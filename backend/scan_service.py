#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SCAN_KB_V1 扫描分析（发型/脸型识别）+ 朗读（TTS）服务层。

- analyze_image：调现有 qwen-vl（复用 hairstyle_review 的 DashScope
  兼容模式调用与 DASHSCOPE_API_KEY，模型 SCAN_VL_MODEL，
  默认 qwen3.8-flash，SCAN_MODEL_V1），按 hairstyle_knowledge 的 schema 输出。
  免费功能：本模块不调用 consume_hairs、不写消费记录。
  图片内容 SHA256 哈希缓存落盘 backend/scan_cache/（非 static，
  不对外暴露），默认 30 天；SCAN_CONTENT_HASH_V1 缓存键按图片
  字节内容算，同一张照片重传换 URL/文件名仍命中、不调模型；
  日志只打哈希前缀，不打图片 URL 全量/密钥。
- synthesize_tts：项目此前无 TTS 能力，走百炼 CosyVoice HTTP 非实时
  合成（POST /api/v1/services/audio/tts/SpeechSynthesizer，复用
  DASHSCOPE_API_KEY；SCAN_TTS_ENDPOINT/MODEL/VOICE 可覆盖，默认主模型
  cosyvoice-v3.5-flash + mp3，TTS_MODEL_V1）。注意 v3.5 无系统音色，
  SCAN_TTS_VOICE 必须填音色复刻/设计返回的专属音色 ID
  （cosyvoice-v3.5-flash- 开头）；未配时自动兜底
  cosyvoice-v3-flash + longanyang 保朗读不断。文本哈希缓存音频到
  backend/static/scan_tts/，返回 /static/scan_tts/<hash>.mp3 相对路径，
  由路由层拼完整 URL。未配置 Key/模型未开通 -> TTS_UNAVAILABLE，
  前端可据此隐藏朗读按钮。
错误统一抛 ScanError(code, message, status)，路由层转 JSON。
"""
import base64
import hashlib
import ipaddress
import json
import os
import re
import time
import uuid
from urllib.parse import urlparse, unquote

import threading

import requests

from secure_download import (  # SEC_FILE_V1
    AUDIO_MAX_BYTES, SafeDownloadError, safe_download, safe_static_path,
    validate_download_url)

MARKER = "SCAN_KB_V1"
TTS_MARKER = "TTS_FIX_V1"
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
_ANALYZE_CACHE_DIR = os.getenv("SCAN_CACHE_DIR") or os.path.join(_BACKEND_DIR, "scan_cache")
_TTS_DIR = os.path.join(_BACKEND_DIR, "static", "scan_tts")


def _sec_file_v3_env_int(name, default, lo, hi):
    try:
        return max(lo, min(hi, int(os.getenv(name, str(default)))))
    except (TypeError, ValueError):
        return default


_CACHE_TTL = _sec_file_v3_env_int(
    "SCAN_CACHE_TTL_SECONDS", 30 * 24 * 3600, 3600, 365 * 24 * 3600)
# SEC_FILE_V3 TTS缓存此前无TTL/无上限：默认30天、500文件/100MB；
# 分析缓存默认2000文件/50MB。均可env调，清理只删哈希命名缓存文件，
# 绝不碰 tts_voice.json 等非哈希文件。
_TTS_CACHE_TTL = _sec_file_v3_env_int(
    "SCAN_TTS_CACHE_TTL_SECONDS", 30 * 24 * 3600, 3600, 365 * 24 * 3600)
_TTS_ENDPOINTS = [e for e in [
    os.getenv("SCAN_TTS_ENDPOINT", ""),
    "https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/audio/tts/SpeechSynthesizer",
    "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer",
] if e]  # TTS_FIX_V2 北京地域优先，与音色创建同域


class ScanError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _hash(*parts):
    return hashlib.sha256("\x00".join(str(p) for p in parts).encode("utf-8")).hexdigest()


# ---------------- 图片 URL 校验（SEC_FILE_V1 白名单防 SSRF） ----------------

def _validate_image_url(image_url):
    url = (image_url or "").strip()
    if not url or len(url) > 2048:
        raise ScanError("SCAN_BAD_REQUEST", "请先上传照片再识别。", 400)
    # SCAN_FIX_V1: 上传返回的本站图是局域网/生产域名 + /static/ 全地址，
    # 先归一化为本站路径走本地读图（containment 校验，防 ../ 穿越）
    parsed = urlparse(url)
    if url.startswith("/static/") or parsed.path.startswith("/static/"):
        if safe_static_path(_BACKEND_DIR, url) is None:
            raise ScanError("SCAN_BAD_REQUEST", "照片地址不正确，请重新上传。", 400)
        return parsed.path if "://" in url else url.split("?")[0]
    # SEC_FILE_V1: 外链只认白名单上游（OSS 等），其余一律拒绝，
    # 不再把任意客户 URL 交给模型侧抓取
    try:
        return validate_download_url(url)
    except SafeDownloadError:
        raise ScanError("SCAN_BAD_REQUEST", "照片地址不正确，请重新上传。", 400)


def _load_image_bytes(image_url):
    """SCAN_CONTENT_HASH_V1: 取图片原始字节 (data, mime)，供内容
    SHA256 算缓存键、未命中时同一份字节转 data URI 喂模型，
    不重复读盘/下载。本站 /static 图读本地文件（开发环境局域网
    地址模型抓不到）；白名单外链（OSS 等）服务端安全下载，
    不让模型抓外链（SCAN_FIX_V2，抓取失败/超时曾致502）。"""
    path = None
    if image_url.startswith("/static/"):
        path = unquote(urlparse(image_url).path)
    else:
        parsed = urlparse(image_url)
        if parsed.path.startswith("/static/"):
            path = unquote(parsed.path)
    if path:
        # SEC_FILE_V1 realpath containment（safe_static_path）
        local = safe_static_path(_BACKEND_DIR, path)
        if not local or not os.path.isfile(local):
            raise ScanError("SCAN_BAD_REQUEST",
                            "照片地址不正确，请重新上传。", 400)
        if os.path.getsize(local) > 10 * 1024 * 1024:
            raise ScanError("SCAN_BAD_REQUEST", "照片太大了，请换一张小一点的。", 400)
        ext = os.path.splitext(local)[1].lower()
        mime = {".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
        with open(local, "rb") as f:
            data = f.read()
        if not data:
            raise ScanError("SCAN_BAD_REQUEST",
                            "照片地址不正确，请重新上传。", 400)
        return data, mime
    parsed = urlparse(image_url)
    host = (parsed.hostname or "").lower()
    last = None
    for attempt in range(3):
        try:
            # SEC_FILE_V1 白名单安全下载（限 10MB/图片魔数）
            resp = safe_download(image_url, max_bytes=10 * 1024 * 1024,
                                 timeout=(10, 30), kind="image")
            resp.raise_for_status()
            data = resp.content
            if not data or len(data) > 10 * 1024 * 1024:
                raise ScanError("SCAN_BAD_REQUEST", "照片太大了，请换一张小一点的。", 400)
            mime = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
            if mime not in ("image/jpeg", "image/png", "image/webp"):
                mime = "image/jpeg"
            print(f"SCAN_FIX_V2 download ok host={host} bytes={len(data)} mime={mime} attempt={attempt+1}", flush=True)
            return data, mime
        except ScanError:
            raise
        except SafeDownloadError:
            # 白名单/类型等确定性拒绝，不重试、不外抛成500
            raise ScanError("SCAN_BAD_REQUEST",
                            "照片地址不正确，请重新上传。", 400)
        except Exception as e:
            last = e
            print(f"SCAN_FIX_V2 download retry attempt={attempt+1} error={type(e).__name__}: {str(e)[:160]}", flush=True)
            time.sleep(1 + attempt)
    raise ScanError("SCAN_MODEL_FAILED", "照片读取失败，本次未扣费。请重新上传再试。", 502) from last


def _image_content(data, mime):
    """SCAN_CONTENT_HASH_V1: 已取到的图片字节转 qwen-vl data URI。"""
    b64 = base64.b64encode(data).decode("ascii")
    return {"type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{b64}"}}


# ---------------- SEC_FILE_V3 缓存容量/TTL清理 ----------------
_CLEANUP_LOCK = threading.Lock()
_CLEANUP_LAST = [0.0]
_ANALYZE_CACHE_RE = re.compile(r"^[0-9a-f]{64}\.json$")
_TTS_CACHE_RE = re.compile(r"^[0-9a-f]{64}\.mp3$")


def _cleanup_one_dir(directory, pattern, ttl, max_files, max_bytes, now):
    """删过期+超容量最旧文件。只认目录直属、哈希命名、非符号链接
    普通文件；返回 (deleted, bytes_freed, kept_files, kept_bytes)。"""
    try:
        names = os.listdir(directory)
    except OSError:
        return 0, 0, 0, 0
    entries = []
    deleted = freed = 0
    for name in names:
        path = os.path.join(directory, name)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            st = os.stat(path)
        except OSError:
            continue
        is_tmp = ".tmp" in name and pattern.match(name.split(".tmp")[0])
        if is_tmp:
            if now - st.st_mtime > 3600:  # 残留临时文件
                try:
                    os.remove(path); deleted += 1; freed += st.st_size
                except OSError:
                    pass
            continue
        if not pattern.match(name):
            continue
        if now - st.st_mtime >= ttl:
            try:
                os.remove(path); deleted += 1; freed += st.st_size
            except OSError:
                entries.append((st.st_mtime, st.st_size, path))
            continue
        entries.append((st.st_mtime, st.st_size, path))
    entries.sort()  # 最旧在前
    total = sum(size for _, size, _ in entries)
    while entries and (len(entries) > max_files or total > max_bytes):
        _, size, path = entries.pop(0)
        try:
            os.remove(path); deleted += 1; freed += size; total -= size
        except OSError:
            break
    return deleted, freed, len(entries), total


def cleanup_scan_caches(force=False):
    """SEC_FILE_V3 节流清理（默认5分钟一次，首调必跑）。失败只记日志
    不影响识别/朗读。返回统计dict或None（节流跳过）。"""
    now = time.time()
    interval = _sec_file_v3_env_int(
        "SCAN_CACHE_CLEANUP_INTERVAL_SECONDS", 300, 60, 86400)
    if not _CLEANUP_LOCK.acquire(blocking=False):
        return None
    try:
        if not force and now - _CLEANUP_LAST[0] < interval:
            return None
        _CLEANUP_LAST[0] = now
        a = _cleanup_one_dir(
            _ANALYZE_CACHE_DIR, _ANALYZE_CACHE_RE, _CACHE_TTL,
            _sec_file_v3_env_int("SCAN_CACHE_MAX_FILES", 2000, 1, 100000),
            _sec_file_v3_env_int("SCAN_CACHE_MAX_BYTES", 50 * 1024 * 1024,
                                 1024, 10 * 1024 ** 3), now)
        t = _cleanup_one_dir(
            _TTS_DIR, _TTS_CACHE_RE, _TTS_CACHE_TTL,
            _sec_file_v3_env_int("SCAN_TTS_CACHE_MAX_FILES", 500, 1, 100000),
            _sec_file_v3_env_int("SCAN_TTS_CACHE_MAX_BYTES", 100 * 1024 * 1024,
                                 1024, 10 * 1024 ** 3), now)
        stats = {"analyze_deleted": a[0], "analyze_kept": a[2],
                 "tts_deleted": t[0], "tts_kept": t[2],
                 "bytes_freed": a[1] + t[1]}
        if a[0] or t[0]:
            print(f"SEC_FILE_V3 scan_cache_cleanup {stats}", flush=True)
        return stats
    except Exception as e:
        print(f"SEC_FILE_V3 scan_cache_cleanup_failed error={type(e).__name__}: {e}",
              flush=True)
        return None
    finally:
        _CLEANUP_LOCK.release()


# ---------------- 分析缓存 ----------------

def _cache_path(key):
    return os.path.join(_ANALYZE_CACHE_DIR, key + ".json")


def _cache_get(key):
    try:
        path = _cache_path(key)
        if os.path.isfile(path) and time.time() - os.path.getmtime(path) >= _CACHE_TTL:
            os.remove(path)  # SEC_FILE_V3 过期即删，不等周期清理
        elif os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"{MARKER} cache_read_failed key={key[:12]} error={type(e).__name__}",
              flush=True)
    return None


def _cache_put(key, payload):
    try:
        os.makedirs(_ANALYZE_CACHE_DIR, exist_ok=True)
        # SEC_FILE_V3 唯一tmp名防并发同key互踩
        tmp = _cache_path(key) + f".tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, _cache_path(key))
        cleanup_scan_caches()
    except Exception as e:
        print(f"{MARKER} cache_write_failed key={key[:12]} error={type(e).__name__}",
              flush=True)


# ---------------- 发型/脸型识别（免费，不扣发丝） ----------------

def analyze_image(scan_type, image_url, rate_check=None):
    """scan_type: hairstyle|face。rate_check: 可选回调，缓存未命中、
    真正调模型前执行，超限时抛 ScanError（缓存命中不计数）。
    返回归一化结果 dict（含 cached/charged_hairs=0）。"""
    cleanup_scan_caches()  # SEC_FILE_V3 节流，首调清过期/超量
    if scan_type not in ("hairstyle", "face"):
        raise ScanError("SCAN_BAD_REQUEST", "识别类型不正确。", 400)
    url = _validate_image_url(image_url)
    try:
        import hairstyle_knowledge as kb
    except Exception as e:
        print(f"{MARKER} kb_import_failed error={type(e).__name__}: {e}", flush=True)
        raise ScanError("SCAN_MODEL_UNAVAILABLE",
                        "识别服务暂未开通，本次未扣费。", 503)
    # SCAN_CONTENT_HASH_V1: 缓存键按图片内容 SHA256，不按 URL——
    # 同一张照片重传换 URL/文件名仍命中，命中不调模型、不计数。
    # 键仍带知识库版本/识别类型/模型，任一变化不吃旧缓存。
    image_data, image_mime = _load_image_bytes(url)
    content_sha256 = hashlib.sha256(image_data).hexdigest()
    model = os.getenv("SCAN_VL_MODEL", "qwen3.8-flash")  # SCAN_MODEL_V1
    key = _hash("SCAN_CONTENT_HASH_V1", kb.KB_VERSION, scan_type,
                content_sha256, model)
    cached = _cache_get(key)
    if cached:
        print(f"{MARKER} SCAN_CONTENT_HASH_V1 analyze cache_hit type={scan_type} "
              f"key={key[:12]} content={content_sha256[:12]}", flush=True)
        return dict(cached, cached=True, charged_hairs=0, free=True)
    if rate_check is not None:
        rate_check()
    if not os.getenv("DASHSCOPE_API_KEY"):
        print(f"{MARKER} analyze unavailable reason=no_dashscope_key type={scan_type}",
              flush=True)
        raise ScanError("SCAN_MODEL_UNAVAILABLE",
                        "识别服务暂未开通，本次未扣费，请稍后再试。", 503)
    try:
        from hairstyle_review import _chat, _parse_json
    except Exception as e:
        print(f"{MARKER} review_import_failed error={type(e).__name__}: {e}", flush=True)
        raise ScanError("SCAN_MODEL_UNAVAILABLE",
                        "识别服务暂未开通，本次未扣费。", 503)
    prompt = kb.build_hairstyle_prompt() if scan_type == "hairstyle" \
        else kb.build_face_prompt()
    # SCAN_CONTENT_HASH_V1: 复用算哈希时已取到的字节，不再读盘/下载
    messages = [{"role": "user", "content": [
        _image_content(image_data, image_mime),
        {"type": "text", "text": prompt}]}]
    started = time.time()
    content = None
    last_exc = None
    for attempt in range(2):
        try:
            content = _chat(messages, model, timeout=90, json_mode=True)
            break
        except Exception as e:
            last_exc = e
            print(f"SCAN_MODEL_V1 model attempt={attempt+1} type={scan_type} model={model} error={type(e).__name__}: {str(e)[:400]}", flush=True)
            if any(x in str(e) for x in ("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404")):
                break
            time.sleep(2)
    if content is None:
        e = last_exc
        # 上游错误只记类型与截断信息，不打图片 URL/密钥
        print(f"{MARKER} analyze model_failed type={scan_type} model={model} "
              f"key={key[:12]} error={type(e).__name__}: {str(e)[:160]}", flush=True)
        # SCAN_FIX_V1: 模型未开通/无权限明确提示，不让客户换照片白试
        if any(s in str(e) for s in ("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404")):
            raise ScanError("SCAN_MODEL_UNAVAILABLE",
                            "识别模型暂未开通，本次未扣费。请联系管理员开通百炼视觉模型。", 503)
        raise ScanError("SCAN_MODEL_FAILED",
                        "这次没识别出来，本次未扣费。换一张清晰正面的照片再试。", 502)
    try:
        raw = _parse_json(content)
    except Exception as e:
        print(f"{MARKER} analyze parse_failed type={scan_type} key={key[:12]} "
              f"error={type(e).__name__}", flush=True)
        raise ScanError("SCAN_PARSE_FAILED",
                        "这次没识别出来，本次未扣费。请再试一次。", 502)
    result = kb.normalize_scan_result(scan_type, raw)
    if not result["summary_lines"]:
        raise ScanError("SCAN_PARSE_FAILED",
                        "这次没识别出来，本次未扣费。换一张清晰正面的照片再试。", 502)
    _cache_put(key, result)
    print(f"{MARKER} SCAN_CONTENT_HASH_V1 analyze ok type={scan_type} model={model} key={key[:12]} content={content_sha256[:12]} "
          f"confidence={result['confidence']} unknowns={len(result['unknowns'])} "
          f"elapsed={time.time() - started:.1f}s charged_hairs=0", flush=True)
    return dict(result, cached=False, charged_hairs=0, free=True)


# ---------------- TTS_VOICE_AUTO_V1 专属音色自动创建 ----------------
# cosyvoice-v3.5-flash 无系统音色：后端用 voice-enrollment 以官方示例
# 音频自动创建专属音色，ID 持久化到 scan_cache/tts_voice.json 复用，
# 不重复创建；创建/轮询失败走兜底模型，朗读不断。
_VOICE_FILE = os.path.join(_ANALYZE_CACHE_DIR, "tts_voice.json")
_VOICE_LOCK = threading.Lock()
_VOICE_SAMPLE_URL = os.getenv(
    "SCAN_TTS_VOICE_SAMPLE_URL",
    "https://dashscope.oss-cn-beijing.aliyuncs.com/samples/audio/cosyvoice/cosyvoice-zeroshot-sample.wav")
_ENROLL_ENDPOINTS = [e for e in [
    os.getenv("SCAN_TTS_ENROLL_ENDPOINT", ""),
    "https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/audio/tts/customization",
    "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/customization",
] if e]


def _voice_record_read():
    try:
        with open(_VOICE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _voice_record_write(record):
    try:
        os.makedirs(_ANALYZE_CACHE_DIR, exist_ok=True)
        tmp = _VOICE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False)
        os.replace(tmp, _VOICE_FILE)
    except Exception as e:
        print(f"TTS_VOICE_AUTO_V1 persist_failed error={type(e).__name__}: {str(e)[:160]}", flush=True)


def _enroll_call(api_key, payload):
    last = None
    for endpoint in _ENROLL_ENDPOINTS:
        try:
            resp = requests.post(endpoint, headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"}, json=payload, timeout=(5, 30))
            if resp.status_code == 200:
                return resp.json()
            last = f"HTTP {resp.status_code} {resp.text[:300]}"
            print(f"TTS_VOICE_AUTO_V1 enroll upstream endpoint={endpoint.split('/')[2]} status={resp.status_code} body={resp.text[:300]}", flush=True)
            if resp.status_code in (401, 403):
                break
        except Exception as e:
            last = f"{type(e).__name__}: {str(e)[:200]}"
            print(f"TTS_VOICE_AUTO_V1 enroll request_failed endpoint={endpoint.split('/')[2]} error={last}", flush=True)
    raise RuntimeError(last or "enroll failed")


def _ensure_auto_voice(api_key, model):
    """返回可用专属音色 ID 或 None（走兜底）。已创建绝不重复创建。"""
    with _VOICE_LOCK:
        record = _voice_record_read() or {}
        voice_id = record.get("voice_id", "")
        if record.get("model") == model and voice_id.startswith(model + "-"):
            if record.get("status") == "OK":
                return voice_id
            if record.get("status") == "FAILED" and time.time() - record.get("updated_at", 0) < 3600:
                return None
        else:
            voice_id = ""
        try:
            if not voice_id:
                data = _enroll_call(api_key, {
                    "model": "voice-enrollment",
                    "input": {"action": "create_voice", "target_model": model,
                              "prefix": "hairscan", "audio": _VOICE_SAMPLE_URL,
                              "language_hints": ["zh"]}})
                out = data.get("output") or {}
                voice_id = out.get("voice_id") or out.get("voice") or ""
                if not voice_id:
                    raise RuntimeError(f"no voice_id in response: {str(data)[:300]}")
                record = {"model": model, "voice_id": voice_id,
                          "status": "PENDING", "updated_at": time.time()}
                _voice_record_write(record)
                print(f"TTS_VOICE_AUTO_V1 created voice={voice_id}", flush=True)
            for attempt in range(6):
                data = _enroll_call(api_key, {
                    "model": "voice-enrollment",
                    "input": {"action": "query_voice", "voice_id": voice_id}})
                out = data.get("output") or {}
                status = str(out.get("status") or "").upper()
                print(f"TTS_VOICE_AUTO_V1 poll attempt={attempt+1} voice={voice_id} status={status or 'unknown'}", flush=True)
                if status == "OK":
                    record.update(status="OK", updated_at=time.time())
                    _voice_record_write(record)
                    return voice_id
                if status in ("UNDEPLOYED", "FAILED", "FAIL"):
                    record.update(status="FAILED", updated_at=time.time())
                    _voice_record_write(record)
                    return None
                time.sleep(5)
            print(f"TTS_VOICE_AUTO_V1 pending voice={voice_id} fallback_this_time=1", flush=True)
            return None
        except Exception as e:
            print(f"TTS_VOICE_AUTO_V1 ensure_failed model={model} error={str(e)[:300]}", flush=True)
            if voice_id:
                _voice_record_write({"model": model, "voice_id": voice_id,
                                     "status": "PENDING", "updated_at": time.time()})
            return None


# ---------------- TTS_XIAODOUZI_V1 小豆子音色优先 ----------------
# tang 在百炼控制台音色库选的「小豆子」ID 形如
# cosyvoice-v3.5-flash-bailian-...（页面截断）。用 voice-enrollment
# list_voice 按 prefix=bailian 查本账号音色，命中即持久化复用；
# 查不到不报错，走原自动创建音色兜底，朗读不断。
_XIAODOUZI_CHECKED = False


def _find_xiaodouzi_voice(api_key, model):
    global _XIAODOUZI_CHECKED
    record = _voice_record_read() or {}
    if (record.get("source") == "xiaodouzi_bailian"
            and record.get("model") == model
            and record.get("status") == "OK"
            and str(record.get("voice_id", "")).startswith(model + "-bailian-")):
        return record["voice_id"]
    if _XIAODOUZI_CHECKED:
        return None
    _XIAODOUZI_CHECKED = True
    try:
        for page in range(5):
            data = _enroll_call(api_key, {
                "model": "voice-enrollment",
                "input": {"action": "list_voice", "prefix": "bailian",
                          "page_index": page, "page_size": 50}})
            out = data.get("output") or {}
            voices = out.get("voices") or out.get("voice_list") or []
            if not voices:
                break
            for item in voices:
                if not isinstance(item, dict):
                    continue
                voice_id = str(item.get("voice_id") or item.get("voice") or "")
                status = str(item.get("status") or "OK").upper()
                target = str(item.get("target_model") or model)
                if (voice_id.startswith(model + "-bailian-")
                        and target == model and status == "OK"):
                    _voice_record_write({
                        "model": model, "voice_id": voice_id, "status": "OK",
                        "source": "xiaodouzi_bailian", "updated_at": time.time()})
                    print(f"TTS_XIAODOUZI_V1 found voice={voice_id}", flush=True)
                    return voice_id
            if len(voices) < 50:
                break
        print(f"TTS_XIAODOUZI_V1 not_found model={model} fallback=auto_voice", flush=True)
    except Exception as e:
        print(f"TTS_XIAODOUZI_V1 list_failed model={model} error={str(e)[:300]}", flush=True)
    return None


# ---------------- 朗读 TTS（点开才合成，文本哈希缓存） ----------------

def synthesize_tts(text, lang="zh", rate_check=None):
    """返回 {audio_path: /static/scan_tts/<hash>.mp3, cached, format}。
    SEC_FILE_V3 rate_check: 缓存未命中、真合成前执行（命中不计数），
    超限抛 ScanError。未配置/模型未开通抛 TTS_UNAVAILABLE(503)，
    上游失败 TTS_FAILED(502)。免费不扣发丝。"""
    cleanup_scan_caches()  # SEC_FILE_V3 节流清理
    clean = " ".join(str(text or "").split()).strip()
    if not clean:
        raise ScanError("TTS_BAD_REQUEST", "没有可朗读的内容。", 400)
    if len(clean) > 500:
        raise ScanError("TTS_TEXT_TOO_LONG", "朗读内容太长了，请分段朗读。", 400)
    lang = (lang or "zh").strip().lower()
    if lang not in ("zh", "en"):
        lang = "zh"
    # TTS_MODEL_V1: 主模型 cosyvoice-v3.5-flash（0.8元/万字符）。
    # v3.5 无系统音色，voice 必须是复刻/设计专属音色 ID；
    # 未配专属音色时不拿 longanyang 硬填（上游会拒绝），走兜底候选。
    model = os.getenv("SCAN_TTS_MODEL", "cosyvoice-v3.5-flash")
    voice = os.getenv("SCAN_TTS_VOICE", "")
    if not voice:
        record = _voice_record_read() or {}
        if record.get("model") == model and record.get("status") == "OK":
            voice = record.get("voice_id", "")
    # TTS_XIAODOUZI_V1: 未显式配 SCAN_TTS_VOICE 时优先小豆子音色
    if not os.getenv("SCAN_TTS_VOICE") and model.startswith("cosyvoice-v3.5"):
        _api_key_early = os.getenv("DASHSCOPE_API_KEY")
        if _api_key_early:
            _xiaodouzi = _find_xiaodouzi_voice(_api_key_early, model)
            if _xiaodouzi:
                voice = _xiaodouzi
    # 缓存键含音色标识，换小豆子后旧音色音频不命中
    key = _hash(model, lang, clean, voice or "TTS_XIAODOUZI_V1")
    filename = key + ".mp3"
    local = os.path.join(_TTS_DIR, filename)
    rel = f"/static/scan_tts/{filename}"
    if os.path.isfile(local) and os.path.getsize(local) > 0:
        if time.time() - os.path.getmtime(local) < _TTS_CACHE_TTL:
            print(f"{MARKER} tts cache_hit key={key[:12]} chars={len(clean)}", flush=True)
            return {"audio_path": rel, "cached": True, "format": "mp3"}
        try:
            os.remove(local)  # SEC_FILE_V3 TTS缓存过期删后重合成
            print(f"SEC_FILE_V3 tts cache_expired key={key[:12]}", flush=True)
        except OSError:
            pass
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        print(f"{MARKER} tts unavailable reason=no_dashscope_key", flush=True)
        raise ScanError("TTS_UNAVAILABLE", "朗读功能暂未开通。", 503)
    if rate_check is not None:
        rate_check()  # SEC_FILE_V3 真合成计数（含音色创建/上游成本前）
    # TTS_FIX_V1: 主模型失败重试+备用模型兜底，上游错误原文进日志
    # TTS_MODEL_V1: v3.5 只有配了专属音色才作主候选，否则直接兜底
    candidates = []
    if model.startswith("cosyvoice-v3.5"):
        if not voice.startswith(model + "-"):
            voice = _ensure_auto_voice(api_key, model) or ""
        if voice.startswith(model + "-"):
            candidates.append((model, voice))
        else:
            print(f"TTS_MODEL_V1 voice_missing model={model} "
                  f"fallback=cosyvoice-v3-flash/longanyang", flush=True)
        candidates.append(("cosyvoice-v3-flash", "longanyang"))
    else:
        candidates.append((model, voice or "longanyang"))
        if model == "cosyvoice-v3-flash":
            candidates.append(("qwen-audio-3.1-tts-flash", "longanhuan_v3.1"))
    audio_content = None
    remote_audio_url = None
    last_status = None
    last_body = ""
    _tts_start = time.time()
    _tts_budget = 90  # TTS_TIMEOUT_V1 总预算秒，前端120秒内必返回
    for cand_model, cand_voice in candidates:
        if time.time() - _tts_start > _tts_budget:
            print(f"TTS_TIMEOUT_V1 budget_exceeded elapsed={time.time()-_tts_start:.1f}s", flush=True)
            break
        payload = {"model": cand_model,
                   "input": {"text": clean, "voice": cand_voice,
                             "format": "mp3", "sample_rate": 24000,
                             "language_hints": ["zh" if lang == "zh" else "en"]}}
        for attempt, _endpoint in enumerate(_TTS_ENDPOINTS[:2]):
            if time.time() - _tts_start > _tts_budget:
                break
            try:
                resp = requests.post(
                    _endpoint,
                    headers={"Authorization": f"Bearer {api_key}",
                             "Content-Type": "application/json"},
                    json=payload, timeout=(5, 30))
            except Exception as e:
                print(f"{TTS_MARKER} tts request_failed model={cand_model} attempt={attempt+1} "
                      f"error={type(e).__name__}: {str(e)[:200]}", flush=True)
                continue
            last_status = resp.status_code
            last_body = resp.text[:800]
            if resp.status_code != 200:
                print(f"{TTS_MARKER} tts upstream status={resp.status_code} model={cand_model} "
                      f"voice={cand_voice} attempt={attempt+1} body={resp.text[:300]}", flush=True)
                if 400 <= resp.status_code < 500:
                    break  # TTS_TIMEOUT_V1 4xx换端点无意义，直接下一候选
                continue  # TTS_FIX_V2 换端点重试
            # TTS_FIX_V3 上游200也可能只给audio.data(base64)或空url，两种都接
            try:
                _audio_obj = (resp.json().get("output") or {}).get("audio") or {}
                audio_url = _audio_obj.get("url") or ""
                _audio_data = _audio_obj.get("data") or ""
            except Exception:
                print(f"TTS_FIX_V3 tts bad_response model={cand_model} body={resp.text[:300]}", flush=True)
                continue
            if _audio_data:
                try:
                    import base64 as _b64
                    audio_content = _b64.b64decode(_audio_data)
                    print(f"TTS_FIX_V3 tts synth_ok_data model={cand_model} bytes={len(audio_content)}", flush=True)
                    break
                except Exception as e:
                    print(f"TTS_FIX_V3 tts data_decode_failed error={type(e).__name__}", flush=True)
                    continue
            # TTS_FIX_V4 上游实际返回 http://dashscope-result-*.aliyuncs.com/...，
            # SEC_FILE_V1 统一白名单校验并升级 https 后安全下载。
            try:
                audio_url = validate_download_url(str(audio_url))
            except SafeDownloadError as _e:
                print(f"TTS_FIX_V4 tts bad_audio_url model={cand_model} error={_e}", flush=True)
                continue
            try:
                audio = safe_download(audio_url, max_bytes=AUDIO_MAX_BYTES,
                                      timeout=(5, 15), kind="audio")
                audio.raise_for_status()
                if not audio.content or len(audio.content) > 10 * 1024 * 1024:
                    raise ValueError("audio size invalid")
                audio_content = audio.content
                print(f"{TTS_MARKER} tts synth_ok model={cand_model} voice={cand_voice} bytes={len(audio_content)}", flush=True)
                break
            except Exception as e:
                print(f"{TTS_MARKER} tts download_failed model={cand_model} error={type(e).__name__}: {str(e)[:160]}", flush=True)
                remote_audio_url = audio_url  # TTS_TIMEOUT_V1 合成已成功，下载失败直返远程音频播放
                break
        if audio_content or remote_audio_url:
            break
    if not audio_content and remote_audio_url:
        print(f"TTS_TIMEOUT_V1 remote_audio_return elapsed={time.time()-_tts_start:.1f}s", flush=True)
        return {"audio_path": remote_audio_url, "cached": False, "format": "mp3"}
    if not audio_content:
        try:
            os.makedirs(_ANALYZE_CACHE_DIR, exist_ok=True)
            with open(os.path.join(_ANALYZE_CACHE_DIR, "tts_last_error.json"), "w", encoding="utf-8") as _f:
                json.dump({"status": last_status, "body": last_body, "candidates": candidates, "ts": time.time()}, _f, ensure_ascii=False)
        except Exception:
            pass
        print(f"TTS_FIX_V3 tts all_failed status={last_status} body={last_body[:300]} candidates={candidates}", flush=True)
        if last_status and 400 <= last_status < 500:
            raise ScanError("TTS_UNAVAILABLE", "朗读模型暂未开通，请在百炼开通 cosyvoice-v3.5-flash 并配置专属音色。", 503)
        raise ScanError("TTS_FAILED", "朗读合成失败，请稍后再试。", 502)
    os.makedirs(_TTS_DIR, exist_ok=True)
    tmp = local + f".tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}"  # SEC_FILE_V3
    with open(tmp, "wb") as f:
        f.write(audio_content)
    os.replace(tmp, local)
    cleanup_scan_caches()  # SEC_FILE_V3 写后节流清理超量最旧
    print(f"{MARKER} tts ok model={model} key={key[:12]} chars={len(clean)} "
          f"bytes={len(audio_content)}", flush=True)
    return {"audio_path": rel, "cached": False, "format": "mp3"}

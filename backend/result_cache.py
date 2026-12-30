#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RESULT_CACHE_V1 生成图结果缓存库（后端）。

一句话生成（ai_hairstyle）/ 发型迁移（face_merge、combined）/
发型提取（hair_segment）/ 素描（combined，经 add-sketch）/
手绘视频（drawing_video，含重生成素描的 combined bundle）/
发型立体展示（hair_showcase，drama 接口 style=hair_showcase）
相同输入命中时直接给旧结果：不调上游 API，扣费口径不变（调用方
仍走 HairService.consume_hairs/bundle 正常扣费、写历史）。前端传
force_regenerate=true 时绕过缓存真调 API，成功后覆盖旧缓存。
短剧主角/素描短剧（随机剧情）不进本缓存；扫描识别/TTS 已自带
缓存且免费，不走本库。

口径：
- 按用户隔离：cache_key 含 user_id，绝不把 A 的结果图给 B。
- 图片指纹优先文件字节 SHA256（同图换文件名/重新上传仍命中）；
  无本地文件时退化为规范化 URL（去 query/fragment，防签名参数变化）。
- 文本参数规范化（去首尾空白、合并连续空白、英文小写）后入 key。
- 表 generation_result_cache 由本模块首次使用时 checkfirst 自建，
  无需人工 DDL；建表/查询/写入任一失败都 fail-open（记日志、
  当未命中），绝不挡生成、绝不改变扣费。
- TTL 默认 45 天（与历史保留一致），RESULT_CACHE_TTL_DAYS 可调，
  0 表示不过期；过期或结果文件已不存在/校验不过视为未命中。
- 总开关 RESULT_CACHE_ENABLED=0/false 可整体停用（命中与写入都停）。
"""
import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta
from urllib.parse import urlparse

MARKER = "RESULT_CACHE_V1"
_TABLE_READY = False
_TABLE_LOCK = threading.Lock()


def _log(msg):
    print(f"{MARKER} {msg}", flush=True)


def cache_enabled():
    return os.getenv("RESULT_CACHE_ENABLED", "1").strip().lower() not in (
        "0", "false", "no", "off")


def force_regenerate(data):
    """解析前端 force_regenerate（JSON bool/数字/字符串、form 字符串）。"""
    if not data:
        return False
    try:
        value = data.get("force_regenerate")
    except AttributeError:
        return False
    if value is True:
        return True
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def normalize_text(value):
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def fingerprint_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return "file:" + h.hexdigest()


def fingerprint_url(url):
    raw = str(url or "").strip()
    try:
        p = urlparse(raw)
        if p.scheme in ("http", "https") and p.netloc:
            raw = f"{p.scheme.lower()}://{p.netloc.lower()}{p.path}"
        else:
            raw = raw.split("?")[0].split("#")[0]
    except Exception:
        raw = raw.split("?")[0].split("#")[0]
    return "url:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def image_fingerprint(path=None, url=None):
    """本地文件存在用字节指纹，否则用 URL 指纹；都没有回 None。"""
    if path and isinstance(path, str) and os.path.isfile(path):
        try:
            return fingerprint_file(path)
        except OSError as e:
            _log(f"fingerprint_file failed path={os.path.basename(path)} "
                 f"error={type(e).__name__}: {e}")
    if url:
        return fingerprint_url(url)
    if path:
        return fingerprint_url(path)
    return None


def make_key(service_type, user_id, parts):
    """parts: dict，值须已是字符串/数字/bool/None（图片先转指纹）。"""
    canonical = json.dumps(
        {"v": 1, "service": service_type, "user_id": user_id, "parts": parts},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _ttl_days():
    try:
        return max(0, int(os.getenv("RESULT_CACHE_TTL_DAYS", "45")))
    except (TypeError, ValueError):
        return 45


def _ensure_table():
    global _TABLE_READY
    if _TABLE_READY:
        return True
    with _TABLE_LOCK:
        if _TABLE_READY:
            return True
        from models import db, GenerationResultCache
        GenerationResultCache.__table__.create(db.engine, checkfirst=True)
        _TABLE_READY = True
        _log("table generation_result_cache ready (checkfirst)")
        return True


def lookup(cache_key):
    """命中回 dict(result_url/sketch_url/service_type/extra)，否则 None。"""
    if not cache_key or not cache_enabled():
        return None
    try:
        _ensure_table()
        from sqlalchemy import text
        from models import db
        with db.engine.connect() as conn:
            row = conn.execute(text(
                "SELECT service_type, result_url, sketch_url, extra_json, "
                "updated_at FROM generation_result_cache "
                "WHERE cache_key = :k"), {"k": cache_key}).fetchone()
        if not row:
            return None
        service_type, result_url, sketch_url, extra_json, updated_at = row
        ttl = _ttl_days()
        if ttl and updated_at:
            if isinstance(updated_at, str):
                updated_at = datetime.fromisoformat(updated_at)
            if updated_at < datetime.now() - timedelta(days=ttl):
                _log(f"expired key={cache_key[:12]} service={service_type}")
                evict(cache_key)
                return None
        extra = {}
        if extra_json:
            try:
                extra = json.loads(extra_json) or {}
            except (TypeError, ValueError):
                extra = {}
        # hit_count/last_hit_at 只做统计，失败不影响命中交付
        try:
            with db.engine.begin() as conn:
                conn.execute(text(
                    "UPDATE generation_result_cache "
                    "SET hit_count = hit_count + 1, last_hit_at = :now "
                    "WHERE cache_key = :k"),
                    {"k": cache_key, "now": datetime.now()})
        except Exception as e:
            _log(f"hit_count update failed error={type(e).__name__}: {e}")
        return {"service_type": service_type, "result_url": result_url,
                "sketch_url": sketch_url, "extra": extra}
    except Exception as e:
        _log(f"lookup failed fail_open error={type(e).__name__}: {e}")
        return None


def store(cache_key, service_type, user_id, result_url,
          sketch_url=None, extra=None):
    """生成成功且已扣费后写入/覆盖；失败只记日志。回 True/False。"""
    if not cache_key or not result_url or not cache_enabled():
        return False
    try:
        _ensure_table()
        from sqlalchemy import text
        from models import db
        now = datetime.now()
        params = {
            "k": cache_key, "uid": user_id, "st": service_type,
            "ru": result_url, "su": sketch_url,
            "extra": json.dumps(extra or {}, ensure_ascii=False),
            "now": now,
        }
        if db.engine.dialect.name == "mysql":
            sql = (
                "INSERT INTO generation_result_cache "
                "(cache_key, user_id, service_type, result_url, sketch_url, "
                "extra_json, hit_count, created_at, updated_at) "
                "VALUES (:k, :uid, :st, :ru, :su, :extra, 0, :now, :now) "
                "ON DUPLICATE KEY UPDATE service_type = VALUES(service_type), "
                "result_url = VALUES(result_url), "
                "sketch_url = VALUES(sketch_url), "
                "extra_json = VALUES(extra_json), updated_at = VALUES(updated_at)")
        else:
            sql = (
                "INSERT INTO generation_result_cache "
                "(cache_key, user_id, service_type, result_url, sketch_url, "
                "extra_json, hit_count, created_at, updated_at) "
                "VALUES (:k, :uid, :st, :ru, :su, :extra, 0, :now, :now) "
                "ON CONFLICT(cache_key) DO UPDATE SET "
                "service_type = excluded.service_type, "
                "result_url = excluded.result_url, "
                "sketch_url = excluded.sketch_url, "
                "extra_json = excluded.extra_json, "
                "updated_at = excluded.updated_at")
        with db.engine.begin() as conn:
            conn.execute(text(sql), params)
        _log(f"stored key={cache_key[:12]} service={service_type} "
             f"user_id={user_id}")
        return True
    except Exception as e:
        _log(f"store failed fail_open error={type(e).__name__}: {e}")
        return False


def evict(cache_key):
    if not cache_key:
        return
    try:
        _ensure_table()
        from sqlalchemy import text
        from models import db
        with db.engine.begin() as conn:
            conn.execute(text(
                "DELETE FROM generation_result_cache WHERE cache_key = :k"),
                {"k": cache_key})
        _log(f"evicted key={cache_key[:12]}")
    except Exception as e:
        _log(f"evict failed fail_open error={type(e).__name__}: {e}")

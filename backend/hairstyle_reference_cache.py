#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HAIR_AUTO_REF_V1 发型库点选自动参考图。

客户点选发型库（只有发型名+note、没上传参考图）时，后台按描述用
百炼 DashScope 文生图（wan2.5-t2i-preview，与 generate_hairstyle_refs.py
同一通道）生成一张该发型的参考人像图，缓存到
static/hairstyle_refs/cache/<hash>.png 复用：每款式只生成一次，
之后所有客户直接命中缓存，不再花文生图成本。
默认热门款已有预置参考图（static/hairstyle_refs/*.png）直接命中。
不抓取网络图片（版权/稳定性）。

HAIR_REVIEW_V1 三方会审（见 hairstyle_review.py）：新生成参考图时
词典规格（标准答案）强制注入提示词，qwen 文本解析与词典比对、
qwen-vl 核对生成图关键属性；VL 不过带修正提示词重生成（限 2 次），
仍不过抛错上层不扣费。qwen 调用失败降级放行（标记 unverified），
词典规格仍生效。缓存键加版本 v2，旧错图（v1 键，如板寸/平头旧缓存）
不再命中，旧文件保留不删、自然隔离；会审通过/降级放行的图写同名
.review.json sidecar，命中已会审缓存零新增调用。预置图按发型名
精确匹配（堵圆寸子串误命中寸头预置），preset/已会审缓存零调用。

预热：部署后低峰期在 backend 目录执行
  python hairstyle_reference_cache.py --hot
或指定款式：
  python hairstyle_reference_cache.py "鸡毛头，..." "韩式微分碎盖，..."
需环境变量 DASHSCOPE_API_KEY（与素描通道共用）。

HAIR_MANUAL_V1 手动备用图：tang（理发师）把靠谱样式图放进
private_manual/hairstyle_refs_manual/<发型名>/（SEC_FILE_V2 已移出
static 公开目录，如 hairstyle_refs_manual/板寸/1.jpg、2.jpg，
支持 jpg/jpeg/png/webp），后端每次生成前自动扫描入候选池，
source=manual、初始权重 90 优先被选；放图后无需重启，
下一次该发型生成即生效。194 款文件夹与清单/说明由后端自动预建，
发型名与发型库精确匹配（见 manual_hairstyle_names.py）。
"""
import hashlib
import json
import os
import random
import shutil
import threading
import time
import uuid

import requests

try:
    from secure_download import (  # SEC_FILE_V1
        IMAGE_MAX_BYTES, is_within, safe_download, safe_download_to_file,
        safe_static_path)
except ImportError:
    from .secure_download import (  # type: ignore
        IMAGE_MAX_BYTES, is_within, safe_download, safe_download_to_file,
        safe_static_path)

try:
    from hairstyle_review import (
        REVIEW_VERSION, compare_attrs, correction_text, lookup_spec,
        rule_parse, spec_prompt_text, text_parse, vl_check,
    )
except ImportError:  # 以包方式导入时
    from .hairstyle_review import (  # type: ignore
        REVIEW_VERSION, compare_attrs, correction_text, lookup_spec,
        rule_parse, spec_prompt_text, text_parse, vl_check,
    )

try:
    from face_mask import batch_mask_manual, ensure_masked, mask_image_file
except ImportError:
    from .face_mask import batch_mask_manual, ensure_masked, mask_image_file  # type: ignore

try:
    from manual_hairstyle_names import HAIR_LIBRARY_ENTRIES, HAIR_LIBRARY_NAMES
except ImportError:  # 以包方式导入时
    from .manual_hairstyle_names import (  # type: ignore
        HAIR_LIBRARY_ENTRIES, HAIR_LIBRARY_NAMES,
    )

REVIEW_MARKER = "HAIR_REVIEW_V1"
MAX_VL_REGENERATE = 2  # VL 核对不过时最多重生成次数（不含首图）

MARKER = "HAIR_AUTO_REF_V1"
EVOLVE_MARKER = "HAIR_EVOLVE_V1"
MAX_CANDIDATES = 10         # HAIR_EVOLVE_V2 每款最多 10 张备用候选图
WEIGHT_MIN, WEIGHT_MAX = 5.0, 100.0
# 正/负反馈权重增量：保存/分享最强，生成成功弱正，失败/无效强负
FEEDBACK_DELTAS = {"save": 5.0, "share": 5.0, "success": 2.0,
                   "regenerate": 1.0, "failure": -8.0, "invalid": -8.0}
# 池满后探索新图概率：偶尔生成挑战者，与最低分比优，胜者入池
EXPLORE_RATE = float(os.getenv("HAIR_EVOLVE_EXPLORE_RATE", "0.1"))
# HAIR_EVOLVE_V2 客户上传图入池门槛：会审分 >=80 且关键属性零冲突才入池
CUSTOMER_POOL_MIN_SCORE = float(os.getenv("HAIR_EVOLVE_CUSTOMER_MIN_SCORE", "80"))
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
REF_DIR = os.path.join(_BASE_DIR, "static", "hairstyle_refs")
CACHE_DIR = os.path.join(REF_DIR, "cache")
POOL_DIR = os.path.join(CACHE_DIR, "pool")  # HAIR_EVOLVE_V1 候选池（图+JSON，无需 DDL）
# HAIR_MANUAL_V1 手动备用图：<发型名>/1.jpg、2.jpg，自动扫描入池
# SEC_FILE_V2 manual 移出 static：未打码/隔离图不再能经
# /static/hairstyle_refs/manual/<发型名>/1.jpg 猜路径直达（生产
# nginx 直服 /static/，Flask 拦截挡不住，必须物理移出）。
# 旧位置只作投递口：启动/监听/生成前自动迁入新目录并改池引用。
MANUAL_MARKER = "HAIR_MANUAL_V1"
MANUAL_DIR = os.path.join(_BASE_DIR, "private_manual",
                          "hairstyle_refs_manual")
LEGACY_MANUAL_DIR = os.path.join(REF_DIR, "manual")
MANUAL_WEIGHT = 90.0        # 理发师手动图初始权重，高于生成图(85)/预置(70)
MANUAL_EXTS = (".jpg", ".jpeg", ".png", ".webp")
T2I_ENDPOINT = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis"
T2I_MODEL = os.getenv("HAIRSTYLE_REF_T2I_MODEL", "wan2.5-t2i-preview")

# 已有预置参考图（generate_hairstyle_refs.py 生成），按发型名命中零成本
PRESET_REFS = {
    "前刺": "qianci.png",
    "羊毛卷": "yangmaojuan.png",
    "纹理烫": "wenlitang.png",
    "背头": "beitou.png",
    "中分": "zhongfen.png",
    "寸头": "cuntou.png",
    "法式卷": "fashijuan.png",
    "侧分": "cefenduanfa.png",
}

# 热门预热清单（描述口径与发型库点选拼出的描述尽量一致即可，
# 缓存键按发型名优先，见 cache_key）
HOT_PREWARM = [
    ("鸡毛头", "男"), ("韩式微分碎盖", "男"), ("前刺发型", "男"),
    ("纹理烫", "男"), ("寸头", "男"), ("侧分短发", "男"),
    ("羊毛卷", "女"), ("法式卷", "女"), ("中分长发", "女"),
    ("锁骨发", "女"), ("大波浪", "女"), ("黑长直", "女"),
]


def _norm(text):
    return "".join((text or "").split()).strip("，,。")


def cache_key(hairstyle_name, description):
    """缓存键优先发型名（同款不同 note/标签共用一张参考图，摊薄成本），
    无名时用完整描述。HAIR_REVIEW_V1：键加版本 v2，旧错图不再命中。"""
    base = _norm(hairstyle_name) or _norm(description)
    return hashlib.sha256(f"{REVIEW_VERSION}|{base}".encode("utf-8")).hexdigest()[:24]


def _sidecar_path(cache_path):
    return cache_path[:-len(".png")] + ".review.json" if cache_path.endswith(".png") \
        else cache_path + ".review.json"


def _reviewed_cache_hit(cache_path):
    """已会审缓存命中：图 + 同名 .review.json（版本 v2）都在才算，
    无 sidecar 的图不直接复用（防未会审图被当已会审）。"""
    if not (os.path.exists(cache_path) and os.path.getsize(cache_path) > 10240):
        return False
    try:
        with open(_sidecar_path(cache_path), encoding="utf-8") as f:
            meta = json.load(f)
        return meta.get("version") == REVIEW_VERSION
    except (OSError, ValueError):
        return False


def _preset_path(hairstyle_name, description=""):
    """HAIR_REVIEW_V1：预置图按发型名精确匹配，不再子串匹配
    （堵圆寸误命中寸头预置、前刺发型误命中前刺等）。"""
    filename = PRESET_REFS.get(_norm(hairstyle_name))
    if not filename:
        return None
    path = os.path.join(REF_DIR, filename)
    if os.path.exists(path) and os.path.getsize(path) > 10240:
        return path
    return None


def _build_prompt(description, gender, hairstyle_name="", correction=""):
    if gender == "女" or any(k in description for k in ("女士", "女生", "女发")):
        who = "一位年轻中国女性"
    elif gender == "男" or any(k in description for k in ("男士", "男生", "男发")):
        who = "一位年轻中国男性"
    else:
        who = "一位年轻中国人"
    prompt = (
        f"{who}，正面半身肖像，发型是：{description}。"
        "头发完整清晰展示，发丝细节真实，无帽子无发饰遮挡，"
        "纯白背景，影棚人像摄影，写实高清，自然表情。"
    )
    # HAIR_REVIEW_V1：词典命中时规格正向+负面强制注入（词典是标准答案）
    spec = lookup_spec(hairstyle_name, description)
    if spec:
        prompt += spec_prompt_text(spec)
    if correction:
        prompt += correction
    return prompt


def _generate_t2i(description, gender, output_path, hairstyle_name="", correction=""):
    api_key = os.getenv("DASHSCOPE_API_KEY")
    if not api_key:
        raise RuntimeError("DASHSCOPE_API_KEY 未配置")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-DashScope-Async": "enable",
    }
    payload = {
        "model": T2I_MODEL,
        "input": {"prompt": _build_prompt(description, gender,
                                           hairstyle_name=hairstyle_name,
                                           correction=correction)},
        "parameters": {"n": 1, "size": "1024*1024"},
    }
    resp = requests.post(T2I_ENDPOINT, headers=headers, json=payload, timeout=60)
    resp.raise_for_status()
    task_id = (resp.json().get("output") or {}).get("task_id")
    if not task_id:
        raise RuntimeError(f"文生图无 task_id: {resp.text[:200]}")

    query_url = f"https://dashscope.aliyuncs.com/api/v1/tasks/{task_id}"
    auth = {"Authorization": f"Bearer {api_key}"}
    deadline = time.time() + 240
    while time.time() < deadline:
        time.sleep(5)
        q = requests.get(query_url, headers=auth, timeout=30)
        if q.status_code != 200:
            continue
        output = q.json().get("output") or {}
        status = output.get("task_status")
        if status == "SUCCEEDED":
            results = output.get("results") or []
            img_url = results[0].get("url") if results else None
            if not img_url:
                raise RuntimeError("文生图成功但无图片 URL")
            # SEC_FILE_V1 文生图结果白名单安全下载
            img = safe_download(img_url, max_bytes=IMAGE_MAX_BYTES,
                                timeout=(10, 60), kind="image")
            img.raise_for_status()
            if len(img.content) < 10240:
                raise RuntimeError("文生图结果过小，疑似无效图")
            tmp_path = f"{output_path}.tmp{os.getpid()}"
            with open(tmp_path, "wb") as f:
                f.write(img.content)
            os.replace(tmp_path, output_path)  # 原子落盘，防并发读到半张图
            return
        if status == "FAILED":
            raise RuntimeError(f"文生图失败: {output.get('message', '未知错误')}")
    raise RuntimeError("文生图超时")


def _generate_with_review(description, hairstyle_name, gender, cache_path, key):
    """HAIR_REVIEW_V1 三方会审生成：①词典 ②qwen文本 ③qwen-vl核图。
    词典是标准答案：文本冲突以词典为准（规格已注入提示词）；
    VL 不过带修正提示词重生成（限 MAX_VL_REGENERATE 次），仍不过抛错
    （上层不扣费、提示换描述/上传参考图）；文本/VL 调用失败降级，
    VL 不可用放行并标记 unverified。"""
    spec = lookup_spec(hairstyle_name, description)
    dict_attrs = rule_parse(hairstyle_name, description)
    text_attrs, text_err = text_parse(hairstyle_name, description)
    text_mismatch = compare_attrs(dict_attrs, text_attrs) if text_attrs else {}
    if text_attrs and text_mismatch:
        print(f"{REVIEW_MARKER} name={hairstyle_name or '-'} dict_vs_text=conflict "
              f"mismatch={text_mismatch} resolution=dict_wins", flush=True)
    # 期望属性：词典命中以词典为准；未命中以规则提取为准、文本补缺
    expected = dict(dict_attrs) if spec else {**(text_attrs or {}), **dict_attrs}

    candidate = f"{cache_path}.candidate{os.getpid()}.png"
    correction = ""
    vl_attrs, vl_err, vl_mismatch = None, None, {}
    attempts = 0
    try:
        while True:
            attempts += 1
            _generate_t2i(description, gender, candidate,
                          hairstyle_name=hairstyle_name, correction=correction)
            vl_attrs, vl_err = vl_check(candidate, hairstyle_name, description)
            if vl_attrs is None:
                # VL 不可用降级放行（词典规格提示词已生效），标记 unverified
                verified, degrade = False, f"vl_unavailable: {vl_err}"
                break
            vl_mismatch = compare_attrs(expected, vl_attrs)
            if not vl_mismatch:
                verified, degrade = True, None
                break
            print(f"{REVIEW_MARKER} name={hairstyle_name or '-'} vl=mismatch "
                  f"attempt={attempts} mismatch={vl_mismatch}", flush=True)
            if attempts > MAX_VL_REGENERATE:
                raise RuntimeError(
                    "发型参考图会审未通过，本次未扣费。请换个描述再试，"
                    "或上传一张想要的发型参考图后再生成。")
            correction = correction_text(vl_mismatch, spec)
        # 通过/降级放行：原子落缓存 + 写 sidecar 标记
        os.replace(candidate, cache_path)
        meta = {
            "marker": REVIEW_MARKER, "version": REVIEW_VERSION,
            "name": hairstyle_name or "", "key": key,
            "verified": verified, "unverified": not verified,
            "degrade": degrade, "attempts": attempts,
            "retries": attempts - 1,
            "dict_attrs": dict_attrs, "text_attrs": text_attrs,
            "text_error": text_err, "vl_attrs": vl_attrs, "vl_error": vl_err,
            "expected_attrs": expected, "ts": int(time.time()),
        }
        tmp_meta = _sidecar_path(cache_path) + f".tmp{os.getpid()}"
        with open(tmp_meta, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False)
        os.replace(tmp_meta, _sidecar_path(cache_path))
        print(f"{REVIEW_MARKER} name={hairstyle_name or '-'} key={key} "
              f"dict={'hit:' + spec['name'] if spec else 'rule'} "
              f"text={'degraded' if text_attrs is None else ('conflict_dict_wins' if text_mismatch else 'agree')} "
              f"vl={'degraded_unverified' if vl_attrs is None else 'agree'} "
              f"verified={verified} retries={attempts - 1}", flush=True)
        return meta
    finally:
        try:
            if os.path.exists(candidate):
                os.remove(candidate)
        except OSError:
            pass



# ---------------- HAIR_EVOLVE_V1 自我进化比优候选池 ----------------
# HAIR_EVOLVE_V2 每款发型最多 10 张候选参考图。来源：系统生成图、预置图，
# 以及客户上传参考图中三方会审高分者——入池前必须脱敏（裁发型区+面部
# 像素化模糊），绝不存客户原图人像；生成结果图仍不入池。
# 初始权重=三方会审符合度；生成成功/保存/分享加权，失败/无效降权；
# 按权重百分比加权选择，同一客户同款连续生成避开上一张轮换；
# 池未满 10 张时生成新图入池积累，池满后低概率生成挑战者比优淘汰最低分。
# 存储：POOL_DIR/<key>.json + 候选图文件，无需数据库 DDL。

def _clamp_weight(w):
    return max(WEIGHT_MIN, min(WEIGHT_MAX, float(w)))


def _initial_weight(meta, source):
    """初始权重来自会审符合度：VL 三方一致最高，降级未核对次之，预置居中。"""
    if source == "manual":
        return MANUAL_WEIGHT
    if source == "preset":
        return 70.0
    if not meta:
        return 50.0
    if meta.get("verified"):
        # 一次通过 85 分，每多重试一轮扣 5（说明越难生成对）
        return _clamp_weight(85.0 - 5.0 * int(meta.get("retries") or 0))
    return 50.0  # unverified 降级放行


def _pool_path(key):
    return os.path.join(POOL_DIR, f"{key}.json")


def _load_pool(key):
    try:
        with open(_pool_path(key), encoding="utf-8") as f:
            pool = json.load(f)
        pool.setdefault("candidates", [])
        pool.setdefault("last_by_user", {})
        # 文件已消失的候选剔除，防选到坏图
        pool["candidates"] = [c for c in pool["candidates"]
                              if os.path.exists(c.get("path", ""))
                              and os.path.getsize(c["path"]) > 10240]
        return pool
    except (OSError, ValueError):
        return {"key": key, "candidates": [], "last_by_user": {}}


def _save_pool(key, pool):
    os.makedirs(POOL_DIR, exist_ok=True)
    tmp = _pool_path(key) + f".tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(pool, f, ensure_ascii=False)
    os.replace(tmp, _pool_path(key))


def _add_candidate(pool, path, source, meta=None, weight_override=None):
    """候选入池；满 10 张时与最低分比优，胜者留下、败者淘汰（删池内文件）。"""
    cand = {
        "id": uuid.uuid4().hex[:12], "path": path, "source": source,
        "weight": _clamp_weight(weight_override) if weight_override is not None else _initial_weight(meta, source),
        "uses": 0, "success": 0, "failure": 0, "save": 0, "share": 0,
        "verified": bool(meta and meta.get("verified")),
        "created_at": int(time.time()), "last_used_at": 0,
    }
    pool["candidates"].append(cand)
    if len(pool["candidates"]) > MAX_CANDIDATES:
        # HAIR_MANUAL_V1：手动图受保护不被淘汰，其余按权重比优
        pool["candidates"].sort(
            key=lambda c: (c.get("source") == "manual", c["weight"]),
            reverse=True)
        evicted = pool["candidates"][MAX_CANDIDATES:]
        pool["candidates"] = pool["candidates"][:MAX_CANDIDATES]
        for old in evicted:
            print(f"{EVOLVE_MARKER} evict id={old['id']} weight={old['weight']:.1f} "
                  f"source={old['source']}", flush=True)
            if old["path"].startswith(POOL_DIR):
                try:
                    os.remove(old["path"])
                except OSError:
                    pass
        if cand not in pool["candidates"]:
            return None  # 挑战者比优落败，不入池
    print(f"{EVOLVE_MARKER} add id={cand['id']} source={source} "
          f"weight={cand['weight']:.1f} pool={len(pool['candidates'])}/{MAX_CANDIDATES}",
          flush=True)
    return cand


def _select_candidate(pool, user_id=None, rng=None):
    """按权重百分比加权选择；同一客户避开上一张（轮换防千人一面），
    池里只剩一张时返回最高权重那张。"""
    cands = pool.get("candidates") or []
    if not cands:
        return None
    rng = rng or random
    last_id = None
    if user_id is not None:
        last_id = (pool.get("last_by_user") or {}).get(str(user_id))
    choices = [c for c in cands if c["id"] != last_id] or list(cands)
    total = sum(_clamp_weight(c["weight"]) for c in choices)
    roll = rng.random() * total
    picked = choices[-1]
    for c in choices:
        roll -= _clamp_weight(c["weight"])
        if roll <= 0:
            picked = c
            break
    pct = _clamp_weight(picked["weight"]) / total * 100 if total else 0
    print(f"{EVOLVE_MARKER} select id={picked['id']} weight={picked['weight']:.1f} "
          f"prob={pct:.1f}% pool={len(cands)} last={last_id or '-'}", flush=True)
    return picked


def record_reference_feedback(hairstyle_name, description, candidate_id, event):
    """反馈加/降权：save/share/success/regenerate 加权，failure/invalid 降权。
    权重钳制 5-100，防单图锁死或被一次失败打死。返回新权重或 None。"""
    if event not in FEEDBACK_DELTAS or not candidate_id:
        return None
    key = cache_key(hairstyle_name, description)
    pool = _load_pool(key)
    for cand in pool["candidates"]:
        if cand["id"] == candidate_id:
            old = cand["weight"]
            cand["weight"] = _clamp_weight(old + FEEDBACK_DELTAS[event])
            if event in ("success", "failure", "invalid", "save", "share"):
                cand[event if event != "invalid" else "failure"] = \
                    cand.get(event if event != "invalid" else "failure", 0) + 1
            _save_pool(key, pool)
            print(f"{EVOLVE_MARKER} feedback event={event} id={candidate_id} "
                  f"weight={old:.1f}->{cand['weight']:.1f}", flush=True)
            return cand["weight"]
    return None


def _generate_candidate(description, hairstyle_name, gender, key):
    """生成一张新候选图（走三方会审，不过抛错不入池），落池目录。"""
    os.makedirs(POOL_DIR, exist_ok=True)
    cand_path = os.path.join(POOL_DIR, f"{key}_{uuid.uuid4().hex[:8]}.png")
    meta = _generate_with_review(description, hairstyle_name, gender, cand_path, key)
    return cand_path, meta



def _desensitize_customer_image(src_path, dst_path):
    """FACE_MASK_V1 客户图入池脱敏：人脸检测打码（内缩椭圆保护
    刘海/鬓角/发型轮廓），整图保留不裁切；无脸/低置信抛错不入池，
    绝不存未打码原图。"""
    result = mask_image_file(src_path, dst_path)
    if result["status"] != "masked":
        raise RuntimeError(f"客户参考图脸部打码隔离 reason={result['status']}")
    if os.path.getsize(dst_path) <= 10240:
        os.remove(dst_path)
        raise RuntimeError("脱敏图过小")


def _fetch_customer_image(image_ref):
    """取客户参考图到临时文件。返回 (path, is_temp)。
    SEC_FILE_V1: 本地只认 static 内文件（containment）；远程走统一
    白名单安全下载（https/公网 DNS/重定向校验/10MB/图片魔数）。"""
    _static_root = os.path.join(_BASE_DIR, "static")
    if image_ref and os.path.isabs(str(image_ref)) and \
            is_within(str(image_ref), _static_root) and \
            os.path.isfile(str(image_ref)):
        return str(image_ref), False
    _local = safe_static_path(_BASE_DIR, image_ref)
    if _local and os.path.isfile(_local):
        return _local, False
    if not (image_ref or "").startswith(("http://", "https://")):
        raise RuntimeError("客户参考图不可达")
    os.makedirs(POOL_DIR, exist_ok=True)
    tmp = os.path.join(POOL_DIR, f".customer_tmp_{uuid.uuid4().hex[:8]}.img")
    try:
        safe_download_to_file(image_ref, tmp, max_bytes=10 * 1024 * 1024,
                              timeout=(5, 30), kind="image")
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return tmp, True


def evaluate_customer_reference(image_ref, hairstyle_name="", description="",
                                gender=""):
    """HAIR_EVOLVE_V2 客户上传参考图择优入池（生成成功后后台调用）。
    三方会审：①词典/规则 ②qwen文本 ③qwen-vl核图。评分口径：
    可比关键属性 >=3、零冲突、会审分>=CUSTOMER_POOL_MIN_SCORE(默认80)
    才入池；初始权重=会审分。低分/VL不可用不入池，不影响客户生成。
    入池图经脱敏，source=customer_upload，与生成图同池比优轮换。
    返回入池候选 dict 或 None。"""
    description = (description or "").strip()
    if not image_ref or not (hairstyle_name or description):
        return None
    os.makedirs(POOL_DIR, exist_ok=True)
    key = cache_key(hairstyle_name, description)
    tmp_path, is_temp, dst_path = None, False, None
    try:
        src_path, is_temp = _fetch_customer_image(image_ref)
        tmp_path = src_path if is_temp else None
        spec = lookup_spec(hairstyle_name, description)
        dict_attrs = rule_parse(hairstyle_name, description)
        text_attrs, _ = text_parse(hairstyle_name, description)
        expected = dict(dict_attrs) if spec else {**(text_attrs or {}), **dict_attrs}
        vl_attrs, vl_err = vl_check(src_path, hairstyle_name, description)
        if not vl_attrs:
            print(f"{EVOLVE_MARKER} customer_upload skip name={hairstyle_name or '-'} "
                  f"reason=vl_unavailable error={vl_err}", flush=True)
            return None
        comparable = [k for k in expected if k in vl_attrs]
        mismatch = compare_attrs(expected, vl_attrs)
        matched = len(comparable) - len(mismatch)
        # 会审分：属性全对且可比项越多分越高（3项80、4项88、5项95）
        score = 0.0
        if comparable and not mismatch:
            score = min(95.0, 56.0 + 8.0 * len(comparable)
                        + (7.0 if spec else 0.0))
        print(f"{EVOLVE_MARKER} customer_upload eval name={hairstyle_name or '-'} "
              f"comparable={len(comparable)} matched={matched} "
              f"mismatch={mismatch} score={score:.1f} "
              f"threshold={CUSTOMER_POOL_MIN_SCORE:.0f}", flush=True)
        if len(comparable) < 3 or mismatch or score < CUSTOMER_POOL_MIN_SCORE:
            print(f"{EVOLVE_MARKER} customer_upload rejected "
                  f"name={hairstyle_name or '-'} score={score:.1f}", flush=True)
            return None
        # 脱敏落池文件（绝不存原图），同图去重靠内容哈希
        dst_path = os.path.join(POOL_DIR, f"{key}_cu_{uuid.uuid4().hex[:8]}.jpg")
        _desensitize_customer_image(src_path, dst_path)
        with open(dst_path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        pool = _load_pool(key)
        if any(c.get("content_hash") == digest for c in pool["candidates"]):
            os.remove(dst_path); dst_path = None
            print(f"{EVOLVE_MARKER} customer_upload duplicate skip", flush=True)
            return None
        added = _add_candidate(pool, dst_path, "customer_upload",
                               meta={"verified": True},
                               weight_override=score)
        if added is None:  # 满池比优落败，删脱敏图
            if os.path.exists(dst_path):
                os.remove(dst_path)
            print(f"{EVOLVE_MARKER} customer_upload evicted_by_pool "
                  f"name={hairstyle_name or '-'} score={score:.1f}", flush=True)
            return None
        added["content_hash"] = digest
        added["review_score"] = score
        _save_pool(key, pool)
        print(f"{EVOLVE_MARKER} customer_upload pooled id={added['id']} "
              f"source=customer_upload weight={added['weight']:.1f} "
              f"pool={len(pool['candidates'])}/{MAX_CANDIDATES}", flush=True)
        return added
    except Exception as e:
        print(f"{EVOLVE_MARKER} customer_upload failed "
              f"name={hairstyle_name or '-'} error={type(e).__name__}: {e}",
              flush=True)
        if dst_path and os.path.exists(dst_path):
            try: os.remove(dst_path)
            except OSError: pass
        return None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try: os.remove(tmp_path)
            except OSError: pass


# ---------------- HAIR_MANUAL_V1 手动备用图 ----------------
# tang 把图放进 manual/<发型名>/1.jpg、2.jpg（jpg/jpeg/png/webp），
# 每次生成前自动扫描：新图以 source=manual、权重 90 入池优先被选，
# 无需重启；删图后候选自动失效（_load_pool 剔除文件消失的候选）；
# 同名文件替换内容直接生效（候选路径直指手动文件）。

def _file_sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# MANUAL_UPLOAD_MARK_V1：投递目录留已上传标记，tang 一眼区分进度。
# 私有目录已有可用图 -> 投递目录/<发型名>/已上传N张.txt；没有 -> 空文件夹。
# 标记只记张数与文件名，不含图片；删标记会在下轮刷新时自动重建。
UPLOAD_MARK_PREFIX = "已上传"
UPLOAD_MARK_SUFFIX = "张.txt"

# MANUAL_MINT_V1：已上传款投递文件夹变薄荷绿，tang 一眼区分进度。
# macOS 双标记：自定义薄荷绿文件夹图标（Icon\r 资源叉）+ 绿色
# Finder 标签「已上传」；未上传保持默认蓝文件夹、无此标签。
# 非 macOS（生产 Linux）自动跳过，不影响生成/迁移/打码。
MINT_TAG_NAME = "已上传"
MINT_TAG_COLOR = 2  # Finder 标签颜色序号：2=绿
_MINT_STATE = {}
_MINT_RSRC_CACHE = None


def _xattr_call(func_name, path, name, value=None):
    """ctypes 调 libSystem xattr（macOS Python 无 os.setxattr 时兜底）。"""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    func = getattr(libc, func_name)
    p = os.fsencode(path)
    n = name.encode()
    if func_name == "setxattr":
        buf = ctypes.create_string_buffer(value, len(value))
        return func(p, n, buf, len(value), 0, 0) == 0
    if func_name == "removexattr":
        return func(p, n, 0) == 0
    size = func(p, n, None, 0, 0, 0)  # getxattr 先问长度
    if size <= 0:
        return None
    buf = ctypes.create_string_buffer(size)
    got = func(p, n, buf, size, 0, 0)
    return buf.raw[:got] if got > 0 else None


def _mint_folder_png():
    """PIL 现画 512 薄荷绿文件夹图（无外部素材依赖）。"""
    import io
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([36, 96, 226, 176], 28, fill=(43, 176, 130, 255))
    d.rounded_rectangle([36, 128, 476, 436], 36, fill=(43, 176, 130, 255))
    d.rounded_rectangle([36, 168, 476, 436], 36, fill=(126, 231, 193, 255))
    d.rounded_rectangle([36, 168, 476, 216], 24, fill=(167, 243, 214, 255))
    d.line([64, 392, 448, 392], fill=(43, 176, 130, 255), width=10)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _mint_resource_fork():
    """薄荷绿图标打包成 Icon\r 用的资源叉（icns 资源 -16455）。"""
    global _MINT_RSRC_CACHE
    if _MINT_RSRC_CACHE is not None:
        return _MINT_RSRC_CACHE
    import struct
    png = _mint_folder_png()
    chunk = b"ic09" + struct.pack(">I", len(png) + 8) + png
    icns = b"icns" + struct.pack(">I", len(chunk) + 8) + chunk
    data_area = struct.pack(">I", len(icns)) + icns
    data_off, map_off = 256, 256 + len(data_area)
    map_len = 50
    header = struct.pack(">IIII", data_off, map_off,
                         len(data_area), map_len) + b"\x00" * 240
    rmap = (struct.pack(">IIII", data_off, map_off,
                        len(data_area), map_len)
            + struct.pack(">IHHH", 0, 0, 0, 28)
            + struct.pack(">H", 50)
            + struct.pack(">H", 0) + b"icns"
            + struct.pack(">HH", 0, 10)
            + struct.pack(">hH", -16455, 0xFFFF)
            + b"\x00\x00\x00\x00" + b"\x00" * 4)
    _MINT_RSRC_CACHE = header + data_area + rmap
    return _MINT_RSRC_CACHE


def _set_finder_flag(path, bit, on):
    import struct
    raw = _xattr_call("getxattr", path, "com.apple.FinderInfo")
    info = bytearray(raw[:32].ljust(32, b"\x00") if raw else b"\x00" * 32)
    flags = struct.unpack(">H", info[8:10])[0]
    flags = flags | bit if on else flags & ~bit
    info[8:10] = struct.pack(">H", flags)
    _xattr_call("setxattr", path, "com.apple.FinderInfo", bytes(info))


def _apply_mint_mark(drop, done):
    """已上传 -> 薄荷绿图标+绿标签；未上传 -> 还原默认。幂等。"""
    import sys
    if sys.platform != "darwin" or _MINT_STATE.get(drop) == done:
        return
    try:
        import plistlib
        raw = _xattr_call("getxattr", drop,
                          "com.apple.metadata:_kMDItemUserTags")
        tags = []
        if raw:
            try:
                tags = [t for t in plistlib.loads(raw)
                        if isinstance(t, str)
                        and t.split("\n")[0] != MINT_TAG_NAME]
            except Exception:
                tags = []
        if done:
            tags.append(f"{MINT_TAG_NAME}\n{MINT_TAG_COLOR}")
        if tags:
            _xattr_call("setxattr", drop,
                        "com.apple.metadata:_kMDItemUserTags",
                        plistlib.dumps(tags, fmt=plistlib.FMT_BINARY))
        else:
            _xattr_call("removexattr", drop,
                        "com.apple.metadata:_kMDItemUserTags")
        icon = os.path.join(drop, "Icon\r")
        if done:
            if not os.path.exists(icon):
                open(icon, "wb").close()
            _xattr_call("setxattr", icon, "com.apple.ResourceFork",
                        _mint_resource_fork())
            _set_finder_flag(icon, 0x4000, True)   # Icon\r 本身隐藏
            _set_finder_flag(drop, 0x0400, True)   # 文件夹有自定义图标
        else:
            if os.path.exists(icon):
                os.remove(icon)
            _set_finder_flag(drop, 0x0400, False)
        _MINT_STATE[drop] = done
    except Exception as e:
        print(f"MANUAL_MINT_V1 failed folder={os.path.basename(drop)} "
              f"error={e}", flush=True)



def _manual_image_names(folder):
    try:
        return sorted(
            fn for fn in os.listdir(folder)
            if fn.lower().endswith(MANUAL_EXTS)
            and os.path.isfile(os.path.join(folder, fn))
            and os.path.getsize(os.path.join(folder, fn)) > 10240)
    except OSError:
        return []


def _write_text_if_changed(path, text):
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return
    except OSError:
        pass
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _refresh_manual_upload_marks():
    """按私有目录实际图数刷新投递目录标记与总进度（幂等）。"""
    try:
        os.makedirs(LEGACY_MANUAL_DIR, exist_ok=True)
        done, todo = [], []
        for name in HAIR_LIBRARY_NAMES:
            drop = os.path.join(LEGACY_MANUAL_DIR, name)
            os.makedirs(drop, exist_ok=True)
            images = _manual_image_names(os.path.join(MANUAL_DIR, name))
            want = (f"{UPLOAD_MARK_PREFIX}{len(images)}"
                    f"{UPLOAD_MARK_SUFFIX}" if images else None)
            for fn in os.listdir(drop):
                if (fn.startswith(UPLOAD_MARK_PREFIX)
                        and fn.endswith(UPLOAD_MARK_SUFFIX)
                        and fn != want):
                    os.remove(os.path.join(drop, fn))
            if want:
                done.append((name, len(images)))
                _write_text_if_changed(
                    os.path.join(drop, want),
                    f"{name} 已上传 {len(images)} 张参考图。\n"
                    "图片已自动迁入私有文件夹并打码入池，"
                    "本文件只是进度标记。\n"
                    "已存文件：" + "、".join(images) + "\n"
                    "继续补图：把新图放进本文件夹即可，"
                    "会自动迁入并更新张数。\n")
            else:
                todo.append(name)
            _apply_mint_mark(drop, bool(images))  # MANUAL_MINT_V1 薄荷绿
        lines = [f"参考图上传进度：已上传 {len(done)}/"
                 f"{len(HAIR_LIBRARY_NAMES)} 款，"
                 f"未上传 {len(todo)} 款。",
                 "看法：薄荷绿文件夹=已传，默认蓝文件夹=未传；"
                 "已传款里还有 已上传N张.txt 记张数。", "", "已上传："]
        lines += [f"- {name}：{count} 张" for name, count in done]
        lines += ["", "未上传："] + [f"- {name}" for name in todo]
        _write_text_if_changed(
            os.path.join(LEGACY_MANUAL_DIR, "上传进度.txt"),
            "\n".join(lines) + "\n")
        return len(done), len(todo)
    except OSError as e:
        print(f"MANUAL_UPLOAD_MARK_V1 refresh failed error={e}",
              flush=True)
        return 0, 0


def _migrate_legacy_manual():
    """SEC_FILE_V2 把旧 static/hairstyle_refs/manual/ 里的手动图
    （含 .facemask.json sidecar）迁到 MANUAL_DIR（static 外），
    并把候选池 JSON 里的旧路径改写为新路径，权重/反馈不丢。
    目标同名已存在时不覆盖：旧图改名加 .legacy 后缀留档待 tang
    核对（不留在公开 static 里）。返回迁移文件数。"""
    import shutil
    moved = 0
    if not os.path.isdir(LEGACY_MANUAL_DIR):
        _refresh_manual_upload_marks()  # MANUAL_UPLOAD_MARK_V1 建投递目录+标记
        return 0
    for root, _dirs, files in os.walk(LEGACY_MANUAL_DIR):
        for fn in files:
            if not (fn.lower().endswith(MANUAL_EXTS)
                    or fn.endswith(".facemask.json")):
                continue
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, LEGACY_MANUAL_DIR)
            dst = os.path.join(MANUAL_DIR, rel)
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.exists(dst):
                    if _file_sha256(dst) == _file_sha256(src):
                        os.remove(src)  # 内容一致的已迁副本，清公开残留
                        continue
                    dst = dst + ".legacy"
                    if os.path.exists(dst):
                        continue  # 两边都留档过，不再动，日志提示人工核对
                shutil.move(src, dst)
                moved += 1
            except OSError as e:
                print(f"SEC_FILE_V2 manual migrate failed file={rel} "
                      f"error={e}", flush=True)
    if moved:
        # 池 JSON 旧路径改写，避免候选因文件搬家被 _load_pool 剔除
        try:
            for fn in os.listdir(POOL_DIR):
                if not fn.endswith(".json"):
                    continue
                pool_path = os.path.join(POOL_DIR, fn)
                with open(pool_path, encoding="utf-8") as f:
                    text = f.read()
                if LEGACY_MANUAL_DIR in text:
                    with open(pool_path, "w", encoding="utf-8") as f:
                        f.write(text.replace(LEGACY_MANUAL_DIR, MANUAL_DIR))
        except OSError as e:
            print(f"SEC_FILE_V2 pool path rewrite failed error={e}",
                  flush=True)
        print(f"SEC_FILE_V2 manual migrated files={moved} "
              f"to=private_manual/hairstyle_refs_manual", flush=True)
    _refresh_manual_upload_marks()  # MANUAL_UPLOAD_MARK_V1 迁完更新张数标记
    return moved


def ensure_manual_dirs():
    """预建 manual 新目录下 194 款发型文件夹 + 清单与放图说明（幂等）。
    后端启动（模块导入）时自动执行，先迁旧 static 里的存量图，
    tang 只需往新目录对应文件夹放图（旧目录放图也会被自动迁入）。"""
    try:
        _migrate_legacy_manual()
        os.makedirs(MANUAL_DIR, exist_ok=True)
        os.makedirs(LEGACY_MANUAL_DIR, exist_ok=True)
        for name in HAIR_LIBRARY_NAMES:
            os.makedirs(os.path.join(MANUAL_DIR, name), exist_ok=True)
            # MANUAL_UPLOAD_MARK_V1 投递目录同步预建，空=未上传
            os.makedirs(os.path.join(LEGACY_MANUAL_DIR, name),
                        exist_ok=True)
        _refresh_manual_upload_marks()  # MANUAL_UPLOAD_MARK_V1 启动刷标记
        list_path = os.path.join(MANUAL_DIR, "发型清单.txt")
        if not os.path.exists(list_path):
            with open(list_path, "w", encoding="utf-8") as f:
                f.write(f"发型库共 {len(HAIR_LIBRARY_ENTRIES)} 条，"
                        "每款一个同名文件夹，往里放 1.jpg、2.jpg 即可。\n\n")
                for i, (name, gender, htype) in enumerate(
                        HAIR_LIBRARY_ENTRIES, 1):
                    f.write(f"{i:3d}. {name}（{gender}/{htype}）"
                            f"  -> manual/{name}/\n")
        readme_path = os.path.join(MANUAL_DIR, "README_放图说明.txt")
        if not os.path.exists(readme_path):
            with open(readme_path, "w", encoding="utf-8") as f:
                f.write(
                    "手动备用发型图放图说明（HAIR_MANUAL_V1）\n"
                    "========================================\n\n"
                    "位置：backend/private_manual/hairstyle_refs_manual/<发型名>/\n"
                    "（SEC_FILE_V2 已移出 static 公开目录，未打码图不公开）\n"
                    "例如：hairstyle_refs_manual/板寸/1.jpg、2.jpg\n"
                    "旧位置 static/hairstyle_refs/manual/ 放图会被自动迁入新目录。\n\n"
                    "规则：\n"
                    "1. 文件夹名就是发型名，已按发型库 194 条预建，"
                    "不要改名；清单见同目录 发型清单.txt。\n"
                    "2. 每款放 1-2 张（可多放），文件名 1.jpg、2.jpg，"
                    "支持 jpg/jpeg/png/webp。\n"
                    "3. 图要正面、发型完整清晰、无帽子遮挡，"
                    "单张大于 10KB。\n"
                    "4. 放好即生效：不用重启后端，下一次客户选该发型"
                    "生成时自动扫描入池，手动图权重 90 优先被选。\n"
                    "5. 换图直接覆盖同名文件；删图后该图自动停用。\n"
                    "6. 手动图不会被自动淘汰；生成图/客户图照常"
                    "在同一候选池里比优轮换。\n"
                    "7. 看进度：旧投递目录 static/hairstyle_refs/manual/"
                    "里薄荷绿文件夹=已传（带绿色已上传标签），"
                    "默认蓝文件夹=未传；已传款里 已上传N张.txt 记张数，"
                    "总表看同目录 上传进度.txt。\n")
    except OSError as e:
        print(f"{MANUAL_MARKER} ensure_dirs failed error={e}", flush=True)


# ---------------- FACE_MASK_WATCH_V1 manual 文件夹监听自动打码 ----------------
# 后端启动后后台轮询 manual/：新图/换图文件稳定（大小+修改时间连续
# 两轮不变，防拷贝到一半就处理）后自动脸部打码，不用等生成触发；
# 生成前 _sync_manual_candidates 仍兜底 ensure_masked，未打码不入池。
# 轮询免新依赖（不用 watchdog）；间隔 FACE_MASK_WATCH_INTERVAL 秒
# （默认 10），FACE_MASK_WATCH_DISABLE=1 可关。
WATCH_MARKER = "FACE_MASK_WATCH_V1"
_WATCH_STARTED = False
_WATCH_LOCK = threading.Lock()


def _watch_scan_once(seen):
    """扫一轮 manual 图，返回更新后的 {path: (size, mtime)}。
    稳定文件调 ensure_masked（sidecar 哈希防重复，隔离图不反复刷日志
    靠 sidecar 命中直接返回）。"""
    _migrate_legacy_manual()  # SEC_FILE_V2 旧投递口新图先迁出 static
    current = {}
    for root, _dirs, files in os.walk(MANUAL_DIR):
        for fn in files:
            if not fn.lower().endswith(MANUAL_EXTS):
                continue
            path = os.path.join(root, fn)
            try:
                st = os.stat(path)
            except OSError:
                continue
            if st.st_size <= 10240:
                continue
            current[path] = (st.st_size, st.st_mtime)
    for path, sig in current.items():
        prev_sig, processed = seen.get(path, (None, False))
        if prev_sig == sig and not processed:
            # 连续两轮稳定且未处理：打码一次，之后只等文件变化
            try:
                ensure_masked(path)
            except Exception as e:
                print(f"{WATCH_MARKER} mask_failed file="
                      f"{os.path.basename(path)} error={e}", flush=True)
            current[path] = (sig, True)
        elif prev_sig == sig:
            current[path] = (sig, True)
        else:
            current[path] = (sig, False)
    return current


def _watch_loop():
    interval = max(3, int(os.getenv("FACE_MASK_WATCH_INTERVAL", "10")))
    print(f"{WATCH_MARKER} started dir=manual interval={interval}s "
          f"（新图放好后自动脸部打码，生成前兜底复检）", flush=True)
    seen = {}
    while True:
        try:
            seen = _watch_scan_once(seen)
        except Exception as e:
            print(f"{WATCH_MARKER} scan_failed error={e}", flush=True)
        time.sleep(interval)


def start_manual_watch():
    """后端启动时启动监听线程（幂等，daemon 不阻塞退出）。"""
    global _WATCH_STARTED
    if os.getenv("FACE_MASK_WATCH_DISABLE") == "1":
        print(f"{WATCH_MARKER} disabled by env", flush=True)
        return
    with _WATCH_LOCK:
        if _WATCH_STARTED:
            return
        _WATCH_STARTED = True
    threading.Thread(target=_watch_loop, daemon=True,
                     name="face-mask-watch").start()


def _manual_files(hairstyle_name, description=""):
    """扫描 manual/<发型名>/ 下的手动图，返回排序后的绝对路径列表。
    发型名精确匹配发型库；无名时用描述首段兜底匹配文件夹。"""
    _migrate_legacy_manual()  # SEC_FILE_V2 生成前兜底迁旧投递口
    name = _norm(hairstyle_name)
    if name not in HAIR_LIBRARY_NAMES:
        head = _norm((description or "").split("，")[0].split(",")[0])
        name = head if head in HAIR_LIBRARY_NAMES else name
    if not name:
        return []
    folder = os.path.join(MANUAL_DIR, name)
    if not os.path.isdir(folder):
        return []
    try:
        files = [os.path.join(folder, fn) for fn in sorted(os.listdir(folder))
                 if fn.lower().endswith(MANUAL_EXTS)
                 and os.path.isfile(os.path.join(folder, fn))
                 and os.path.getsize(os.path.join(folder, fn)) > 10240]
    except OSError:
        return []
    return files


def _sync_manual_candidates(pool, hairstyle_name, description=""):
    """把 manual/ 里的新图同步进候选池（source=manual，权重 90）。
    已入池的同路径图不重复添加、权重不重置（保留反馈升降）。
    返回本次新增数量。"""
    added = 0
    known_paths = {c.get("path") for c in pool["candidates"]}
    for path in _manual_files(hairstyle_name, description):
        # FACE_MASK_V1 入池前自动脸部打码；无脸/低置信隔离不入池，
        # 已入池的同路径图也原地打码（不留未打码图在池里）
        if not ensure_masked(path):
            continue
        if path in known_paths:
            continue
        cand = _add_candidate(pool, path, "manual",
                              meta={"verified": True},
                              weight_override=MANUAL_WEIGHT)
        if cand is not None:
            cand["manual_file"] = os.path.basename(path)
            added += 1
            print(f"{MANUAL_MARKER} pooled name={hairstyle_name or '-'} "
                  f"file={os.path.basename(path)} weight={MANUAL_WEIGHT:.1f} "
                  f"pool={len(pool['candidates'])}/{MAX_CANDIDATES}",
                  flush=True)
    return added



def get_reference_candidate(description, hairstyle_name="", gender="", user_id=None):
    """返回 dict(path, source, candidate_id, weight)。失败抛 RuntimeError 不扣费。
    池未满 10 张：生成新图入池并用新图（积累备用图，越用越全）；
    生成失败且池里有图时回退选已有图，不阻断客户。
    池满：按权重轮换选择，低概率生成挑战者比优。"""
    description = (description or "").strip()
    if not description:
        raise RuntimeError("发型描述为空")
    os.makedirs(POOL_DIR, exist_ok=True)
    key = cache_key(hairstyle_name, description)

    # 池锁防同款并发写池（多进程安全），排队上限 20 分钟
    lock_path = _pool_path(key) + ".lock"
    waited = 0
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock_path) > 1800:
                    os.remove(lock_path)
                    continue
            except OSError:
                pass
            if waited >= 1200:
                raise RuntimeError("参考图生成排队超时")
            time.sleep(3)
            waited += 3
    try:
        pool = _load_pool(key)
        # 存量迁移：预置图/已会审旧缓存作为首张候选入池（不重复生成）
        if not pool["candidates"]:
            preset = _preset_path(hairstyle_name, description)
            legacy = os.path.join(CACHE_DIR, f"{key}.png")
            if preset:
                _add_candidate(pool, preset, "preset")
            elif _reviewed_cache_hit(legacy):
                _add_candidate(pool, legacy, "cache")
        # HAIR_MANUAL_V1：每次生成前自动扫描手动图入池（放图免重启生效）
        _sync_manual_candidates(pool, hairstyle_name, description)
        has_manual = any(c.get("source") == "manual"
                         for c in pool["candidates"])

        picked, source = None, None
        # 有理发师手动图时不再花成本生成积累，直接在池内比优轮换
        need_new = (not has_manual
                    and len(pool["candidates"]) < MAX_CANDIDATES)
        explore = (not need_new and not has_manual
                   and len(pool["candidates"]) >= MAX_CANDIDATES
                   and random.random() < EXPLORE_RATE)
        if need_new or explore:
            try:
                cand_path, meta = _generate_candidate(
                    description, hairstyle_name, gender, key)
                added = _add_candidate(pool, cand_path, "generated", meta)
                if added is not None:
                    picked, source = added, "generated"
                else:
                    source = "cache"  # 挑战者落败，改选池内图
            except Exception as e:
                if not pool["candidates"]:
                    raise  # 池空且生成失败：上层不扣费
                print(f"{EVOLVE_MARKER} generate_failed fallback_pool "
                      f"name={hairstyle_name or '-'} error={e}", flush=True)
                source = "cache"
        if picked is None:
            picked = _select_candidate(pool, user_id=user_id)
            source = source or (picked["source"] if picked["source"]
                                in ("manual", "preset") else "cache")
        # FACE_MASK_WATCH_V1 生成前兜底：选中的 manual 图复检打码，
        # 未打码/隔离图剔除重选，绝不把未打码图送去生成
        if picked.get("source") == "manual" and not ensure_masked(picked["path"]):
            print(f"{WATCH_MARKER} guard_evict candidate={picked['id']} "
                  f"file={os.path.basename(picked['path'])}（未打码不入池）",
                  flush=True)
            pool["candidates"] = [c for c in pool["candidates"]
                                  if c["id"] != picked["id"]]
            picked = _select_candidate(pool, user_id=user_id)
            if picked is None:
                _save_pool(key, pool)
                raise RuntimeError("参考图脸部打码隔离，本次未扣费，请稍后再试")
            source = picked["source"] if picked["source"] in (
                "manual", "preset") else "cache"
        picked["uses"] = picked.get("uses", 0) + 1
        picked["last_used_at"] = int(time.time())
        if user_id is not None:
            pool.setdefault("last_by_user", {})[str(user_id)] = picked["id"]
            # 只保留最近 500 个客户轮换记录，防 JSON 无限涨
            if len(pool["last_by_user"]) > 500:
                pool["last_by_user"] = dict(
                    list(pool["last_by_user"].items())[-500:])
        _save_pool(key, pool)
        print(f"{MARKER} source={source} name={hairstyle_name or '-'} key={key} "
              f"candidate={picked['id']} weight={picked['weight']:.1f} "
              f"pool={len(pool['candidates'])}/{MAX_CANDIDATES}", flush=True)
        return {"path": picked["path"], "source": source,
                "candidate_id": picked["id"], "weight": picked["weight"]}
    finally:
        try:
            os.remove(lock_path)
        except OSError:
            pass


def get_or_create_reference(description, hairstyle_name="", gender="", user_id=None):
    """兼容旧调用：返回 (本地参考图路径, source)。"""
    result = get_reference_candidate(description, hairstyle_name=hairstyle_name,
                                     gender=gender, user_id=user_id)
    return result["path"], result["source"]


# HAIR_MANUAL_V1：后端启动时预建 194 款手动图文件夹+清单/说明
ensure_manual_dirs()
# FACE_MASK_WATCH_V1：后端启动监听 manual 新图自动打码
# （命令行批处理/预热时不启监听，避免与批处理抢同一文件）
if __name__ != "__main__":
    start_manual_watch()


if __name__ == "__main__":
    import sys
    from dotenv import load_dotenv
    load_dotenv(os.path.join(_BASE_DIR, ".env"))
    args = sys.argv[1:]
    if args == ["--mask-manual"]:
        # FACE_MASK_V1 存量 manual 图批处理打码
        batch_mask_manual(MANUAL_DIR, MANUAL_EXTS)
        sys.exit(0)
    elif args == ["--hot"]:
        items = HOT_PREWARM
    elif args:
        items = [(a.split("，")[0], "") for a in args]
        # 指定描述时用完整描述生成、首段作发型名
        for desc, (name, _) in zip(args, items):
            try:
                path, source = get_or_create_reference(desc, hairstyle_name=name)
                print(f"OK {name} source={source} {path}")
            except Exception as e:
                print(f"FAIL {name}: {e}")
        sys.exit(0)
    else:
        print(__doc__)
        sys.exit(0)
    for name, gender in items:
        try:
            path, source = get_or_create_reference(name, hairstyle_name=name, gender=gender)
            print(f"OK {name} source={source} {path}")
        except Exception as e:
            print(f"FAIL {name}: {e}")

#!/usr/bin/env python3
"""
发型迁移Flask应用 - 阿里云API版本
使用头发分割API和人脸融合API实现专业发型迁移
"""

import logging

import os
import sys
import time
import uuid
from flask import Flask, render_template, request, jsonify, send_file, g
from werkzeug.utils import secure_filename
import cv2
import numpy as np
from PIL import Image

# 加载环境变量
try:
    from dotenv import load_dotenv

    load_dotenv(override=True)
    print("✅ 已加载.env环境变量")
except ImportError:
    print("⚠️ 未安装python-dotenv，使用系统环境变量")

# 导入阿里云发型迁移模块(修复版)
from aliyun_hair_transfer_fixed import AliyunHairTransferFixed

# 导入头发分割模块
try:
    from hair_segmentation import HairSegmentation

    HAIR_SEG_AVAILABLE = True
except ImportError as e:
    HAIR_SEG_AVAILABLE = False
    HairSegmentation = None
    print(f"⚠️  头发分割模块不可用: {e}")

# 导入可选模块(容错)
try:
    from image_preprocessor import ImagePreprocessor

    PREPROCESSOR_AVAILABLE = True
except ImportError as e:
    PREPROCESSOR_AVAILABLE = False
    ImagePreprocessor = None
    print(f"⚠️  图像预处理模块不可用: {e}")

try:
    from sketch_converter import SketchConverter

    SKETCH_AVAILABLE = True
except ImportError as e:
    SKETCH_AVAILABLE = False
    SketchConverter = None
    print(f"⚠️  素描转换模块不可用: {e}")

# 导入AI发型生成模块
try:
    from ai_hairstyle_generator import AIHairstyleGenerator

    AI_HAIRSTYLE_AVAILABLE = True
except ImportError as e:
    AI_HAIRSTYLE_AVAILABLE = False
    AIHairstyleGenerator = None
    print(f"⚠️  AI发型生成模块不可用: {e}")

# RESULT_GUARD_V1 生成结果校验（扣费前硬拦无效结果）
from image_guard import validate_image_result, validate_video_result, remove_file_quietly

# SEC_FILE_V1 统一安全下载（白名单/https/公网DNS/重定向/大小/类型）
# + static 路径 containment，客户 URL 生成接口全覆盖
from secure_download import (
    IMAGE_MAX_BYTES, VIDEO_MAX_BYTES, SafeDownloadError, is_within,
    safe_basename, safe_download, safe_download_to_file, safe_join,
    safe_static_path, validate_download_url)
# SEC_FILE_V2 上传守卫 + manual 未打码图 static 拦截
from upload_guard import check_upload_rate, client_ip as upload_client_ip
from upload_guard import validate_upload_file

# 导入API蓝图
try:
    from api import api_bp

    API_BP_AVAILABLE = True
except ImportError as e:
    API_BP_AVAILABLE = False
    api_bp = None
    print(f"⚠️  API蓝图不可用: {e}")

# 导入数据库配置
try:
    from models import db
    from config import get_config

    DB_AVAILABLE = True
except ImportError as e:
    DB_AVAILABLE = False
    print(f"⚠️  数据库模块不可用: {e}")

# 导入认证和消费服务
try:
    from auth import login_required
    from hair_service import HairService

    AUTH_AVAILABLE = True
except ImportError as e:
    AUTH_AVAILABLE = False
    # DEACTIVATE_FIX_V1: fail-closed。auth 导入失败时 login_required
    # 不再 no-op 放行，统一 503，避免无鉴权裸奔（生成/充值等）。
    from functools import wraps as _wraps

    def login_required(f):
        @_wraps(f)
        def _auth_unavailable(*args, **kwargs):
            print("DEACTIVATE_FIX_V1 auth 不可用，login_required fail-closed 503")
            return jsonify({'error': '认证服务不可用',
                            'code': 'AUTH_UNAVAILABLE'}), 503
        return _auth_unavailable

    HairService = None
    print(f"⚠️  认证和消费模块不可用: {e}")


# Flask应用配置
app = Flask(__name__)
app.config["SECRET_KEY"] = os.urandom(24)

# 使用绝对路径，基于项目根目录（app.py 的父目录）
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = _BASE_DIR
app.config["UPLOAD_FOLDER"] = os.path.join(_PROJECT_ROOT, "static", "uploads")
app.config["RESULT_FOLDER"] = os.path.join(_PROJECT_ROOT, "static", "results")
app.config["HAIR_EXTRACTED_FOLDER"] = os.path.join(_PROJECT_ROOT, "static", "hair_extracted")
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20MB（SEC_FILE_V2 单文件另限10MB，见 upload_guard）


@app.before_request
def _sec_file_v2_block_manual_static():
    """SEC_FILE_V2 manual 隔离图/未打码图不经 static 直达。

    manual 图已移出 static（backend/private_manual/，见
    hairstyle_reference_cache），此处再挡 Flask 层直达与
    .facemask.json sidecar；生产 nginx 直服 /static/ 的一层由
    config/nginx.conf 同名 location 404 兜底。已打码入池图走
    本地路径直传生成器，不受影响。"""
    from urllib.parse import unquote as _unquote
    path = _unquote(request.path or "")
    if path.startswith("/static/hairstyle_refs/manual/") \
            or path.endswith(".facemask.json"):
        print(f"SEC_FILE_V2 manual static blocked path={path}", flush=True)
        return jsonify({"error": "资源不存在"}), 404
    return None


@app.errorhandler(413)
def _sec_file_v2_too_large(error):
    """SEC_FILE_V2 超 MAX_CONTENT_LENGTH 回 JSON，不回 HTML 错误页。"""
    return jsonify({"success": False, "code": "UPLOAD_TOO_LARGE",
                    "error": "上传内容过大，单张图片不能超过10MB"}), 413


def _sec_file_v2_upload_rate_response():
    """SEC_FILE_V2 带文件上传的生成接口限流（extract/transfer 的
    form 文件方式；JSON URL 方式不计数）。超限返回 429 响应，否则 None。"""
    if not request.files:
        return None
    user = getattr(g, "current_user", None)
    retry_after = check_upload_rate(
        user.id if user else "anon", upload_client_ip(request))
    if not retry_after:
        return None
    resp = jsonify({"success": False, "code": "RATE_LIMITED",
                    "error": f"上传太频繁，请{retry_after}秒后重试"})
    resp.headers["Retry-After"] = str(retry_after)
    return resp, 429

# SEC_FILE_V3 短剧并发上限（防并行刷 RunningHub）：单用户默认1
# （DRAMA_USER_CONCURRENCY 可调1-2）、全局默认3
# （DRAMA_GLOBAL_CONCURRENCY 可调1-10，与 RH 并发上限对齐）。
# 注册表为进程内（现行单进程部署）；槽位1小时自动过期防泄漏，
# 线程 finally 必释放。提交时预扣发丝、成功幂等结算、失败退款，
# 见 generate_drama_video / recover_pending_drama_tasks。
import threading as _sec_file_v3_threading
_SEC_FILE_V3_DRAMA_LOCK = _sec_file_v3_threading.Lock()
_SEC_FILE_V3_DRAMA_ACTIVE = {}  # task_id -> (user_id, started_at)


def _sec_file_v3_env_int(name, default, lo, hi):
    try:
        return max(lo, min(hi, int(os.getenv(name, str(default)))))
    except (TypeError, ValueError):
        return default


def _sec_file_v3_drama_acquire(user_id, task_id):
    """占一个短剧槽位。返回 (ok, code, message)。同 task 重占视为已占。"""
    user_limit = _sec_file_v3_env_int("DRAMA_USER_CONCURRENCY", 1, 1, 2)
    global_limit = _sec_file_v3_env_int("DRAMA_GLOBAL_CONCURRENCY", 3, 1, 10)
    now = time.time()
    with _SEC_FILE_V3_DRAMA_LOCK:
        for tid in [t for t, (_, ts) in _SEC_FILE_V3_DRAMA_ACTIVE.items()
                    if now - ts > 3600]:
            del _SEC_FILE_V3_DRAMA_ACTIVE[tid]
            print(f"SEC_FILE_V3 drama slot_expired task_id={tid}", flush=True)
        if task_id in _SEC_FILE_V3_DRAMA_ACTIVE:
            return True, None, None
        user_active = sum(1 for uid, _ in _SEC_FILE_V3_DRAMA_ACTIVE.values()
                          if uid == user_id)
        global_active = len(_SEC_FILE_V3_DRAMA_ACTIVE)
        if user_active >= user_limit:
            print(f"SEC_FILE_V3 drama user_concurrency_limited user_id={user_id} "
                  f"active={user_active} limit={user_limit}", flush=True)
            return False, "DRAMA_USER_BUSY", \
                "你已有一个短剧正在生成，请等它完成后再提交，本次未扣费。"
        if global_active >= global_limit:
            print(f"SEC_FILE_V3 drama global_concurrency_limited user_id={user_id} "
                  f"active={global_active} limit={global_limit}", flush=True)
            return False, "DRAMA_GLOBAL_BUSY", \
                "当前生成人数较多，请稍后再试，本次未扣费。"
        _SEC_FILE_V3_DRAMA_ACTIVE[task_id] = (user_id, now)
        print(f"SEC_FILE_V3 drama slot_acquired user_id={user_id} task_id={task_id} "
              f"user_active={user_active + 1}/{user_limit} "
              f"global_active={global_active + 1}/{global_limit}", flush=True)
        return True, None, None


def _sec_file_v3_drama_release(task_id):
    with _SEC_FILE_V3_DRAMA_LOCK:
        gone = _SEC_FILE_V3_DRAMA_ACTIVE.pop(task_id, None)
    if gone:
        print(f"SEC_FILE_V3 drama slot_released task_id={task_id} "
              f"held_seconds={time.time() - gone[1]:.0f}", flush=True)


def _sec_file_v3_drama_wait_acquire(user_id, task_id, timeout_seconds=1800):
    """恢复任务等槽位（不因重启时槽满而丢任务/误退款）。"""
    deadline = time.time() + timeout_seconds
    while True:
        ok, code, _ = _sec_file_v3_drama_acquire(user_id, task_id)
        if ok:
            return True
        if time.time() >= deadline:
            print(f"SEC_FILE_V3 drama recovery_slot_timeout task_id={task_id} "
                  f"code={code}", flush=True)
            return False
        time.sleep(10)


# 导入详细日志配置
from logging_config import (
    setup_logging,
    RequestLogger,
    log_security_event,
    log_performance,
)
import logging

# 配置详细日志系统
try:
    from config import get_config

    config = get_config()
    setup_logging(env=os.getenv("FLASK_ENV", "development"))
except Exception as e:
    print(f"⚠️ 日志配置失败，使用默认配置: {e}")

# 创建logger
logger = logging.getLogger(__name__)

# 设置请求日志记录器
request_logger = RequestLogger()

# 导入性能监控装饰器
from monitoring_config import monitor_performance


# ACCOUNT_ISOLATION_V1: 启动报警（只报警/确认，不改开关）。
# 特权开关在非开发环境的强制关闭由 config 负责；此处核对原始环境变量与
# config 生效值是否一致，防止带特权开关误上生产而无人察觉。
def _account_isolation_startup_check():
    """APP_ENV 非 development/local 且特权开关开时大字报警（ACCOUNT_ISOLATION_V1）"""
    raw_developer = os.getenv("DEVELOPER_MODE_ENABLED", "").strip().lower() == "true"
    raw_experiment = os.getenv("EXPERIMENT_MODE_ENABLED", "").strip().lower() == "true"
    app_env = os.getenv("APP_ENV", "").strip().lower()
    effective_developer = raw_developer
    effective_experiment = raw_experiment
    try:
        import config as _config

        app_env = str(getattr(_config, "APP_ENV", app_env) or "").strip().lower()
        raw_developer = bool(
            getattr(_config, "DEVELOPER_MODE_ENABLED_RAW", raw_developer)
        )
        raw_experiment = bool(
            getattr(_config, "EXPERIMENT_MODE_ENABLED_RAW", raw_experiment)
        )
        effective_developer = bool(
            getattr(_config, "DEVELOPER_MODE_ENABLED", raw_developer)
        )
        effective_experiment = bool(
            getattr(_config, "EXPERIMENT_MODE_ENABLED", raw_experiment)
        )
    except Exception as e:
        logger.warning(
            "ACCOUNT_ISOLATION_V1 启动检查读取 config 失败，"
            f"按环境变量原始值判断: {type(e).__name__}: {e}"
        )
    privileged = (
        raw_developer or raw_experiment or effective_developer or effective_experiment
    )
    if app_env not in ("development", "local") and privileged:
        banner = (
            "\n" + "!" * 72
            + f"\n!!! ACCOUNT_ISOLATION_V1 警告: APP_ENV={app_env or '(未设置)'} "
            "非 development/local，但特权开关被打开 !!!"
            + f"\n!!! DEVELOPER_MODE_ENABLED raw={raw_developer} "
            f"effective={effective_developer}; "
            f"EXPERIMENT_MODE_ENABLED raw={raw_experiment} "
            f"effective={effective_experiment} !!!"
            + "\n!!! config 应已在非开发环境强制关闭特权开关（effective 应为 False）；"
            "若 effective 为 True 请立即停服检查，勿带特权开关上生产 !!!"
            + "\n" + "!" * 72
        )
        print(banner, flush=True)
        logger.critical(
            "ACCOUNT_ISOLATION_V1 privileged switch on in non-dev env: "
            "app_env=%s developer_raw=%s developer_effective=%s "
            "experiment_raw=%s experiment_effective=%s",
            app_env or "(unset)",
            raw_developer,
            effective_developer,
            raw_experiment,
            effective_experiment,
        )
    else:
        print(
            "ACCOUNT_ISOLATION_V1 启动检查: "
            f"app_env={app_env or '(未设置)'} "
            f"developer_effective={effective_developer} "
            f"experiment_effective={effective_experiment}",
            flush=True,
        )
        logger.info(
            "ACCOUNT_ISOLATION_V1 startup check ok: app_env=%s "
            "developer_effective=%s experiment_effective=%s",
            app_env or "(unset)",
            effective_developer,
            effective_experiment,
        )


_account_isolation_startup_check()


def get_full_url(relative_path):
    """
    生成完整的URL（用于返回给小程序）

    Args:
        relative_path: 相对路径，如 '/static/hair_extracted/file.png'

    Returns:
        str: 完整URL，如 'https://example.com/static/hair_extracted/file.png'
    """
    from flask import request

    try:
        # 检查是否经过反向代理（Nginx）
        forwarded_proto = request.headers.get('X-Forwarded-Proto')
        if forwarded_proto:
            protocol = forwarded_proto
        else:
            # 本地开发环境使用 HTTP，生产环境使用 HTTPS
            host = request.host
            # 本地地址（localhost、127.0.0.1、局域网 IP）使用 HTTP
            if 'localhost' in host or '127.0.0.1' in host or host.startswith('192.168.') or host.startswith('10.') or host.startswith('172.'):
                protocol = 'http'
            else:
                protocol = 'https'
        host = request.host
        return f"{protocol}://{host}{relative_path}"
    except RuntimeError:
        return f"http://localhost:5003{relative_path}"


def _charge_failed_response(consume_result):
    """CHARGE_ATOMIC_V1: 扣费失败不交付结果——不带 result_url/sketch_url，
    带 required/available 发丝与引导文案，状态码沿用本文件预检的 400。"""
    result = consume_result or {}
    payload = {
        "success": False,
        "error": result.get("error", "扣费失败"),
        "message": result.get("error", "扣费失败"),
        "code": result.get("code", "CHARGE_FAILED"),
        "required": result.get("required"),
        "available": result.get("available"),
    }
    for key in ("action", "vip_upgrade_message", "annual_limit_reached"):
        if result.get(key) is not None:
            payload[key] = result[key]
    print(f"CHARGE_ATOMIC_V1 扣费失败不交付: code={payload['code']}, "
          f"required={payload['required']}, available={payload['available']}")
    return jsonify(payload), 400


def _result_invalid_response(service_type, reason, paths=()):
    """RESULT_GUARD_V1: 结果校验失败——删落盘文件、不扣费、不写历史，
    返回明确可重试错误（文案含未扣费）。调用点须在 consume_hairs 之前。"""
    for path in paths:
        remove_file_quietly(path)
    print(f"RESULT_GUARD_V1 service_type={service_type} rejected reason={reason} 未扣费")
    return jsonify({
        "success": False,
        "error": "这次生成的结果无效，本次未扣费。请换一张照片或换个描述后重试。",
        "message": "这次生成的结果无效，本次未扣费。请换一张照片或换个描述后重试。",
        "code": "RESULT_INVALID",
        "reason": reason,
    }), 400


# RESULT_CACHE_V1 生成结果缓存库（一句话/迁移/提取/素描/手绘视频/
# 发型立体展示）：相同输入命中给旧结果、不调上游 API，扣费仍走
# consume_hairs/bundle 正常扣费写历史；前端 force_regenerate=true
# 绕过真调 API 并覆盖缓存。短剧主角/素描短剧随机不缓存；扫描/TTS
# 已自带缓存且免费。缓存层任何异常 fail-open 当未命中。
def _rc_force(json_data=None):
    from result_cache import force_regenerate
    return force_regenerate(json_data) or force_regenerate(request.form)


def _rc_key(service_type, parts):
    if not (AUTH_AVAILABLE and DB_AVAILABLE):
        return None
    try:
        from result_cache import make_key
        return make_key(service_type, g.current_user.id, parts)
    except Exception as e:
        print(f"RESULT_CACHE_V1 key failed fail_open: {type(e).__name__}: {e}")
        return None


def _rc_entry_ok(entry, service_type):
    """命中交付前校验：结果图（及素描图）本地文件在且过 RESULT_GUARD
    基础校验；文件已被清理/损坏回 False，调用方淘汰后走真生成。"""
    for url in (entry.get("result_url"), entry.get("sketch_url")):
        if not url:
            continue
        local = safe_static_path(_BASE_DIR, url)
        if not local or not os.path.isfile(local):
            # 远程地址（OSS/RunningHub）本地无文件可验，靠 TTL 兜底放行；
            # 本站 static 地址文件不在则淘汰走真生成
            if str(url).startswith(("http://", "https://")) and "/static/" not in str(url):
                continue
            print(f"RESULT_CACHE_V1 cached file missing url={url}")
            return False
        if str(url).split("?")[0].lower().endswith((".mp4", ".mov")):
            _ok, _reason, _ = validate_video_result(
                local, service_type=service_type)
        else:
            _ok, _reason, _ = validate_image_result(
                local, service_type=service_type,
                require_alpha=(service_type == "hair_segment"))
        if not _ok:
            print(f"RESULT_CACHE_V1 cached file invalid reason={_reason}")
            return False
    return bool(entry.get("result_url"))


def _rc_lookup(cache_key, service_type, force):
    if not cache_key:
        return None
    if force:
        print(f"RESULT_CACHE_V1 force_regenerate bypass service={service_type} "
              f"key={cache_key[:12]}")
        return None
    from result_cache import lookup, evict
    entry = lookup(cache_key)
    if not entry:
        print(f"RESULT_CACHE_V1 miss service={service_type} key={cache_key[:12]}")
        return None
    if not _rc_entry_ok(entry, entry.get("service_type") or service_type):
        evict(cache_key)
        print(f"RESULT_CACHE_V1 evicted stale service={service_type} "
              f"key={cache_key[:12]}")
        return None
    print(f"RESULT_CACHE_V1 hit service={entry.get('service_type')} "
          f"key={cache_key[:12]} 不调API正常扣费")
    return entry


def _rc_store(cache_key, service_type, result_url, sketch_url=None, extra=None,
              user_id=None):
    if not cache_key or not (AUTH_AVAILABLE and DB_AVAILABLE):
        return
    from result_cache import store
    # 线程内无 request g（立体展示异步生成），调用方显式传 user_id
    uid = user_id if user_id is not None else g.current_user.id
    store(cache_key, service_type, uid, result_url,
          sketch_url=sketch_url, extra=extra)


def _rc_charge(service_type, result_url, **kwargs):
    """缓存命中扣费：与真生成同一 consume_hairs（正常扣费+写历史）。
    回 (task_id, consume_result, cost)；扣费失败 consume_result.success
    为 False，调用方回 _charge_failed_response 不交付旧图。"""
    task_id = str(uuid.uuid4())
    user = g.current_user
    consume_result = HairService().consume_hairs(
        user=user, service_type=service_type, task_id=task_id,
        result_url=result_url, **kwargs)
    cost = consume_result["hairs_consumed"] if consume_result["success"] else 0
    return task_id, consume_result, cost


def _rc_consume_fields(response_data, consume_result):
    if consume_result and consume_result["success"]:
        response_data["hairs_consumed"] = consume_result["hairs_consumed"]
        response_data["remaining_scissor"] = consume_result["remaining_scissor"]
        response_data["remaining_comb"] = consume_result["remaining_comb"]
        response_data["remaining_total"] = consume_result["remaining_total"]
    return response_data


# 配置数据库
if DB_AVAILABLE:
    config = get_config()
    app.config["SQLALCHEMY_DATABASE_URI"] = (
        f"mysql+pymysql://{config.MYSQL_USER}:{config.MYSQL_PASSWORD}@{config.MYSQL_HOST}:{config.MYSQL_PORT}/{config.MYSQL_DATABASE}?charset=utf8mb4"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)
    print("✅ 数据库已配置")

# 允许的文件扩展名
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "bmp"}

# 创建必要的目录
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
os.makedirs(app.config["RESULT_FOLDER"], exist_ok=True)
os.makedirs(app.config["HAIR_EXTRACTED_FOLDER"], exist_ok=True)

# 注册API蓝图
if API_BP_AVAILABLE:
    app.register_blueprint(api_bp)
    print("✅ API蓝图已注册")

# SEC_FILE_V2 启动即触发 manual 迁移+打码监听：hairstyle_reference_cache
# 导入时 ensure_manual_dirs（含旧 static manual 迁出）+ start_manual_watch，
# 不等首次生成才迁，缩短未打码图留在公开 static 的窗口。失败只报警，
# 不挡后端启动（生成时仍会再导入兜底）。
try:
    import hairstyle_reference_cache as _hair_ref_cache  # noqa: F401
    print("SEC_FILE_V2 manual migrate/watch 已在启动时触发", flush=True)
except Exception as _e:
    print(f"SEC_FILE_V2 manual migrate/watch 启动触发失败: {_e}", flush=True)


def allowed_file(filename):
    """检查文件扩展名是否允许"""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def ensure_image_resolution(image_url, max_size=1990):
    """
    确保图片分辨率在阿里云API限制以内（低于2000x2000）
    
    Args:
        image_url: 图片URL（HTTP或本地路径）
        max_size: 最大边长，默认1990（留有余量）
    
    Returns:
        str: 处理后的图片URL（如果需要压缩则返回新的OSS URL，否则返回原URL）
    """
    try:
        import io

        # SEC_FILE_V1 本站 static 图读本地；外链白名单安全下载；
        # 本地路径只认 static 内（containment）
        _local = safe_static_path(_BASE_DIR, image_url)
        if _local and os.path.isfile(_local):
            img = Image.open(_local)
        elif image_url.startswith(("http://", "https://")):
            resp = safe_download(image_url, max_bytes=IMAGE_MAX_BYTES,
                                 timeout=(5, 10), kind="image")
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content))
        elif is_within(image_url, os.path.join(_BASE_DIR, "static")):
            img = Image.open(image_url)
        else:
            raise SafeDownloadError("SEC_FILE_V1 图片地址不允许")
        
        width, height = img.size
        print(f"   原始分辨率: {width}x{height}")
        
        # 检查是否需要压缩
        if width <= max_size and height <= max_size:
            print(f"   ✅ 分辨率符合要求，无需压缩")
            return image_url
        
        # 计算缩放比例
        scale = min(max_size / width, max_size / height)
        new_width = int(width * scale)
        new_height = int(height * scale)
        print(f"   压缩到: {new_width}x{new_height}")
        
        # 缩放图片
        img = img.resize((new_width, new_height), Image.LANCZOS)
        
        # 保存并上传到OSS
        temp_path = f"/tmp/resized_{uuid.uuid4().hex[:8]}.jpg"
        img.save(temp_path, format='JPEG', quality=90)
        
        new_url = upload_to_oss(temp_path)
        os.remove(temp_path)
        print(f"   ✅ 已上传压缩后的图片到OSS")
        
        return new_url
        
    except SafeDownloadError:
        raise  # SEC_FILE_V1 白名单拦截不降级放行给上游 API
    except Exception as e:
        print(f"   ⚠️ 图片分辨率检查失败: {e}，使用原始图片")
        return image_url


def process_hairstyle_reference_image(image_url):
    """
    处理发型参考图：下载、调整尺寸、增强清晰度
    返回处理后的本地路径
    """
    import cv2
    import numpy as np
    from urllib.parse import urlparse

    try:
        # SEC_FILE_V1 本站 static 读本地；外链白名单安全下载；
        # 本地路径只认 static 内（containment）
        print(f"   📥 下载参考图: {image_url}")
        _local = safe_static_path(_BASE_DIR, image_url)
        if _local and os.path.isfile(_local):
            img = cv2.imread(_local)
        elif image_url.startswith(("http://", "https://")):
            response = safe_download(image_url, max_bytes=IMAGE_MAX_BYTES,
                                     timeout=(5, 30), kind="image")
            if response.status_code != 200:
                print(f"   ⚠️ 下载失败: {response.status_code}")
                return None
            img_array = np.frombuffer(response.content, np.uint8)
            img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        elif is_within(image_url, os.path.join(_BASE_DIR, "static")):
            img = cv2.imread(image_url)
        else:
            print("   ⚠️ SEC_FILE_V1 参考图地址不允许")
            return None

        if img is None:
            print(f"   ⚠️ 图片解码失败")
            return None

        # 调整尺寸到 512x512（高质量缩略图）
        target_size = 512
        h, w = img.shape[:2]

        # 保持宽高比，缩放后居中裁剪
        scale = target_size / min(h, w)
        new_w, new_h = int(w * scale), int(h * scale)
        img_resized = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)

        # 居中裁剪到正方形
        start_x = (new_w - target_size) // 2
        start_y = (new_h - target_size) // 2
        img_cropped = img_resized[start_y:start_y + target_size, start_x:start_x + target_size]

        # 增强清晰度（USM锐化）
        gaussian = cv2.GaussianBlur(img_cropped, (0, 0), 3)
        img_sharpened = cv2.addWeighted(img_cropped, 1.5, gaussian, -0.5, 0)

        # 保存到专用目录
        output_dir = os.path.join(app.config["UPLOAD_FOLDER"], "hairstyle_refs_custom")
        os.makedirs(output_dir, exist_ok=True)

        filename = f"custom_ref_{uuid.uuid4().hex[:8]}.png"
        output_path = os.path.join(output_dir, filename)
        cv2.imwrite(output_path, img_sharpened, [cv2.IMWRITE_PNG_COMPRESSION, 6])

        print(f"   ✅ 参考图处理完成: {filename} ({target_size}x{target_size})")
        return f"/static/uploads/hairstyle_refs_custom/{filename}"

    except Exception as e:
        print(f"   ❌ 处理参考图失败: {e}")
        return None


def save_upload_file(file, prefix="image"):
    """保存上传的文件并预处理（SEC_FILE_V2：大小/扩展名/魔数/PIL
    校验不过抛 UploadGuardError(ValueError)，调用方 except 转 400）"""
    if not file:
        raise ValueError("不支持的文件格式")
    ext, _size = validate_upload_file(file)
    # SEC_FILE_V2 全长 uuid：static/uploads 文件名不可猜
    filename = f"{prefix}_{uuid.uuid4().hex}.{ext}"
    filepath = os.path.join(app.config["UPLOAD_FOLDER"], filename)

    # 保存原始文件
    file.save(filepath)

    # 图像预处理(如果可用)
    if PREPROCESSOR_AVAILABLE:
        try:
            preprocessor = ImagePreprocessor()
            processed_path, info = preprocessor.preprocess_image(filepath)

            print(f"✅ 图像预处理完成:")
            print(f"   原始: {info['original_size'] / 1024:.1f}KB")
            print(f"   最终: {info['final_size'] / 1024:.1f}KB")

            # 如果进行了处理,删除原始文件
            if info["resized"] or info["compressed"]:
                if os.path.exists(filepath) and filepath != processed_path:
                    os.remove(filepath)
                return processed_path
            else:
                return filepath
        except Exception as e:
            print(f"⚠️  图像预处理失败: {e}")
            print(f"   使用原始文件")
            return filepath
    else:
        print(f"   跳过预处理(模块不可用)")
        return filepath


def upload_to_oss(local_path: str, max_retries: int = 3) -> str:
    """
    上传文件到阿里云OSS并返回公网可访问的URL

    配置信息:
    - 上传Endpoint: 内网 (oss-cn-shanghai-internal.aliyuncs.com) — 免流量费
    - 返回URL: 公网 (oss-cn-shanghai.aliyuncs.com) — AI API和前端代理需要公网可访问
    - Bucket: 从 Config.OSS_BUCKET_NAME 读取
    - 重试机制: 最多重试3次

    Args:
        local_path: 本地文件路径
        max_retries: 最大重试次数

    Returns:
        oss_url: OSS公网URL地址

    Raises:
        Exception: 上传失败时抛出异常
    """
    import oss2
    from datetime import datetime
    import uuid
    import time
    import requests
    import urllib3
    from config import Config

    # ===== OSS配置 =====
    access_key_id = Config.ALIBABA_CLOUD_ACCESS_KEY_ID
    access_key_secret = Config.ALIBABA_CLOUD_ACCESS_KEY_SECRET
    endpoint = Config.OSS_INTERNAL_ENDPOINT
    public_endpoint = Config.OSS_ENDPOINT
    bucket_name = Config.OSS_BUCKET_NAME

    # 检查配置
    if not access_key_id or not access_key_secret:
        raise ValueError(
            "未设置阿里云AccessKey环境变量!\n"
            "请设置: ALIBABA_CLOUD_ACCESS_KEY_ID 和 ALIBABA_CLOUD_ACCESS_KEY_SECRET"
        )

    # ===== 生成对象名称 =====
    # 获取文件扩展名
    filename = os.path.basename(local_path)
    file_ext = os.path.splitext(filename)[1]

    # 生成唯一的对象名称
    # 格式: hairstyle-transfer/YYYYMMDD/uuid_timestamp.ext
    date_str = datetime.now().strftime("%Y%m%d")
    unique_id = uuid.uuid4().hex[:8]
    timestamp = int(datetime.now().timestamp())
    object_name = f"hairstyle-transfer/{date_str}/{unique_id}_{timestamp}{file_ext}"

    # ===== 重试上传机制 =====
    for attempt in range(max_retries):
        try:
            print(f"📤 上传文件到OSS... (尝试 {attempt + 1}/{max_retries})")
            print(f"   本地路径: {local_path}")
            print(f"   对象名称: {object_name}")

            # ===== 创建OSS客户端 =====
            auth = oss2.Auth(access_key_id, access_key_secret)
            bucket = oss2.Bucket(auth, endpoint, bucket_name)

            # 企业网络优化：通过会话配置超时
            # 在重试机制中处理网络超时问题
            print(f"   启用企业网络模式：3次重试 + 指数退避")

            # 上传文件到OSS
            result = bucket.put_object_from_file(object_name, local_path)

            # 检查上传结果
            if result.status != 200:
                raise Exception(f"上传失败: HTTP {result.status}")

            # ===== 生成公网URL =====
            # 上传用内网（免流量费），返回URL用公网（AI API和前端代理需要公网可访问）
            public_url = f"https://{bucket_name}.{public_endpoint}/{object_name}"

            print(f"✅ 上传成功!")
            print(f"   公网URL: {public_url}")

            return public_url

        except (
            oss2.exceptions.RequestError,
            requests.exceptions.ReadTimeout,
            requests.exceptions.Timeout,
            urllib3.exceptions.ReadTimeoutError,
            urllib3.exceptions.ConnectTimeoutError,
        ) as e:
            error_msg = str(e)
            print(f"❌ 上传尝试 {attempt + 1} 失败: {error_msg}")

            # 如果不是最后一次尝试，等待后重试
            if attempt < max_retries - 1:
                wait_time = 3  # 固定等待3秒
                print(f"   等待 {wait_time} 秒后重试...")
                time.sleep(wait_time)
            else:
                # 最后一次尝试失败
                raise Exception(
                    f"上传失败 (已重试{max_retries}次): {error_msg}\n"
                    f"可能原因:\n"
                    f"1. 网络连接不稳定\n"
                    f"2. 文件过大\n"
                    f"3. 企业网络/代理设置问题\n"
                    f"4. OSS服务暂时不可用\n"
                    f"\n建议:\n"
                    f"- 检查网络连接\n"
                    f"- 尝试较小尺寸的图片\n"
                    f"- 稍后重试"
                )

        except oss2.exceptions.NoSuchBucket:
            raise Exception(
                f"Bucket不存在: {bucket_name}\n请先创建Bucket或检查Bucket名称是否正确"
            )
        except oss2.exceptions.AccessDenied:
            raise Exception(
                "访问被拒绝!\n"
                "请检查:\n"
                "1. AccessKey是否正确\n"
                "2. 是否有OSS操作权限\n"
                "3. Bucket是否在当前账号下"
            )
        except ImportError as e:
            raise Exception(
                "未安装必要的库!\n"
                f"错误: {e}\n"
                "请运行: pip3 install oss2 requests urllib3"
            )
        except Exception as e:
            error_msg = str(e)
            print(f"❌ 上传尝试 {attempt + 1} 失败: {error_msg}")

            # 非网络错误不重试
            if "NoSuchBucket" in error_msg or "AccessDenied" in error_msg:
                raise Exception(f"配置错误: {error_msg}")

            # 其他未知错误，最后一次尝试失败时抛出
            if attempt == max_retries - 1:
                raise Exception(f"上传失败 (已重试{max_retries}次): {error_msg}")

            # 等待后重试
            wait_time = (attempt + 1) * 3
            print(f"   等待 {wait_time} 秒后重试...")
            time.sleep(wait_time)


@app.route("/")
def index():
    """首页"""
    return render_template("index.html")


@app.route("/api/extract-hair", methods=["POST"])
@login_required
@monitor_performance
def extract_hair():
    """提取发型API"""
    _rate_resp = _sec_file_v2_upload_rate_response()  # SEC_FILE_V2
    if _rate_resp:
        return _rate_resp
    try:
        print(f"\n📥 收到发型提取请求")
        print(f"   Form data keys: {list(request.form.keys())}")
        print(f"   Files keys: {list(request.files.keys())}")

        # 检查头发分割模块是否可用
        if not HAIR_SEG_AVAILABLE:
            return jsonify(
                {
                    "error": "头发分割功能不可用",
                    "message": "请检查hair_segmentation模块是否正确安装",
                }
            ), 503

        # 检查发型参考图（URL或文件）
        # 先尝试从JSON获取（因为小程序发送的是JSON）
        json_data = request.get_json(silent=True)
        if json_data:
            print(f"   从JSON获取数据")
            hairstyle_image = json_data.get("image_url")
            hairstyle_file = None
        else:
            # 从form获取（兼容旧的文件上传方式）
            print(f"   从Form获取数据")
            hairstyle_image = request.form.get("image_url")
            hairstyle_file = (
                request.files.get("hairstyle_image")
                if "hairstyle_image" in request.files
                else None
            )

        if not hairstyle_image and not hairstyle_file:
            return jsonify({"error": "缺少发型参考图"}), 400

        # 余额检查
        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()
            required_hairs = hair_service.calculate_cost(user, "hair_segment")

            if not user.has_enough_hairs(required_hairs):
                return jsonify(
                    {
                        "error": "余额不足",
                        "message": f"需要 {required_hairs} 发丝，当前余额 {user.get_total_hairs()} 发丝",
                        "required": required_hairs,
                        "available": user.get_total_hairs(),
                    }
                ), 400

            print(f"💰 余额检查通过: 需要 {required_hairs} 发丝")

        # 处理发型参考图（URL或文件）
        print(f"\n📤 保存发型参考图...")
        hairstyle_url = None
        hairstyle_path = None  # 初始化，用于后续获取文件名
        if hairstyle_file:
            # 文件上传
            hairstyle_path = save_upload_file(hairstyle_file, "hairstyle")
            print(f"   发型图(文件上传): {hairstyle_path}")
            # 上传到OSS获取URL
            print(f"\n☁️  上传到OSS...")
            try:
                hairstyle_url = upload_to_oss(hairstyle_path)
            except Exception as e:
                return jsonify({"error": "OSS上传失败", "message": str(e)}), 500
        else:
            # URL方式（SEC_FILE_V1：本站 static 读本地上传 OSS；
            # 外链只认白名单上游，其余拒绝，不交给阿里云 API 抓取）
            _local = safe_static_path(_BASE_DIR, hairstyle_image)
            if _local and os.path.isfile(_local):
                hairstyle_path = _local
                print(f"   发型图(本站static): {hairstyle_path}")
                try:
                    hairstyle_url = upload_to_oss(hairstyle_path)
                except Exception as e:
                    return jsonify({"error": "OSS上传失败", "message": str(e)}), 500
            elif hairstyle_image.startswith(("http://", "https://")):
                try:
                    hairstyle_url = validate_download_url(hairstyle_image)
                except SafeDownloadError:
                    return jsonify({"error": "图片地址不允许，请重新上传"}), 400
                hairstyle_path = hairstyle_url  # 用于后续获取文件名
                print(f"   发型图(OSS URL): {hairstyle_url}")
            else:
                # 本地相对路径：只取安全文件名拼 uploads（containment）
                hairstyle_filename = safe_basename(hairstyle_image)
                if not hairstyle_filename:
                    return jsonify({"error": "图片地址不正确，请重新上传"}), 400
                hairstyle_path = safe_join(app.config["UPLOAD_FOLDER"], hairstyle_filename)
                print(f"   发型图(本地路径): {hairstyle_path}")
                # 上传到OSS获取URL
                print(f"\n☁️  上传到OSS...")
                try:
                    hairstyle_url = upload_to_oss(hairstyle_path)
                except Exception as e:
                    return jsonify({"error": "OSS上传失败", "message": str(e)}), 500

        # RESULT_CACHE_V1 提取缓存：同图命中给旧图不调分割API，正常扣费
        from result_cache import image_fingerprint as _rc_fp
        _rc_cache_key = _rc_key("hair_segment", {
            "image": _rc_fp(hairstyle_path if isinstance(hairstyle_path, str)
                            and os.path.isfile(hairstyle_path) else None,
                            hairstyle_image or hairstyle_url),
        })
        _rc_entry = _rc_lookup(_rc_cache_key, "hair_segment", _rc_force(json_data))
        if _rc_entry:
            _task_id, _consume, _cost = _rc_charge(
                "hair_segment", _rc_entry["result_url"],
                original_hair_url=hairstyle_url)
            if not _consume["success"]:
                return _charge_failed_response(_consume)
            return jsonify(_rc_consume_fields({
                "success": True,
                "result_url": _rc_entry["result_url"],
                "original_url": get_full_url(
                    f"/static/uploads/{os.path.basename(hairstyle_path)}"),
                "cost": _cost,
                "task_id": _task_id,
                "message": "发型提取成功",
                "cached": True,
                "cache_hit": True,
            }, _consume))

        # 提取发型
        print(f"\n✂️  提取发型...")

        # 检查并压缩图片分辨率（阿里云API要求低于2000x2000）
        hairstyle_url = ensure_image_resolution(hairstyle_url, max_size=1990)

        hair_seg = HairSegmentation()

        # 调用头发分割API - 带空白重试
        max_extract_attempts = 2
        extract_success = False

        for extract_attempt in range(max_extract_attempts):
            result = hair_seg.segment_hair(image_url=hairstyle_url)

            if not result["success"]:
                if extract_attempt < max_extract_attempts - 1:
                    print(f"⚠️ 发型提取失败(尝试{extract_attempt+1}), 重试...")
                    continue
                return jsonify({"error": "发型提取失败", "message": result["message"]}), 500

            # 下载提取的发型图
            print(f"\n📥 下载提取的发型...")
            output_filename = f"hair_extracted_{uuid.uuid4().hex[:8]}.png"
            extracted_path = os.path.join(
                app.config["HAIR_EXTRACTED_FOLDER"], output_filename
            )

            download_success = hair_seg.download_hair_image(
                result["hair_url"], extracted_path
            )

            if download_success and os.path.exists(extracted_path):
                extract_success = True
                if extract_attempt > 0:
                    print(f"✅ 第{extract_attempt+1}次尝试获得有效图像")
                break
            else:
                print(f"⚠️ 下载失败或图像为空白(尝试{extract_attempt+1}/{max_extract_attempts})")
                if os.path.exists(extracted_path):
                    os.remove(extracted_path)

        if not extract_success:
            return jsonify(
                {
                    "error": "发型提取失败",
                    "message": "阿里云API多次返回空白结果，请稍后重试",
                }
            ), 500

        # RESULT_GUARD_V1 提取透明图扣费前校验：alpha 覆盖率/空白/解码，
        # 失败不扣费不写历史（consume_hairs 在下方，历史随扣费同事务）
        _ok, _reason, _ = validate_image_result(
            extracted_path, service_type="hair_segment", require_alpha=True)
        if not _ok:
            return _result_invalid_response("hair_segment", _reason, [extracted_path])

        print(f"✅ 发型提取成功!")
        print(f"   提取的发型: {extracted_path}")

        # 返回结果
        original_filename = os.path.basename(hairstyle_path)
        extracted_filename = os.path.basename(extracted_path)

        # 生成完整URL
        result_url = get_full_url(f"/static/hair_extracted/{extracted_filename}")
        original_url = get_full_url(f"/static/uploads/{original_filename}")

        # 消费发丝
        task_id = str(uuid.uuid4())
        consume_result = None
        cost = 0  # CHARGE_ATOMIC_V1: 只认实扣，不写死默认价

        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()

            consume_result = hair_service.consume_hairs(
                user=user,
                service_type="hair_segment",
                task_id=task_id,
                result_url=result_url,
                original_hair_url=hairstyle_url,
            )

            if not consume_result["success"]:
                return _charge_failed_response(consume_result)
            cost = consume_result["hairs_consumed"]
            print(f"💰 消费成功: {cost} 发丝")
            # RESULT_CACHE_V1 真生成成功且已扣费后入缓存（force 时覆盖）
            _rc_store(_rc_cache_key, "hair_segment", result_url)

        response_data = {
            "success": True,
            "result_url": result_url,
            "original_url": original_url,
            "cost": cost,
            "task_id": task_id,
            "message": "发型提取成功",
            "cached": False,
            "cache_hit": False,
        }

        # 添加消费信息
        if consume_result and consume_result["success"]:
            response_data["hairs_consumed"] = consume_result["hairs_consumed"]
            response_data["remaining_scissor"] = consume_result["remaining_scissor"]
            response_data["remaining_comb"] = consume_result["remaining_comb"]
            response_data["remaining_total"] = consume_result["remaining_total"]

        return jsonify(response_data)

    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        print(f"❌ 发型提取失败: {e}")
        import traceback

        traceback.print_exc()
        return jsonify({"error": f"发型提取失败: {str(e)}"}), 500


@app.route("/api/transfer", methods=["POST"])
@login_required
@monitor_performance
def transfer_hairstyle():
    """发型迁移API"""
    _rate_resp = _sec_file_v2_upload_rate_response()  # SEC_FILE_V2
    if _rate_resp:
        return _rate_resp
    try:
        # ENTRY_FIX_V1: 只记字段名/请求头名称，不打印值
        # （Authorization/JWT、图片地址等不进日志）
        logger.info("\n📥 收到发型迁移请求")
        logger.info(f"   Form data keys: {list(request.form.keys())}")
        logger.info(f"   Files keys: {list(request.files.keys())}")
        logger.info(f"ENTRY_FIX_V1 transfer header_keys={sorted(request.headers.keys())}")

        print(f"\n📥 收到发型迁移请求")
        print(f"   Form data keys: {list(request.form.keys())}")
        print(f"   Files keys: {list(request.files.keys())}")
        print(f"ENTRY_FIX_V1 transfer header_keys={sorted(request.headers.keys())}")

        # 先尝试从JSON获取数据（因为小程序发送的是JSON）
        json_data = request.get_json(silent=True)
        logger.info(f"   JSON parsed: {json_data is not None}")
        if json_data:
            print(f"   从JSON获取数据")
            # ENTRY_FIX_V1: 只记 JSON 字段名，不打印整包数据
            print(f"ENTRY_FIX_V1 transfer json_keys={sorted(json_data.keys())}")
            original_hair_url = json_data.get("hairstyle_image")
            customer_image = json_data.get("customer_image")
            customer_file = None
        else:
            # 从form获取（兼容旧的文件上传方式）
            print(f"   从Form获取数据")
            original_hair_url = request.form.get("hairstyle_image")
            customer_image = request.form.get("customer_image")
            customer_file = (
                request.files.get("customer_image")
                if "customer_image" in request.files
                else None
            )

        print(f"   hairstyle_image: {original_hair_url}")
        print(f"   customer_image: {customer_image}")
        print(f"   customer_file: {customer_file}")

        if not original_hair_url:
            print(f"   ❌ 缺少原始发型图")
            return jsonify({"error": "缺少原始发型图"}), 400

        if not customer_image and not customer_file:
            print(f"   ❌ 缺少客户照片")
            return jsonify({"error": "缺少客户照片"}), 400

        # 处理客户照片（URL或文件）
        print(f"\n📤 保存客户照片...")
        if customer_file:
            # 文件上传
            customer_path = save_upload_file(customer_file, "customer")
            print(f"   客户图(文件上传): {customer_path}")
        else:
            # SEC_FILE_V1 本站 static 直用本地；否则安全文件名拼 uploads
            _local = safe_static_path(_BASE_DIR, customer_image)
            if _local and os.path.isfile(_local):
                customer_path = _local
            else:
                customer_filename = safe_basename(customer_image)
                if not customer_filename:
                    return jsonify({"error": "客户照片地址不正确，请重新上传"}), 400
                customer_path = safe_join(app.config["UPLOAD_FOLDER"], customer_filename)
            print(f"   客户图(URL): {customer_path}")

        # 如果客户图本地文件不存在且是OSS URL，先从OSS下载到本地
        if customer_image and (customer_image.startswith("http://") or customer_image.startswith("https://")):
            if not os.path.exists(customer_path):
                try:
                    print(f"   ️  从OSS下载客户图到本地...")
                    _n = safe_download_to_file(
                        customer_image, customer_path,
                        max_bytes=IMAGE_MAX_BYTES, timeout=(5, 30),
                        kind="image")  # SEC_FILE_V1
                    print(f"   ✅ 下载成功: {_n} bytes")
                except Exception as e:
                    print(f"    下载异常: {e}")

        # SEC_FILE_V1 本站 static 直用本地；否则安全文件名拼 uploads
        _local = safe_static_path(_BASE_DIR, original_hair_url)
        if _local and os.path.isfile(_local):
            hairstyle_path = _local
        else:
            original_filename = safe_basename(original_hair_url)
            if not original_filename:
                return jsonify({"error": "原始发型图地址不正确,请重新上传"}), 400
            hairstyle_path = safe_join(app.config["UPLOAD_FOLDER"], original_filename)

        # 如果本地文件不存在且是OSS URL，先从OSS下载到本地
        if not os.path.exists(hairstyle_path) and (original_hair_url.startswith("http://") or original_hair_url.startswith("https://")):
            try:
                print(f"   ⬇️  从OSS下载发型图到本地...")
                _n = safe_download_to_file(
                    original_hair_url, hairstyle_path,
                    max_bytes=IMAGE_MAX_BYTES, timeout=(5, 30),
                    kind="image")  # SEC_FILE_V1
                print(f"   ✅ 下载成功: {_n} bytes")
            except Exception as e:
                print(f"    下载异常: {e}")

        if not os.path.exists(hairstyle_path):
            return jsonify({"error": "原始发型图不存在,请重新上传"}), 400

        print(f"   发型图(原始): {hairstyle_path}")

        # RESULT_CACHE_V1 迁移缓存：客户图+发型图+参数相同命中给旧图，
        # 不预处理/不传OSS/不调迁移API，仍正常扣费。参数在此提前解析
        # 一份做 key（与下方正式解析同源同值，不改下方逻辑）。
        if json_data:
            _rc_model_version = json_data.get("model_version", "v1")
            _rc_blend = float(json_data.get("fusion_degree", "0.5"))
            _rc_enable_sketch = bool(json_data.get("enable_sketch", False))
            _rc_sketch_style = json_data.get("sketch_style", "artistic")
        else:
            _rc_model_version = request.form.get("model_version", "v1")
            _rc_blend = float(request.form.get("face_blend_ratio", "0.5"))
            _rc_enable_sketch = request.form.get(
                "enable_sketch", "false").lower() == "true"
            _rc_sketch_style = request.form.get("sketch_style", "artistic")
        from result_cache import image_fingerprint as _rc_fp
        _rc_cache_key = _rc_key("face_merge", {
            "customer": _rc_fp(customer_path, customer_image),
            "hairstyle": _rc_fp(hairstyle_path, original_hair_url),
            "model_version": str(_rc_model_version),
            "face_blend_ratio": round(_rc_blend, 4),
            "enable_sketch": _rc_enable_sketch,
            "sketch_style": str(_rc_sketch_style) if _rc_enable_sketch else "",
        })
        _rc_entry = _rc_lookup(_rc_cache_key, "face_merge", _rc_force(json_data))
        if _rc_entry:
            _rc_service = _rc_entry.get("service_type") or "face_merge"
            if AUTH_AVAILABLE and DB_AVAILABLE:
                _user = g.current_user
                _required = HairService().calculate_cost(_user, _rc_service)
                if not _user.has_enough_hairs(_required):
                    return jsonify({
                        "error": "余额不足",
                        "message": f"需要 {_required} 发丝，当前余额 "
                                   f"{_user.get_total_hairs()} 发丝",
                        "required": _required,
                        "available": _user.get_total_hairs(),
                    }), 400
            _task_id, _consume, _cost = _rc_charge(
                _rc_service, _rc_entry["result_url"],
                original_hair_url=original_hair_url,
                customer_image_url=customer_image,
                model_version=_rc_model_version,
                face_blend_ratio=_rc_blend,
                sketch_url=_rc_entry.get("sketch_url"))
            if not _consume["success"]:
                return _charge_failed_response(_consume)
            _extra = _rc_entry.get("extra") or {}
            _resp = {
                "success": True,
                "result_url": _rc_entry["result_url"],
                "cost": _cost,
                "task_id": _task_id,
                "cached": True,
                "cache_hit": True,
                "info": {
                    "elapsed_time": 0,
                    "template_id": _extra.get("template_id"),
                    "model_version": _rc_model_version,
                },
            }
            if _rc_enable_sketch:
                _resp["info"]["sketch_enabled"] = True
                _resp["info"]["sketch_success"] = bool(
                    _rc_entry.get("sketch_url"))
                _resp["info"]["sketch_style"] = _rc_sketch_style
                _resp["info"]["sketch_method"] = _extra.get(
                    "sketch_method", "unknown")
                if _rc_entry.get("sketch_url"):
                    _resp["sketch_url"] = _rc_entry["sketch_url"]
                elif _extra.get("sketch_error"):
                    _resp["info"]["sketch_error"] = _extra["sketch_error"]
            return jsonify(_rc_consume_fields(_resp, _consume))

        # 预处理图像以确保符合阿里云API要求（2000x2000限制）
        if PREPROCESSOR_AVAILABLE:
            print(f"\n🔧 预处理图像以满足API要求...")
            try:
                preprocessor = ImagePreprocessor()

                # 预处理发型图
                hairstyle_path, hairstyle_info = preprocessor.preprocess_image(
                    hairstyle_path
                )
                if hairstyle_info["resized"]:
                    print(
                        f"   发型图已调整: {hairstyle_info['original_width']}x{hairstyle_info['original_height']} -> {hairstyle_info['target_width']}x{hairstyle_info['target_height']}"
                    )

                # 预处理客户图
                customer_path, customer_info = preprocessor.preprocess_image(
                    customer_path
                )
                if customer_info["resized"]:
                    print(
                        f"   客户图已调整: {customer_info['original_width']}x{customer_info['original_height']} -> {customer_info['target_width']}x{customer_info['target_height']}"
                    )

            except Exception as e:
                logger.warning(f"⚠️  图像预处理失败: {e}")
                print(f"⚠️  图像预处理失败: {e}")
                print(f"   使用原始文件继续...")
        else:
            print(f"   跳过预处理(模块不可用)")

        # 上传到OSS获取URL（并发上传，节省50%时间）
        print(f"\n☁️  并发上传到OSS...")
        try:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
                f1 = executor.submit(upload_to_oss, hairstyle_path)
                f2 = executor.submit(upload_to_oss, customer_path)
                hairstyle_url = f1.result()  # 使用原始发型图
                customer_url = f2.result()
            print(f"✅ OSS并发上传完成")
        except NotImplementedError as e:
            return jsonify(
                {
                    "error": "请先配置OSS上传功能",
                    "message": str(e),
                    "help": "阿里云API需要公网可访问的图像URL,请配置OSS后重试",
                }
            ), 501

        # 获取参数
        # 从JSON或Form获取参数
        if json_data:
            model_version = json_data.get("model_version", "v1")
            face_blend_ratio = float(
                json_data.get("fusion_degree", "0.5")
            )  # 小程序发送的是 fusion_degree
            enable_sketch = json_data.get("enable_sketch", False)
            sketch_style = json_data.get("sketch_style", "artistic")
            print(f"   [DEBUG] enable_sketch from JSON: {enable_sketch} (type: {type(enable_sketch)})")
            print(f"   [DEBUG] sketch_style from JSON: {sketch_style}")
            print(f"   [DEBUG] All JSON keys: {list(json_data.keys())}")
        else:
            model_version = request.form.get("model_version", "v1")
            face_blend_ratio = float(request.form.get("face_blend_ratio", "0.5"))
            enable_sketch = request.form.get("enable_sketch", "false").lower() == "true"
            sketch_style = request.form.get("sketch_style", "artistic")
            print(f"   [DEBUG] enable_sketch from Form: {enable_sketch}")

        # 检查素描功能是否可用
        if enable_sketch and not SKETCH_AVAILABLE:
            print(f"\n⚠️  素描模块不可用,将跳过素描转换")
            enable_sketch = False

        print(f"\n⚙️  处理参数:")
        print(f"   模型版本: {model_version}")
        print(f"   脸型融合权重: {face_blend_ratio}")
        print(f"   素描效果: {enable_sketch}")
        if enable_sketch:
            print(f"   素描风格: {sketch_style}")

        # 余额检查（检查最大可能费用）
        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()
            max_service_type = "combined" if enable_sketch else "face_merge"
            max_required_hairs = hair_service.calculate_cost(user, max_service_type)

            if not user.has_enough_hairs(max_required_hairs):
                return jsonify(
                    {
                        "error": "余额不足",
                        "message": f"需要 {max_required_hairs} 发丝，当前余额 {user.get_total_hairs()} 发丝",
                        "required": max_required_hairs,
                        "available": user.get_total_hairs(),
                    }
                ), 400

            print(f"💰 余额检查通过: 需要最多 {max_required_hairs} 发丝")

        # 创建发型迁移服务(修复版)
        print(f"\n🔧 初始化服务...")
        service = AliyunHairTransferFixed()

        # 执行发型迁移
        result_image, info = service.transfer_hairstyle(
            hairstyle_image_url=hairstyle_url,
            customer_image_url=customer_url,
            model_version=model_version,
            face_blend_ratio=face_blend_ratio,
            save_dir=app.config["RESULT_FOLDER"],
            enable_sketch=enable_sketch,
            sketch_style=sketch_style,
        )

        # 返回结果
        result_filename = os.path.basename(info["save_path"])
        result_url = get_full_url(f"/static/results/{result_filename}")

        # 确定实际服务类型（根据素描是否成功）
        sketch_success = (
            enable_sketch
            and info.get("sketch_enabled", False)
            and "sketch_path" in info
            and info["sketch_path"]
            and os.path.exists(info["sketch_path"])  # 验证文件确实存在
        )
        
        if enable_sketch and not sketch_success:
            print(f"⚠️  素描失败或文件不存在 - sketch_enabled: {info.get('sketch_enabled')}, sketch_path: {info.get('sketch_path')}, 文件存在: {os.path.exists(info.get('sketch_path', '')) if info.get('sketch_path') else False}")

        # RESULT_GUARD_V1 迁移结果扣费前校验：空白/与客户原图近乎相同硬拦，
        # 失败不扣费不写历史、删结果与素描落盘文件
        _result_path = info.get("save_path")
        _ok, _reason, _ = validate_image_result(
            _result_path, service_type="face_merge",
            input_path=customer_path, compare_input=True)
        if not _ok:
            return _result_invalid_response(
                "face_merge", _reason,
                [_result_path, info.get("sketch_path")])

        # RESULT_GUARD_V1 素描段校验（含 OpenCV 降级产物）：素描无效沿用
        # 降级口径——删素描文件、只收迁移费，不按 combined 扣
        if sketch_success:
            _ok, _reason, _ = validate_image_result(
                info["sketch_path"], service_type="combined_sketch",
                input_path=_result_path, compare_input=True)
            if not _ok:
                print(f"RESULT_GUARD_V1 素描结果无效降级只收迁移费: {_reason}")
                remove_file_quietly(info["sketch_path"])
                info["sketch_enabled"] = False
                info["sketch_error"] = f"素描结果无效({ _reason })，已降级"
                sketch_success = False

        actual_service_type = "combined" if sketch_success else "face_merge"
        task_id = str(uuid.uuid4())

        # 消费发丝
        consume_result = None
        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()

            consume_result = hair_service.consume_hairs(
                user=user,
                service_type=actual_service_type,
                task_id=task_id,
                result_url=result_url,
                original_hair_url=hairstyle_url,
                customer_image_url=customer_url,
                model_version=model_version,
                face_blend_ratio=face_blend_ratio,
                sketch_url=get_full_url(
                    f"/static/results/{os.path.basename(info['sketch_path'])}"
                )
                if sketch_success
                else None,
            )

            if not consume_result["success"]:
                # CHARGE_ATOMIC_V1: 扣费失败不交付已生成图片
                return _charge_failed_response(consume_result)

            cost = consume_result["hairs_consumed"]
            print(f"💰 实际消费: {cost} 发丝 (服务类型: {actual_service_type})")
        else:
            # CHARGE_ATOMIC_V1: 无认证/DB 降级模式未扣费，cost 如实为 0
            cost = 0

        # RESULT_CACHE_V1 真生成成功且已扣费后入缓存（force 时覆盖；
        # 素描降级时按实际 face_merge 存，命中不重复收 combined）
        if consume_result and consume_result["success"]:
            _rc_store(
                _rc_cache_key, actual_service_type, result_url,
                sketch_url=get_full_url(
                    f"/static/results/{os.path.basename(info['sketch_path'])}")
                if sketch_success else None,
                extra={"template_id": info.get("template_id"),
                       "sketch_method": info.get("sketch_method"),
                       "sketch_error": info.get("sketch_error")})

        # 构建返回信息
        response_data = {
            "success": True,
            "result_url": result_url,
            "cost": cost,
            "task_id": task_id,
            "cached": False,
            "cache_hit": False,
            "info": {
                "elapsed_time": info["elapsed_time"],
                "template_id": info["template_id"],
                "model_version": model_version,
            },
        }

        # 添加消费信息
        if consume_result and consume_result["success"]:
            response_data["hairs_consumed"] = consume_result["hairs_consumed"]
            response_data["remaining_scissor"] = consume_result["remaining_scissor"]
            response_data["remaining_comb"] = consume_result["remaining_comb"]
            response_data["remaining_total"] = consume_result["remaining_total"]

        # 添加素描信息
        if enable_sketch:
            response_data["info"]["sketch_enabled"] = True
            response_data["info"]["sketch_success"] = sketch_success
            response_data["info"]["sketch_style"] = sketch_style
            response_data["info"]["sketch_method"] = info.get(
                "sketch_method", "unknown"
            )

            # 如果有素描图片，添加URL
            if sketch_success:
                sketch_filename = os.path.basename(info["sketch_path"])
                response_data["sketch_url"] = get_full_url(
                    f"/static/results/{sketch_filename}"
                )
                print(f"✅ 素描图片URL: {response_data['sketch_url']}")
            elif "sketch_error" in info:
                # 素描失败但启用了，添加错误信息
                print(f"⚠️  素描转换失败: {info['sketch_error']}")
                response_data["info"]["sketch_error"] = info["sketch_error"]
            else:
                print(f"⚠️  素描功能未启用或不可用")

        return jsonify(response_data)

    except ValueError as e:
        logger.error(f"❌ ValueError: {e}", exc_info=True)
        print(f"❌ ValueError: {e}")
        import traceback

        traceback.print_exc()
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        logger.error(f"❌ 处理失败: {e}", exc_info=True)
        print(f"❌ 处理失败: {e}")
        print(f"❌ 异常类型: {type(e).__name__}")
        import traceback

        traceback.print_exc()
        
        # 阿里云人脸检测失败 - 图片中未检测到人脸
        error_str = str(e)
        if "未检测到人脸" in error_str or "no face detected" in error_str.lower():
            return jsonify({
                "error": "图片中未检测到人脸",
                "detail": "请确保上传的照片中包含清晰的人脸，且人脸完整无遮挡。建议使用正面照，光线充足。"
            }), 400
        
        # 阿里云 InvalidParameter 错误 - 图片格式/参数问题
        if "InvalidParameter" in error_str or "参数错误" in error_str:
            return jsonify({
                "error": "图片格式不正确",
                "detail": "请上传包含清晰人脸的正面照片，确保光线充足、人脸完整无遮挡。"
            }), 400
        
        return jsonify({"error": f"处理失败: {str(e)}"}), 500


@app.route("/api/ai-hairstyle/suggestions", methods=["GET"])
@login_required
def get_hairstyle_suggestions():
    """返回推荐发型列表（默认 + 用户自定义，用户可覆盖默认）"""
    from models import UserHairstyleSuggestion

    default_suggestions = [
        {"name": "前刺发型", "description": "前刺短发，刘海向前竖起，利落帅气", "reference_image": ""},
        {"name": "羊毛卷", "description": "小卷度羊毛卷，蓬松自然，复古时尚", "reference_image": ""},
        {"name": "纹理烫", "description": "自然纹理烫发，柔和卷度，韩系风格", "reference_image": ""},
        {"name": "背头发型", "description": "大背头，梳理整齐，商务精英范", "reference_image": ""},
        {"name": "中分长发", "description": "中分长发，自然垂落，文艺气质", "reference_image": ""},
        {"name": "寸头", "description": "超短寸头，干净利落，硬汉风格", "reference_image": ""},
        {"name": "法式卷", "description": "法式慵懒卷发，浪漫蓬松，优雅随性", "reference_image": ""},
        {"name": "侧分短发", "description": "侧分短发，清爽干练，日常百搭", "reference_image": ""},
    ]

    user = g.current_user
    user_suggestions = UserHairstyleSuggestion.query.filter_by(user_id=user.id).order_by(UserHairstyleSuggestion.sort_order).all()

    # 构建覆盖映射
    overrides = {}
    pure_customs = []
    for s in user_suggestions:
        ref_img = ""
        if s.reference_image:
            ref_img = get_full_url(s.reference_image) if s.reference_image.startswith("/static/") else s.reference_image
        item = {
            "id": s.id,
            "name": s.name,
            "description": s.name,
            "reference_image": ref_img,
            "is_custom": True,
            "overrides_default": s.overrides_default
        }
        if s.overrides_default:
            # reference_image 为 __hidden__ 表示客户删除了该自带发型（仅对自己隐藏）
            overrides[s.overrides_default] = None if s.reference_image == "__hidden__" else item
        else:
            pure_customs.append(item)

    # 应用覆盖
    result = []
    for s in default_suggestions:
        if s["name"] in overrides:
            if overrides[s["name"]] is not None:
                result.append(overrides[s["name"]])
            # None = 已被客户删除，不展示
        else:
            s["is_custom"] = False
            s["overrides_default"] = None
            result.append(s)

    # 添加纯自定义发型
    result.extend(pure_customs)

    return jsonify({"success": True, "suggestions": result})


@app.route("/api/ai-hairstyle/suggestions", methods=["POST"])
@login_required
def add_hairstyle_suggestion():
    """添加自定义发型"""
    from models import UserHairstyleSuggestion

    user = g.current_user
    json_data = request.get_json(silent=True)
    if not json_data:
        return jsonify({"error": "请提供数据"}), 400

    name = json_data.get("name", "").strip()
    if not name:
        return jsonify({"error": "请输入发型名称"}), 400
    if len(name) > 20:
        return jsonify({"error": "发型名称不能超过20个字"}), 400

    max_count = 20
    # 已删除自带发型的隐藏标记不占自定义名额
    current_count = sum(1 for s in UserHairstyleSuggestion.query.filter_by(user_id=user.id).all() if s.reference_image != "__hidden__")
    if current_count >= max_count:
        return jsonify({"error": f"最多只能添加{max_count}个自定义发型"}), 400

    reference_image = json_data.get("reference_image", "")
    if reference_image:
        # 如果已经是 OSS URL 或 http URL，直接使用
        if reference_image.startswith("http"):
            print(f"\n🖼️  使用已有 URL: {reference_image}")
        else:
            print(f"\n🖼️  处理参考图...")
            processed_path = process_hairstyle_reference_image(reference_image)
            if processed_path:
                reference_image = processed_path
            else:
                reference_image = None

    max_order = db.session.query(db.func.max(UserHairstyleSuggestion.sort_order)).filter_by(user_id=user.id).scalar() or 0

    overrides_default = json_data.get("overrides_default")

    suggestion = UserHairstyleSuggestion(
        user_id=user.id,
        name=name,
        reference_image=reference_image,
        sort_order=max_order + 1,
        overrides_default=overrides_default
    )
    db.session.add(suggestion)
    db.session.commit()

    ref_img = ""
    if suggestion.reference_image:
        ref_img = get_full_url(suggestion.reference_image) if suggestion.reference_image.startswith("/static/") else suggestion.reference_image

    return jsonify({
        "success": True,
        "suggestion": {
            "id": suggestion.id,
            "name": suggestion.name,
            "reference_image": ref_img,
            "is_custom": True
        }
    })


@app.route("/api/ai-hairstyle/suggestions/hide-default", methods=["POST"])
@login_required
def hide_default_hairstyle_suggestion():
    """客户删除项目自带发型：仅对自己隐藏，不影响其他客户"""
    from models import UserHairstyleSuggestion

    user = g.current_user
    json_data = request.get_json(silent=True) or {}
    name = (json_data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "缺少发型名称"}), 400

    existing = UserHairstyleSuggestion.query.filter_by(user_id=user.id, overrides_default=name).first()
    if existing:
        existing.name = ""
        existing.reference_image = "__hidden__"
    else:
        db.session.add(UserHairstyleSuggestion(
            user_id=user.id,
            name="",
            reference_image="__hidden__",
            sort_order=0,
            overrides_default=name
        ))
    db.session.commit()
    return jsonify({"success": True})


@app.route("/api/ai-hairstyle/suggestions/<int:suggestion_id>", methods=["PUT"])
@login_required
def update_hairstyle_suggestion(suggestion_id):
    """修改自定义发型"""
    from models import UserHairstyleSuggestion

    user = g.current_user
    suggestion = UserHairstyleSuggestion.query.filter_by(id=suggestion_id, user_id=user.id).first()
    if not suggestion:
        return jsonify({"error": "发型不存在"}), 404

    json_data = request.get_json(silent=True)
    if not json_data:
        return jsonify({"error": "请提供数据"}), 400

    name = json_data.get("name", "").strip()
    if not name:
        return jsonify({"error": "请输入发型名称"}), 400
    if len(name) > 20:
        return jsonify({"error": "发型名称不能超过20个字"}), 400

    suggestion.name = name

    if "reference_image" in json_data:
        reference_image = json_data["reference_image"]
        if reference_image:
            # 如果已经是 OSS URL 或 http URL，直接使用
            if reference_image.startswith("http"):
                print(f"\n🖼️  使用已有 URL: {reference_image}")
            else:
                print(f"\n🖼️  处理参考图...")
                processed_path = process_hairstyle_reference_image(reference_image)
                if processed_path:
                    reference_image = processed_path
                else:
                    reference_image = None
        else:
            reference_image = None
        suggestion.reference_image = reference_image

    if "overrides_default" in json_data:
        suggestion.overrides_default = json_data["overrides_default"]

    db.session.commit()

    ref_img = ""
    if suggestion.reference_image:
        ref_img = get_full_url(suggestion.reference_image) if suggestion.reference_image.startswith("/static/") else suggestion.reference_image

    return jsonify({
        "success": True,
        "suggestion": {
            "id": suggestion.id,
            "name": suggestion.name,
            "reference_image": ref_img,
            "is_custom": True
        }
    })


@app.route("/api/ai-hairstyle/suggestions/<int:suggestion_id>", methods=["DELETE"])
@login_required
def delete_hairstyle_suggestion(suggestion_id):
    """删除自定义发型"""
    from models import UserHairstyleSuggestion

    user = g.current_user
    suggestion = UserHairstyleSuggestion.query.filter_by(id=suggestion_id, user_id=user.id).first()
    if not suggestion:
        return jsonify({"error": "发型不存在"}), 404

    db.session.delete(suggestion)
    db.session.commit()
    return jsonify({"success": True})


# ==================== HAIR_PREF_V1 发型偏好（置顶/自定义图标） ====================
# hairstyle_id 格式 lib:<发型名>（前端发型库按名标识）；pin_order 1-5 置顶，
# NULL 表示仅自定义图标。存量库须先执行 models.py 中
# UserHairstylePreference 注释里的建表 DDL，否则本组接口返回 500
# （日志 HAIR_PREF_V1 ... failed），注销/清除数据则跳过偏好删除不阻断。

_HAIR_PREF_MAX_PINNED = 5


def _validate_hair_pref_id(value):
    """HAIR_PREF_V1: 校验 hairstyle_id，返回 (hairstyle_id, error)。"""
    if not isinstance(value, str):
        return None, "hairstyle_id 必须是字符串"
    hairstyle_id = value.strip()
    if len(hairstyle_id) > 64:
        return None, "hairstyle_id 不能超过64个字符"
    if not hairstyle_id.startswith("lib:"):
        return None, "hairstyle_id 格式应为 lib:<发型名>"
    name = hairstyle_id[4:]
    if not name or name != name.strip():
        return None, "hairstyle_id 格式应为 lib:<发型名>"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in hairstyle_id):
        return None, "hairstyle_id 含有非法字符"
    return hairstyle_id, None


def _validate_hair_pref_icon_url(value):
    """HAIR_PREF_V1: 校验图标 URL，返回 (url, error)；空 url 表示删除图标。"""
    if value is None:
        return "", None
    if not isinstance(value, str):
        return None, "custom_icon_url 必须是字符串"
    url = value.strip()
    if not url:
        return "", None
    if len(url) > 500:
        return None, "custom_icon_url 不能超过500个字符"
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return None, "custom_icon_url 含有非法字符"
    if url.startswith("/static/"):
        if ".." in url.split("/"):
            return None, "custom_icon_url 不允许包含 .. 路径"
        return url, None
    if url.startswith("http://") or url.startswith("https://"):
        rest = url.split("://", 1)[1]
        host = rest.split("/")[0].split("?")[0].split("#")[0]
        if not host:
            return None, "custom_icon_url 缺少域名"
        return url, None
    return None, "custom_icon_url 只允许 http/https 或 /static/ 地址"


def _hair_pref_payload(user_id):
    """HAIR_PREF_V1: 组装 GET/PUT 统一返回（pinned 按 pin_order 升序）。"""
    from models import UserHairstylePreference

    rows = UserHairstylePreference.query.filter_by(user_id=user_id).all()
    pinned_rows = sorted(
        [r for r in rows if r.pin_order is not None],
        key=lambda r: r.pin_order,
    )
    return {
        "success": True,
        "pinned": [
            {
                "hairstyle_id": r.hairstyle_id,
                "pin_order": r.pin_order,
                "custom_icon_url": r.custom_icon_url,
            }
            for r in pinned_rows
        ],
        "icons": {r.hairstyle_id: r.custom_icon_url for r in rows if r.custom_icon_url},
    }


@app.route("/api/ai-hairstyle/preferences", methods=["GET"])
@login_required
def get_hairstyle_preferences():
    """HAIR_PREF_V1: 读取当前用户发型偏好（置顶 + 自定义图标）。"""
    user = g.current_user
    try:
        payload = _hair_pref_payload(user.id)
    except Exception as e:
        db.session.rollback()
        print(f"HAIR_PREF_V1 GET failed user_id={user.id} error={e}", flush=True)
        return jsonify({"success": False, "error": "发型偏好读取失败",
                        "code": "HAIR_PREF_FAILED"}), 500
    print(f"HAIR_PREF_V1 GET user_id={user.id} pinned={len(payload['pinned'])} "
          f"icons={len(payload['icons'])}", flush=True)
    return jsonify(payload)


@app.route("/api/ai-hairstyle/preferences", methods=["PUT"])
@login_required
def put_hairstyle_preferences():
    """HAIR_PREF_V1: 全量替换置顶（≤5、去重保序），保留已有自定义图标。"""
    from models import UserHairstylePreference

    user = g.current_user
    json_data = request.get_json(silent=True)
    if not isinstance(json_data, dict) or "pinned" not in json_data:
        return jsonify({"success": False, "error": "请提供 pinned 列表"}), 400
    raw_pinned = json_data.get("pinned")
    if not isinstance(raw_pinned, list):
        return jsonify({"success": False, "error": "pinned 必须是列表"}), 400

    pinned = []
    seen = set()
    for item in raw_pinned:
        hairstyle_id, error = _validate_hair_pref_id(item)
        if error:
            return jsonify({"success": False, "error": error}), 400
        if hairstyle_id not in seen:
            seen.add(hairstyle_id)
            pinned.append(hairstyle_id)
    if len(pinned) > _HAIR_PREF_MAX_PINNED:
        return jsonify({"success": False,
                        "error": f"最多置顶{_HAIR_PREF_MAX_PINNED}个发型"}), 400

    try:
        rows = UserHairstylePreference.query.filter_by(user_id=user.id).all()
        by_id = {r.hairstyle_id: r for r in rows}
        # 先清全部 pin_order 并 flush，避免换位时撞 UNIQUE(user_id, pin_order)
        for row in rows:
            row.pin_order = None
        db.session.flush()
        pinned_set = set(pinned)
        for row in rows:
            # 取消置顶且无图标的行无保留价值，删掉；有图标的保留（仅图标）
            if row.hairstyle_id not in pinned_set and not row.custom_icon_url:
                db.session.delete(row)
        for index, hairstyle_id in enumerate(pinned, start=1):
            row = by_id.get(hairstyle_id)
            if row is None:
                row = UserHairstylePreference(
                    user_id=user.id, hairstyle_id=hairstyle_id)
                db.session.add(row)
            row.pin_order = index
        db.session.commit()
        payload = _hair_pref_payload(user.id)
    except Exception as e:
        db.session.rollback()
        print(f"HAIR_PREF_V1 PUT failed user_id={user.id} error={e}", flush=True)
        return jsonify({"success": False, "error": "发型偏好保存失败",
                        "code": "HAIR_PREF_FAILED"}), 500
    print(f"HAIR_PREF_V1 PUT user_id={user.id} pinned={pinned}", flush=True)
    return jsonify(payload)


@app.route("/api/ai-hairstyle/preferences/icon", methods=["POST"])
@login_required
def post_hairstyle_preference_icon():
    """HAIR_PREF_V1: upsert 自定义图标；空 url 删图标（无置顶则删行）。"""
    from models import UserHairstylePreference

    user = g.current_user
    json_data = request.get_json(silent=True)
    if not isinstance(json_data, dict) or "custom_icon_url" not in json_data:
        return jsonify({"success": False, "error": "请提供 custom_icon_url"}), 400
    hairstyle_id, error = _validate_hair_pref_id(json_data.get("hairstyle_id"))
    if error:
        return jsonify({"success": False, "error": error}), 400
    icon_url, error = _validate_hair_pref_icon_url(json_data.get("custom_icon_url"))
    if error:
        return jsonify({"success": False, "error": error}), 400

    try:
        row = UserHairstylePreference.query.filter_by(
            user_id=user.id, hairstyle_id=hairstyle_id).first()
        if not icon_url:
            if row is not None:
                if row.pin_order is None:
                    db.session.delete(row)
                else:
                    row.custom_icon_url = None
        elif row is None:
            db.session.add(UserHairstylePreference(
                user_id=user.id, hairstyle_id=hairstyle_id,
                pin_order=None, custom_icon_url=icon_url))
        else:
            row.custom_icon_url = icon_url
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"HAIR_PREF_V1 ICON failed user_id={user.id} "
              f"hairstyle_id={hairstyle_id} error={e}", flush=True)
        return jsonify({"success": False, "error": "自定义图标保存失败",
                        "code": "HAIR_PREF_FAILED"}), 500
    print(f"HAIR_PREF_V1 ICON user_id={user.id} hairstyle_id={hairstyle_id} "
          f"has_icon={bool(icon_url)}", flush=True)
    return jsonify({"success": True, "hairstyle_id": hairstyle_id,
                    "custom_icon_url": icon_url or None})


@app.route("/api/ai-hairstyle/generate", methods=["POST"])
@login_required
@monitor_performance
def generate_ai_hairstyle():
    """AI一句话生成发型"""
    try:
        logger.info("\n✨ 收到AI发型生成请求")

        if not AI_HAIRSTYLE_AVAILABLE:
            return jsonify({"error": "AI发型生成模块不可用，请检查DASHSCOPE_API_KEY配置"}), 501

        json_data = request.get_json(silent=True)
        if not json_data:
            return jsonify({"error": "请提供JSON格式数据"}), 400

        customer_image = json_data.get("customer_image")
        description = json_data.get("description", "").strip()
        reference_image = json_data.get("reference_image", "").strip()

        if not customer_image:
            return jsonify({"error": "请上传你的照片"}), 400
        if not description:
            return jsonify({"error": "请描述你想要的发型"}), 400
        if len(description) > 200:
            return jsonify({"error": "发型描述不能超过200个字符"}), 400
        # HAIR_AUTO_REF_V1 点选发型库无参考图：后台按发型名+note 自动
        # 生成/缓存参考图（见下方余额检查后），客户无感；参考图与原图
        # 相同仍拦截。失败不扣费，RESULT_GUARD_V1 结果守卫保留。
        hairstyle_name = (json_data.get("hairstyle_name") or "").strip()
        hairstyle_gender = (json_data.get("hairstyle_gender") or "").strip()
        if reference_image and reference_image == customer_image:
            print("RESULT_GUARD_V1 service_type=ai_hairstyle ok=False reason=reference_same_as_customer 未扣费")
            return jsonify({
                "success": False,
                "error": "参考图不能和你的照片是同一张，本次未扣费。请上传一张想要的发型参考图后再生成。",
                "message": "参考图不能和你的照片是同一张，本次未扣费。请上传一张想要的发型参考图后再生成。",
                "code": "REFERENCE_IMAGE_REQUIRED",
            }), 400

        print(f"\n✨ AI发型生成:")
        print(f"   描述: {description}")
        print(f"   图片: {customer_image[:80]}...")
        if reference_image:
            print(f"   参考图: {reference_image[:80]}...")

        # 余额检查
        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()
            required_hairs = hair_service.calculate_cost(user, "ai_hairstyle")

            if not user.has_enough_hairs(required_hairs):
                return jsonify({
                    "error": "余额不足",
                    "message": f"需要 {required_hairs} 发丝，当前余额 {user.get_total_hairs()} 发丝",
                    "required": required_hairs,
                    "available": user.get_total_hairs(),
                }), 400

            print(f"💰 余额检查通过: 需要 {required_hairs} 发丝")

        # 确保图片在OSS上（SEC_FILE_V1：本站 static 直用本地；
        # 外链白名单安全下载；文件名 containment）
        _local = safe_static_path(_BASE_DIR, customer_image)
        if _local and os.path.isfile(_local):
            local_file_path = _local
            image_url = customer_image
        elif customer_image.startswith(("http://", "https://")):
            image_url = customer_image
            local_file_path = None
            filename = safe_basename(customer_image)
            if filename:
                local_path = safe_join(app.config["UPLOAD_FOLDER"], filename)
                if not os.path.exists(local_path):
                    try:
                        safe_download_to_file(
                            customer_image, local_path,
                            max_bytes=IMAGE_MAX_BYTES, timeout=(5, 30),
                            kind="image")
                        local_file_path = local_path
                    except Exception as e:
                        print(f"   ⚠️ 下载图片到本地失败: {e}")
                else:
                    local_file_path = local_path
        else:
            _name = safe_basename(customer_image)
            if not _name:
                return jsonify({"error": "照片地址不正确，请重新上传"}), 400
            local_file_path = safe_join(app.config["UPLOAD_FOLDER"], _name)
            image_url = upload_to_oss(local_file_path)

        # 调用AI发型生成器（人脸融合方案）
        print(f"\n🔧 调试信息:")
        print(f"   reference_image 变量值：'{reference_image}'")
        print(f"   reference_image 长度：{len(reference_image) if reference_image else 0}")
        
        # RESULT_GUARD_V1 参考图若是本地 /static 路径，解析本地文件直传生成器
        # SEC_FILE_V1 containment：本站 static 全地址/相对路径都只认 static 内
        local_reference_path = None
        if reference_image:
            _local = safe_static_path(_BASE_DIR, reference_image)
            if _local and os.path.isfile(_local):
                local_reference_path = _local
            elif not reference_image.startswith(("http://", "https://")):
                _ref_name = safe_basename(reference_image)
                if _ref_name:
                    for _folder in (app.config["UPLOAD_FOLDER"], app.config["RESULT_FOLDER"]):
                        _candidate = safe_join(_folder, _ref_name)
                        if os.path.exists(_candidate):
                            local_reference_path = _candidate
                            break

        # RESULT_CACHE_V1 一句话缓存：客户图+描述+发型名/性别+参考图
        # （无参考图记 auto，自动配图轮换不进 key）相同命中给旧图，
        # 不配参考图/不调生成API，仍正常扣费；再生成一张须前端传
        # force_regenerate=true 绕过。
        from result_cache import image_fingerprint as _rc_fp, normalize_text as _rc_norm
        _rc_cache_key = _rc_key("ai_hairstyle", {
            "customer": _rc_fp(local_file_path, customer_image),
            "description": _rc_norm(description),
            "hairstyle_name": _rc_norm(hairstyle_name),
            "hairstyle_gender": _rc_norm(hairstyle_gender),
            "reference": _rc_fp(local_reference_path, reference_image)
            if (reference_image or local_reference_path) else "auto",
        })
        _rc_entry = _rc_lookup(_rc_cache_key, "ai_hairstyle", _rc_force(json_data))
        if _rc_entry:
            _task_id, _consume, _cost = _rc_charge(
                "ai_hairstyle", _rc_entry["result_url"],
                original_hair_url=None,
                customer_image_url=customer_image)
            if not _consume["success"]:
                return _charge_failed_response(_consume)
            return jsonify(_rc_consume_fields({
                "success": True,
                "result_url": _rc_entry["result_url"],
                "cost": _cost,
                "task_id": _task_id,
                "cached": True,
                "cache_hit": True,
                "expanded_prompt": (_rc_entry.get("extra") or {}).get(
                    "expanded_prompt", ""),
                "reference_candidate_id": None,
                "reference_hairstyle_name": hairstyle_name,
            }, _consume))

        # HAIR_AUTO_REF_V1 无参考图（点选发型库/纯描述）：余额已确认后
        # 才自动配参考图，避免余额不足也花文生图成本；失败不扣费。
        _ref_candidate_id = None
        if not reference_image and not local_reference_path:
            try:
                # HAIR_EVOLVE_V1 候选池比优：按权重轮换选参考图，
                # 同一客户同款连续生成换下一张；池未满自动积累到 10 张
                from hairstyle_reference_cache import get_reference_candidate
                _uid = g.current_user.id if (AUTH_AVAILABLE and DB_AVAILABLE) else None
                _cand = get_reference_candidate(
                    description, hairstyle_name=hairstyle_name,
                    gender=hairstyle_gender, user_id=_uid)
                _auto_path, _auto_source = _cand["path"], _cand["source"]
                _ref_candidate_id = _cand["candidate_id"]
                local_reference_path = _auto_path
                # SEC_FILE_V2 manual 图已移出 static：只传本地路径给
                # 生成器，不再拼 /static/../private_manual 假路径
                _static_root = os.path.join(
                    os.path.dirname(os.path.abspath(__file__)), "static")
                reference_image = ("/static/" + os.path.relpath(
                    _auto_path, _static_root)
                    if is_within(_auto_path, _static_root) else None)
                print(f"HAIR_AUTO_REF_V1 resolved source={_auto_source} ref={reference_image or 'local-private'}", flush=True)
            except Exception as _e:
                print(f"HAIR_AUTO_REF_V1 failed name={hairstyle_name or '-'} error={_e} 未扣费", flush=True)
                # HAIR_REVIEW_V1 会审未通过时透传换描述/上传参考图提示（仍未扣费）
                _msg = str(_e) if "会审未通过" in str(_e) else "发型参考图自动生成失败，本次未扣费。请重试，或上传一张想要的发型参考图后再生成。"
                return jsonify({
                    "success": False,
                    "error": _msg,
                    "message": _msg,
                    "code": "REFERENCE_AUTO_FAILED",
                }), 502

        generator = AIHairstyleGenerator()
        result_url_remote, info = generator.generate(
            customer_image_url=image_url,
            description=description,
            local_customer_path=local_file_path,
            reference_image_url=reference_image if reference_image else None,
            local_reference_path=local_reference_path,
        )

        if not result_url_remote:
            # HAIR_EVOLVE_V1 生成失败：该候选参考图降权（不扣费路径）
            if _ref_candidate_id:
                try:
                    from hairstyle_reference_cache import record_reference_feedback
                    record_reference_feedback(hairstyle_name, description,
                                              _ref_candidate_id, "failure")
                except Exception:
                    pass
            error_msg = info.get("error", "生成失败")
            if info.get("code") == "REFERENCE_IMAGE_REQUIRED":
                return jsonify({"success": False, "error": error_msg,
                                "message": error_msg,
                                "code": "REFERENCE_IMAGE_REQUIRED"}), 400
            # GEN_FIX_V1 失败不扣费（consume_hairs在成功校验后），友好文案+code
            return jsonify({"success": False, "error": error_msg,
                            "message": error_msg,
                            "code": info.get("code", "GENERATE_FAILED")}), 502

        # 下载结果到本地（SEC_FILE_V1 RunningHub 结果白名单安全下载）
        result_filename = f"ai_hairstyle_{uuid.uuid4().hex[:8]}.png"
        result_local_path = safe_join(app.config["RESULT_FOLDER"], result_filename)
        os.makedirs(app.config["RESULT_FOLDER"], exist_ok=True)

        try:
            safe_download_to_file(result_url_remote, result_local_path,
                                  max_bytes=IMAGE_MAX_BYTES,
                                  timeout=(10, 60), kind="image")
        except Exception as e:
            print(f"SEC_FILE_V1 结果下载失败: {e}")
            return jsonify({"error": "下载生成结果失败"}), 500

        result_url = get_full_url(f"/static/results/{result_filename}")

        # RESULT_GUARD_V1 一句话结果扣费前校验：空白/与原图相同或近乎相同硬拦
        _ok, _reason, _ = validate_image_result(
            result_local_path, service_type="ai_hairstyle",
            input_path=local_file_path, compare_input=True)
        if not _ok:
            # HAIR_EVOLVE_V1 结果无效：候选降权，本次不扣费
            if _ref_candidate_id:
                try:
                    from hairstyle_reference_cache import record_reference_feedback
                    record_reference_feedback(hairstyle_name, description,
                                              _ref_candidate_id, "invalid")
                except Exception:
                    pass
            return _result_invalid_response("ai_hairstyle", _reason, [result_local_path])

        # 扣费
        task_id = str(uuid.uuid4())
        consume_result = None
        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()
            consume_result = hair_service.consume_hairs(
                user=user,
                service_type="ai_hairstyle",
                task_id=task_id,
                result_url=result_url,
                original_hair_url=None,
                customer_image_url=customer_image,
            )
            if not consume_result["success"]:
                # CHARGE_ATOMIC_V1: 扣费失败不交付，不再写死 cost=60
                return _charge_failed_response(consume_result)
            cost = consume_result["hairs_consumed"]
        else:
            cost = 0

        # RESULT_CACHE_V1 真生成成功且已扣费后入缓存（force 时覆盖）
        if consume_result and consume_result["success"]:
            _rc_store(_rc_cache_key, "ai_hairstyle", result_url,
                      extra={"expanded_prompt": info.get("expanded_prompt", "")})

        # HAIR_EVOLVE_V2 客户自带参考图：生成成功后后台三方会审择优入池
        # （高分才入、脱敏存图，低分不入）；不阻塞响应、不影响扣费。
        if reference_image and not _ref_candidate_id:
            try:
                import threading as _threading
                from hairstyle_reference_cache import evaluate_customer_reference
                _threading.Thread(
                    target=evaluate_customer_reference,
                    args=(local_reference_path or reference_image,),
                    kwargs={"hairstyle_name": hairstyle_name,
                            "description": description,
                            "gender": hairstyle_gender},
                    daemon=True).start()
            except Exception:
                pass
        # HAIR_EVOLVE_V1 生成成功且已扣费：候选弱正加权
        if _ref_candidate_id:
            try:
                from hairstyle_reference_cache import record_reference_feedback
                record_reference_feedback(hairstyle_name, description,
                                          _ref_candidate_id, "success")
            except Exception:
                pass
        response_data = {
            "success": True,
            "result_url": result_url,
            "cost": cost,
            "task_id": task_id,
            "expanded_prompt": info.get("expanded_prompt", ""),
            # 前端保存/分享时回传做强正反馈（见 reference-feedback 接口）
            "reference_candidate_id": _ref_candidate_id,
            "reference_hairstyle_name": hairstyle_name,
            "cached": False,
            "cache_hit": False,
        }

        if consume_result and consume_result["success"]:
            response_data["hairs_consumed"] = consume_result["hairs_consumed"]
            response_data["remaining_scissor"] = consume_result["remaining_scissor"]
            response_data["remaining_comb"] = consume_result["remaining_comb"]
            response_data["remaining_total"] = consume_result["remaining_total"]

        return jsonify(response_data)

    except Exception as e:
        logger.error(f"❌ AI发型生成失败: {e}", exc_info=True)
        print(f"❌ AI发型生成失败: {e}")
        import traceback
        traceback.print_exc()

        error_str = str(e)
        if "未检测到人脸" in error_str or "no face" in error_str.lower():
            return jsonify({
                "error": "图片中未检测到人脸",
                "detail": "请确保上传的照片中包含清晰的人脸，建议使用正面照。"
            }), 400

        return jsonify({"error": f"处理失败: {str(e)}"}), 500


@app.route("/api/ai-hairstyle/reference-feedback", methods=["POST"])
@login_required
def reference_feedback():
    """HAIR_EVOLVE_V1 保存/分享正反馈：候选参考图加权。
    前端在客户保存到相册/分享成功后调用，传生成响应里的
    reference_candidate_id + reference_hairstyle_name + description。"""
    data = request.get_json(silent=True) or {}
    event = (data.get("event") or "").strip()
    if event not in ("save", "share", "regenerate"):
        return jsonify({"success": False, "error": "event 只支持 save/share/regenerate"}), 400
    try:
        from hairstyle_reference_cache import record_reference_feedback
        weight = record_reference_feedback(
            (data.get("hairstyle_name") or "").strip(),
            (data.get("description") or "").strip(),
            (data.get("candidate_id") or "").strip(), event)
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
    if weight is None:
        return jsonify({"success": False, "error": "候选不存在"}), 404
    return jsonify({"success": True, "weight": weight})


@app.route("/api/ai-hairstyle/drama", methods=["POST"])
@login_required
def generate_drama_video():
    """短剧主角：以新发型结果图为主角生成 5 秒短剧（RunningHub 图生视频）- 异步模式"""
    from drama_generator import DRAMA_TEMPLATES, SKETCH_DRAMA_TEMPLATES, DramaNotConfigured, generate_drama, is_configured
    import threading

    logger.info("🎬 收到短剧生成请求")
    json_data = request.get_json(silent=True) or {}
    logger.info(f"   请求数据：{json_data}")
    image_url = (json_data.get("image_url") or "").strip()
    # DRAMA_REPO_V1：未知主题/风格明确报错，不静默降级到默认主题
    template = (json_data.get("template") or "").strip() or None
    style = (json_data.get("style") or "").strip() or None
    lang = "en" if str(json_data.get("lang") or "").lower().startswith("en") else "zh"  # DRAMA_LANG_V1 按界面语言
    if style is not None and style not in SKETCH_DRAMA_TEMPLATES:
        return jsonify({"error": "未知短剧风格，请重新选择"}), 400
    if not image_url:
        return jsonify({"error": "请先生成新发型"}), 400
    if template is not None and template not in DRAMA_TEMPLATES:
        return jsonify({"error": "未知短剧主题，请重新选择"}), 400
    if template is None and style is None:
        return jsonify({"error": "请选择短剧场景"}), 400
    if template is None:
        template = "ceo"  # 素描/立体展示只传 style 时的历史记录占位，生成只走 style

    if not is_configured():
        return jsonify({"error": "短剧主角即将上线，敬请期待", "coming_soon": True}), 503

    user = g.current_user
    hair_service = HairService()
    required_hairs = hair_service.calculate_cost(user, "drawing_video_creative")
    if not user.has_enough_hairs(required_hairs):
        return jsonify({
            "error": "余额不足",
            "message": f"需要 {required_hairs} 发丝，当前余额 {user.get_total_hairs()} 发丝",
            "required": required_hairs,
            "available": user.get_total_hairs(),
        }), 400

    # SEC_FILE_V1 本站 static 直用本地（containment）；外链白名单
    # 安全下载到 results（安全文件名，防穿越覆盖）
    _local = safe_static_path(_BASE_DIR, image_url)
    if _local and os.path.isfile(_local):
        local_path = _local
    else:
        filename = safe_basename(image_url)
        if not filename:
            return jsonify({"error": "结果图读取失败，请重新生成发型后再试"}), 400
        local_path = safe_join(app.config["RESULT_FOLDER"], filename)
        if not os.path.exists(local_path):
            try:
                safe_download_to_file(image_url, local_path,
                                      max_bytes=IMAGE_MAX_BYTES,
                                      timeout=(5, 30), kind="image")
            except Exception as e:
                print(f"SEC_FILE_V1 短剧源图下载失败: {e}")
                return jsonify({"error": "结果图读取失败，请重新生成发型后再试"}), 400

    # RESULT_CACHE_V1 发型立体展示缓存：仅 style=hair_showcase（短剧
    # 主角/素描短剧随机剧情不缓存）。同图命中给旧视频：不占并发槽、
    # 不预扣冻结、不调 RunningHub，直接正常扣费+写短剧历史，任务
    # 状态直接 completed，前端轮询一次即得。force_regenerate 绕过。
    _rc_showcase_key = None
    if style == "hair_showcase":
        from result_cache import image_fingerprint as _rc_fp
        _rc_showcase_key = _rc_key("hair_showcase", {
            "image": _rc_fp(local_path, image_url),
            "style": "hair_showcase",
        })
        _rc_entry = _rc_lookup(_rc_showcase_key, "hair_showcase",
                               _rc_force(json_data))
        if _rc_entry:
            _video_url = _rc_entry["result_url"]
            if _video_url.startswith("/static/"):
                _video_url = get_full_url(_video_url)
            _task_id, _consume, _cost = _rc_charge(
                "drawing_video_creative", _video_url,
                original_hair_url=None, customer_image_url=image_url)
            if not _consume["success"]:
                return jsonify({
                    "success": False,
                    "code": _consume.get("code", "INSUFFICIENT_BALANCE"),
                    "error": _consume.get("error", "余额不足"),
                    "message": f"需要 {required_hairs} 发丝，当前余额 "
                               f"{user.get_total_hairs()} 发丝",
                    "required": required_hairs,
                    "available": _consume.get(
                        "available", user.get_total_hairs()),
                    "charged_hairs": 0,
                }), 400
            try:
                from datetime import datetime, timedelta
                from models import DramaHistoryRecord
                if not DramaHistoryRecord.query.filter_by(
                        task_id=_task_id).first():
                    db.session.add(DramaHistoryRecord(
                        user_id=user.id, task_id=_task_id,
                        video_url=_video_url, source_image_url=image_url,
                        template=template, template_name="发型立体展示",
                        hairs_consumed=_cost,
                        expire_at=datetime.now() + timedelta(days=45)))
                    db.session.commit()
            except Exception as _e:
                logger.warning(f"RESULT_CACHE_V1 立体展示命中历史保存失败: {_e}")
                db.session.rollback()
            from cache_service import get_cache_service
            get_cache_service().set(f"drama_task:{_task_id}", {
                "status": "completed", "progress": 100,
                "message": "视频生成完成", "video_url": _video_url,
                "template": template, "style": style, "lang": lang,
                "user_id": user.id, "image_url": image_url,
                "created_at": time.time(), "cached": True,
                "hairs_consumed": _cost,
                "remaining_total": _consume.get("remaining_total"),
            }, expire_seconds=3600)
            return jsonify({
                "success": True, "task_id": _task_id,
                "pre_deducted_hairs": _cost,
                "remaining_total": _consume.get("remaining_total"),
                "message": "任务已提交，请轮询查询状态",
                "cached": True, "cache_hit": True,
                "status": "completed", "video_url": _video_url,
            })

    task_id = str(uuid.uuid4())

    # SEC_FILE_V3 并发上限先于预扣与 RunningHub：超限直接429，
    # 不扣费、不调上游。槽位在生成线程 finally 释放。
    _slot_ok, _slot_code, _slot_msg = _sec_file_v3_drama_acquire(user.id, task_id)
    if not _slot_ok:
        resp = jsonify({"success": False, "code": _slot_code,
                        "error": _slot_msg, "charged_hairs": 0})
        resp.headers["Retry-After"] = "60"
        return resp, 429

    from cache_service import get_cache_service
    cache = get_cache_service()
    # SEC_FILE_V3 提交预扣（冻结）：以 task_id 原子扣 required_hairs，
    # 成功时 consume_hairs 同 task 幂等结算不重复扣，失败 refund_hairs
    # CAS 退款。预扣失败不启动线程、不调 RunningHub。
    pre_consume = hair_service.consume_hairs(
        user=user, service_type="drawing_video_creative", task_id=task_id,
        result_url=None, original_hair_url=None,
        customer_image_url=image_url)
    if not pre_consume or not pre_consume.get("success"):
        _sec_file_v3_drama_release(task_id)
        return jsonify({
            "success": False,
            "code": (pre_consume or {}).get("code", "INSUFFICIENT_BALANCE"),
            "error": (pre_consume or {}).get("error", "余额不足"),
            "message": f"需要 {required_hairs} 发丝，当前余额 {user.get_total_hairs()} 发丝",
            "required": required_hairs,
            "available": (pre_consume or {}).get("available", user.get_total_hairs()),
            "charged_hairs": 0,
        }), 400
    print(f"SEC_FILE_V3 drama pre_deducted user_id={user.id} task_id={task_id} "
          f"hairs={pre_consume.get('hairs_consumed', required_hairs)}", flush=True)
    cache.set(f"drama_task:{task_id}", {
        "status": "pending",
        "progress": 0,
        "message": "欣喜视频生成中……",  # RH_PROGRESS_TEXT_V1
        "template": template,
        "style": style,
        "lang": lang,
        "user_id": user.id,
        "image_url": image_url,
        "local_path": local_path,
        "pre_deducted_hairs": pre_consume.get("hairs_consumed", required_hairs),
        "created_at": time.time()
    }, expire_seconds=86400)  # SEC_FILE_V3 预扣任务24h可恢复/退款

    def run_drama_generation():
        _settled = False  # SEC_FILE_V3 结算成功后尾部异常不再退款
        with app.app_context():
          try:
            try:
                # SEC_FILE_V3 状态更新保留 style/lang/local_path，
                # 重启恢复不丢风格与源图路径
                cache.set(f"drama_task:{task_id}", {
                    "status": "processing",
                    "progress": 10,
                    "message": "欣喜视频生成中……",  # RH_PROGRESS_TEXT_V1
                    "template": template,
                    "style": style,
                    "lang": lang,
                    "user_id": user.id,
                    "image_url": image_url,
                    "local_path": local_path,
                    "pre_deducted_hairs": pre_consume.get("hairs_consumed", required_hairs),
                    "created_at": time.time()
                }, expire_seconds=86400)  # SEC_FILE_V3 预扣任务24h可恢复/退款

                # DRAMA_PROGRESS_V1: 启动进度更新线程，在 generate_drama 执行期间定期更新进度
                _progress_stop = threading.Event()
                def _update_progress():
                    progress = 10
                    while not _progress_stop.wait(30):  # 每 30 秒更新一次
                        progress = min(progress + 5, 75)  # 最高到 75%
                        cache.set(f"drama_task:{task_id}", {
                            "status": "processing",
                            "progress": progress,
                            "message": f"视频生成中…({progress}%)",
                            "template": template,
                            "style": style,
                            "lang": lang,
                            "user_id": user.id,
                            "image_url": image_url,
                            "local_path": local_path,
                            "pre_deducted_hairs": pre_consume.get("hairs_consumed", required_hairs),
                            "created_at": time.time()
                        }, expire_seconds=86400)
                _progress_thread = threading.Thread(target=_update_progress, daemon=True)
                _progress_thread.start()

                try:
                    video_url_remote = generate_drama(local_path, template, style=style, lang=lang)
                finally:
                    _progress_stop.set()
                    _progress_thread.join(timeout=5)

                cache.set(f"drama_task:{task_id}", {
                    "status": "processing",
                    "progress": 80,
                    "message": "欣喜视频生成中……",  # RH_PROGRESS_TEXT_V1
                    "template": template,
                    "style": style,
                    "lang": lang,
                    "user_id": user.id,
                    "image_url": image_url,
                    "local_path": local_path,
                    "pre_deducted_hairs": pre_consume.get("hairs_consumed", required_hairs),
                    "created_at": time.time()
                }, expire_seconds=86400)  # SEC_FILE_V3 预扣任务24h可恢复/退款

                video_filename = f"drama_{uuid.uuid4().hex}.mp4"  # CHARGE_ATOMIC_V1: 完整uuid不可猜，前端只用后端返回URL
                video_local_path = safe_join(app.config["RESULT_FOLDER"], video_filename)
                # SEC_FILE_V1 RunningHub 视频白名单安全下载（限大小/类型）
                safe_download_to_file(video_url_remote, video_local_path,
                                      max_bytes=VIDEO_MAX_BYTES,
                                      timeout=(10, 120), kind="video")

                # RESULT_GUARD_V1 短剧/立体展示扣费前视频校验：容器/解码/
                # 时长/抽帧空白/帧间变化，失败删文件抛错走 failed 分支，
                # 不扣费不写历史（consume_hairs 在下方）
                _svc = "hair_showcase" if style == "hair_showcase" else "drawing_video_creative"
                _ok, _reason, _ = validate_video_result(video_local_path, service_type=_svc)
                if not _ok:
                    remove_file_quietly(video_local_path)
                    raise Exception("这次生成的结果无效，本次未扣费。请换个场景或稍后重试。")

                # 使用原始 RunningHub URL（本地文件可能未部署到生产服务器）
                video_url = video_url_remote

                # SEC_FILE_V3 成功结算：提交已预扣，同 task_id 幂等
                # 返回 already_consumed 不重复扣；预扣记录已退款/失效
                # 则此处失败拦截不交付（DRAMA_CHARGE_V1 口径不变）
                consume_result = hair_service.consume_hairs(
                    user=user,
                    service_type="drawing_video_creative",
                    task_id=task_id,
                    result_url=video_url,
                    original_hair_url=None,
                    customer_image_url=image_url,
                )
                if not consume_result or not consume_result.get("success"):
                    # DRAMA_CHARGE_V1/CHARGE_ATOMIC_V1 扣费失败拦截：不交付视频、
                    # 不写成功历史、删本地落盘文件，任务标 failed
                    try:
                        os.remove(video_local_path)
                    except OSError:
                        pass
                    raise Exception(f"扣费失败: {(consume_result or {}).get('error', '未知错误')}")
                _settled = True

                # 保存短剧历史记录
                try:
                    from datetime import datetime, timedelta
                    from models import DramaHistoryRecord
                    from drama_generator import DRAMA_TEMPLATES
                    
                    expire_at = datetime.now() + timedelta(days=45)
                    template_name = (SKETCH_DRAMA_TEMPLATES.get(style, {}).get('name') if style else None) or DRAMA_TEMPLATES.get(template, {}).get('name', template)
                    hairs_consumed = consume_result.get("hairs_consumed", 0) if consume_result and consume_result.get("success") else 0
                    
                    drama_record = DramaHistoryRecord(
                        user_id=user.id,
                        task_id=task_id,
                        video_url=video_url,
                        source_image_url=image_url,
                        template=template,
                        template_name=template_name,
                        hairs_consumed=hairs_consumed,
                        expire_at=expire_at
                    )
                    if DramaHistoryRecord.query.filter_by(task_id=task_id).first():
                        logger.info(f"DRAMA_CHARGE_V1 短剧历史已存在跳过: task_id={task_id}")
                    else:
                        db.session.add(drama_record)
                        db.session.commit()
                        logger.info(f"✅ 短剧历史记录已保存: task_id={task_id}")
                except Exception as e:
                    logger.warning(f"保存短剧历史记录失败: {e}")
                    db.session.rollback()

                # RESULT_CACHE_V1 立体展示真生成成功且已结算后入缓存
                # （force 时覆盖；存本站相对路径，命中时拼当前域名）
                if style == "hair_showcase" and _rc_showcase_key:
                    _rc_store(_rc_showcase_key, "hair_showcase",
                              f"/static/results/{video_filename}",
                              extra={"remote_video_url": video_url},
                              user_id=user.id)

                cache.set(f"drama_task:{task_id}", {
                    "status": "completed",
                    "progress": 100,
                    "message": "视频生成完成",
                    "video_url": video_url,
                    "template": template,
                    "user_id": user.id,
                    "image_url": image_url,
                    "created_at": time.time(),
                    "hairs_consumed": consume_result["hairs_consumed"] if consume_result and consume_result["success"] else 0,
                    "remaining_total": consume_result["remaining_total"] if consume_result and consume_result["success"] else user.get_total_hairs()
                }, expire_seconds=3600)

            except Exception as e:
                logger.error(f"❌ 短剧生成失败: {e}", exc_info=True)
                # SEC_FILE_V3 失败退预扣：refund_hairs CAS 防重复退，
                # 已结算成功后历史保存等尾部异常不在此路径（其自带try）
                _refund = {"success": False, "refunded_hairs": 0} if _settled else \
                    hair_service.refund_hairs(
                        user=user, service_type="drawing_video_creative",
                        task_id=task_id, reason="短剧生成失败退预扣")
                print(f"SEC_FILE_V3 drama refund_on_failure task_id={task_id} "
                      f"result={_refund}", flush=True)
                cache.set(f"drama_task:{task_id}", {
                    "status": "failed",
                    "progress": 0,
                    "message": f"生成失败: {str(e)}",
                    "template": template,
                    "style": style,
                    "lang": lang,
                    "user_id": user.id,
                    "image_url": image_url,
                    "local_path": local_path,
                    "charged_hairs": 0 if _refund.get("success") else None,
                    "refunded_hairs": _refund.get("refunded_hairs", 0),
                    "created_at": time.time()
                }, expire_seconds=3600)
          finally:
            _sec_file_v3_drama_release(task_id)

    thread = threading.Thread(target=run_drama_generation, daemon=True)
    try:
        thread.start()
    except Exception:
        # SEC_FILE_V3 线程没起来：退预扣+放槽，不留冻结余额
        hair_service.refund_hairs(
            user=user, service_type="drawing_video_creative",
            task_id=task_id, reason="短剧任务启动失败退预扣")
        _sec_file_v3_drama_release(task_id)
        raise

    return jsonify({
        "success": True,
        "task_id": task_id,
        "pre_deducted_hairs": pre_consume.get("hairs_consumed", required_hairs),
        "remaining_total": pre_consume.get("remaining_total"),
        "message": "任务已提交，请轮询查询状态",
        "cached": False,
        "cache_hit": False
    })


@app.route("/api/ai-hairstyle/drama/status/<task_id>", methods=["GET"])
@login_required
def get_drama_status(task_id):
    """查询短剧生成任务状态"""
    from cache_service import get_cache_service
    cache = get_cache_service()
    task_data = cache.get(f"drama_task:{task_id}")

    if not task_data:
        return jsonify({"error": "任务不存在或已过期"}), 404

    if task_data.get("user_id") != g.current_user.id:
        return jsonify({"error": "无权访问此任务"}), 403

    return jsonify(task_data)


@app.route("/api/add-sketch", methods=["POST"])
@login_required
def add_sketch():
    """为已有发型迁移结果添加素描效果（分步模式第2步）"""
    try:
        # ENTRY_FIX_V1: 只记字段名/请求头名称，不打印值
        logger.info("\n🎨 收到素描添加请求")
        logger.info(f"   Form data keys: {list(request.form.keys())}")
        logger.info(f"ENTRY_FIX_V1 add_sketch header_keys={sorted(request.headers.keys())}")

        print(f"\n🎨 收到素描添加请求")
        print(f"   Form data keys: {list(request.form.keys())}")
        print(f"ENTRY_FIX_V1 add_sketch header_keys={sorted(request.headers.keys())}")

        # 获取请求数据
        json_data = request.get_json(silent=True)
        if json_data:
            print(f"   从JSON获取数据")
            logger.info(f"ENTRY_FIX_V1 add_sketch json_keys={sorted(json_data.keys())}")
            result_url = json_data.get("result_url")
            sketch_style = json_data.get("sketch_style", "artistic")
            logger.info(f"   result_url: {result_url}")
            logger.info(f"   sketch_style: {sketch_style}")
        else:
            print(f"   从Form获取数据")
            result_url = request.form.get("result_url")
            sketch_style = request.form.get("sketch_style", "artistic")

        print(f"   result_url: {result_url}")
        print(f"   sketch_style: {sketch_style}")

        if not result_url:
            print(f"   ❌ 缺少result_url参数")
            return jsonify({"error": "缺少result_url参数"}), 400

        # 余额检查（分步模式素描优化需要88发丝）
        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()
            required_hairs = hair_service.calculate_cost(
                user, "combined"
            )  # 分步素描优化是combined类型

            if not user.has_enough_hairs(required_hairs):
                return jsonify(
                    {
                        "error": "余额不足",
                        "message": f"需要 {required_hairs} 发丝，当前余额 {user.get_total_hairs()} 发丝",
                        "required": required_hairs,
                        "available": user.get_total_hairs(),
                    }
                ), 400

            print(f"💰 余额检查通过: 需要 {required_hairs} 发丝")

        # SEC_FILE_V1: 不再拼 localhost 直连下载（SSRF）；本站
        # static 图 containment 后读本地，外链白名单安全下载
        _local = safe_static_path(_BASE_DIR, result_url)
        if _local and os.path.isfile(_local):
            from urllib.parse import urlparse as _up
            result_url = _up(result_url).path if "://" in result_url else result_url.split("?")[0]

        # RESULT_CACHE_V1 素描缓存：源图+风格相同命中给旧素描图，
        # 不传OSS/不调百炼API，仍按 combined 正常扣费
        from result_cache import image_fingerprint as _rc_fp
        _rc_cache_key = _rc_key("combined_sketch", {
            "source": _rc_fp(_local if _local and os.path.isfile(_local)
                             else None, result_url),
            "sketch_style": str(sketch_style),
        })
        _rc_entry = _rc_lookup(_rc_cache_key, "combined", _rc_force(json_data))
        if _rc_entry:
            _task_id, _consume, _cost = _rc_charge(
                "combined", _rc_entry["result_url"],
                original_hair_url=result_url)
            if not _consume["success"]:
                return _charge_failed_response(_consume)
            return jsonify(_rc_consume_fields({
                "success": True,
                "sketch_url": _rc_entry["result_url"],
                "original_url": result_url,
                "sketch_style": sketch_style,
                "cost": _cost,
                "task_id": _task_id,
                "cached": True,
                "cache_hit": True,
            }, _consume))

        # 检查素描功能是否可用
        if not SKETCH_AVAILABLE:
            return jsonify(
                {
                    "error": "素描功能不可用",
                    "message": "请检查sketch_converter模块是否正确安装",
                }
            ), 503

        print(f"\n📥 下载发型迁移结果...")
        temp_dir = app.config["UPLOAD_FOLDER"]
        os.makedirs(temp_dir, exist_ok=True)
        temp_filename = f"temp_sketch_input_{uuid.uuid4().hex[:8]}.png"
        temp_filepath = safe_join(temp_dir, temp_filename)
        try:
            if _local and os.path.isfile(_local):
                import shutil as _shutil
                _shutil.copyfile(_local, temp_filepath)
            else:
                safe_download_to_file(result_url, temp_filepath,
                                      max_bytes=IMAGE_MAX_BYTES,
                                      timeout=(5, 30), kind="image")
        except Exception as e:
            print(f"SEC_FILE_V1 素描源图读取失败: {e}")
            return jsonify({"error": "无法下载发型迁移结果"}), 400

        print(f"   临时文件: {temp_filepath}")

        # 上传到OSS
        print(f"\n☁️  上传到OSS...")
        try:
            result_oss_url = upload_to_oss(temp_filepath)
        except Exception as e:
            return jsonify({"error": "OSS上传失败", "message": str(e)}), 500

        # 生成素描效果（使用百炼AI API）
        print(f"\n✏️  生成素描效果...")
        try:
            # 使用百炼素描转换器
            from bailian_sketch_converter import BailianSketchConverter

            bailian_converter = BailianSketchConverter()

            # 调用百炼API进行素描转换
            sketch_url, sketch_info = bailian_converter.convert(
                image_url=result_oss_url,  # 使用已上传到OSS的图片URL
                style=sketch_style,
                local_file_path=temp_filepath,  # 提供本地文件路径以提高效率
            )

            if not sketch_url or not sketch_info.get("success", False):
                error_msg = sketch_info.get("error", "未知错误")
                raise Exception(f"百炼API转换失败: {error_msg}")

            print(f"✅ 百炼素描转换成功: {sketch_url}")

            # 下载素描结果（SEC_FILE_V1 百炼结果白名单安全下载）
            print(f"📥 下载素描结果...")
            results_dir = app.config["RESULT_FOLDER"]
            os.makedirs(results_dir, exist_ok=True)
            sketch_filename = f"sketch_{uuid.uuid4().hex[:8]}.png"
            sketch_path = safe_join(results_dir, sketch_filename)
            safe_download_to_file(sketch_url, sketch_path,
                                  max_bytes=IMAGE_MAX_BYTES,
                                  timeout=(5, 30), kind="image")

            # 验证文件
            if not os.path.exists(sketch_path):
                raise Exception(f"素描文件保存失败: {sketch_path}")

            file_size = os.path.getsize(sketch_path)
            if file_size == 0:
                raise Exception(f"素描文件为空: {sketch_path}")

            # RESULT_GUARD_V1 素描结果统一校验（补原内联检测解码失败漏网：
            # cv2.imread 为 None 时原逻辑直接放行扣费）
            _ok, _reason, _ = validate_image_result(
                sketch_path, service_type="combined_sketch",
                input_path=temp_filepath, compare_input=True)
            if not _ok:
                remove_file_quietly(sketch_path)
                raise Exception("这次生成的结果无效，本次未扣费。请换个素描风格或稍后重试。")

            print(f"✅ 素描文件已保存: {sketch_path} ({file_size} bytes)")

        except Exception as e:
            print(f"   ❌ 素描生成失败: {e}")
            if "未扣费" in str(e):
                return jsonify({"success": False, "error": str(e),
                                "message": str(e), "code": "RESULT_INVALID"}), 400
            return jsonify({"error": "素描生成失败", "message": str(e)}), 500

        if not sketch_path or not os.path.exists(sketch_path):
            return jsonify(
                {"error": "素描生成失败", "message": "无法生成素描图片"}
            ), 500

        print(f"   素描图片: {sketch_path}")

        # 返回结果
        sketch_url = get_full_url(f"/static/results/{sketch_filename}")

        print(f"✅ 素描生成成功!")

        # 消费发丝
        task_id = str(uuid.uuid4())
        consume_result = None
        cost = 0  # CHARGE_ATOMIC_V1: 只认实扣，不写死默认价

        if AUTH_AVAILABLE and DB_AVAILABLE:
            user = g.current_user
            hair_service = HairService()

            consume_result = hair_service.consume_hairs(
                user=user,
                service_type="combined",  # 分步素描优化
                task_id=task_id,
                result_url=sketch_url,
                original_hair_url=result_oss_url,
            )

            if not consume_result["success"]:
                return _charge_failed_response(consume_result)
            cost = consume_result["hairs_consumed"]
            print(f"💰 消费成功: {cost} 发丝")

        # RESULT_CACHE_V1 真生成成功且已扣费后入缓存（force 时覆盖）
        if consume_result and consume_result["success"]:
            _rc_store(_rc_cache_key, "combined", sketch_url)

        response_data = {
            "success": True,
            "sketch_url": sketch_url,
            "original_url": result_url,
            "sketch_style": sketch_style,
            "cost": cost,
            "task_id": task_id,
            "cached": False,
            "cache_hit": False,
        }

        # 添加消费信息
        if consume_result and consume_result["success"]:
            response_data["hairs_consumed"] = consume_result["hairs_consumed"]
            response_data["remaining_scissor"] = consume_result["remaining_scissor"]
            response_data["remaining_comb"] = consume_result["remaining_comb"]
            response_data["remaining_total"] = consume_result["remaining_total"]

        return jsonify(response_data)

    except Exception as e:
        logger.error(f"❌ 素描添加失败: {e}", exc_info=True)
        print(f"❌ 素描添加失败: {e}")
        print(f"❌ 异常类型: {type(e).__name__}")
        import traceback

        traceback.print_exc()
        return jsonify({"error": f"素描添加失败: {str(e)}"}), 500


@app.route("/api/health", methods=["GET"])
@monitor_performance
def health_check():
    """健康检查（ACCOUNT_ISOLATION_V1: 只回 status，不暴露密钥配置情况）"""
    return jsonify({"status": "ok"})


def init_app_monitoring():
    """初始化应用监控"""
    from monitoring_config import init_monitoring

    try:
        monitor, health = init_monitoring(app)
        logger.info("监控系统初始化成功")
    except Exception as e:
        logger.warning(f"监控系统初始化失败: {e}")


def init_self_healing_system():
    """初始化自愈系统 Phase 1"""
    try:
        from self_healing import init_self_healing
        # ACCOUNT_ISOLATION_V1: 监控/修复属管理员权限，注入 is_admin
        # （不受开发者免付开关控制）；dev 免付相关逻辑不在此处改动。
        from auth import is_admin

        redis_client = None
        try:
            from cache_service import get_cache_service
            cache = get_cache_service()
            redis_client = cache.redis_client if cache else None
        except Exception:
            pass

        init_self_healing(
            app=app,
            db=db,
            is_admin_func=is_admin,
            redis_client=redis_client,
        )
        logger.info("自愈系统 Phase 1 初始化成功")
    except Exception as e:
        logger.warning(f"自愈系统初始化失败（不影响主业务）: {e}")


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("🚀 发型迁移系统 - 阿里云API版本")
    print("=" * 60)

    # 检查环境变量
    if not os.getenv("ALIBABA_CLOUD_ACCESS_KEY_ID"):
        print("\n❌ 错误: 未设置阿里云AccessKey")
        print("\n请设置环境变量:")
        print("export ALIBABA_CLOUD_ACCESS_KEY_ID='your-key-id'")
        print("export ALIBABA_CLOUD_ACCESS_KEY_SECRET='your-key-secret'")
        print("\n然后重新启动应用")
        sys.exit(1)

    print("\n✅ 环境变量配置正确")

    print("\n⚠️  重要提示:")
    print("   1. 请确保已开通阿里云视觉智能服务")
    print("   2. 请配置OSS上传功能(修改upload_to_oss函数)")
    print("   3. 图像必须上传到OSS并使用公网URL")
    print("   4. 监控和日志系统已启用")

    # 初始化监控系统
    init_app_monitoring()

    # 初始化自愈系统
    init_self_healing_system()

    # 恢复未完成的短剧任务
    def recover_pending_drama_tasks():
        """服务启动时恢复未完成的短剧生成任务"""
        import threading
        
        try:
            from cache_service import get_cache_service
            cache = get_cache_service()
            if not cache.redis_client:
                logger.info("缓存不可用，跳过任务恢复")
                return

            # 查找所有进行中的短剧任务
            task_keys = cache.keys("drama_task:*")
            pending_count = 0

            for key in task_keys:
                task_data = cache.get(key)
                if not task_data:
                    continue

                status = task_data.get("status")
                if status in ("pending", "processing"):
                    task_id = key.split(":")[-1]
                    local_path = task_data.get("local_path")
                    template = task_data.get("template")
                    user_id = task_data.get("user_id")

                    # SEC_FILE_V1 恢复任务本地路径只认 static 内
                    if not local_path or not os.path.exists(local_path) or \
                            not is_within(local_path, os.path.join(_BASE_DIR, "static")):
                        logger.warning(f"任务 {task_id} 本地文件不存在或不在static内，跳过恢复")
                        # SEC_FILE_V3 源图丢失无法恢复：退提交预扣并标
                        # failed，不让冻结余额悬空（无预扣时refund自拒绝）
                        try:
                            with app.app_context():
                                from models import User as _LostUser
                                _lu = _LostUser.query.get(user_id)
                                _lr = HairService().refund_hairs(
                                    user=_lu, service_type="drawing_video_creative",
                                    task_id=task_id, reason="短剧恢复源图丢失退预扣") \
                                    if _lu is not None else {"success": False}
                            print(f"SEC_FILE_V3 drama recovery_lost_source_refund "
                                  f"task_id={task_id} result={_lr}", flush=True)
                            cache.set(f"drama_task:{task_id}", {
                                "status": "failed",
                                "message": "生成失败: 源图已失效，本次未扣费，请重新生成",
                                "template": template, "user_id": user_id,
                                "refunded_hairs": _lr.get("refunded_hairs", 0),
                            }, expire_seconds=3600)
                        except Exception as _le:
                            print(f"SEC_FILE_V3 drama recovery_lost_source_failed "
                                  f"task_id={task_id} error={_le}", flush=True)
                        continue

                    pending_count += 1

                    def run_recovery(tid=task_id, lp=local_path, tpl=template, uid=user_id,
                                     sty=task_data.get("style"), img=task_data.get("image_url"), lng=task_data.get("lang") or "zh"):
                        # DRAMA_CHARGE_V1: 恢复任务与正常任务同路——app_context 内生成、
                        # 扣费（失败不交付）、写短剧历史，防重启白嫖
                        _settled = False  # SEC_FILE_V3
                        _slot_held = False
                        with app.app_context():
                          try:
                            try:
                                from drama_generator import generate_drama, DRAMA_TEMPLATES, SKETCH_DRAMA_TEMPLATES
                                from models import User, DramaHistoryRecord
                                import requests as req

                                logger.info(f"🔄 恢复短剧任务 {tid}")
                                # SEC_FILE_V3 恢复同守并发上限：等槽位，
                                # 超时标failed并退预扣（下方except统一退）
                                if not _sec_file_v3_drama_wait_acquire(uid, tid):
                                    raise Exception("生成排队超时，本次未扣费，请重新提交")
                                _slot_held = True
                                fresh_user = User.query.get(uid)
                                if fresh_user is None:
                                    raise Exception("用户不存在，恢复任务取消")
                                hair_service = HairService()
                                required_hairs = hair_service.calculate_cost(fresh_user, "drawing_video_creative")
                                # SEC_FILE_V3 恢复预扣/核验：新任务提交时已
                                # 预扣，同task幂等不重复扣；旧任务无记录则
                                # 此处预扣后再生成；已退款记录直接拒绝，
                                # 不白生成。余额检查含在consume内（已预扣
                                # 任务余额已扣过，不再误判余额不足）。
                                pre_consume = hair_service.consume_hairs(
                                    user=fresh_user,
                                    service_type="drawing_video_creative",
                                    task_id=tid, result_url=None,
                                    original_hair_url=None,
                                    customer_image_url=img)
                                if not pre_consume or not pre_consume.get("success"):
                                    raise Exception(
                                        f"恢复任务扣费核验失败: {(pre_consume or {}).get('error', '未知错误')}")
                                print(f"SEC_FILE_V3 drama recovery_pre_deducted task_id={tid} "
                                      f"already={pre_consume.get('already_consumed')} "
                                      f"hairs={pre_consume.get('hairs_consumed')}", flush=True)
                                # SEC_FILE_V3 已有成功历史（崩溃前已结算交付）：
                                # 直接标completed，不重复调RunningHub/不重复扣
                                _done = DramaHistoryRecord.query.filter_by(task_id=tid).first()
                                if _done is not None:
                                    _settled = True
                                    cache.set(f"drama_task:{tid}", {
                                        "status": "completed", "progress": 100,
                                        "message": "视频生成完成",
                                        "video_url": _done.video_url,
                                        "template": tpl, "style": sty, "lang": lng,
                                        "user_id": uid, "image_url": img,
                                        "recovered": True,
                                        "hairs_consumed": _done.hairs_consumed or 0,
                                        "remaining_total": pre_consume.get("remaining_total"),
                                    }, expire_seconds=86400)  # SEC_FILE_V3 预扣任务24h可恢复/退款
                                    print(f"SEC_FILE_V3 drama recovery_already_done task_id={tid}", flush=True)
                                    return

                                cache.set(f"drama_task:{tid}", {
                                    "status": "processing",
                                    "progress": 10,
                                    "message": "服务恢复，正在重新生成...",
                                    "template": tpl,
                                    "style": sty,
                                    "user_id": uid,
                                    "image_url": img,
                                    "local_path": lp,
                                    "recovered": True
                                }, expire_seconds=3600)

                                video_url_remote = generate_drama(lp, tpl, style=sty, lang=lng)

                                video_filename = f"drama_{uuid.uuid4().hex}_recovered.mp4"  # CHARGE_ATOMIC_V1: 完整uuid不可猜
                                video_local_path = safe_join(app.config["RESULT_FOLDER"], video_filename)
                                # SEC_FILE_V1 恢复路径同走白名单安全下载
                                safe_download_to_file(video_url_remote, video_local_path,
                                                      max_bytes=VIDEO_MAX_BYTES,
                                                      timeout=(10, 120), kind="video")
                                # RESULT_GUARD_V1 恢复路径与正常线程共用扣费前视频校验
                                _svc = "hair_showcase" if sty == "hair_showcase" else "drawing_video_creative"
                                _ok, _reason, _ = validate_video_result(video_local_path, service_type=_svc)
                                if not _ok:
                                    remove_file_quietly(video_local_path)
                                    raise Exception("这次生成的结果无效，本次未扣费。请换个场景或稍后重试。")
                                video_url = video_url_remote

                                # SEC_FILE_V3 成功结算：同task幂等不重复扣
                                consume_result = hair_service.consume_hairs(
                                    user=fresh_user,
                                    service_type="drawing_video_creative",
                                    task_id=tid,
                                    result_url=video_url,
                                    original_hair_url=None,
                                    customer_image_url=img,
                                )
                                if not consume_result or not consume_result.get("success"):
                                    # CHARGE_ATOMIC_V1: 扣费失败删本地落盘文件、不交付
                                    try:
                                        os.remove(video_local_path)
                                    except OSError:
                                        pass
                                    raise Exception(f"扣费失败: {(consume_result or {}).get('error', '未知错误')}")
                                _settled = True

                                try:
                                    from datetime import datetime, timedelta
                                    if not DramaHistoryRecord.query.filter_by(task_id=tid).first():
                                        template_name = (SKETCH_DRAMA_TEMPLATES.get(sty, {}).get('name') if sty else None) or DRAMA_TEMPLATES.get(tpl, {}).get('name', tpl)
                                        db.session.add(DramaHistoryRecord(
                                            user_id=uid,
                                            task_id=tid,
                                            video_url=video_url,
                                            source_image_url=img,
                                            template=tpl,
                                            template_name=template_name,
                                            hairs_consumed=consume_result.get("hairs_consumed", 0),
                                            expire_at=datetime.now() + timedelta(days=45)
                                        ))
                                        db.session.commit()
                                except Exception as e:
                                    logger.warning(f"恢复任务保存短剧历史失败: {e}")
                                    db.session.rollback()

                                # RESULT_CACHE_V1 恢复路径立体展示成功后入缓存
                                if sty == "hair_showcase":
                                    try:
                                        from result_cache import (
                                            image_fingerprint as _rc_fp,
                                            make_key as _rc_make_key)
                                        _rc_store(
                                            _rc_make_key("hair_showcase", uid, {
                                                "image": _rc_fp(lp, img),
                                                "style": "hair_showcase"}),
                                            "hair_showcase",
                                            f"/static/results/{video_filename}",
                                            extra={"remote_video_url": video_url},
                                            user_id=uid)
                                    except Exception as _rc_e:
                                        print(f"RESULT_CACHE_V1 recovery store "
                                              f"failed: {_rc_e}", flush=True)

                                cache.set(f"drama_task:{tid}", {
                                    "status": "completed",
                                    "progress": 100,
                                    "message": "视频生成完成（服务恢复后完成）",
                                    "video_url": video_url,
                                    "template": tpl,
                                    "style": sty,
                                    "user_id": uid,
                                    "image_url": img,
                                    "recovered": True,
                                    "hairs_consumed": consume_result.get("hairs_consumed", 0),
                                    "remaining_total": consume_result.get("remaining_total")
                                }, expire_seconds=3600)
                                logger.info(f"✅ 任务 {tid} 恢复完成")
                            except Exception as e:
                                logger.error(f"❌ 任务 {tid} 恢复失败: {e}")
                                # SEC_FILE_V3 恢复失败退预扣（CAS防重复；
                                # 已结算不退；无记录/已退时refund自会拒绝）
                                _refund = {"success": False, "refunded_hairs": 0}
                                if not _settled:
                                    try:
                                        from models import User as _RefundUser
                                        _ru = _RefundUser.query.get(uid)
                                        if _ru is not None:
                                            _refund = HairService().refund_hairs(
                                                user=_ru,
                                                service_type="drawing_video_creative",
                                                task_id=tid,
                                                reason="短剧恢复失败退预扣")
                                    except Exception as _re:
                                        print(f"SEC_FILE_V3 drama recovery_refund_failed "
                                              f"task_id={tid} error={_re}", flush=True)
                                print(f"SEC_FILE_V3 drama recovery_refund task_id={tid} "
                                      f"result={_refund}", flush=True)
                                cache.set(f"drama_task:{tid}", {
                                    "status": "failed",
                                    "message": f"恢复失败: {str(e)}",
                                    "template": tpl,
                                    "style": sty,
                                    "lang": lng,
                                    "user_id": uid,
                                    "image_url": img,
                                    "local_path": lp,
                                    "charged_hairs": 0 if _refund.get("success") else None,
                                    "refunded_hairs": _refund.get("refunded_hairs", 0)
                                }, expire_seconds=3600)
                          finally:
                            if _slot_held:
                                _sec_file_v3_drama_release(tid)

                    thread = threading.Thread(target=run_recovery, daemon=True)
                    thread.start()

            if pending_count > 0:
                logger.info(f"🔄 已恢复 {pending_count} 个未完成的短剧任务")
                print(f"🔄 已恢复 {pending_count} 个未完成的短剧任务")
        except Exception as e:
            logger.warning(f"任务恢复失败（不影响启动）: {e}")

    recover_pending_drama_tasks()

    print("\n🌐 启动Flask应用...")
    print("   访问地址: http://localhost:5003")
    print("   监控端点: http://localhost:5003/api/monitoring/metrics")
    print("   健康检查: http://localhost:5003/api/monitoring/health")
    print("=" * 60 + "\n")

    # 启动前检查数据库连接
    if DB_AVAILABLE:
        try:
            with app.app_context():
                with db.engine.connect() as conn:
                    conn.execute(db.text("SELECT 1"))
            print("✅ 数据库连接正常")
        except Exception as e:
            print(f"\n❌ 数据库连接失败: {e}")
            print("请检查 .env 中的 MYSQL_* 配置，或确认 MySQL 服务正在运行")
            sys.exit(1)

    app.run(host="0.0.0.0", port=5003, debug=False)  # 生产环境关闭debug

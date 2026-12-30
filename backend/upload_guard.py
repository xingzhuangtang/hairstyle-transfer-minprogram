#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SEC_FILE_V2 上传守卫（堵文件组第 2 组）：匿名上传登录限流配套。

此前 /api/upload 是 optional_login：匿名可无限上传图片到 static/OSS，
只看扩展名、无大小/魔数校验，可刷存储/带宽、塞伪装文件。现行规则
（调用方负责先 login_required，本模块只做限流与文件校验）：
- 单文件上限 10MB（前端已 compressImage 80%，正常照片远低于此；
  全局 MAX_CONTENT_LENGTH 20MB 仍兜底 multipart 总量）。
- 扩展名白名单 png/jpg/jpeg/bmp（与现行 ALLOWED_EXTENSIONS 一致，
  不新增类型免下游生成链路不认），且文件魔数必须与扩展名同族，
  Content-Type 若带具体类型必须是 image/*。
- PIL verify 真解码校验 + 尺寸上限（单边 <=8000、像素 <=4000 万），
  挡伪装文件与解压炸弹；校验后文件指针复位，调用方照常 save。
- 限流：单用户 30 次/分钟、单 IP 90 次/分钟（内存滑动窗口，
  单进程口径与 api.check_rate_limit 一致，多 worker 各自计数）。
  IP 取 X-Forwarded-For 首段（与 api.get_client_ip 同口径，部署层
  nginx proxy_set_header 已覆写该头）；即便 IP 被伪造，用户维度
  仍封顶，匿名已被 login_required 挡在门外。
"""
import os
import threading
import time

MARKER = "SEC_FILE_V2"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "bmp"}
_MAX_SIDE = 8000
_MAX_PIXELS = 40_000_000

_MAGIC = {
    "jpg": lambda h: h[:3] == b"\xff\xd8\xff",
    "jpeg": lambda h: h[:3] == b"\xff\xd8\xff",
    "png": lambda h: h[:8] == b"\x89PNG\r\n\x1a\n",
    "bmp": lambda h: h[:2] == b"BM",
}
_PIL_FORMAT = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "bmp": "BMP"}


class UploadGuardError(ValueError):
    """上传校验失败；status 为应返回的 HTTP 状态码。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def client_ip(request):
    """与 api.get_client_ip 同口径：信任反代写入的 X-Forwarded-For 首段。"""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


# ---------------- 限流（内存滑动窗口，单进程） ----------------
_rate_store = {}
_rate_lock = threading.Lock()
_USER_LIMIT, _IP_LIMIT, _WINDOW = 30, 90, 60


def check_upload_rate(user_id, ip):
    """超限返回 retry_after 秒，否则 None。用户+IP 双维度任一超限即拦。"""
    now = time.time()
    rules = [(f"upload_user:{user_id}", _USER_LIMIT),
             (f"upload_ip:{ip}", _IP_LIMIT)]
    with _rate_lock:
        if len(_rate_store) > 10000:  # 防 key 无限累积
            for stale in [k for k, v in _rate_store.items()
                          if not v or now - max(v) > 3600]:
                del _rate_store[stale]
        for key, limit in rules:
            stamps = _rate_store.setdefault(key, [])
            stamps[:] = [t for t in stamps if now - t < _WINDOW]
            if len(stamps) >= limit:
                retry_after = int(_WINDOW - (now - min(stamps))) + 1
                print(f"{MARKER} rate_limited key={key} "
                      f"retry_after={retry_after}", flush=True)
                return retry_after
        for key, _limit in rules:
            _rate_store[key].append(now)
    return None


def validate_upload_file(file):
    """校验上传图片：大小/扩展名/魔数/Content-Type/PIL 真解码。

    通过返回 (ext, size_bytes)，文件指针复位到 0；不通过抛
    UploadGuardError（ValueError 子类，现行 extract/transfer 的
    except ValueError -> 400 可直接接住）。
    """
    filename = (getattr(file, "filename", "") or "").strip()
    if not filename or "." not in filename:
        raise UploadGuardError("文件名为空或缺少扩展名")
    ext = filename.rsplit(".", 1)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadGuardError("不支持的文件格式，仅支持 png/jpg/jpeg/bmp")

    content_type = (getattr(file, "content_type", "") or "") \
        .split(";")[0].strip().lower()
    if content_type and content_type not in (
            "application/octet-stream", "binary/octet-stream") \
            and not content_type.startswith("image/"):
        raise UploadGuardError("文件类型不正确，请上传图片")

    stream = file.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)
    if size <= 0:
        raise UploadGuardError("上传文件为空")
    if size > MAX_UPLOAD_BYTES:
        raise UploadGuardError(
            f"图片过大（{size // 1024 // 1024}MB），"
            f"单张不能超过 {MAX_UPLOAD_BYTES // 1024 // 1024}MB",
            status=413)

    head = stream.read(16)
    stream.seek(0)
    if not _MAGIC[ext](head):
        raise UploadGuardError("文件内容与图片格式不符，请重新上传")

    try:
        from PIL import Image
        with Image.open(stream) as img:
            if img.format != _PIL_FORMAT[ext]:
                raise UploadGuardError("文件内容与图片格式不符，请重新上传")
            width, height = img.size
            if width <= 0 or height <= 0 or width > _MAX_SIDE \
                    or height > _MAX_SIDE or width * height > _MAX_PIXELS:
                raise UploadGuardError("图片尺寸过大，请压缩后重新上传")
            img.verify()
    except UploadGuardError:
        raise
    except Exception:
        raise UploadGuardError("图片已损坏或格式不正确，请重新上传")
    finally:
        stream.seek(0)
    return ext, size

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SEC_FILE_V1 统一安全下载 + 路径 containment（堵文件组第 1 组）。

背景：客户可控 URL（customer_image / hairstyle_image / image_url /
result_url / sketch_url / proxy url 等）与上游返回 URL（OSS、RunningHub、
百炼 DashScope、阿里云视觉、微信）此前多处 requests/httpx 直连下载，
无域名白名单、无内网拦截、无重定向校验、无大小/类型上限，
可被用来打内网（SSRF）或拖垮内存；static 路径拼接多处未做
realpath containment，../ 可穿越读/删 static 外文件。

本模块是唯一入口，规则：
- 只允许 https（白名单域名的 http 结果 URL 先升级 https 再下载，
  永不以 http 发出请求，如 dashscope-result-*.aliyuncs.com）。
- 域名白名单：现行上游后缀/精确域名（见下方常量）；运维可用环境
  变量 SEC_DOWNLOAD_EXTRA_HOSTS 追加后缀（逗号分隔，如
  ".example-cdn.com,cdn.example.com"），无需改代码。
- 禁 userinfo、禁非 443 端口；DNS 解析后全部 IP 必须是公网
  （ip.is_global），任一私网/回环/链路本地/保留即拒绝。
- 重定向手动逐跳校验（最多 3 跳），每跳重新过白名单+DNS。
- 流式读取 + 大小上限（Content-Length 预检 + 实际字节计数双保险），
  超时由调用方给（连接/读取元组）。
- kind=image/video/audio 时校验 Content-Type（octet-stream 放行靠
  魔数兜底）与文件魔数，防把 HTML/内网响应冒充媒体落盘。
- 本站 /static/ 全地址不走网络：safe_static_path 做 realpath
  containment 后读本地文件（局域网/生产域名同理）。

残留：DNS 校验与 requests 实际连接之间存在 TOCTOU（rebinding），
白名单为可信上游域名时风险可控；如需彻底消除需 IP pinning + SNI，
不在本组范围。
"""
import ipaddress
import os
import socket
from contextlib import contextmanager
from urllib.parse import unquote, urljoin, urlparse

import requests

MARKER = "SEC_FILE_V1"

# 现行上游：阿里云 OSS/百炼结果（*.aliyuncs.com）、RunningHub
# （*.runninghub.cn + rh-images-tos.xiaoyaoyou.com 存储）、
# 百炼千问（*.qianwenaiapi.com）、微信（api.weixin.qq.com 小程序码/
# jscode2session、qlogo 头像）。
_ALLOWED_SUFFIXES = (
    ".aliyuncs.com",
    ".xiaoyaoyou.com",
    ".runninghub.cn",
    ".qianwenaiapi.com",
)
_ALLOWED_EXACT = {
    "dashscope.aliyuncs.com",
    "api.weixin.qq.com",
    "www.runninghub.cn",
    "rh-images-tos.xiaoyaoyou.com",
    "hair-transfer-bucket.oss-cn-shanghai.aliyuncs.com",
    "oss-cn-shanghai.aliyuncs.com",
    "cn-beijing.maas.qianwenaiapi.com",
    "thirdwx.qlogo.cn",
    "wx.qlogo.cn",
}

IMAGE_MAX_BYTES = 20 * 1024 * 1024
VIDEO_MAX_BYTES = 200 * 1024 * 1024
AUDIO_MAX_BYTES = 10 * 1024 * 1024

_KIND_CONTENT_PREFIX = {"image": "image/", "video": "video/", "audio": "audio/"}
_GENERIC_CONTENT_TYPES = {
    "", "application/octet-stream", "binary/octet-stream",
    "application/x-download",
}


class SafeDownloadError(ValueError):
    """URL 不在白名单 / 解析到内网 / 超限 / 类型不符。"""


def _extra_hosts():
    raw = os.getenv("SEC_DOWNLOAD_EXTRA_HOSTS", "")
    return [h.strip().lower() for h in raw.split(",") if h.strip()]


def is_allowed_host(host):
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        return False
    if host in _ALLOWED_EXACT:
        return True
    if any(host.endswith(suffix) for suffix in _ALLOWED_SUFFIXES):
        return True
    for extra in _extra_hosts():
        if extra.startswith("."):
            if host.endswith(extra):
                return True
        elif host == extra:
            return True
    return False


def _check_dns_public(host):
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as e:
        raise SafeDownloadError(f"{MARKER} 域名解析失败 host={host}") from e
    if not infos:
        raise SafeDownloadError(f"{MARKER} 域名无解析结果 host={host}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise SafeDownloadError(
                f"{MARKER} 域名解析到非公网地址 host={host}")


def normalize_download_url(url):
    """校验并归一化下载 URL；http 白名单域名升级 https。返回 str。"""
    url = str(url or "").strip()
    if not url or len(url) > 4096:
        raise SafeDownloadError(f"{MARKER} URL 为空或过长")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https"):
        raise SafeDownloadError(f"{MARKER} 只允许 https 下载 scheme={parsed.scheme}")
    if parsed.username or parsed.password:
        raise SafeDownloadError(f"{MARKER} URL 不允许带账号信息")
    if parsed.port not in (None, 443):
        raise SafeDownloadError(f"{MARKER} URL 端口不允许 port={parsed.port}")
    if not is_allowed_host(host):
        raise SafeDownloadError(f"{MARKER} 域名不在白名单 host={host or '-'}")
    _check_dns_public(host)
    if parsed.scheme == "http":
        url = "https://" + url[len("http://"):]
    return url


def validate_download_url(url):
    """只校验不下载（给上游 API 传 URL 前用）。返回归一化 URL。"""
    return normalize_download_url(url)


def _magic_ok(kind, data):
    if not kind:
        return True
    if not data:
        return False
    if kind == "image":
        return (
            data[:3] == b"\xff\xd8\xff"                      # jpeg
            or data[:8] == b"\x89PNG\r\n\x1a\n"              # png
            or data[:6] in (b"GIF87a", b"GIF89a")            # gif
            or data[:2] == b"BM"                             # bmp
            or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        )
    if kind == "video":
        return (
            data[4:8] == b"ftyp"                             # mp4/mov
            or data[:4] == b"\x1a\x45\xdf\xa3"               # webm/mkv
            or (data[:4] == b"RIFF" and data[8:12] == b"AVI ")
        )
    if kind == "audio":
        return (
            data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
            or (data[:4] == b"RIFF" and data[8:12] == b"WAVE")
            or data[:4] == b"OggS" or data[:4] == b"fLaC"
            or data[4:8] == b"ftyp"                          # m4a
        )
    return True


def _check_content_type(kind, headers):
    if not kind:
        return
    ctype = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ctype in _GENERIC_CONTENT_TYPES:
        return  # 靠魔数兜底
    if ctype == "application/mp4" and kind == "video":
        return
    if not ctype.startswith(_KIND_CONTENT_PREFIX.get(kind, "")):
        raise SafeDownloadError(
            f"{MARKER} Content-Type 与 {kind} 不符 type={ctype}")


class SafeResponse:
    """requests.Response 的最小子集：status_code/content/headers。"""

    def __init__(self, status_code, content, headers, url):
        self.status_code = status_code
        self.content = content
        self.headers = headers
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise SafeDownloadError(
                f"{MARKER} 下载失败 HTTP {self.status_code}")


def _open_validated(url, timeout, headers=None, method="GET"):
    """逐跳校验重定向，返回 (requests.Response(stream), final_url)。"""
    current = normalize_download_url(url)
    for _ in range(4):
        resp = requests.request(
            method, current, timeout=timeout, stream=True,
            allow_redirects=False, headers=headers or {})
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            resp.close()
            if not location:
                raise SafeDownloadError(f"{MARKER} 重定向无 Location")
            current = normalize_download_url(urljoin(current, location))
            continue
        return resp, current
    raise SafeDownloadError(f"{MARKER} 重定向次数过多")


def safe_download(url, max_bytes=IMAGE_MAX_BYTES, timeout=(5, 30),
                  kind=None, headers=None):
    """安全下载到内存。非 200 不抛错（调用方看 status_code），
    白名单/内网/超限/类型问题抛 SafeDownloadError。"""
    resp, final_url = _open_validated(url, timeout, headers)
    try:
        if resp.status_code == 200:
            _check_content_type(kind, resp.headers)
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise SafeDownloadError(
                    f"{MARKER} 文件过大 declared={declared} max={max_bytes}")
        chunks, size = [], 0
        for chunk in resp.iter_content(65536):
            if not chunk:
                continue
            size += len(chunk)
            if size > max_bytes:
                raise SafeDownloadError(
                    f"{MARKER} 文件过大 max={max_bytes}")
            chunks.append(chunk)
        content = b"".join(chunks)
        if resp.status_code == 200 and kind and not _magic_ok(kind, content):
            raise SafeDownloadError(f"{MARKER} 文件魔数与 {kind} 不符")
        return SafeResponse(resp.status_code, content,
                            dict(resp.headers), final_url)
    finally:
        resp.close()


def safe_download_to_file(url, dest_path, max_bytes=IMAGE_MAX_BYTES,
                          timeout=(5, 60), kind=None, headers=None):
    """安全下载落盘：先写同目录临时文件，校验通过才原子替换。
    返回写入字节数；非 200/校验失败抛 SafeDownloadError 且不留文件。"""
    resp = safe_download(url, max_bytes=max_bytes, timeout=timeout,
                         kind=kind, headers=headers)
    if resp.status_code != 200:
        raise SafeDownloadError(
            f"{MARKER} 下载失败 HTTP {resp.status_code}")
    dest_dir = os.path.dirname(os.path.abspath(dest_path))
    os.makedirs(dest_dir, exist_ok=True)
    tmp_path = f"{dest_path}.sec_tmp{os.getpid()}"
    try:
        with open(tmp_path, "wb") as f:
            f.write(resp.content)
        os.replace(tmp_path, dest_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return len(resp.content)


def safe_head(url, timeout=(5, 10)):
    """安全 HEAD（逐跳校验重定向）。返回 SafeResponse（content 为空）。"""
    resp, final_url = _open_validated(url, timeout, method="HEAD")
    try:
        return SafeResponse(resp.status_code, b"",
                            dict(resp.headers), final_url)
    finally:
        resp.close()


class SafeStream:
    """流式响应（proxy/video Range 用）：iter_content 带大小上限。"""

    def __init__(self, resp, final_url, max_bytes):
        self._resp = resp
        self.status_code = resp.status_code
        self.headers = dict(resp.headers)
        self.url = final_url
        self._max_bytes = max_bytes

    def iter_content(self, chunk_size=8192):
        size = 0
        for chunk in self._resp.iter_content(chunk_size):
            if not chunk:
                continue
            size += len(chunk)
            if size > self._max_bytes:
                raise SafeDownloadError(
                    f"{MARKER} 流式文件过大 max={self._max_bytes}")
            yield chunk

    def close(self):
        self._resp.close()


@contextmanager
def safe_stream(url, max_bytes=VIDEO_MAX_BYTES, timeout=(5, 120),
                kind=None, headers=None):
    resp, final_url = _open_validated(url, timeout, headers)
    stream = SafeStream(resp, final_url, max_bytes)
    try:
        if resp.status_code in (200, 206):
            _check_content_type(kind, resp.headers)
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise SafeDownloadError(
                    f"{MARKER} 文件过大 declared={declared} max={max_bytes}")
        yield stream
    finally:
        stream.close()


# ---------------- 路径 containment ----------------

def is_within(path, base_dir):
    base = os.path.realpath(base_dir)
    target = os.path.realpath(path)
    return target == base or target.startswith(base + os.sep)


def safe_join(base_dir, *parts):
    """拼接并保证结果在 base_dir 内；穿越抛 SafeDownloadError。"""
    base = os.path.realpath(base_dir)
    target = os.path.realpath(os.path.join(base, *parts))
    if target != base and not target.startswith(base + os.sep):
        raise SafeDownloadError(f"{MARKER} 路径穿越拦截 base={base}")
    return target


def safe_static_path(backend_dir, url_or_path):
    """把 /static/... 路径或本站全地址映射到 backend/static 内本地路径。
    不是 /static/ 或穿越出 static 返回 None（不抛错，调用方决定降级）。"""
    if not url_or_path:
        return None
    raw = str(url_or_path).strip()
    path = urlparse(raw).path if "://" in raw else raw.split("?")[0].split("#")[0]
    path = unquote(path)
    if path.startswith("static/"):
        path = "/" + path
    if not path.startswith("/static/"):
        return None
    # SEC_FILE_V2 manual 隔离图/未打码图与打码 sidecar 不经客户
    # URL 读本地（manual 已移出 static，此处防 legacy 残留被引用）
    _rel = path[len("/static/"):]
    if _rel.startswith("hairstyle_refs/manual/") \
            or _rel.endswith(".facemask.json"):
        return None
    static_root = os.path.join(os.path.abspath(backend_dir), "static")
    try:
        return safe_join(static_root, path[len("/static/"):])
    except SafeDownloadError:
        return None


def safe_basename(url_or_path, fallback=""):
    """从 URL/路径取安全文件名（去 query、解码、只留 basename）。"""
    raw = str(url_or_path or "")
    path = urlparse(raw).path if "://" in raw else raw.split("?")[0].split("#")[0]
    name = os.path.basename(unquote(path).rstrip("/"))
    if name in ("", ".", ".."):
        return fallback
    return name


def safe_remove_within(path, base_dir):
    """只删 base_dir 内的普通文件；穿越/不存在返回 False。"""
    if not path or not is_within(path, base_dir):
        return False
    target = os.path.realpath(path)
    if os.path.isfile(target):
        os.remove(target)
        return True
    return False

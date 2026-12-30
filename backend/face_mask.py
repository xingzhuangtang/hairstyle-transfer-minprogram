#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FACE_MASK_V1 脸部自动打码。

hairstyle_refs/manual 内置图与客户上传参考图入池前自动人脸检测打码：
- OpenCV Haar 正脸+侧脸检测（opencv-python 已在 requirements，无新依赖）；
- 打码区为内缩椭圆：横向内缩 14% 保护鬓角/两侧发丝，顶部从脸框
  30% 高度起保护刘海/发际线，底部到 94% 覆盖口鼻下巴；
- 椭圆内强像素化+高斯模糊，边缘羽化，发型轮廓不动；
- 检测不到人脸/低置信：不写图、隔离（不入池），日志 FACE_MASK_V1
  quarantine，等 tang 换图（文件内容变化后自动重试）；
- manual 图原地打码（原子替换，不留未打码原图），sidecar
  <图>.facemask.json 记内容哈希，同一内容不重复处理；
- 不做任何水印处理。
"""
import hashlib
import json
import os
import threading

# FACE_MASK_WATCH_V1 监听线程与生成兜底可能同时处理同一文件，串行化
_ENSURE_LOCK = threading.Lock()

MARKER = "FACE_MASK_V1"
SIDECAR_SUFFIX = ".facemask.json"
# Haar detectMultiScale3 权重阈值：低于此视为低置信隔离
MIN_WEIGHT = float(os.getenv("FACE_MASK_MIN_WEIGHT", "1.0"))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _detect_faces(gray):
    """返回 [(x,y,w,h,weight)]，正脸+侧脸（含镜像）合并去重。"""
    import cv2
    h_img, w_img = gray.shape[:2]
    min_side = max(40, int(min(w_img, h_img) * 0.08))
    cascades = []
    for name in ("haarcascade_frontalface_alt2.xml",
                 "haarcascade_profileface.xml"):
        path = os.path.join(cv2.data.haarcascades, name)
        if os.path.exists(path):
            cascades.append(cv2.CascadeClassifier(path))
    if not cascades:
        raise RuntimeError("人脸检测模型缺失")
    found = []
    for idx, cascade in enumerate(cascades):
        variants = [(gray, False)]
        if idx == 1:  # 侧脸级联只认一个朝向，镜像补另一侧
            variants.append((cv2.flip(gray, 1), True))
        for img, flipped in variants:
            rects, _reject, weights = cascade.detectMultiScale3(
                img, scaleFactor=1.1, minNeighbors=5,
                minSize=(min_side, min_side), outputRejectLevels=True)
            for (x, y, w, h), weight in zip(rects, weights):
                if flipped:
                    x = w_img - x - w
                found.append((int(x), int(y), int(w), int(h), float(weight)))
    # IoU 去重，保留权重高者
    found.sort(key=lambda r: -r[4])
    kept = []
    for rect in found:
        x, y, w, h, _wt = rect
        dup = False
        for kx, ky, kw, kh, _kwt in kept:
            ix = max(0, min(x + w, kx + kw) - max(x, kx))
            iy = max(0, min(y + h, ky + kh) - max(y, ky))
            inter = ix * iy
            union = w * h + kw * kh - inter
            if union and inter / union > 0.4:
                dup = True
                break
        if not dup:
            kept.append(rect)
    return kept


def mask_box(x, y, w, h, img_w, img_h):
    """打码椭圆外接框：内缩保护刘海/鬓角/发际线。"""
    x0 = int(x + w * 0.14)
    x1 = int(x + w * 0.86)
    y0 = int(y + h * 0.30)
    y1 = int(y + h * 0.94)
    return (max(0, x0), max(0, y0), min(img_w, x1), min(img_h, y1))


def mask_image_file(src_path, dst_path=None):
    """检测并打码。成功写 dst（默认原地原子替换）返回 dict；
    无脸/低置信不写任何文件，status=no_face/low_confidence。"""
    import cv2
    import numpy as np
    img = cv2.imread(src_path, cv2.IMREAD_COLOR)
    if img is None:
        return {"status": "unreadable", "faces": 0}
    img_h, img_w = img.shape[:2]
    if img_w < 64 or img_h < 64:
        return {"status": "too_small", "faces": 0}
    gray = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    faces = _detect_faces(gray)
    strong = [f for f in faces if f[4] >= MIN_WEIGHT]
    if not faces:
        return {"status": "no_face", "faces": 0}
    if not strong:
        return {"status": "low_confidence", "faces": len(faces),
                "max_weight": max(f[4] for f in faces)}
    out = img.copy()
    for x, y, w, h, _wt in strong:
        x0, y0, x1, y1 = mask_box(x, y, w, h, img_w, img_h)
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        roi = out[y0:y1, x0:x1]
        small = cv2.resize(roi, (max(4, roi.shape[1] // 16),
                                 max(4, roi.shape[0] // 16)),
                           interpolation=cv2.INTER_LINEAR)
        pixel = cv2.resize(small, (roi.shape[1], roi.shape[0]),
                           interpolation=cv2.INTER_NEAREST)
        pixel = cv2.GaussianBlur(pixel, (0, 0), 6)
        mask = np.zeros((y1 - y0, x1 - x0), dtype=np.float32)
        cv2.ellipse(mask, ((x1 - x0) // 2, (y1 - y0) // 2),
                    ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 1.0, -1)
        mask = cv2.GaussianBlur(mask, (0, 0), 3)[..., None]
        out[y0:y1, x0:x1] = (pixel * mask + roi * (1 - mask)).astype("uint8")
    dst = dst_path or src_path
    ext = os.path.splitext(dst)[1].lower() or ".jpg"
    ok, buf = cv2.imencode(ext, out,
                           [cv2.IMWRITE_JPEG_QUALITY, 92] if ext in
                           (".jpg", ".jpeg") else [])
    if not ok:
        return {"status": "encode_failed", "faces": len(strong)}
    tmp = dst + f".tmp{os.getpid()}"
    with open(tmp, "wb") as f:
        f.write(buf.tobytes())
    os.replace(tmp, dst)
    return {"status": "masked", "faces": len(strong)}


def ensure_masked(path):
    """FACE_MASK_WATCH_V1 线程安全入口（监听/生成兜底共用）。"""
    with _ENSURE_LOCK:
        return _ensure_masked_locked(path)


def _ensure_masked_locked(path):
    """manual 图入池前确保已打码。True=可入池，False=隔离不入池。
    同一内容只处理一次（sidecar 哈希）；换图后自动重试。"""
    sidecar = path + SIDECAR_SUFFIX
    try:
        digest = _sha256(path)
    except OSError:
        return False
    try:
        with open(sidecar, encoding="utf-8") as f:
            rec = json.load(f)
        if rec.get("sha256") == digest:
            return rec.get("status") == "masked"
    except (OSError, ValueError):
        pass
    try:
        result = mask_image_file(path)
    except Exception as e:  # cv2 缺失等：隔离，不放行未打码图
        result = {"status": "error", "faces": 0, "error": str(e)}
    status = result["status"]
    try:
        with open(sidecar, "w", encoding="utf-8") as f:
            json.dump({"sha256": _sha256(path), "status": status,
                       "faces": result.get("faces", 0)}, f,
                      ensure_ascii=False)
    except OSError:
        pass
    if status == "masked":
        print(f"{MARKER} masked file={os.path.basename(path)} "
              f"faces={result.get('faces', 0)}", flush=True)
        return True
    print(f"{MARKER} quarantine file={os.path.basename(path)} "
          f"reason={status}（不入池，换图后自动重试）", flush=True)
    return False


def batch_mask_manual(manual_dir, exts=(".jpg", ".jpeg", ".png", ".webp")):
    """存量 manual 图批处理，返回计数 dict。"""
    counts = {"total": 0, "masked": 0, "quarantine": 0}
    for root, _dirs, files in os.walk(manual_dir):
        for fn in sorted(files):
            if not fn.lower().endswith(exts):
                continue
            path = os.path.join(root, fn)
            if os.path.getsize(path) <= 10240:
                continue
            counts["total"] += 1
            if ensure_masked(path):
                counts["masked"] += 1
            else:
                counts["quarantine"] += 1
    print(f"{MARKER} batch total={counts['total']} "
          f"masked={counts['masked']} quarantine={counts['quarantine']}",
          flush=True)
    return counts

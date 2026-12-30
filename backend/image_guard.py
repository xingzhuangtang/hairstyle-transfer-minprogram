#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RESULT_GUARD_V1 生成结果对比防无效扣费 —— 统一校验模块

所有生成类功能在「结果落盘后、扣费/写历史前」调用本模块：
校验失败 => 调用方不扣费、不写历史、删落盘文件、返回可重试错误。

口径（保守硬拦、零误判档）：
- 硬拦只用确定无效的证据：文件缺失/过小、解码失败、尺寸过小、
  空白/纯黑/近纯色、透明图 alpha 覆盖率近零、与输入文件 SHA256 相同、
  与输入同尺寸且像素差异极小（近乎原图回吐）；视频另查 ftyp 魔数、
  cv2 可解码、时长合理、抽帧全空白/纯黑、抽帧间无变化。
- 相似度指标（dHash 汉明距离、缩放后 MAE）只打日志不硬拦：
  无样本校准前不拿相似度误杀正常结果，后续凭日志再定阈值。
- 每条校验打一行日志：RESULT_GUARD_V1 service_type=... ok=... metrics=...

旧接口 is_blank_image / check_image_file / validate_result_image 保留兼容。
"""

import hashlib
import logging
import os

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)

# ---- 硬拦阈值（保守档，勿随意调严）----
MIN_IMAGE_BYTES = 512          # 小于此基本不可能是正常生成结果
MIN_IMAGE_DIM = 32             # 宽/高任一小于此视为异常小图
MIN_VIDEO_BYTES = 8192
BLANK_MEAN = 240.0             # 空白：高亮 + 低方差 + 非白像素极少（三者同时）
BLANK_STD = 15.0
BLANK_NON_WHITE_RATIO = 0.02
SOLID_STD = 3.0                # 近纯色（任何颜色）
BLACK_MEAN = 8.0               # 近纯黑板
ALPHA_COVERAGE_MIN = 0.001     # 透明图 alpha>16 覆盖率低于 0.1% 视为全透明
SAME_SIZE_MAE_MAX = 0.5        # 同尺寸与输入 MAE 小于此且变化像素极少 => 原图回吐
SAME_SIZE_CHANGED_RATIO_MAX = 0.001
VIDEO_MIN_DURATION = 0.5       # 秒
VIDEO_MAX_DURATION = 180.0     # 秒
VIDEO_FRAME_MAE_MIN = 0.3      # 抽帧间最大 MAE 小于此视为静止画面


def _log(service_type, ok, reason, metrics):
    line = (f"RESULT_GUARD_V1 service_type={service_type} ok={ok} "
            f"reason={reason} metrics={metrics}")
    print(line, flush=True)
    if ok:
        logger.info(line)
    else:
        logger.warning(line)


def remove_file_quietly(path):
    """校验失败时删落盘结果文件（不抛错）。"""
    if path:
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_rgba(path):
    """PIL 解码为 RGBA numpy 数组；失败抛异常。"""
    with Image.open(path) as img:
        img.load()
        return np.asarray(img.convert("RGBA"))


def _gray_and_alpha(rgba):
    """RGBA -> (合成到白底的灰度图, alpha 覆盖率或 None)。"""
    alpha = rgba[:, :, 3].astype(np.float32) / 255.0
    has_alpha = bool(np.any(rgba[:, :, 3] < 250))
    coverage = float(np.mean(rgba[:, :, 3] > 16)) if has_alpha else None
    rgb = rgba[:, :, :3].astype(np.float32)
    composited = rgb * alpha[:, :, None] + 255.0 * (1.0 - alpha[:, :, None])
    gray = (0.299 * composited[:, :, 0] + 0.587 * composited[:, :, 1]
            + 0.114 * composited[:, :, 2])
    return gray, coverage


def _blank_reason(gray):
    """空白/纯黑/近纯色判定，返回 (reason或None, stats)。"""
    mean = float(np.mean(gray))
    std = float(np.std(gray))
    non_white = float(np.mean(gray < 240))
    stats = {
        "mean": round(mean, 2),
        "std": round(std, 2),
        "non_white_ratio": round(non_white, 6),
    }
    if std < SOLID_STD:
        return f"near_solid(std={std:.2f})", stats
    if mean > BLANK_MEAN and std < BLANK_STD and non_white < BLANK_NON_WHITE_RATIO:
        return f"blank(mean={mean:.1f},std={std:.1f},non_white={non_white:.4f})", stats
    if mean < BLACK_MEAN and std < BLANK_STD:
        return f"near_black(mean={mean:.1f},std={std:.1f})", stats
    return None, stats


def _dhash(gray):
    small = np.asarray(
        Image.fromarray(gray.astype(np.uint8)).resize((9, 8), Image.BILINEAR),
        dtype=np.int16,
    )
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return value


def _similarity_metrics(result_gray, input_gray):
    """dHash/MAE 只记录不硬拦。"""
    metrics = {}
    try:
        dh = bin(_dhash(result_gray) ^ _dhash(input_gray)).count("1")
        metrics["dhash_hamming"] = dh
        r = np.asarray(Image.fromarray(result_gray.astype(np.uint8)).resize((64, 64), Image.BILINEAR), dtype=np.float32)
        i = np.asarray(Image.fromarray(input_gray.astype(np.uint8)).resize((64, 64), Image.BILINEAR), dtype=np.float32)
        metrics["mae_64"] = round(float(np.mean(np.abs(r - i))), 3)
    except Exception as e:  # 指标计算失败不影响校验结论
        metrics["similarity_error"] = type(e).__name__
    return metrics


def validate_image_result(path, service_type="unknown", input_path=None,
                          require_alpha=False, compare_input=False):
    """
    校验生成图片结果。返回 (ok: bool, reason: str, metrics: dict)。
    require_alpha=True 用于发型提取透明图：无 alpha 通道不硬拦（上游可能回白底图），
    但有 alpha 且覆盖率近零硬拦。compare_input=True 时与输入比 SHA256/同尺寸像素差。
    """
    metrics = {}
    try:
        if not path or not os.path.exists(path):
            _log(service_type, False, "file_missing", metrics)
            return False, "file_missing", metrics
        size = os.path.getsize(path)
        metrics["bytes"] = size
        if size < MIN_IMAGE_BYTES:
            _log(service_type, False, f"file_too_small({size})", metrics)
            return False, "file_too_small", metrics
        try:
            rgba = _load_rgba(path)
        except Exception as e:
            metrics["decode_error"] = f"{type(e).__name__}: {e}"
            _log(service_type, False, "decode_failed", metrics)
            return False, "decode_failed", metrics
        h, w = rgba.shape[:2]
        metrics["width"], metrics["height"] = int(w), int(h)
        if w < MIN_IMAGE_DIM or h < MIN_IMAGE_DIM:
            _log(service_type, False, f"image_too_small({w}x{h})", metrics)
            return False, "image_too_small", metrics

        gray, coverage = _gray_and_alpha(rgba)
        if coverage is not None:
            metrics["alpha_coverage"] = round(coverage, 6)
            if coverage < ALPHA_COVERAGE_MIN:
                _log(service_type, False, f"alpha_coverage_too_low({coverage:.6f})", metrics)
                return False, "alpha_coverage_too_low", metrics
        elif require_alpha:
            metrics["alpha"] = "none"

        blank, stats = _blank_reason(gray)
        metrics.update(stats)
        if blank:
            _log(service_type, False, blank, metrics)
            return False, blank, metrics

        if compare_input and input_path and os.path.exists(input_path):
            try:
                if _sha256(path) == _sha256(input_path):
                    _log(service_type, False, "identical_to_input_sha256", metrics)
                    return False, "identical_to_input", metrics
                input_rgba = _load_rgba(input_path)
                input_gray, _ = _gray_and_alpha(input_rgba)
                metrics.update(_similarity_metrics(gray, input_gray))
                if input_rgba.shape[:2] == rgba.shape[:2]:
                    diff = np.abs(gray - input_gray)
                    mae = float(np.mean(diff))
                    changed = float(np.mean(diff > 10))
                    metrics["same_size_mae"] = round(mae, 4)
                    metrics["same_size_changed_ratio"] = round(changed, 6)
                    if mae < SAME_SIZE_MAE_MAX and changed < SAME_SIZE_CHANGED_RATIO_MAX:
                        _log(service_type, False, "near_identical_to_input", metrics)
                        return False, "near_identical_to_input", metrics
            except Exception as e:
                # 输入图读不了只记日志，不因此误拦结果
                metrics["compare_error"] = type(e).__name__

        _log(service_type, True, "ok", metrics)
        return True, "ok", metrics
    except Exception as e:
        # 守卫自身异常：不误杀正常生成（fail-open），但必须留痕
        metrics["guard_error"] = f"{type(e).__name__}: {e}"
        _log(service_type, True, "guard_error_fail_open", metrics)
        return True, "guard_error_fail_open", metrics


def validate_video_result(path, service_type="unknown"):
    """
    校验生成视频结果。返回 (ok, reason, metrics)。
    能查：大小、ftyp 魔数、cv2 可解码、时长、抽帧非全空白/纯黑、帧间有变化。
    不能查：内容是否与客户本人/目标发型一致（需语义模型，不在本守卫范围）。
    """
    metrics = {}
    try:
        if not path or not os.path.exists(path):
            _log(service_type, False, "file_missing", metrics)
            return False, "file_missing", metrics
        size = os.path.getsize(path)
        metrics["bytes"] = size
        if size < MIN_VIDEO_BYTES:
            _log(service_type, False, f"file_too_small({size})", metrics)
            return False, "file_too_small", metrics
        with open(path, "rb") as f:
            header = f.read(16)
        metrics["ftyp"] = header[4:8].decode("ascii", "replace") if len(header) >= 8 else ""
        if len(header) < 8 or header[4:8] != b"ftyp":
            _log(service_type, False, "bad_container_no_ftyp", metrics)
            return False, "bad_container_no_ftyp", metrics

        try:
            import cv2
        except Exception as e:
            metrics["cv2_error"] = type(e).__name__
            _log(service_type, False, "cv2_unavailable_cannot_verify", metrics)
            return False, "cv2_unavailable", metrics

        cap = cv2.VideoCapture(path)
        try:
            if not cap.isOpened():
                _log(service_type, False, "video_decode_failed", metrics)
                return False, "video_decode_failed", metrics
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            metrics["fps"] = round(fps, 2)
            metrics["frame_count"] = frame_count
            if fps <= 0 or frame_count < 2:
                _log(service_type, False, "video_no_frames", metrics)
                return False, "video_no_frames", metrics
            duration = frame_count / fps
            metrics["duration_s"] = round(duration, 2)
            if duration < VIDEO_MIN_DURATION or duration > VIDEO_MAX_DURATION:
                _log(service_type, False, f"duration_unreasonable({duration:.2f}s)", metrics)
                return False, "duration_unreasonable", metrics

            grays = []
            frame_stats = []
            for ratio in (0.1, 0.5, 0.9):
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(frame_count * ratio)))
                ok_read, frame = cap.read()
                if not ok_read or frame is None:
                    continue
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
                small = cv2.resize(gray, (64, 64))
                grays.append(small)
                blank, stats = _blank_reason(gray)
                frame_stats.append({"ratio": ratio, "blank": blank, **stats})
            metrics["sampled_frames"] = len(grays)
            metrics["frame_stats"] = frame_stats
            if not grays:
                _log(service_type, False, "video_frames_unreadable", metrics)
                return False, "video_frames_unreadable", metrics
            if all(s["blank"] for s in frame_stats):
                _log(service_type, False, "video_frames_all_blank", metrics)
                return False, "video_frames_all_blank", metrics
            if len(grays) >= 2:
                max_mae = 0.0
                for a in range(len(grays)):
                    for b in range(a + 1, len(grays)):
                        max_mae = max(max_mae, float(np.mean(np.abs(grays[a] - grays[b]))))
                metrics["frame_max_mae_64"] = round(max_mae, 3)
                if max_mae < VIDEO_FRAME_MAE_MIN:
                    _log(service_type, False, "video_static_no_change", metrics)
                    return False, "video_static_no_change", metrics
        finally:
            cap.release()

        _log(service_type, True, "ok", metrics)
        return True, "ok", metrics
    except Exception as e:
        metrics["guard_error"] = f"{type(e).__name__}: {e}"
        _log(service_type, True, "guard_error_fail_open", metrics)
        return True, "guard_error_fail_open", metrics


# ==================== 旧接口兼容（原空白检测） ====================

def is_blank_image(image, brightness_threshold=240, std_threshold=15,
                   non_white_ratio_threshold=0.02):
    """兼容旧签名：image 为 numpy 数组。返回 (is_blank, reason, stats)。"""
    if image is None or getattr(image, "size", 0) == 0:
        return True, "图像为空", {"error": "empty"}
    if len(image.shape) == 3 and image.shape[2] == 4:
        gray, coverage = _gray_and_alpha(image)
        if coverage is not None and coverage < ALPHA_COVERAGE_MIN:
            return True, f"alpha覆盖率过低({coverage:.6f})", {"alpha_coverage": coverage}
    elif len(image.shape) == 3 and image.shape[2] >= 3:
        # OpenCV BGR 顺序
        gray = (0.299 * image[:, :, 2] + 0.587 * image[:, :, 1]
                + 0.114 * image[:, :, 0]).astype(np.float32)
    elif len(image.shape) == 3:
        gray = image[:, :, 0].astype(np.float32)
    else:
        gray = image.astype(np.float32)
    reason, stats = _blank_reason(gray)
    return (reason is not None), (reason or "图像内容正常"), stats


def check_image_file(file_path, brightness_threshold=240, std_threshold=15,
                     non_white_ratio_threshold=0.02):
    """兼容旧签名。返回 (is_blank, reason, stats)。"""
    ok, reason, metrics = validate_image_result(file_path, service_type="legacy_check")
    return (not ok), reason, metrics


def validate_result_image(image_or_path, operation_name="unknown",
                          auto_retry_func=None, max_retries=2):
    """兼容旧签名。返回 (is_valid, image, reason, stats)。"""
    current = image_or_path
    last_reason, last_stats = "", {}
    for attempt in range(max_retries + 1):
        if isinstance(current, str):
            is_blank, reason, stats = check_image_file(current)
        else:
            is_blank, reason, stats = is_blank_image(current)
        if not is_blank:
            return True, current, "正常", stats
        last_reason, last_stats = reason, stats
        logger.warning(f"[{operation_name}] 空白图像 (尝试 {attempt + 1}/{max_retries + 1}): {reason}")
        if attempt < max_retries and auto_retry_func is not None:
            try:
                current = auto_retry_func()
                if current is None:
                    break
            except Exception as e:
                logger.error(f"[{operation_name}] 重试失败: {e}")
                break
        else:
            break
    return False, None, last_reason, last_stats

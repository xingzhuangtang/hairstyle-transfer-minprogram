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
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20MB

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
        import requests as req
        import io
        
        # 下载图片
        if image_url.startswith("http://") or image_url.startswith("https://"):
            resp = req.get(image_url, timeout=10)
            img = Image.open(io.BytesIO(resp.content))
        else:
            img = Image.open(image_url)
        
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
        # 下载图片
        print(f"   📥 下载参考图: {image_url}")
        if image_url.startswith("http"):
            response = requests.get(image_url, timeout=30)
            if response.status_code != 200:
                print(f"   ⚠️ 下载失败: {response.status_code}")
                return None
            img_array = np.frombuffer(response.content, np.uint8)
            img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        else:
            # 本地路径
            img = cv2.imread(image_url)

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
    """保存上传的文件并预处理"""
    if not file or not allowed_file(file.filename):
        raise ValueError("不支持的文件格式")

    # 生成唯一文件名
    ext = file.filename.rsplit(".", 1)[1].lower()
    filename = f"{prefix}_{uuid.uuid4().hex[:8]}.{ext}"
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
            # URL方式
            if hairstyle_image.startswith("http://") or hairstyle_image.startswith("https://"):
                # 已经是完整的HTTP URL，直接使用
                hairstyle_url = hairstyle_image
                hairstyle_path = hairstyle_image  # 用于后续获取文件名
                print(f"   发型图(OSS URL): {hairstyle_url}")
            else:
                # 本地相对路径，需要拼接
                hairstyle_filename = hairstyle_image.split("/")[-1]
                hairstyle_path = os.path.join(app.config["UPLOAD_FOLDER"], hairstyle_filename)
                print(f"   发型图(本地路径): {hairstyle_path}")
                # 上传到OSS获取URL
                print(f"\n☁️  上传到OSS...")
                try:
                    hairstyle_url = upload_to_oss(hairstyle_path)
                except Exception as e:
                    return jsonify({"error": "OSS上传失败", "message": str(e)}), 500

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

        response_data = {
            "success": True,
            "result_url": result_url,
            "original_url": original_url,
            "cost": cost,
            "task_id": task_id,
            "message": "发型提取成功",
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
    try:
        logger.info("\n📥 收到发型迁移请求")
        logger.info(f"   Form data keys: {list(request.form.keys())}")
        logger.info(f"   Files keys: {list(request.files.keys())}")
        logger.info(f"   Request headers: {dict(request.headers)}")

        print(f"\n📥 收到发型迁移请求")
        print(f"   Form data keys: {list(request.form.keys())}")
        print(f"   Files keys: {list(request.files.keys())}")
        print(f"   Request headers: {dict(request.headers)}")

        # 先尝试从JSON获取数据（因为小程序发送的是JSON）
        json_data = request.get_json(silent=True)
        logger.info(f"   JSON parsed: {json_data is not None}")
        if json_data:
            print(f"   从JSON获取数据")
            print(f"   JSON数据: {json_data}")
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
            # URL方式：已上传过，提取文件名
            if customer_image.startswith("http://") or customer_image.startswith(
                "https://"
            ):
                # 完整URL：提取文件名
                customer_filename = customer_image.split("/")[-1]
            else:
                # 相对路径
                customer_filename = customer_image.split("/")[-1]
            customer_path = os.path.join(app.config["UPLOAD_FOLDER"], customer_filename)
            print(f"   客户图(URL): {customer_path}")

        # 如果客户图本地文件不存在且是OSS URL，先从OSS下载到本地
        if customer_image and (customer_image.startswith("http://") or customer_image.startswith("https://")):
            if not os.path.exists(customer_path):
                try:
                    import requests as req
                    print(f"   ️  从OSS下载客户图到本地...")
                    resp = req.get(customer_image, timeout=30)
                    if resp.status_code == 200:
                        os.makedirs(os.path.dirname(customer_path), exist_ok=True)
                        with open(customer_path, 'wb') as f:
                            f.write(resp.content)
                        print(f"   ✅ 下载成功: {len(resp.content)} bytes")
                    else:
                        print(f"   ❌ 下载失败: status={resp.status_code}")
                except Exception as e:
                    print(f"    下载异常: {e}")

        # 从URL获取原始发型图本地路径
        # original_hair_url格式可能是完整URL或相对路径
        if original_hair_url.startswith("http://") or original_hair_url.startswith(
            "https://"
        ):
            original_filename = original_hair_url.split("/")[-1]
        else:
            original_filename = original_hair_url.split("/")[-1]
        hairstyle_path = os.path.join(app.config["UPLOAD_FOLDER"], original_filename)

        # 如果本地文件不存在且是OSS URL，先从OSS下载到本地
        if not os.path.exists(hairstyle_path) and (original_hair_url.startswith("http://") or original_hair_url.startswith("https://")):
            try:
                import requests as req
                print(f"   ⬇️  从OSS下载发型图到本地...")
                resp = req.get(original_hair_url, timeout=30)
                if resp.status_code == 200:
                    os.makedirs(os.path.dirname(hairstyle_path), exist_ok=True)
                    with open(hairstyle_path, 'wb') as f:
                        f.write(resp.content)
                    print(f"   ✅ 下载成功: {len(resp.content)} bytes")
                else:
                    print(f"   ❌ 下载失败: status={resp.status_code}")
            except Exception as e:
                print(f"    下载异常: {e}")

        if not os.path.exists(hairstyle_path):
            return jsonify({"error": "原始发型图不存在,请重新上传"}), 400

        print(f"   发型图(原始): {hairstyle_path}")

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

        # 构建返回信息
        response_data = {
            "success": True,
            "result_url": result_url,
            "cost": cost,
            "task_id": task_id,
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
        if len(description) > 100:
            return jsonify({"error": "发型描述不能超过超过100个字符"}), 400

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

        # 确保图片在OSS上
        if customer_image.startswith("http://") or customer_image.startswith("https://"):
            image_url = customer_image
            # 尝试下载到本地以供base64编码
            local_file_path = None
            filename = customer_image.split("/")[-1]
            local_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            if not os.path.exists(local_path):
                try:
                    import requests as req
                    resp = req.get(customer_image, timeout=30)
                    if resp.status_code == 200:
                        os.makedirs(os.path.dirname(local_path), exist_ok=True)
                        with open(local_path, "wb") as f:
                            f.write(resp.content)
                        local_file_path = local_path
                except Exception as e:
                    print(f"   ⚠️ 下载图片到本地失败: {e}")
            else:
                local_file_path = local_path
        else:
            local_file_path = os.path.join(app.config["UPLOAD_FOLDER"], customer_image.split("/")[-1])
            image_url = upload_to_oss(local_file_path)

        # 调用AI发型生成器（人脸融合方案）
        print(f"\n🔧 调试信息:")
        print(f"   reference_image 变量值：'{reference_image}'")
        print(f"   reference_image 长度：{len(reference_image) if reference_image else 0}")
        
        generator = AIHairstyleGenerator()
        result_url_remote, info = generator.generate(
            customer_image_url=image_url,
            description=description,
            local_customer_path=local_file_path,
            reference_image_url=reference_image if reference_image else None,
        )

        if not result_url_remote:
            error_msg = info.get("error", "生成失败")
            return jsonify({"error": error_msg}), 500

        # 下载结果到本地
        import requests as req
        result_filename = f"ai_hairstyle_{uuid.uuid4().hex[:8]}.png"
        result_local_path = os.path.join(app.config["RESULT_FOLDER"], result_filename)
        os.makedirs(app.config["RESULT_FOLDER"], exist_ok=True)

        resp = req.get(result_url_remote, timeout=60)
        if resp.status_code == 200:
            with open(result_local_path, "wb") as f:
                f.write(resp.content)
        else:
            return jsonify({"error": "下载生成结果失败"}), 500

        result_url = get_full_url(f"/static/results/{result_filename}")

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

        response_data = {
            "success": True,
            "result_url": result_url,
            "cost": cost,
            "task_id": task_id,
            "expanded_prompt": info.get("expanded_prompt", ""),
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
    template = (json_data.get("template") or "ceo").strip()
    style = (json_data.get("style") or "").strip() or None
    if style not in SKETCH_DRAMA_TEMPLATES:
        style = None  # 非法 style 忽略，走原场景模板
    if not image_url:
        return jsonify({"error": "请先生成新发型"}), 400
    if template not in DRAMA_TEMPLATES:
        return jsonify({"error": "请选择短剧场景"}), 400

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

    import requests as req
    filename = image_url.split("/")[-1].split("?")[0]
    local_path = os.path.join(app.config["RESULT_FOLDER"], filename)
    if not os.path.exists(local_path):
        resp = req.get(image_url, timeout=30)
        if resp.status_code != 200:
            return jsonify({"error": "结果图读取失败，请重新生成发型后再试"}), 400
        os.makedirs(app.config["RESULT_FOLDER"], exist_ok=True)
        with open(local_path, "wb") as f:
            f.write(resp.content)

    task_id = str(uuid.uuid4())

    from cache_service import get_cache_service
    cache = get_cache_service()
    cache.set(f"drama_task:{task_id}", {
        "status": "pending",
        "progress": 0,
        "message": "任务已提交，等待处理",
        "template": template,
        "style": style,
        "user_id": user.id,
        "image_url": image_url,
        "local_path": local_path,
        "created_at": time.time()
    }, expire_seconds=3600)

    def run_drama_generation():
        with app.app_context():
            try:
                cache.set(f"drama_task:{task_id}", {
                    "status": "processing",
                    "progress": 10,
                    "message": "正在上传素材到 RunningHub...",
                    "template": template,
                    "user_id": user.id,
                    "image_url": image_url,
                    "local_path": local_path,
                    "created_at": time.time()
                }, expire_seconds=3600)

                video_url_remote = generate_drama(local_path, template, style=style)

                cache.set(f"drama_task:{task_id}", {
                    "status": "processing",
                    "progress": 80,
                    "message": "正在下载视频...",
                    "template": template,
                    "user_id": user.id,
                    "image_url": image_url,
                    "created_at": time.time()
                }, expire_seconds=3600)

                video_filename = f"drama_{uuid.uuid4().hex}.mp4"  # CHARGE_ATOMIC_V1: 完整uuid不可猜，前端只用后端返回URL
                video_local_path = os.path.join(app.config["RESULT_FOLDER"], video_filename)
                resp = req.get(video_url_remote, timeout=120)
                if resp.status_code != 200:
                    raise Exception("短剧视频下载失败")
                with open(video_local_path, "wb") as f:
                    f.write(resp.content)
                
                # 使用原始 RunningHub URL（本地文件可能未部署到生产服务器）
                video_url = video_url_remote

                # 先扣费（DRAMA_CHARGE_V1：consume_hairs 内按 id 重查用户，余额真落库）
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
                cache.set(f"drama_task:{task_id}", {
                    "status": "failed",
                    "progress": 0,
                    "message": f"生成失败: {str(e)}",
                    "template": template,
                    "user_id": user.id,
                    "image_url": image_url,
                    "created_at": time.time()
                }, expire_seconds=3600)

    thread = threading.Thread(target=run_drama_generation, daemon=True)
    thread.start()

    return jsonify({
        "success": True,
        "task_id": task_id,
        "message": "任务已提交，请轮询查询状态"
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
        logger.info("\n🎨 收到素描添加请求")
        logger.info(f"   Form data keys: {list(request.form.keys())}")
        logger.info(f"   Request headers: {dict(request.headers)}")

        print(f"\n🎨 收到素描添加请求")
        print(f"   Form data keys: {list(request.form.keys())}")
        print(f"   Request headers: {dict(request.headers)}")

        # 获取请求数据
        json_data = request.get_json(silent=True)
        if json_data:
            print(f"   从JSON获取数据")
            logger.info(f"   JSON data: {json_data}")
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

        # 处理 result_url：如果是完整URL，提取相对路径
        if result_url.startswith("http://") or result_url.startswith("https://"):
            # 从完整URL中提取相对路径
            # 格式: http://localhost:5003/static/results/xxx.png
            result_url = "/" + "/".join(result_url.split("/")[3:])
            print(f"   转换后的result_url: {result_url}")

        # 检查素描功能是否可用
        if not SKETCH_AVAILABLE:
            return jsonify(
                {
                    "error": "素描功能不可用",
                    "message": "请检查sketch_converter模块是否正确安装",
                }
            ), 503

        # 下载已生成的发型迁移结果
        print(f"\n📥 下载发型迁移结果...")
        logger.info(f"   Downloading from: http://localhost:5003{result_url}")
        import requests

        response = requests.get(f"http://localhost:5003{result_url}")
        logger.info(f"   Response status: {response.status_code}")
        if response.status_code != 200:
            return jsonify({"error": "无法下载发型迁移结果"}), 400

        # 保存为临时文件
        temp_dir = app.config["UPLOAD_FOLDER"]
        os.makedirs(temp_dir, exist_ok=True)

        temp_filename = f"temp_sketch_input_{uuid.uuid4().hex[:8]}.png"
        temp_filepath = os.path.join(temp_dir, temp_filename)

        with open(temp_filepath, "wb") as f:
            f.write(response.content)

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

            # 下载素描结果
            print(f"📥 下载素描结果...")
            import requests

            response = requests.get(sketch_url, timeout=30)
            if response.status_code != 200:
                raise Exception(f"下载素描结果失败: HTTP {response.status_code}")

            # 保存到本地
            results_dir = app.config["RESULT_FOLDER"]
            os.makedirs(results_dir, exist_ok=True)

            sketch_filename = f"sketch_{uuid.uuid4().hex[:8]}.png"
            sketch_path = os.path.join(results_dir, sketch_filename)

            with open(sketch_path, "wb") as f:
                f.write(response.content)

            # 验证文件
            if not os.path.exists(sketch_path):
                raise Exception(f"素描文件保存失败: {sketch_path}")

            file_size = os.path.getsize(sketch_path)
            if file_size == 0:
                raise Exception(f"素描文件为空: {sketch_path}")

            # 空白图像检测 - 防止百炼 API 返回白板结果
            sketch_img = cv2.imread(sketch_path, cv2.IMREAD_UNCHANGED)
            if sketch_img is not None:
                if len(sketch_img.shape) == 3:
                    sk_gray = cv2.cvtColor(sketch_img, cv2.COLOR_BGRA2GRAY) if sketch_img.shape[2] == 4 else cv2.cvtColor(sketch_img, cv2.COLOR_BGR2GRAY)
                else:
                    sk_gray = sketch_img
                sk_mean = float(np.mean(sk_gray))
                sk_std = float(np.std(sk_gray))
                sk_non_white = float(np.sum(sk_gray < 240)) / sk_gray.size
                if (sk_mean > 240 and sk_std < 15) or sk_non_white < 0.02 or sk_std < 3.0:
                    os.remove(sketch_path)
                    raise Exception(f"素描结果为空白(亮度={sk_mean:.1f}, 方差={sk_std:.1f}, 非白比={sk_non_white:.4f})")

            print(f"✅ 素描文件已保存: {sketch_path} ({file_size} bytes)")

        except Exception as e:
            print(f"   ❌ 素描生成失败: {e}")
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

        response_data = {
            "success": True,
            "sketch_url": sketch_url,
            "original_url": result_url,
            "sketch_style": sketch_style,
            "cost": cost,
            "task_id": task_id,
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
    """健康检查"""
    try:
        # 检查环境变量
        has_access_key = bool(os.getenv("ALIBABA_CLOUD_ACCESS_KEY_ID"))
        has_secret = bool(os.getenv("ALIBABA_CLOUD_ACCESS_KEY_SECRET"))

        return jsonify(
            {
                "status": "ok" if (has_access_key and has_secret) else "warning",
                "access_key_configured": has_access_key,
                "secret_configured": has_secret,
                "message": "服务正常"
                if (has_access_key and has_secret)
                else "请配置AccessKey",
            }
        )
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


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
        from models import is_developer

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
            is_developer_func=is_developer,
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

                    if not local_path or not os.path.exists(local_path):
                        logger.warning(f"任务 {task_id} 本地文件不存在，跳过恢复")
                        continue

                    pending_count += 1

                    def run_recovery(tid=task_id, lp=local_path, tpl=template, uid=user_id,
                                     sty=task_data.get("style"), img=task_data.get("image_url")):
                        # DRAMA_CHARGE_V1: 恢复任务与正常任务同路——app_context 内生成、
                        # 扣费（失败不交付）、写短剧历史，防重启白嫖
                        with app.app_context():
                            try:
                                from drama_generator import generate_drama, DRAMA_TEMPLATES, SKETCH_DRAMA_TEMPLATES
                                from models import User, DramaHistoryRecord
                                import requests as req

                                logger.info(f"🔄 恢复短剧任务 {tid}")
                                fresh_user = User.query.get(uid)
                                if fresh_user is None:
                                    raise Exception("用户不存在，恢复任务取消")
                                hair_service = HairService()
                                required_hairs = hair_service.calculate_cost(fresh_user, "drawing_video_creative")
                                if not fresh_user.has_enough_hairs(required_hairs):
                                    raise Exception(f"余额不足，恢复任务取消（需要 {required_hairs} 发丝，余额 {fresh_user.get_total_hairs()} 发丝）")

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

                                video_url_remote = generate_drama(lp, tpl, style=sty)

                                video_filename = f"drama_{uuid.uuid4().hex}_recovered.mp4"  # CHARGE_ATOMIC_V1: 完整uuid不可猜
                                video_local_path = os.path.join(app.config["RESULT_FOLDER"], video_filename)
                                resp = req.get(video_url_remote, timeout=120)
                                if resp.status_code != 200:
                                    raise Exception("短剧视频下载失败")
                                with open(video_local_path, "wb") as f:
                                    f.write(resp.content)
                                video_url = video_url_remote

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
                                cache.set(f"drama_task:{tid}", {
                                    "status": "failed",
                                    "message": f"恢复失败: {str(e)}",
                                    "template": tpl,
                                    "user_id": uid
                                }, expire_seconds=3600)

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

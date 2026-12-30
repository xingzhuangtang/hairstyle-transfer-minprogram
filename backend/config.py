#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配置文件
包含数据库、Redis、支付等配置
"""

import os
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# ACCOUNT_ISOLATION_V1: 运行环境与特权兜底。
# APP_ENV 未设置时回退 FLASK_ENV；两者都未设置则为空（未知环境）。
# 只有 APP_ENV in {"development", "local"} 才允许开发者/实验/DEBUG
# 特权生效；生产或未知环境一律强制关闭（fail-closed），只报警、
# 不拒绝启动（config 会被运维/迁移脚本导入，拒绝启动会连带打挂脚本）。
# 管理员（ADMIN_ACCOUNTS）不受此限：关特权不能锁死管理员大盘/退款审批。
APP_ENV = (os.getenv("APP_ENV") or os.getenv("FLASK_ENV") or "").strip().lower()
IS_DEVELOPMENT_ENV = APP_ENV in ("development", "local")
# 兼容别名，供 B/C 组判断“特权开关是否允许生效”
PRIVILEGE_ENV_ALLOWED = IS_DEVELOPMENT_ENV
_DEBUG_RAW = os.getenv("DEBUG", "False").lower() == "true"


APP_VERSION = "V1.26.0"


class Config:
    """基础配置"""

    APP_VERSION = APP_VERSION

    # Flask配置
    SECRET_KEY = os.getenv("SECRET_KEY", os.urandom(24).hex())
    # ACCOUNT_ISOLATION_V1: 非 development/local 环境 DEBUG 强制关
    DEBUG = _DEBUG_RAW and IS_DEVELOPMENT_ENV

    # 服务器配置
    SERVER_HOST = os.getenv("SERVER_HOST", "localhost:5003")
    SERVER_URL = os.getenv("SERVER_URL", "https://xn--gmq63iba0780e.com")

    # 文件上传配置
    UPLOAD_FOLDER = "static/uploads"
    RESULT_FOLDER = "static/results"
    HAIR_EXTRACTED_FOLDER = "static/hair_extracted"
    MAX_CONTENT_LENGTH = 20 * 1024 * 1024  # 20MB

    # 允许的文件扩展名
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "bmp"}

    # JWT配置
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", os.urandom(32).hex())
    JWT_ACCESS_TOKEN_EXPIRES = 7 * 24 * 60 * 60  # 7天（SEC_JWT_V1，原30天；过期前端静默重登）

    # 阿里云配置
    ALIBABA_CLOUD_ACCESS_KEY_ID = os.getenv("ALIBABA_CLOUD_ACCESS_KEY_ID")
    ALIBABA_CLOUD_ACCESS_KEY_SECRET = os.getenv("ALIBABA_CLOUD_ACCESS_KEY_SECRET")
    DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY")

    # OSS配置
    OSS_ENDPOINT = os.getenv("OSS_ENDPOINT", "oss-cn-shanghai.aliyuncs.com")
    OSS_INTERNAL_ENDPOINT = os.getenv("OSS_INTERNAL_ENDPOINT", "oss-cn-shanghai-internal.aliyuncs.com")
    OSS_BUCKET_NAME = os.getenv("OSS_BUCKET_NAME", "hair-transfer-bucket")

    # 微信小程序配置
    WECHAT_APP_ID = os.getenv("WECHAT_APP_ID")
    # SHARE_ATTR_V2: 小程序码打开的环境版本 release正式/trial体验/develop开发，默认正式
    WECHAT_MINIPROGRAM_ENV_VERSION = os.getenv("WECHAT_MINIPROGRAM_ENV_VERSION", "release")
    WECHAT_APP_SECRET = os.getenv("WECHAT_APP_SECRET")

    # 微信支付配置 (API v2 - 向后兼容)
    WECHAT_API_KEY = os.getenv("WECHAT_API_KEY")

    # 微信支付配置 (API v3)
    WECHAT_PAY_ENV = os.getenv("WECHAT_PAY_ENV", "production")  # sandbox 或 production
    WECHAT_MCH_ID = os.getenv("WECHAT_MCH_ID")
    WECHAT_PAY_CERT_PATH = os.getenv("WECHAT_PAY_CERT_PATH")  # 商户API证书
    WECHAT_PAY_KEY_PATH = os.getenv("WECHAT_PAY_KEY_PATH")  # 商户API私钥
    WECHAT_PAY_PLATFORM_CERT_PATH = os.getenv(
        "WECHAT_PAY_PLATFORM_CERT_PATH"
    )  # 微信支付平台证书
    WECHAT_PAY_API_V3_KEY = os.getenv("WECHAT_PAY_API_V3_KEY")  # API v3密钥(32字节)
    WECHAT_NOTIFY_URL = os.getenv("WECHAT_NOTIFY_URL")

    # 微信虚拟支付配置（全平台）
    WECHAT_VIRTUAL_PAY_MCH_ID = os.getenv("WECHAT_VIRTUAL_PAY_MCH_ID", "")  # 虚拟支付商户号
    WECHAT_VIRTUAL_PAY_NOTIFY_URL = os.getenv("WECHAT_VIRTUAL_PAY_NOTIFY_URL", "")  # 虚拟支付回调URL
    VIRTUAL_OFFER_ID = os.getenv("VIRTUAL_OFFER_ID", "")  # 虚拟支付 OfferID
    VIRTUAL_SANDBOX_APP_KEY = os.getenv("VIRTUAL_SANDBOX_APP_KEY", "")  # 沙箱 AppKey
    VIRTUAL_PRODUCTION_APP_KEY = os.getenv("VIRTUAL_PRODUCTION_APP_KEY", "")  # 现网 AppKey
    # MONEY_FIX_V2 消息推送验签（MP后台 开发管理-消息推送 的 Token/EncodingAESKey）
    WECHAT_MESSAGE_TOKEN = os.getenv("WECHAT_MESSAGE_TOKEN", "")
    WECHAT_MESSAGE_ENCODING_AES_KEY = os.getenv("WECHAT_MESSAGE_ENCODING_AES_KEY", "")
    # 虚拟商品ID映射（充值档位和会员）
    # 格式: {"10": "virtual_goods_id_10", "20": "virtual_goods_id_20", ...}
    WECHAT_VIRTUAL_GOODS_IDS = {
        "recharge_10": os.getenv("VIRTUAL_GOODS_RECHARGE_10", ""),      # 10元充值
        "recharge_20": os.getenv("VIRTUAL_GOODS_RECHARGE_20", ""),      # 20元充值
        "recharge_50": os.getenv("VIRTUAL_GOODS_RECHARGE_50", ""),      # 50元充值
        "recharge_100": os.getenv("VIRTUAL_GOODS_RECHARGE_100", ""),    # 100元充值
        "member_vip": os.getenv("VIRTUAL_GOODS_MEMBER_VIP", ""),        # VIP会员
    }

    # 支付宝配置
    ALIPAY_APP_ID = os.getenv("ALIPAY_APP_ID")
    ALIPAY_PRIVATE_KEY = os.getenv("ALIPAY_PRIVATE_KEY")
    ALIPAY_PUBLIC_KEY = os.getenv("ALIPAY_PUBLIC_KEY")
    ALIPAY_PRIVATE_KEY_FILE = os.getenv("ALIPAY_PRIVATE_KEY_FILE")
    ALIPAY_PUBLIC_KEY_FILE = os.getenv("ALIPAY_PUBLIC_KEY_FILE")
    ALIPAY_NOTIFY_URL = os.getenv("ALIPAY_NOTIFY_URL")

    # 短信配置（阿里云短信）
    SMS_ACCESS_KEY_ID = os.getenv("SMS_ACCESS_KEY_ID")
    SMS_ACCESS_KEY_SECRET = os.getenv("SMS_ACCESS_KEY_SECRET")
    SMS_SIGN_NAME = os.getenv("SMS_SIGN_NAME")
    SMS_TEMPLATE_CODE = os.getenv("SMS_TEMPLATE_CODE")

    # 企业微信配置（客服通知 + 退款审批）
    WECHAT_CORP_ID = os.getenv("WECHAT_CORP_ID")
    WECHAT_CORP_SECRET = os.getenv("WECHAT_CORP_SECRET")
    WECHAT_AGENT_ID = os.getenv("WECHAT_AGENT_ID")


class DevelopmentConfig(Config):
    """开发环境配置"""

    # 数据库配置
    MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", 3306))
    MYSQL_USER = os.getenv("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "hairstyle_transfer")

    # Redis配置
    REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
    REDIS_DB = int(os.getenv("REDIS_DB", 0))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "")


class ProductionConfig(Config):
    """生产环境配置"""

    DEBUG = False

    # 数据库配置
    MYSQL_HOST = os.getenv("MYSQL_HOST")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", 3306))
    MYSQL_USER = os.getenv("MYSQL_USER")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD")
    MYSQL_DATABASE = os.getenv("MYSQL_DATABASE")

    # Redis配置
    REDIS_HOST = os.getenv("REDIS_HOST")
    REDIS_PORT = int(os.getenv("REDIS_PORT", 6379))
    REDIS_DB = int(os.getenv("REDIS_DB", 0))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD")


# 配置映射
config = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "default": DevelopmentConfig,
}


# 获取当前配置
def get_config(env=None):
    """获取配置"""
    if env is None:
        env = os.getenv("FLASK_ENV", "development")
    return config.get(env, DevelopmentConfig)


# ============================================
# 充值规则配置
# ============================================

# 普通用户充值规则
NORMAL_RECHARGE_RULES = {
    10:  {"scissor_hairs": 1000, "comb_hairs": 0,     "bonus_ratio": 1.0},
    20:  {"scissor_hairs": 2000, "comb_hairs": 88,    "bonus_ratio": 1.044},
    50:  {"scissor_hairs": 5000, "comb_hairs": 588,   "bonus_ratio": 1.1176},
    100: {"scissor_hairs": 10000, "comb_hairs": 1688, "bonus_ratio": 1.1688},
}

# 陪跑会员充值规则 (额外赠送 comb_hairs)
VIP_RECHARGE_RULES = {
    10:  {"scissor_hairs": 1000, "comb_hairs": 8,    "bonus_ratio": 1.0},
    20:  {"scissor_hairs": 2000, "comb_hairs": 48,   "bonus_ratio": 1.044},
    50:  {"scissor_hairs": 5000, "comb_hairs": 299,  "bonus_ratio": 1.1176},
    100: {"scissor_hairs": 10000, "comb_hairs": 888, "bonus_ratio": 1.1688},
}

# 统一充值规则引用 (根据用户类型动态选择)
RECHARGE_RULES = {
    "normal": NORMAL_RECHARGE_RULES,
    "vip": VIP_RECHARGE_RULES,
}


# ============================================
# 收费规则配置
# ============================================

# 普通用户服务价格
NORMAL_SERVICE_PRICING = {
    "hair_segment": 20,         # 发型分割（别名）
    "extract_hair_only": 20,    # 仅提取发型
    "face_merge": 40,           # 脸型融合（别名）
    "migrate_hair_only": 40,    # 仅迁移发型
    "sketch": 88,               # 素描（别名）
    "sketch_only": 88,          # 单独素描
    "combined": 88,             # 综合处理 (发型迁移 + 素描)
    "face_merge_step": 40,      # 分步模式第1步：仅发型迁移（别名）
    "step1_migrate": 40,        # 分步模式第 1 步 (发型迁移)
    "sketch_step": 88,          # 分步模式第2步：基于第1步结果生成素描（别名）
    "step2_sketch": 88,         # 分步模式第 2 步 (素描)
    "drawing_video": 200,       # 手绘视频（帧合成）
    "drawing_video_creative": 800,  # AI短剧主角（DashScope）
    "ai_hairstyle": 88,             # AI一句话生成发型（RunningHub）
}

# 陪跑会员服务价格（会员专享价）
VIP_SERVICE_PRICING = {
    "hair_segment": 10,         # 发型分割（别名）
    "extract_hair_only": 10,    # 仅提取发型
    "face_merge": 20,           # 脸型融合（别名）
    "migrate_hair_only": 20,    # 仅迁移发型
    "sketch": 46,               # 素描（别名）
    "sketch_only": 46,          # 单独素描
    "combined": 46,             # 综合处理 (发型迁移 + 素描)
    "face_merge_step": 20,      # 分步模式第1步（会员专享价）（别名）
    "step1_migrate": 20,        # 分步模式第 1 步
    "sketch_step": 46,          # 分步模式第2步（会员专享价）（别名）
    "step2_sketch": 46,         # 分步模式第 2 步
    "drawing_video": 100,       # 手绘视频（帧合成）
    "drawing_video_creative": 600,  # AI短剧主角（DashScope）
    "ai_hairstyle": 46,             # AI一句话生成发型（会员专享价）
}

# 统一收费规则引用 (根据用户类型动态选择)
PRICING_RULES = {
    "normal": NORMAL_SERVICE_PRICING,
    "vip": VIP_SERVICE_PRICING,
}


# ============================================
# 会员配置
# ============================================

MEMBER_CONFIG = {
    "vip": {
        "price": 99,                    # ¥99/年
        "duration_days": 365,           # 365 天
        "purchase_bonus": {"comb_hairs": 1000},  # 购买/续费即赠
        "privileges": {
            "pricing_mode": "member_price_list",  # OLD_COPY_FIX_V1: 会员按专享价目表计价，不按折扣率算价
            "history_retention_days": 45,      # 历史记录保留
            "auto_downgrade": True             # 到期自动降级为 normal
        }
    }
}


# ============================================
# 新用户福利配置
# ============================================

NEW_USER_BONUS = {
    "comb_hairs": 264,      # 注册赠送梳子发丝（约 3 次 AI 生成）
    "trigger": "注册完成"
}


# ============================================
# 余额不足自动赠送配置
# ============================================

AUTO_GIFT_CONFIG = {
    "max_gifts_per_year": 0,       # 年度上限 0 次（取消自动赠送）
    "normal_user_bonus": 0,        # 普通用户不再自动赠送
    "vip_user_bonus": 0,           # 陪跑会员不再自动赠送
}


# ============================================
# 访客模式配置
# ============================================

GUEST_MODE_CONFIG = {
    "initial_bonus": 176,           # 游客首次赠送梳子发丝（约 2 次 AI 生成）
    "auto_renew_bonus": 0,          # 取消续赠
    "max_bonus_per_year": 1,        # 年度上限 1 次（仅首次赠送，取消续赠）
    "registration_bonus": 264,      # 注册赠送梳子发丝（约 3 次 AI 生成）
    "bonus_valid_hours": 168,       # 游客赠送有效期 7 天
}


# ============================================
# 开发者 / 实验账号配置（EXPERIMENT_V1 / DEV_GRANT_V1）
# ============================================
# 纯环境变量，默认全部关闭；已移除 debug_config.py fallback：
# 生产即使误部署 debug_config.py 也不会被读取，开关关就是关。
# 本地开发在 backend/.env（或启动环境）设置，例如：
#   APP_ENV=development
#   DEVELOPER_MODE_ENABLED=true
#   DEVELOPER_ACCOUNTS=<开发者user_id，逗号分隔>
#   EXPERIMENT_MODE_ENABLED=true
#   EXPERIMENT_USER_IDS=<实验账号user_id，逗号分隔>
#   ADMIN_ACCOUNTS=<管理员user_id，逗号分隔>  # 可选，未设回退 DEVELOPER_ACCOUNTS
# 生产：APP_ENV=production（或不设）；即使误开开发者/实验/DEBUG 也会被
# ACCOUNT_ISOLATION_V1 强制关闭并报警，管理员名单不受影响。
def _parse_id_list(raw):
    ids = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.append(int(part))
        except ValueError:
            print(f"EXPERIMENT_V1 配置警告: 忽略非数字账号ID {part!r}", flush=True)
    return ids


# ACCOUNT_ISOLATION_V1: 原始开关只代表“想开”；有效开关还必须在
# development/local 环境。现有调用方读的 DEVELOPER_MODE_ENABLED /
# EXPERIMENT_MODE_ENABLED 一律是有效值，生产误开自动失效。
DEVELOPER_MODE_ENABLED_RAW = os.getenv("DEVELOPER_MODE_ENABLED", "False").lower() == "true"
DEVELOPER_ACCOUNTS = _parse_id_list(os.getenv("DEVELOPER_ACCOUNTS", ""))
EXPERIMENT_MODE_ENABLED_RAW = os.getenv("EXPERIMENT_MODE_ENABLED", "False").lower() == "true"
EXPERIMENT_USER_IDS = _parse_id_list(os.getenv("EXPERIMENT_USER_IDS", ""))

DEVELOPER_MODE_ENABLED = DEVELOPER_MODE_ENABLED_RAW and IS_DEVELOPMENT_ENV
EXPERIMENT_MODE_ENABLED = EXPERIMENT_MODE_ENABLED_RAW and IS_DEVELOPMENT_ENV
# Config.DEBUG 已在类定义处按同一规则强制；此处再兜底一次，防子类/外部改写后不一致
if not IS_DEVELOPMENT_ENV:
    Config.DEBUG = False
    DevelopmentConfig.DEBUG = False

# ACCOUNT_ISOLATION_V1: 管理员名单与开发者名单拆开。
# ADMIN_ACCOUNTS 未设置 -> 回退 DEVELOPER_ACCOUNTS 名单（存量部署零改动，
# 管理员 ID 不变）；显式设为空字符串 -> 无管理员（明确关闭，不回退）。
# 管理员判定只看此名单，不受 DEVELOPER_MODE_ENABLED / APP_ENV 影响。
_admin_raw = os.getenv("ADMIN_ACCOUNTS")
if _admin_raw is None:
    ADMIN_ACCOUNTS = list(DEVELOPER_ACCOUNTS)
    _admin_source = "fallback_developer_accounts"
else:
    ADMIN_ACCOUNTS = _parse_id_list(_admin_raw)
    _admin_source = "env"
# 同步挂到 Config 上，供走 get_config() 的调用方读取
Config.ADMIN_ACCOUNTS = ADMIN_ACCOUNTS
Config.APP_ENV = APP_ENV

_privilege_forced_off = (not IS_DEVELOPMENT_ENV) and (
    DEVELOPER_MODE_ENABLED_RAW or EXPERIMENT_MODE_ENABLED_RAW or _DEBUG_RAW)
if _privilege_forced_off:
    print(
        "ACCOUNT_ISOLATION_V1 WARNING privilege_forced_off app_env=%r "
        "developer_raw=%s experiment_raw=%s debug_raw=%s "
        "effective_developer=False effective_experiment=False effective_debug=False "
        "(set APP_ENV=development or APP_ENV=local to enable privileges; "
        "admin accounts are unaffected)" % (
            APP_ENV, DEVELOPER_MODE_ENABLED_RAW,
            EXPERIMENT_MODE_ENABLED_RAW, _DEBUG_RAW),
        flush=True,
    )
print(
    "ACCOUNT_ISOLATION_V1 config app_env=%r is_development_env=%s "
    "developer_enabled=%s developer_count=%d "
    "experiment_enabled=%s experiment_count=%d "
    "admin_count=%d admin_source=%s debug=%s" % (
        APP_ENV, IS_DEVELOPMENT_ENV,
        DEVELOPER_MODE_ENABLED, len(DEVELOPER_ACCOUNTS),
        EXPERIMENT_MODE_ENABLED, len(EXPERIMENT_USER_IDS),
        len(ADMIN_ACCOUNTS), _admin_source, Config.DEBUG),
    flush=True,
)
print(
    "EXPERIMENT_V1 config developer_enabled=%s developer_count=%d "
    "experiment_enabled=%s experiment_count=%d" % (
        DEVELOPER_MODE_ENABLED, len(DEVELOPER_ACCOUNTS),
        EXPERIMENT_MODE_ENABLED, len(EXPERIMENT_USER_IDS)),
    flush=True,
)

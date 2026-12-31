// RELEASE_CONFIG_V1: 开发版走局域网本地调试，体验版/正式版走生产 https 域名
// 生产域名与 backend/config.py 的 SERVER_URL 默认值一致（千人千面.com 的 punycode）
// 若生产域名变更，只改 PROD_API_BASE_URL 这一行，并同步 MP 后台合法域名
const DEV_API_BASE_URL = "http://192.168.3.145:5003"
const PROD_API_BASE_URL = "https://xn--gmq63iba0780e.com"
let _envVersion = 'develop'
try {
  _envVersion = wx.getAccountInfoSync().miniProgram.envVersion || 'develop'
} catch (e) {
  _envVersion = 'develop'
}
// CONSOLE_PROD_V1 正式版关闭普通日志，保留 warn/error 错误日志
if (_envVersion === 'release') {
  const _noop = function () {}
  console.log = _noop
  console.info = _noop
  console.debug = _noop
}
export const APP_VERSION = 'V1.26.0'
export const API_ENV_VERSION = _envVersion
export const API_BASE_URL = _envVersion === 'develop' ? DEV_API_BASE_URL : PROD_API_BASE_URL

// 存储键位定义
export const STORAGE_KEYS = {
  TOKEN: 'token',
  USER_INFO: 'user_info',
  PENDING_ORDERS: 'pending_orders',
  REDIRECT_URL: 'redirect_url'
}

// 价格配置
export const PRICING = {
  normal: {
    hairSegment: 20,
    faceMerge: 40,
    sketch: 88,
    combined: 88,
    drawingVideo: 200,
    drawingVideoCreative: 800,
    aiHairstyle: 88
  },
  vip: {
    hairSegment: 10,
    faceMerge: 20,
    sketch: 46,
    combined: 46,
    drawingVideo: 100,
    drawingVideoCreative: 600,
    aiHairstyle: 46
  }
}

// 服务类型
export const SERVICE_TYPES = {
  HAIR_SEGMENT: 'hair_segment',
  FACE_MERGE: 'face_merge',
  SKETCH: 'sketch',
  COMBINED: 'combined',
  AI_HAIRSTYLE: 'ai_hairstyle'
}

// 模型版本
export const MODEL_VERSIONS = ['v1', 'v2']
export const MODEL_VERSION_NAMES = ['脸型适配', '保持脸型']

// 素描风格
export const SKETCH_STYLES = [
  { label: '铅笔素描', value: 'pencil' },
  { label: '日式动漫', value: 'anime' },
  { label: '水墨风格', value: 'ink' },
  { label: '淡彩素描', value: 'vivid' }
]

// 充值规则配置
export const RECHARGE_RULES = [
  { amount: 10, scissorHairs: 1000, combHairs: 0, bonus: 0 },
  { amount: 20, scissorHairs: 2000, combHairs: 88, bonus: 88, recommended: true },
  { amount: 50, scissorHairs: 5000, combHairs: 588, bonus: 588 },
  { amount: 100, scissorHairs: 10000, combHairs: 1688, bonus: 1688 }
]

// 会员配置
export const MEMBER_CONFIG = {
  price: 99,
  durationDays: 365,
  bonusHairs: 1000
}

// 会员等级名称
export const MEMBER_LEVEL_NAMES = {
  vip: '陪跑会员',
  normal: '普通用户'
}

// 余额不足自动赠送配置（已取消自动赠送）
export const INSUFFICIENT_BONUS_CONFIG = {
  checkAfterHours: 0,        // 已取消自动赠送
  cooldownHours: 0,          // 已取消自动赠送
  maxBonusTimesPerYear: 0,   // 已取消自动赠送
  normalUserBonus: 0,        // 已取消自动赠送
  vipUserBonus: 0            // 已取消自动赠送
}

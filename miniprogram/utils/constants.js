export const API_BASE_URL = "http://192.168.3.145:5003"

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

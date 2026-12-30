// utils/phoneGate.js 钱功能绑手机引导 PHONE_GATE_V1
// 充值 / 开通会员 / 提现（含佣金本地消费）点击前检查，未绑弹窗引导去设置页绑手机；
// 后端 403 PHONE_REQUIRED 由 request.js 调 handlePhoneRequiredError 兜底同一弹窗。
// 推广分享、游客生成不走这里，不拦截。开发者 / 实验账号认后端下发标志豁免，不弹窗。
import { getUserInfo } from './storage.js'

let _modalShown = false

function t(key, fallback) {
  try {
    const v = getApp().t(key)
    return v && v !== key ? v : fallback
  } catch (e) {
    return fallback
  }
}

// PHONE_GATE_V1 豁免只认后端下发标志，不写死账号 ID
export function isPhoneGateExempt(user) {
  const u = user || getUserInfo()
  return !!(u && (u.is_developer === true || u.is_experiment === true))
}

export function hasBoundPhone(user) {
  if (!user) return false
  if (user.has_phone === true || user.phone_bound === true || user.is_phone_bound === true) return true
  if (user.has_phone === false || user.phone_bound === false || user.is_phone_bound === false) return false
  const phone = user.phone || user.phone_number || user.mobile || ''
  return !!String(phone).trim()
}

// 无用户信息时不前端拦截（交后端 PHONE_REQUIRED 兜底），避免误伤已绑用户
export function needsPhoneBind(user) {
  const u = user || getUserInfo()
  if (!u) return false
  if (isPhoneGateExempt(u)) return false
  if (u.needs_phone_bind === true) return true
  if (u.needs_phone_bind === false) return false
  return !hasBoundPhone(u)
}

// 264 发丝只对尚未完成注册的游客承诺；已注册但未绑（如解绑后）不承诺重发
function bonusHairsFor(user, opts) {
  if (opts && opts.bonusHairs > 0) return opts.bonusHairs
  if (!user) return 0
  if (user.register_bonus_claimed === true ||
      user.has_received_register_bonus === true ||
      user.register_bonus_received === true) return 0
  if (user.user_type === 'guest' || user.is_guest === true) return 264
  return 0
}

export function showPhoneRequiredModal(opts) {
  const options = opts || {}
  const user = options.user || getUserInfo()
  if (isPhoneGateExempt(user)) return false
  if (_modalShown) return true
  _modalShown = true
  const bonus = bonusHairsFor(user, options)
  const content = bonus > 0
    ? t('login.phoneRequiredContentBonus', '充值、开通会员和提现需先绑定手机号。绑定完成注册，还送{hairs}发丝，绑定后即可继续。').replace('{hairs}', String(bonus))
    : t('login.phoneRequiredContent', '充值、开通会员和提现需先绑定手机号，绑定后即可继续。')
  console.log('PHONE_GATE_V1 未绑手机号，弹窗引导绑定 bonus=' + bonus)
  wx.showModal({
    title: t('login.phoneRequiredTitle', '请先绑定手机号'),
    content: content,
    confirmText: t('login.goBindPhone', '去绑定'),
    cancelText: t('login.phoneRequiredCancel', '暂不'),
    success: (res) => {
      _modalShown = false
      if (res.confirm) {
        // 现行绑手机入口：设置页手机号弹窗（bindPhone=1 自动打开）；失败回退登录页
        wx.navigateTo({
          url: '/pages/settings/settings?bindPhone=1',
          fail: () => wx.navigateTo({ url: '/pages/login/login' })
        })
      }
    },
    fail: () => { _modalShown = false }
  })
  return true
}

// 点击前检查：已绑 / 豁免 / 无信息放行；未绑弹窗并返回 false
export function ensurePhoneBound(user) {
  const u = user || getUserInfo()
  if (!needsPhoneBind(u)) return true
  showPhoneRequiredModal({ user: u })
  return false
}

export function isPhoneRequiredError(e) {
  const code = (e && e.data && e.data.code) || (e && typeof e.code === 'string' ? e.code : null)
  return code === 'PHONE_REQUIRED'
}

// 后端 403 PHONE_REQUIRED 兜底：弹同一引导弹窗；豁免账号不弹（返回 false，页面照常提示）
export function handlePhoneRequiredError(e) {
  if (!isPhoneRequiredError(e)) return false
  const data = (e && e.data) || {}
  const bonus = data.register_bonus || data.bonus_hairs || data.phone_bind_bonus || 0
  return showPhoneRequiredModal({ bonusHairs: bonus })
}

export default {
  isPhoneGateExempt,
  hasBoundPhone,
  needsPhoneBind,
  showPhoneRequiredModal,
  ensurePhoneBound,
  isPhoneRequiredError,
  handlePhoneRequiredError
}

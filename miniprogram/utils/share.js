// utils/share.js
// SHARE_ATTR_V1 分享归因：统一拼 ref/desc、预取并缓存自己的推广码。
// 推广码来源顺序：本地缓存(带账号id校验) -> user_info 里的码字段 -> 现行接口 POST /api/referral/qrcode 的 referral_code。
// 拿不到码时分享照常进行（不带 ref），绝不因取码失败阻断分享；页面 onLoad/onShow 提前预取，onShare 同步取缓存。
import { post } from './request.js'

export const SHARE_DESC_MAX = 60

const CODE_FIELDS = ['referral_code', 'promotion_code', 'invite_code', 'ref_code', 'referralCode']

function safeStorage(key) {
  try { return wx.getStorageSync(key) } catch (e) { return '' }
}

function currentUser() {
  try {
    const app = getApp()
    if (app && app.globalData && app.globalData.userInfo) return app.globalData.userInfo
  } catch (e) {}
  return safeStorage('user_info') || safeStorage('userInfo') || null
}

function codeFromUser(user) {
  if (!user) return ''
  for (let i = 0; i < CODE_FIELDS.length; i++) {
    const v = user[CODE_FIELDS[i]]
    if (v) return String(v).trim()
  }
  return ''
}

/** 缓存自己的推广码（绑定当前账号 id，换账号后旧码自动失效） */
export function cacheOwnReferralCode(code) {
  const c = code ? String(code).trim() : ''
  if (!c) return ''
  try {
    wx.setStorageSync('my_referral_code', c)
    const user = currentUser()
    wx.setStorageSync('my_referral_code_uid', user && user.id != null ? String(user.id) : '')
  } catch (e) {}
  return c
}

/** 同步取自己的推广码（onShareAppMessage/onShareTimeline 必须同步返回） */
export function getOwnReferralCode() {
  const user = currentUser()
  const fromUser = codeFromUser(user)
  if (fromUser) return cacheOwnReferralCode(fromUser)
  const cached = safeStorage('my_referral_code')
  if (!cached) return ''
  const cachedUid = safeStorage('my_referral_code_uid')
  // 已知当前账号且与缓存账号不一致：旧码作废，避免把别人的码带出去
  if (user && user.id != null && cachedUid && String(user.id) !== String(cachedUid)) return ''
  return String(cached).trim()
}

let _ensurePromise = null
/**
 * 预取推广码：页面 onLoad/onShow 调用（fire-and-forget 即可）。
 * 已有缓存直接返回；无 token 不请求；失败静默，分享时不带 ref 照常分享。
 */
export function ensureOwnReferralCode() {
  const existing = getOwnReferralCode()
  if (existing) return Promise.resolve(existing)
  if (!safeStorage('token')) return Promise.resolve('')
  if (_ensurePromise) return _ensurePromise
  _ensurePromise = post('/api/referral/qrcode', {}, { allowGuest: true })
    .then((res) => {
      const code = res && (res.referral_code || res.promotion_code || res.invite_code)
      return code ? cacheOwnReferralCode(code) : ''
    })
    .catch(() => '')
    .then((code) => { _ensurePromise = null; return code })
  return _ensurePromise
}

/** 描述截断：去多余空白、限长，防分享 path/query 过长 */
export function truncateShareDesc(desc, max) {
  const limit = max || SHARE_DESC_MAX
  const text = String(desc || '').replace(/\s+/g, ' ').trim()
  return text.length > limit ? text.slice(0, limit) : text
}

/**
 * 拼分享 query：ref=<推广码>（兼容旧 scene 由 app.js 解析侧处理）+ desc=<发型描述>
 * 返回不带 ? 的 query 串；无码无描述时返回 ''。
 */
export function buildShareQuery(desc) {
  const parts = []
  const code = getOwnReferralCode()
  if (code) parts.push('ref=' + encodeURIComponent(code))
  const d = truncateShareDesc(desc)
  if (d) parts.push('desc=' + encodeURIComponent(d))
  return parts.join('&')
}

/** 拼分享 path（path 已带 ? 时用 & 续接） */
export function buildSharePath(path, desc) {
  const query = buildShareQuery(desc)
  if (!query) return path
  return path + (path.indexOf('?') === -1 ? '?' : '&') + query
}

/** 开启右上角菜单的转发 + 分享到朋友圈（朋友圈分享需显式开启） */
export function enableShareMenu() {
  try {
    wx.showShareMenu({ menus: ['shareAppMessage', 'shareTimeline'] })
  } catch (e) {}
}

/** 合规分享标题：只描述内容，不诱导分享、不承诺奖励/解锁 */
export function getShareTitle(app, desc, kind) {
  const d = truncateShareDesc(desc, 20)
  let key = 'share.titleDefault'
  let fallback = '发型迁移AI：上传照片，试试新发型'
  if (kind === 'drama') { key = 'share.titleDrama'; fallback = '我用新发型生成了一段短剧' }
  else if (kind === 'result') { key = 'share.titleResult'; fallback = '看看我试的新发型效果' }
  if (d && kind !== 'drama') { key = 'share.titleWithDesc'; fallback = '我试了这个发型：' + d }
  try {
    const title = app && app.t ? app.t(key, d ? { desc: d } : undefined) : ''
    if (title && title !== key) return title
  } catch (e) {}
  return fallback
}

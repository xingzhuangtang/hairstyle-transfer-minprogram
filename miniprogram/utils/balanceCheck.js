// utils/balanceCheck.js 余额不足统一弹窗 BALANCE_POPUP_V1 BALANCE_TRUNC_V1
import { refreshUserInfo } from './auth.js'
import { getUserInfo } from './storage.js'

function isVipUser(user) {
  if (!user) return false
  if (typeof user.is_vip === 'boolean') return user.is_vip
  if (user.member_level !== 'vip') return false
  if (!user.member_expire_at) return false
  return new Date(user.member_expire_at).getTime() > Date.now()
}

function balanceOf(user) {
  if (!user) return 0
  return (user.scissor_hairs || 0) + (user.comb_hairs || 0)
}

function onAiHairstylePage() {
  try {
    const pages = getCurrentPages()
    const cur = pages && pages.length ? pages[pages.length - 1] : null
    return !!(cur && cur.route && cur.route.indexOf('ai-hairstyle') >= 0)
  } catch (e) {
    return false
  }
}

// BALANCE_TRUNC_V1 先 showModal 完整显示详情（可换行不截断），确认后再弹短选项 actionSheet
export function showBalancePopup(opts) {
  const required = opts.required || 0
  const available = opts.available || 0
  const serviceName = opts.serviceName || '本次生成'
  const vipCost = opts.vipCost
  const user = opts.user || getUserInfo()
  const lack = Math.max(required - available, 0)
  const tryCost = isVipUser(user) ? 46 : 88
  const canTry = available >= tryCost && required > tryCost && !onAiHairstylePage()
  const tryText = '先试一句话生成发型（' + tryCost + ' 发丝）'
  console.log('BALANCE_TRUNC_V1 余额不足弹窗', serviceName, required, available, 'canTry=' + canTry)
  const goTry = () => wx.navigateTo({ url: '/pages/ai-hairstyle/ai-hairstyle' })
  const goRecharge = () => wx.navigateTo({ url: '/pages/balance/balance' })
  const goMember = () => wx.navigateTo({ url: '/pages/member/member' })
  const goRegister = () => wx.navigateTo({ url: '/pages/login/login' })

  let lines = serviceName + '需 ' + required + ' 发丝\n当前余额 ' + available + ' 发丝\n还差 ' + lack + ' 发丝'
  let options = [] // {text, fn}
  if (user && user.user_type === 'guest') {
    lines += '\n完成注册再送 264 发丝。'
    if (canTry) options.push({ text: tryText, fn: goTry })
    options.push({ text: '去注册', fn: goRegister })
  } else if (isVipUser(user) || !vipCost || vipCost >= required) {
    lines += '\n充值后即可继续生成。'
    if (canTry) options.push({ text: tryText, fn: goTry })
    options.push({ text: '去充值', fn: goRecharge })
  } else {
    lines += '\n开通陪跑会员本次仅需 ' + vipCost + ' 发丝。'
    if (canTry) options.push({ text: tryText, fn: goTry })
    options.push({ text: '去充值', fn: goRecharge })
    options.push({ text: '开通会员（本次仅 ' + vipCost + ' 发丝）', fn: goMember })
  }
  if (canTry) lines += '\n当前余额可先体验一句话生成发型。'

  if (options.length === 1) {
    wx.showModal({
      title: '余额不足',
      content: lines,
      confirmText: options[0].text.length > 4 ? '确定' : options[0].text,
      cancelText: '取消',
      success: (res) => { if (res.confirm) options[0].fn() }
    })
    return
  }
  wx.showModal({
    title: '余额不足',
    content: lines,
    confirmText: '选择方式',
    cancelText: '取消',
    success: (res) => {
      if (!res.confirm) return
      wx.showActionSheet({
        alertText: '余额不足',
        itemList: options.map(o => o.text),
        success: (r) => { const o = options[r.tapIndex]; if (o) o.fn() },
        fail: () => {}
      })
    }
  })
}

export async function ensureBalance(opts) {
  let user = getUserInfo()
  try {
    const r = await refreshUserInfo()
    if (r && r.success && r.user) user = r.user
    else return true
  } catch (e) {
    return true
  }
  const vip = isVipUser(user)
  const required = vip && opts.vipCost ? opts.vipCost : opts.normalCost
  const available = balanceOf(user)
  if (available >= required) return true
  showBalancePopup({ required, available, serviceName: opts.serviceName, vipCost: opts.vipCost, user })
  return false
}

export function handleBalanceError(e, opts) {
  const data = (e && e.data) || {}
  const msg = (e && (e.error || e.message)) || data.error || data.message || ''
  const required = data.required || (opts && opts.required)
  const available = data.available
  if (!String(msg).includes('余额不足') && !(required && available !== undefined)) return false
  showBalancePopup({
    required: required || 0,
    available: available !== undefined ? available : balanceOf(getUserInfo()),
    serviceName: (opts && opts.serviceName) || '本次生成',
    vipCost: opts && opts.vipCost
  })
  return true
}

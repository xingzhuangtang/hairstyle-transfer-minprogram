/**
 * 认证管理
 * 提供登录、登出、权限检查等功能
 */

import { post, get } from './request.js'
import { setToken, getToken, setUserInfo, getUserInfo, clearAuthInfo, setRedirectUrl, getRedirectUrl } from './storage.js'
import { cacheOwnReferralCode } from './share.js'

// SHARE_ATTR_V1 登录成功后补报分享归因 pending（无 token 时保留的）；失败不影响登录结果
function trackReferralAfterLogin(user) {
  try {
    if (user) {
      const code = user.referral_code || user.promotion_code || user.invite_code || user.ref_code || user.referralCode
      if (code) cacheOwnReferralCode(code)
    }
    const app = getApp()
    if (app && app.trackPendingReferral) app.trackPendingReferral()
  } catch (e) {}
}

/**
 * 检查登录状态
 */
export function checkLogin() {
  const token = getToken()
  const userInfo = getUserInfo()
  return !!(token && userInfo)
}

/**
 * 检查是否为会员
 */
export function isPremium() {
  const userInfo = getUserInfo()
  return userInfo && userInfo.member_level === 'vip'
}

/**
 * 获取用户信息
 */
export function getUser() {
  return getUserInfo()
}

/**
 * 生成设备信息
 */
function getDeviceInfo() {
  try {
    const systemInfo = wx.getSystemInfoSync()

    // 生成设备 ID（基于系统信息生成固定 ID）
    const uniqueStr = `${systemInfo.brand}-${systemInfo.model}-${systemInfo.system}-${systemInfo.platform}`
    let hash = 0
    for (let i = 0; i < uniqueStr.length; i++) {
      const char = uniqueStr.charCodeAt(i)
      hash = ((hash << 5) - hash) + char
      hash = hash & hash
    }
    const deviceId = `device_${Math.abs(hash).toString(16).padStart(8, '0')}`

    // 检测设备类型
    const model = systemInfo.model.toLowerCase()
    const platform = systemInfo.platform
    let deviceType = 'desktop'
    if (platform === 'ios' || platform === 'android') {
      deviceType = (model.includes('ipad') || model.includes('tablet')) ? 'tablet' : 'mobile'
    }

    // 生成设备名称
    const unknown = getApp().t('common.unknown')
    const deviceName = `${systemInfo.brand || unknown} ${systemInfo.model || unknown}`

    return {
      device_id: deviceId,
      device_name: deviceName,
      device_type: deviceType
    }
  } catch (e) {
    console.error('获取设备信息失败:', e)
    return null
  }
}

/**
 * 微信登录
 */
export async function wechatLogin() {
  try {
    // 1. 获取code
    const loginRes = await wx.login()

    if (!loginRes.code) {
      throw new Error('获取微信code失败')
    }

    // 2. 获取设备信息
    const deviceInfo = getDeviceInfo()

    // 3. 调用后端API
    const res = await post('/api/auth/wechat/login', {
      code: loginRes.code,
      device_info: deviceInfo
    })

    if (res.success) {
      // 4. 保存Token和用户信息
      setToken(res.token)
      setUserInfo(res.user)

      // 5. 更新全局数据
      const app = getApp()
      app.globalData.token = res.token
      app.globalData.userInfo = res.user
      app.globalData.isPremium = res.user.member_level === 'vip'
      trackReferralAfterLogin(res.user)

      return {
        success: true,
        user: res.user,
        isGuest: res.is_guest,
        deviceBound: res.device_bound
      }
    } else {
      return {
        success: false,
        error: res.error || getApp().t('login.loginFail')
      }
    }
  } catch (e) {
    console.error('微信登录失败:', e)
    return {
      success: false,
      error: e.error || e.message || getApp().t('login.loginFail')
    }
  }
}

/**
 * 游客静默登录（自动接待）
 * 首次进入：游客模式（赠送 176 根梳子发丝，约 2 次 AI 生成）
 * 已绑定微信/手机：普通用户模式
 * 已购买 VIP：会员模式
 */
export async function guestLogin() {
  try {
    // 1. 获取 code
    const loginRes = await wx.login()

    if (!loginRes.code) {
      throw new Error('获取微信 code 失败')
    }

    // 2. 获取设备信息
    const deviceInfo = getDeviceInfo()

    // 3. 调用后端 API（后端根据 user_type 和 member_level 自动判断用户模式）
    const res = await post('/api/auth/wechat/login', {
      code: loginRes.code,
      device_info: deviceInfo
    })

    if (res.success) {
      // 4. 保存 Token 和用户信息
      setToken(res.token)
      setUserInfo(res.user)

      // 5. 更新全局数据
      const app = getApp()
      app.globalData.token = res.token
      app.globalData.userInfo = res.user
      app.globalData.isPremium = res.user.member_level === 'vip'

      trackReferralAfterLogin(res.user)

      // 6. 判断用户模式
      const userMode = getUserMode(res.user)
      console.log('自动登录成功:', {
        user_type: res.user.user_type,
        member_level: res.user.member_level,
        userMode: userMode
      })

      return {
        success: true,
        user: res.user,
        userMode: userMode,  // guest, normal, vip
        isNewGuest: res.is_new_user && res.user.user_type === 'guest'
      }
    } else {
      return {
        success: false,
        error: res.error || getApp().t('login.loginFail')
      }
    }
  } catch (e) {
    console.error('游客登录失败:', e)
    return {
      success: false,
      error: e.error || e.message || getApp().t('login.loginFail')
    }
  }
}

/**
 * 判断用户模式
 * @param {Object} user - 用户信息
 * @returns {string} - 'guest' | 'normal' | 'vip'
 */
export function getUserMode(user) {
  if (!user) return 'guest'

  // 游客模式：user_type='guest'
  if (user.user_type === 'guest') {
    return 'guest'
  }

  // 会员模式：member_level='vip'
  if (user.member_level === 'vip') {
    return 'vip'
  }

  // 普通用户模式：user_type='registered' 且 member_level='normal'
  return 'normal'
}

/**
 * 手机号登录
 */
export async function phoneLogin(phone, code, deviceInfo) {
  try {
    const res = await post('/api/auth/phone/login', {
      phone: phone,
      code: code,
      device_info: deviceInfo
    })

    if (res.success) {
      // 保存Token和用户信息
      setToken(res.token)
      setUserInfo(res.user)

      // 更新全局数据
      const app = getApp()
      app.globalData.token = res.token
      app.globalData.userInfo = res.user
      app.globalData.isPremium = res.user.member_level === 'vip'
      trackReferralAfterLogin(res.user)

      return {
        success: true,
        user: res.user
      }
    } else {
      return {
        success: false,
        error: res.error || getApp().t('login.loginFail')
      }
    }
  } catch (e) {
    console.error('手机号登录失败:', e)
    return {
      success: false,
      error: e.error || e.message || getApp().t('login.loginFail')
    }
  }
}

/**
 * 发送验证码
 */
export async function sendVerificationCode(phone) {
  try {
    const res = await post('/api/auth/phone/send-code', {
      phone: phone
    })

    console.log('发送验证码返回:', res)

    return {
      success: res.success,
      error: res.error,
      code: res.code,  // 测试模式下返回验证码
      expire_time: res.expire_time,
      test_mode: res.test_mode
    }
  } catch (e) {
    console.error('发送验证码失败:', e)
    return {
      success: false,
      error: e.error || e.message || getApp().t('common.sendFail')
    }
  }
}

/**
 * 绑定手机号
 */
export async function bindPhone(phone, code) {
  try {
    const res = await post('/api/auth/bind-phone', {
      phone: phone,
      verification_code: code
    })

    if (res.success) {
      // 更新用户信息
      setUserInfo(res.user)

      const app = getApp()
      app.globalData.userInfo = res.user
      trackReferralAfterLogin(res.user)

      return {
        success: true,
        user: res.user
      }
    } else {
      return {
        success: false,
        error: res.error || getApp().t('login.bindFail'),
        code: res.code,
        // PHONE_ONE_ACCOUNT_V1: 占用即拒绝，页面弹提示用原微信登录，不合并
        phone_already_bound: res.code === 'PHONE_ALREADY_BOUND' || res.code === 'MERGE_CONFIRM_REQUIRED'
      }
    }
  } catch (e) {
    console.error('绑定手机号失败:', e)
    // PHONE_ONE_ACCOUNT_V1: 字符串错误码在 e.data.code（e.code 是数字状态码）；占用即拒绝，不合并
    const errCode = (e && e.data && e.data.code) || (e && typeof e.code === 'string' ? e.code : null)
    return {
      success: false,
      error: e.error || e.message || getApp().t('login.bindFail'),
      code: errCode,
      phone_already_bound: errCode === 'PHONE_ALREADY_BOUND' || errCode === 'MERGE_CONFIRM_REQUIRED'
    }
  }
}

/**
 * 退出登录
 */
export function logout() {
  // 清除本地存储
  clearAuthInfo()

  // 清除全局数据
  const app = getApp()
  app.globalData.token = null
  app.globalData.userInfo = null
  app.globalData.isPremium = false

  // 跳转到登录页
  wx.reLaunch({
    url: '/pages/login/login'
  })
}

/**
 * 检查会员权限
 * 如果不是会员，显示升级提示
 */
export function checkPremium(showTip = true) {
  if (isPremium()) {
    return true
  }

  if (showTip) {
    const t = (key) => getApp().t(key)
    wx.showModal({
      title: t('common.upgradeMember'),
      content: t('common.upgradeMemberContent'),
      confirmText: t('common.upgradeNowBtn'),
      cancelText: t('common.cancel'),
      success: (res) => {
        if (res.confirm) {
          wx.navigateTo({
            url: '/pages/member/member'
          })
        }
      }
    })
  }

  return false
}

/**
 * 刷新用户信息
 */
export async function refreshUserInfo() {
  try {
    // 使用 allowGuest: true 允许访客访问
    const res = await get('/api/user/info', {}, { allowGuest: true })

    if (res.success) {
      setUserInfo(res.user)

      const app = getApp()
      app.globalData.userInfo = res.user
      app.globalData.isPremium = res.user ? res.user.member_level === 'vip' : false
      if (res.user) {
        const code = res.user.referral_code || res.user.promotion_code || res.user.invite_code || res.user.ref_code || res.user.referralCode
        if (code) cacheOwnReferralCode(code)
      }

      return {
        success: true,
        user: res.user
      }
    } else {
      return {
        success: false,
        error: res.error || getApp().t('common.fail')
      }
    }
  } catch (e) {
    console.error('刷新用户信息失败:', e)
    // 401 错误表示未登录，返回特定错误码
    if (e && e.code === 401) {
      return {
        success: false,
        error: getApp().t('common.pleaseLogin'),
        code: 401,
        needLogin: true
      }
    }
    return {
      success: false,
      error: e.error || e.message || getApp().t('common.fail')
    }
  }
}

/**
 * 检查登录并提示
 * 如果未登录，显示可选登录提示（不强制跳转）
 * @param {string} action - 需要登录才能执行的操作描述
 * @returns {Promise<boolean>} - 用户是否选择登录
 */
export function optionalLogin(action) {
  const t = (key, params) => getApp().t(key, params)
  const actionText = action || t('index.loginMore')
  return new Promise((resolve) => {
    if (!checkLogin()) {
      wx.showModal({
        title: t('common.tip'),
        content: t('common.optionalLoginContent', { action: actionText }),
        confirmText: t('common.loginAction'),
        cancelText: t('common.notNowAction'),
        success: (res) => {
          if (res.confirm) {
            // 保存当前路径
            const pages = getCurrentPages()
            const currentPage = pages[pages.length - 1]
            const currentUrl = '/' + currentPage.route
            setRedirectUrl(currentUrl)

            wx.navigateTo({
              url: '/pages/login/login'
            })
            resolve(false)
          } else {
            resolve(false)
          }
        },
        fail: () => {
          resolve(false)
        }
      })
      return
    }
    resolve(true)
  })
}

/**
 * 检查登录并跳转
 * 如果未登录，跳转到登录页（用于必须登录的场景）
 */
export function requireLogin() {
  if (!checkLogin()) {
    // 保存当前路径
    const pages = getCurrentPages()
    const currentPage = pages[pages.length - 1]
    const currentUrl = '/' + currentPage.route

    setRedirectUrl(currentUrl)

    // 跳转登录
    wx.navigateTo({
      url: '/pages/login/login'
    })

    return false
  }

  return true
}

/**
 * 登录成功后跳转
 */
export function redirectAfterLogin() {
  const redirectUrl = getRedirectUrl()

  if (redirectUrl) {
    // 返回之前的页面
    wx.redirectTo({
      url: redirectUrl,
      fail: () => {
        // 如果页面不存在，跳转到首页
        wx.switchTab({
          url: '/pages/index/index'
        })
      }
    })
  } else {
    // 跳转到首页
    wx.switchTab({
      url: '/pages/index/index'
    })
  }
}

/**
 * ADMIN_ISO_V1 检查是否为管理员账号
 * 后端下发 is_admin：只看管理员白名单，不受开发者模式开关控制。
 * 关开发者模式（堵免付）后管理员入口（客户档案/留言/退款/监控）仍显示。
 */
export function isAdminAccount() {
  const userInfo = getUserInfo()
  return !!(userInfo && userInfo.is_admin === true)
}

/**
 * 检查是否为开发者账号
 * ADMIN_ISO_V1 后端下发 is_developer：白名单 + 开发者模式开关开才为 true。
 * 仅用于开发者工具/免付等特权入口，不再决定管理员菜单显示。
 */
export function isDeveloperAccount() {
  const userInfo = getUserInfo()
  return !!(userInfo && userInfo.is_developer === true)
}

/**
 * ADMIN_ISO_V1 检查是否为实验账号（后端下发 is_experiment，开关控制）
 */
export function isExperimentAccount() {
  const userInfo = getUserInfo()
  return !!(userInfo && userInfo.is_experiment === true)
}

/**
 * 开发者模式激活说明
 * 开发者模式必须通过配置 DEVELOPER_MODE_ENABLED=true 和 DEVELOPER_ACCOUNTS 来启用
 */
export function getDeveloperModeInstructions() {
  return getApp().t('profile.devInstructions')
}

/**
 * 切换会员状态（开发者功能）
 * 注意：此功能仅在开发者模式启用时可用
 */
export async function toggleVip() {
  try {
    const res = await post('/api/dev/toggle-vip', {})

    if (res.success) {
      // 更新本地存储的用户信息
      setUserInfo(res.user)

      // 更新全局数据
      const app = getApp()
      app.globalData.userInfo = res.user
      app.globalData.isPremium = res.user.member_level === 'vip'

      return {
        success: true,
        user: res.user,
        message: res.message
      }
    } else {
      return {
        success: false,
        error: res.error || getApp().t('profile.switchFail')
      }
    }
  } catch (e) {
    console.error('切换会员状态失败:', e)
    return {
      success: false,
      error: e.error || e.message || getApp().t('profile.switchFail')
    }
  }
}

export default {
  checkLogin,
  isPremium,
  isAdminAccount,
  isDeveloperAccount,
  isExperimentAccount,
  getDeveloperModeInstructions,
  getUser,
  getUserMode,
  wechatLogin,
  guestLogin,
  phoneLogin,
  sendVerificationCode,
  bindPhone,
  logout,
  checkPremium,
  refreshUserInfo,
  requireLogin,
  optionalLogin,
  redirectAfterLogin,
  toggleVip
}

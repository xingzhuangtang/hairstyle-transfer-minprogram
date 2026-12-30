// app.js
import { API_BASE_URL } from './utils/constants.js'
import { getUserMode } from './utils/auth.js'
import { initLocale, onLocaleChange, getLocale } from './utils/i18n.js'

App({
  globalData: {
    userInfo: null,
    token: null,
    isPremium: false,
    accountDeactivated: false, // DEACTIVATE_FIX_V1 已注销后禁止游客自动登录重试
    locale: 'zh-CN'
  },

  onLaunch(options) {
    // 初始化语言偏好
    this.globalData.locale = initLocale()

    // 监听语言变更
    onLocaleChange((locale) => {
      this.globalData.locale = locale
      this.setTabBarLabels()
    })

    // 初始化 tabBar 标签（延迟确保 tabBar 已就绪）
    setTimeout(() => {
      this.setTabBarLabels()
    }, 100)

    console.log('小程序启动')

    // SHARE_ATTR_V1 先解析分享/扫码归因（query.ref、query.scene、扫码 scene），存 pending 待上报
    this.captureReferralFromOptions(options)

    // 检查本地是否已有登录信息
    const token = wx.getStorageSync('token')
    if (!token) {
      // 无登录信息，自动游客静默登录（不阻塞页面加载）；登录成功后 guestAutoLogin 内补报归因
      this.guestAutoLogin().catch(e => {
        console.log('游客自动登录最终失败:', e)
      })
    } else {
      // 已有 token（老用户点分享进来也要上报）：刷新用户信息后补报 pending 归因
      this.refreshUserInfo().then(() => this.trackPendingReferral())
      this.trackPendingReferral()
    }
  },

  onShow(options) {
    // SHARE_ATTR_V1 热启动点分享/扫码进来同样解析归因；无新码时补报之前 pending（无 token 时登录后补报）
    if (!this.captureReferralFromOptions(options)) {
      this.trackPendingReferral()
    }

    // 确保 globalData.locale 与 i18n 模块同步
    this.globalData.locale = getLocale()

    // 更新 tabBar 标签（确保语言切换后标签正确）
    this.setTabBarLabels()

    console.log('小程序显示')

    // 移除自动刷新用户信息，改为按需加载
    // 用户进入需要登录的页面时再引导登录
  },

  /**
   * 全局翻译函数
   */
  t(key, params) {
    const { t: translate } = require('./utils/i18n.js')
    return translate(key, params)
  },

  /**
   * 设置当前页面导航栏标题（基于当前语言）
   */
  setNavTitle(page, titleKey) {
    const title = this.t(titleKey)
    try {
      wx.setNavigationBarTitle({ title: title })
    } catch (e) {
      console.error('setNavTitle error:', e)
    }
  },

  /**
   * 动态设置 tabBar 文本（基于当前语言）
   */
  setTabBarLabels() {
    try {
      wx.setTabBarItem({
        index: 0,
        text: this.t('tabBar.home')
      })
      wx.setTabBarItem({
        index: 1,
        text: this.t('tabBar.profile')
      })
    } catch (e) {
      console.error('setTabBarLabels error:', e)
    }
  },

  /**
   * 刷新用户信息
   */
  async refreshUserInfo() {
    try {
      const res = await this.request({
        url: '/api/user/info',
        method: 'GET',
        allowGuest: true
      })

      if (res.success) {
        this.globalData.userInfo = res.user
        this.globalData.isPremium = res.user.member_level === 'vip'
        wx.setStorageSync('user_info', res.user)
        this.cacheOwnReferralCodeFromUser(res.user)

        // 判断用户模式
        const userMode = getUserMode(res.user)
        console.log('用户模式:', userMode)
      }
    } catch (e) {
      // DEACTIVATE_FIX_V1 已注销已在 request() 清理+提示一次，这里不重试
      if (e && e.code === 'ACCOUNT_DEACTIVATED') {
        console.log('DEACTIVATE_FIX_V1 刷新用户信息遇已注销账号，不重试')
        return
      }
      // 忽略错误（可能是未登录）
      console.log('刷新用户信息失败:', e)
    }
  },

  /**
   * 网络请求封装
   */
  request(options) {
    return new Promise((resolve, reject) => {
      const token = this.globalData.token || wx.getStorageSync('token')

      const header = {
        'Content-Type': 'application/json'
      }

      // 添加 Token
      if (token) {
        header['Authorization'] = `Bearer ${token}`
      }

      wx.request({
        url: API_BASE_URL + options.url,
        method: options.method || 'GET',
        data: options.data || {},
        header: {
          ...header,
          ...options.header
        },
        timeout: options.timeout || 30000,
        success: (res) => {
          if (res.statusCode === 200) {
            resolve(res.data)
          } else if (res.statusCode === 401) {
            // Token 过期，清除登录信息
            this.clearLoginInfo()

            // 检查是否允许访客访问（不强制跳转登录页）
            if (options.allowGuest) {
              reject({ error: this.t('common.pleaseLogin'), code: 401 })
              return
            }

            wx.reLaunch({
              url: '/pages/login/login'
            })
            reject({ error: this.t('common.sessionExpired') })
          } else if (res.statusCode === 403 && res.data && res.data.code === 'ACCOUNT_DEACTIVATED') {
            // DEACTIVATE_FIX_V1 已注销：清 token、提示一次、不重试刷屏
            this.handleAccountDeactivated()
            reject({
              error: res.data.error || '账号已注销，原余额和历史无法恢复',
              code: 'ACCOUNT_DEACTIVATED',
              statusCode: 403,
              data: res.data
            })
          } else {
            reject(res.data || { error: this.t('common.requestFail') })
          }
        },
        fail: (err) => {
          console.error('网络请求失败:', err)
          reject({ error: this.t('common.networkRequestFail') })
        }
      })
    })
  },

  /**
   * 清除登录信息
   */
  /**
   * 游客自动静默登录
   * 首次进入自动调用微信登录，获取固定的用户 ID（用于追踪客户）
   * 支持重试，最多重试 2 次
   */
  async guestAutoLogin(retryCount = 0) {
    // DEACTIVATE_FIX_V1 已注销账号不再游客自动登录
    if (this.globalData.accountDeactivated) {
      console.log('DEACTIVATE_FIX_V1 已注销，跳过游客自动登录')
      return
    }
    const maxRetries = 2
    try {
      const loginRes = await wx.login()
      if (!loginRes.code) {
        console.log('游客自动登录：获取code失败')
        return
      }

      // 获取设备信息（使用共享模块）
      const { getDeviceInfo } = await import('./utils/device.js')
      const deviceInfo = getDeviceInfo()

      // 调用后端微信登录接口，传递设备信息
      const res = await this.request({
        url: '/api/auth/wechat/login',
        method: 'POST',
        data: {
          code: loginRes.code,
          device_info: deviceInfo
        },
        allowGuest: true  // 登录接口不应触发 401 跳转
      })

      if (res.success && res.user) {
        // 保存 token 和用户信息
        wx.setStorageSync('token', res.token)
        wx.setStorageSync('user_info', res.user)
        this.globalData.token = res.token
        this.globalData.userInfo = res.user
        this.cacheOwnReferralCodeFromUser(res.user)

        console.log('游客自动登录成功，账号 ID:', res.user.id, 'device_id:', res.user.device_id)

        // 检查是否有待处理的推广追踪
        this.trackPendingReferral()
      }
    } catch (e) {
      // DEACTIVATE_FIX_V1 已注销已在 request() 清理+提示一次，绝不重试刷屏
      if (e && e.code === 'ACCOUNT_DEACTIVATED') {
        console.log('DEACTIVATE_FIX_V1 游客自动登录遇已注销账号，不重试')
        return
      }
      console.log('游客自动登录失败:', e)
      // 重试逻辑
      if (retryCount < maxRetries) {
        console.log(`游客自动登录重试 (${retryCount + 1}/${maxRetries})...`)
        await new Promise(resolve => setTimeout(resolve, 1000))
        await this.guestAutoLogin(retryCount + 1)
      }
    }
  },

  /**
   * 检查待处理的游客赠送
   */
  async checkPendingGuestBonus() {
    const userInfo = wx.getStorageSync('user_info')
    if (!userInfo || userInfo.user_type !== 'guest') {
      return
    }

    try {
      const res = await this.request({
        url: '/api/account/check-guest-bonus',
        method: 'POST',
        allowGuest: true
      })

      if (res.success && res.hairs) {
        wx.showModal({
          title: this.t('app.guestBonusTitle'),
          content: this.t('app.guestBonusContent', { hairs: res.hairs }),
          showCancel: false,
          success: () => {
            // 刷新用户信息
            this.refreshUserInfo()
          }
        })
      }
    } catch (e) {
      // 忽略错误（可能是没有待处理的赠送记录）
    }
  },

  clearLoginInfo() {
    this.globalData.token = null
    this.globalData.userInfo = null
    this.globalData.isPremium = false
    wx.removeStorageSync('token')
    wx.removeStorageSync('user_info')
    wx.removeStorageSync('userInfo')
    // SHARE_ATTR_V1 换账号后旧推广码作废；pending 归因保留，登录后补报
    wx.removeStorageSync('my_referral_code')
    wx.removeStorageSync('my_referral_code_uid')
  },

  /**
   * DEACTIVATE_FIX_V1 已注销账号：清认证+全局、只弹一次提示、禁止游客自动登录
   */
  handleAccountDeactivated() {
    console.log('DEACTIVATE_FIX_V1 账号已注销，清除登录信息')
    this.globalData.accountDeactivated = true
    this.clearLoginInfo()
    wx.removeStorageSync('pending_orders')
    // 与 request.js 共用 globalData 标志，两路只弹一次
    if (this._deactivatedModalShown || this.globalData._deactivatedModalShown) return
    this._deactivatedModalShown = true
    this.globalData._deactivatedModalShown = true
    let title = '注销账号'
    let content = '账号已注销，原余额和历史无法恢复'
    let confirmText = '确定'
    try {
      if (this.t('profile.deactivateAccount') !== 'profile.deactivateAccount') title = this.t('profile.deactivateAccount')
      if (this.t('profile.deactivatedNotice') !== 'profile.deactivatedNotice') content = this.t('profile.deactivatedNotice')
      if (this.t('common.confirm') !== 'common.confirm') confirmText = this.t('common.confirm')
    } catch (e) {}
    wx.showModal({ title, content, showCancel: false, confirmText })
  },

  /**
   * SHARE_ATTR_V2 解析归因码：兼容 ref=xxx、scene=xxx、ref_xxx、纯码、带 query 的整串
   * 注意：推广码本身是 ref_xxxxxxxx，ref_ 是码的一部分，绝不能剥；只剥 scene_ 前缀
   */
  parseReferralCode(raw) {
    if (raw == null) return ''
    let text = String(raw).trim()
    if (!text) return ''
    try { text = decodeURIComponent(text) } catch (e) {}
    text = text.trim()
    const kv = text.match(/(?:^|[?&#])(?:ref|scene)=([^&#]+)/)
    if (kv) {
      text = kv[1]
      try { text = decodeURIComponent(text) } catch (e) {}
    } else if (/^scene[_-]/i.test(text)) {
      // SHARE_ATTR_V2: 只剥 scene_，保留 ref_（推广码本体 ref_xxxxxxxx）
      text = text.replace(/^scene[_-]/i, '')
    }
    text = text.trim()
    return /^[A-Za-z0-9_-]{1,64}$/.test(text) ? text : ''
  },

  /** SHARE_ATTR_V1 自己的推广码（本地缓存/user_info 字段），用于防自荐 */
  getOwnReferralCode() {
    try {
      const user = this.globalData.userInfo || wx.getStorageSync('user_info') || wx.getStorageSync('userInfo')
      if (user) {
        const fields = ['referral_code', 'promotion_code', 'invite_code', 'ref_code', 'referralCode']
        for (let i = 0; i < fields.length; i++) {
          if (user[fields[i]]) return String(user[fields[i]]).trim()
        }
        const cached = wx.getStorageSync('my_referral_code')
        const cachedUid = wx.getStorageSync('my_referral_code_uid')
        if (cached && !(user.id != null && cachedUid && String(user.id) !== String(cachedUid))) {
          return String(cached).trim()
        }
        return ''
      }
      return String(wx.getStorageSync('my_referral_code') || '').trim()
    } catch (e) {
      return ''
    }
  },

  cacheOwnReferralCodeFromUser(user) {
    if (!user) return
    const fields = ['referral_code', 'promotion_code', 'invite_code', 'ref_code', 'referralCode']
    for (let i = 0; i < fields.length; i++) {
      if (user[fields[i]]) {
        try {
          wx.setStorageSync('my_referral_code', String(user[fields[i]]).trim())
          wx.setStorageSync('my_referral_code_uid', user.id != null ? String(user.id) : '')
        } catch (e) {}
        return
      }
    }
  },

  clearPendingReferral() {
    this.globalData.pendingReferralScene = null
    try {
      wx.removeStorageSync('pending_referral_code')
      wx.removeStorageSync('referral_scene')
    } catch (e) {}
  },

  /**
   * SHARE_ATTR_V1 从启动参数解析归因：options.query.ref / options.query.scene / 扫码 options.scene
   * 解析到码存 pending 并立即尝试上报（无 token 时等登录后补报）；返回是否解析到码
   */
  captureReferralFromOptions(options) {
    if (!options) return false
    const query = options.query || {}
    const code = this.parseReferralCode(query.ref) ||
      this.parseReferralCode(query.scene) ||
      this.parseReferralCode(options.scene)
    if (!code) return false
    // onLaunch 后紧跟 onShow 带同一参数：短时间内同码只处理一次，防重复刷
    const now = Date.now()
    if (this._lastReferralCapture && this._lastReferralCapture.code === code &&
        now - this._lastReferralCapture.ts < 5000) return true
    this._lastReferralCapture = { code: code, ts: now }
    // 防自荐：是自己的码直接跳过（后端也防），不存 pending 防重复刷
    const own = this.getOwnReferralCode()
    if (own && own === code) {
      console.log('SHARE_ATTR_V1 自荐跳过，不上报')
      if (this.globalData.pendingReferralScene === code) this.clearPendingReferral()
      return true
    }
    console.log('SHARE_ATTR_V1 归因来源已记录，待上报')
    this.globalData.pendingReferralScene = code
    try {
      wx.setStorageSync('pending_referral_code', code)
      wx.setStorageSync('referral_scene', code)
    } catch (e) {}
    this.trackPendingReferral()
    return true
  },

  /**
   * SHARE_ATTR_V1 上报待处理归因：POST /api/referral/track {scene: code, ref: code}
   * 成功或已绑定/自荐/无效等终态后清 pending 防重复刷；无 token/网络失败保留，登录或下次 onShow 补报
   */
  async trackPendingReferral() {
    if (this._referralTracking) return
    let code = this.globalData.pendingReferralScene
    if (!code) {
      try {
        code = wx.getStorageSync('pending_referral_code') || wx.getStorageSync('referral_scene') || ''
      } catch (e) { code = '' }
      code = this.parseReferralCode(code)
      if (code) this.globalData.pendingReferralScene = code
    }
    if (!code) return

    const own = this.getOwnReferralCode()
    if (own && own === code) {
      console.log('SHARE_ATTR_V1 自荐跳过，清除 pending')
      this.clearPendingReferral()
      return
    }

    const token = this.globalData.token || wx.getStorageSync('token')
    if (!token) {
      console.log('SHARE_ATTR_V1 无 token，归因保留待登录后补报')
      return
    }

    this._referralTracking = true
    try {
      const res = await this.request({
        url: '/api/referral/track',
        method: 'POST',
        data: { scene: code, ref: code },
        allowGuest: true
      })
      const resText = JSON.stringify(res || {})
      const terminal = !res || res.success !== false ||
        /already|bound|self|invalid|已绑定|自荐|自己|无效|不存在/i.test(resText)
      if (terminal) {
        console.log('SHARE_ATTR_V1 归因上报完成，清除 pending')
        this.clearPendingReferral()
      } else {
        console.log('SHARE_ATTR_V1 归因上报未成功，保留 pending 待补报:', res && (res.error || res.message || ''))
      }
    } catch (e) {
      const errText = JSON.stringify(e || {})
      const status = e && (e.statusCode || e.code)
      // 已绑定/自荐/无效码等终态（含 400/404/409）清除防刷；401/5xx/网络保留待登录或下次补报
      if (/already|bound|self|invalid|已绑定|自荐|自己|无效|不存在/i.test(errText) ||
          status === 400 || status === 404 || status === 409) {
        console.log('SHARE_ATTR_V1 归因终态，清除 pending')
        this.clearPendingReferral()
      } else {
        console.log('SHARE_ATTR_V1 归因上报失败，保留 pending 待补报:', e && (e.error || e.message || e.code || ''))
      }
    } finally {
      this._referralTracking = false
    }
  }
})

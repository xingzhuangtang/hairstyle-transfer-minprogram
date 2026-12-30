// pages/profile/profile.js
import { getUser, isPremium, logout, refreshUserInfo } from '../../utils/auth.js'
import { checkPremium, requireLogin } from '../../utils/auth.js'
import { API_BASE_URL } from '../../utils/constants.js'
import { post } from '../../utils/request.js'
import { getUnreadCount } from '../../api/chat.js'
import { onLocaleChange } from '../../utils/i18n.js'

const app = getApp()

Page({
  data: {
    userInfo: {},
    isPremium: false,
    isAdmin: false,
    isDeveloper: false,
    isExperiment: false,
    experimentLoading: false,
    experimentCustomBalance: '',
    experimentScissor: '',
    experimentComb: '',
    developerLoading: false,
    developerScissor: '',
    developerComb: '',
    memberLevelName: '普通用户',
    totalHairs: 0,
    daysRemaining: 0,
    hoursRemaining: 0,
    resetLoading: false,
    chatUnreadCount: 0,
    refundEnabled: false,
    // i18n
    tProfileGuestMode: '您当前是游客模式',
    tProfileLoginNow: '立即登录',
    tProfileLoginSync: '登录后可同步数据、享受会员折扣和更多功能',
    tProfileNoNickname: '未设置昵称',
    tProfileNoPhone: '未绑定手机',
    tProfileDeviceLabel: '设备 ID：',
    tProfileDbUserIdLabel: '用户识别 ID：',
    tProfileRemainingDays: '还剩{days}天',
    tProfileRemainingHours: '还剩{hours}小时',
    tProfileExpired: '已过期',
    tProfileScissorHairs: '剪刀发丝',
    tProfileCombHairs: '梳子发丝',
    tProfileHistory: '历史记录',
    tProfileConsumption: '消费记录',
    tProfileRecharge: '充值中心',
    tProfileMemberCenter: '会员中心',
    tProfileOnlineService: '在线客服',
    tProfileMessage: '客户留言',
    tProfileMySurprise: '我的惊喜',
    tProfileRefundApply: '退款申请',
    tProfileDeviceManage: '设备管理',
    tProfileAboutUs: '关于我们',
    tAnnouncementTitle: '公告',
    tAnnouncementAdmin: '公告管理',
    tProfileRegistered: '普通用户',
    tProfileClearData: '清除数据，重新测试（模拟新客户）',
    tProfileVipMember: 'VIP 会员',
    tProfileNormalUser: '普通用户',
    tMessageAdminTitle: '留言管理',
    tProfileCustomerAdmin: '客户档案',
    tProfileRefundAdmin: '退款权限',
    tProfileMonitor: '系统监控',
    tIndexTotal: '总发丝',
    tCommonUnknown: '未知',
    tCommonSettings: '设置',
    tCommonLogout: '退出登录',
    tCommonNotLoggedIn: '未登录',
    tCommonGuest: '游客',
    tProfileConfirmLogout: '确认退出',
    tProfileLogoutContent: '确定要退出登录吗？',
    tProfileConfirmClear: '确认清除',
    tProfileClearContent: '将清除当前账号的所有数据，重新以新客户身份体验。确定继续？',
    tProfileConfirmClearBtn: '确定清除',
    tProfileDataCleared: '数据已清除，重新登录中...',
    tProfileClearFail: '清除失败',
    tProfileSwitchSuccess: '切换成功',
    // DEACTIVATE_FIX_V1 注销账号（中文兜底，i18n 加载后覆盖）
    deactivateLoading: false,
    tProfileDeactivateAccount: '注销账号',
    tProfileDeactivateTitle: '注销账号？',
    tProfileDeactivateContent: '注销后，剩余发丝和存钱罐将作废，会员立即失效，历史记录无法恢复，同一微信无法重新登录恢复原账号。确定继续吗？',
    tProfileDeactivateConfirmTitle: '再次确认注销',
    tProfileDeactivateConfirmContent: '这是最后一步，注销后不可撤销。确定注销账号吗？',
    tProfileDeactivateConfirmBtn: '确认注销',
    tProfileDeactivateSuccess: '账号已注销',
    tProfileDeactivateFail: '注销失败'
  },

  onLoad() {
    this._loadI18n()
    this._setupLocaleListener()
  },

  onShow() {
    this._loadI18n()
    this.loadUserInfo().then(() => {
      // 用户信息加载完成后，重新渲染 i18n 文本（使用最新的 daysRemaining）
      this._loadI18n()
    })
    // 只有已登录用户才加载未读消息数，避免 401 跳转登录页
    if (wx.getStorageSync('token')) {
      this.loadChatUnreadCount()
    }
    this._updateNavTitle()
  },

  onUnload() {
    this.stopCountdownTimer()
  },

  _setupLocaleListener() {
    onLocaleChange(() => {
      this._loadI18n()
      this._updateNavTitle()
    })
  },

  _updateNavTitle() {
    const app = getApp()
    app.setNavTitle(this, 'tabBar.profile')
  },

  _loadI18n() {
    const app = getApp()
    const t = (key) => app.t(key)
    const userInfo = this.data.userInfo || {}
    const days = this.data.daysRemaining
    const hours = this.data.hoursRemaining

    this.setData({
      tProfileGuestMode: t('profile.guestMode'),
      tProfileLoginNow: t('profile.loginNow'),
      tProfileLoginSync: t('profile.loginSync'),
      tProfileNoNickname: t('profile.noNickname'),
      tProfileNoPhone: t('profile.noPhone'),
      tProfileDeviceLabel: t('profile.deviceLabel'),
      tProfileDbUserIdLabel: t('profile.dbUserIdLabel'),
      tProfileRemainingDays: t('profile.remainingDays').replace('{days}', String(days)),
      tProfileRemainingHours: t('profile.remainingHours').replace('{hours}', String(hours)),
      tProfileExpired: t('profile.expired'),
      tProfileScissorHairs: t('profile.scissorHairs'),
      tProfileCombHairs: t('profile.combHairs'),
      tProfileHistory: t('profile.history'),
      tProfileConsumption: t('profile.consumption'),
      tProfileRecharge: t('profile.recharge'),
      tProfileMemberCenter: t('profile.memberCenter'),
      tProfileOnlineService: t('profile.onlineService'),
      tProfileMessage: t('profile.message'),
      tProfileMySurprise: t('profile.mySurprise'),
      tProfileRefundApply: t('profile.refundApply'),
      tProfileDeviceManage: t('profile.deviceManage'),
      tProfileAboutUs: t('profile.aboutUs'),
      tAnnouncementTitle: t('announcement.title'),
      tAnnouncementAdmin: t('announcement.adminTitle'),
      tProfileRegistered: t('profile.registered'),
      tProfileClearData: t('profile.clearData'),
      tProfileVipMember: t('profile.vipMember'),
      tProfileNormalUser: t('profile.registered'),
      tMessageAdminTitle: t('messageAdmin.title'),
      tProfileCustomerAdmin: t('customerAdmin.title'),
      tProfileRefundAdmin: t('refundAdmin.title'),
      tProfileMonitor: t('monitor.title'),
      tIndexTotal: t('index.total'),
      tCommonUnknown: t('common.unknown'),
      tCommonSettings: t('common.settings'),
      tCommonLogout: t('common.logout'),
      tCommonNotLoggedIn: t('common.notLoggedIn'),
      tCommonGuest: t('common.guest'),
      tCommonConfirm: t('common.confirm'),
      tCommonCancel: t('common.cancel'),
      tProfileConfirmLogout: t('profile.confirmLogout'),
      tProfileLogoutContent: t('profile.logoutContent'),
      tProfileConfirmClear: t('profile.confirmClear'),
      tProfileClearContent: t('profile.clearContent'),
      tProfileConfirmClearBtn: t('profile.confirmClearBtn'),
      tProfileDataCleared: t('profile.dataCleared'),
      tProfileClearFail: t('profile.clearFail'),
      tProfileSwitchSuccess: t('profile.switchSuccess'),
      // DEACTIVATE_FIX_V1 无 key 时回退中文兜底（t 缺 key 返回 key 本身）
      tProfileDeactivateAccount: t('profile.deactivateAccount') === 'profile.deactivateAccount' ? '注销账号' : t('profile.deactivateAccount'),
      tProfileDeactivateTitle: t('profile.deactivateTitle') === 'profile.deactivateTitle' ? '注销账号？' : t('profile.deactivateTitle'),
      tProfileDeactivateContent: t('profile.deactivateContent') === 'profile.deactivateContent' ? this.data.tProfileDeactivateContent : t('profile.deactivateContent'),
      tProfileDeactivateConfirmTitle: t('profile.deactivateConfirmTitle') === 'profile.deactivateConfirmTitle' ? '再次确认注销' : t('profile.deactivateConfirmTitle'),
      tProfileDeactivateConfirmContent: t('profile.deactivateConfirmContent') === 'profile.deactivateConfirmContent' ? '这是最后一步，注销后不可撤销。确定注销账号吗？' : t('profile.deactivateConfirmContent'),
      tProfileDeactivateConfirmBtn: t('profile.deactivateConfirmBtn') === 'profile.deactivateConfirmBtn' ? '确认注销' : t('profile.deactivateConfirmBtn'),
      tProfileDeactivateSuccess: t('profile.deactivateSuccess') === 'profile.deactivateSuccess' ? '账号已注销' : t('profile.deactivateSuccess'),
      tProfileDeactivateFail: t('profile.deactivateFail') === 'profile.deactivateFail' ? '注销失败' : t('profile.deactivateFail')
    })
  },

  /**
   * 加载用户信息
   */
  async loadUserInfo() {
    try {
      const res = await refreshUserInfo()

      if (res.success && res.user) {
        const userInfo = res.user
        const isPremium = typeof userInfo.is_vip === 'boolean' ? userInfo.is_vip : (userInfo.member_level === 'vip' && (!userInfo.member_expire_at || new Date(userInfo.member_expire_at) > new Date()))
        // ADMIN_ISO_V1 三标志分开认后端下发：is_admin 只看白名单（管理员菜单），
        // is_developer 开关控制（开发者特权），is_experiment 开关控制（实验面板）
        const isAdmin = userInfo.is_admin === true
        const isDeveloper = userInfo.is_developer === true
        const isExperiment = userInfo.is_experiment === true  // EXPERIMENT_V1 后端下发，不写死ID
        const totalHairs = (userInfo.scissor_hairs || 0) + (userInfo.comb_hairs || 0)

        // 计算剩余天数和小时数
        let daysRemaining = 0
        let hoursRemaining = 0
        if (isPremium && userInfo.member_expire_at) {
          const expireTime = new Date(userInfo.member_expire_at)
          const now = new Date()
          const diffTime = expireTime - now
          daysRemaining = Math.floor(diffTime / (1000 * 60 * 60 * 24))
          hoursRemaining = Math.floor((diffTime % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60))
        }

        this.setData({
          userInfo: userInfo,
          isPremium: isPremium,
          isAdmin: isAdmin,
          isDeveloper: isDeveloper,
          isExperiment: isExperiment,
          memberLevelName: isPremium ? getApp().t('member.companionVip') : (userInfo.member_level === 'vip' ? '过期会员' : this.data.tProfileNormalUser),
          totalHairs: totalHairs,
          daysRemaining: daysRemaining > 0 ? daysRemaining : 0,
          hoursRemaining: hoursRemaining > 0 ? hoursRemaining : 0,
          refundEnabled: userInfo.refund_enabled || false
        })

        // 启动倒计时
        this.startCountdownTimer()
      } else {
        // 未登录，显示默认状态（不跳转登录页）
        this.setData({
          userInfo: {},
          isPremium: false,
          isAdmin: false,
          isDeveloper: false,
          isExperiment: false,
          memberLevelName: this.data.tCommonGuest,
          totalHairs: 0,
          daysRemaining: 0,
          hoursRemaining: 0,
          refundEnabled: false
        })
      }
    } catch (e) {
      console.error('加载用户信息失败:', e)
      // 未登录，显示默认状态（不跳转登录页）
      this.setData({
        userInfo: {},
        isPremium: false,
        isAdmin: false,
        isDeveloper: false,
        isExperiment: false,
        memberLevelName: this.data.tCommonGuest,
        totalHairs: 0,
        daysRemaining: 0,
        hoursRemaining: 0,
        refundEnabled: false
      })
    }
  },

  /**
   * 启动倒计时定时器
   */
  startCountdownTimer() {
    this.stopCountdownTimer()
    this.countdownTimer = setInterval(() => {
      this.updateCountdown()
    }, 60 * 60 * 1000) // 每小时更新一次
  },

  /**
   * 停止倒计时定时器
   */
  stopCountdownTimer() {
    if (this.countdownTimer) {
      clearInterval(this.countdownTimer)
      this.countdownTimer = null
    }
  },

  /**
   * 更新倒计时显示
   */
  updateCountdown() {
    const userInfo = this.data.userInfo
    if (!userInfo || !userInfo.member_expire_at) return

    const expireTime = new Date(userInfo.member_expire_at)
    const now = new Date()
    const diffTime = expireTime - now

    if (diffTime <= 0) {
      this.setData({ daysRemaining: 0, hoursRemaining: 0 })
      return
    }

    const daysRemaining = Math.floor(diffTime / (1000 * 60 * 60 * 24))
    const hoursRemaining = Math.floor((diffTime % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60))

    this.setData({
      daysRemaining: daysRemaining > 0 ? daysRemaining : 0,
      hoursRemaining: hoursRemaining > 0 ? hoursRemaining : 0
    })

    // 更新 i18n 文本
    this._loadI18n()
  },


  /**
   * 跳转到登录页
   */
  goToLogin() {
    wx.navigateTo({
      url: '/pages/login/login'
    })
  },

  /**
   * 跳转到历史记录
   */
  goToHistory() {
    if (!requireLogin()) {
      return
    }

    // 检查会员权限
    if (!checkPremium(true)) {
      return
    }

    wx.navigateTo({
      url: '/pages/history/history'
    })
  },

  /**
   * 跳转到短剧历史
   */
  goToDramaHistory() {
    if (!requireLogin()) {
      return
    }

    wx.navigateTo({
      url: '/pages/drama-history/drama-history'
    })
  },

  /**
   * 跳转到消费记录
   */
  goToConsumption() {
    if (!requireLogin()) {
      return
    }

    wx.navigateTo({
      url: '/pages/consumption/consumption'
    })
  },

  /**
   * 跳转到充值中心
   */
  goToBalance() {
    if (!requireLogin()) {
      return
    }

    wx.navigateTo({
      url: '/pages/balance/balance'
    })
  },

  /**
   * 跳转到会员中心
   */
  goToMember() {
    if (!requireLogin()) {
      return
    }

    wx.navigateTo({
      url: '/pages/member/member'
    })
  },

  /**
   * 跳转到关于我们
   */
  goToAbout() {
    wx.navigateTo({
      url: '/pages/about/about'
    })
  },

  /**
   * 跳转到设备管理（游客和登录用户都可访问）
   */
  goToDevice() {
    wx.navigateTo({
      url: '/pages/device/device'
    })
  },

  /**
   * 跳转到设置
   */
  goToSettings() {
    if (!requireLogin()) {
      return
    }

    wx.navigateTo({
      url: '/pages/settings/settings'
    })
  },

  /**
   * 跳转到在线客服
   */
  goToChat() {
    wx.navigateTo({
      url: '/pages/chat/chat'
    })
  },

  /**
   * 加载聊天未读数
   */
  async loadChatUnreadCount() {
    try {
      const count = await getUnreadCount()
      this.setData({ chatUnreadCount: count || 0 })
    } catch (e) {
      // 静默失败，不影响主功能
    }
  },

  /**
   * 跳转到客户留言
   */
  goToMessage() {
    wx.navigateTo({
      url: '/pages/message/message'
    })
  },

  /**
   * 跳转到客户档案（管理员功能，ADMIN_ISO_V1 认 is_admin）
   */
  goToAnnouncement() { wx.navigateTo({ url: '/pages/announcement/announcement' }) }, // ANNOUNCE_V1
  goToAnnouncementAdmin() { wx.navigateTo({ url: '/pages/announcement/announcement?admin=1' }) }, // ANNOUNCE_FIX_V1

  goToCustomerAdmin() {
    wx.navigateTo({
      url: '/pages/customer-admin/customer-admin'
    })
  },

  /**
   * 跳转到留言管理（管理员功能，ADMIN_ISO_V1 认 is_admin）
   */
  goToMessageAdmin() {
    wx.navigateTo({
      url: '/pages/message-admin/message-admin'
    })
  },

  /**
   * 跳转到退款权限管理（管理员功能，ADMIN_ISO_V1 认 is_admin）
   */
  goToRefundAdmin() {
    wx.navigateTo({
      url: '/pages/refund-admin/refund-admin'
    })
  },

  /**
   * 跳转到系统监控（管理员功能，ADMIN_ISO_V1 认 is_admin）
   */
  goToMonitor() {
    wx.navigateTo({
      url: '/pages/monitor/monitor'
    })
  },

  /**
   * 跳转到我的惊喜（推广返佣）
   */
  goToReferral() {
    wx.navigateTo({
      url: '/pages/referral/referral'
    })
  },

  /**
   * 跳转到退款申请
   */
  goToRefund() {
    wx.navigateTo({
      url: '/pages/refund/refund'
    })
  },

  /**
   * 退出登录
   */
  handleLogout() {
    wx.showModal({
      title: this.data.tProfileConfirmLogout,
      content: this.data.tProfileLogoutContent,
      confirmText: this.data.tCommonConfirm,
      cancelText: this.data.tCommonCancel,
      success: (res) => {
        if (res.confirm) {
          logout()
        }
      }
    })
  },

  /**
   * DEACTIVATE_FIX_V1 注销账号：双重确认（ADMIN_ISO_V1 管理员/开发者/实验账号入口不显示，后端亦拒绝）
   */
  handleDeactivate() {
    if (this.data.deactivateLoading || this.data.isAdmin || this.data.isDeveloper || this.data.isExperiment) return
    wx.showModal({
      title: this.data.tProfileDeactivateTitle,
      content: this.data.tProfileDeactivateContent,
      confirmText: this.data.tCommonConfirm,
      cancelText: this.data.tCommonCancel,
      confirmColor: '#e64340',
      success: (res) => {
        if (!res.confirm) return
        wx.showModal({
          title: this.data.tProfileDeactivateConfirmTitle,
          content: this.data.tProfileDeactivateConfirmContent,
          confirmText: this.data.tProfileDeactivateConfirmBtn,
          cancelText: this.data.tCommonCancel,
          confirmColor: '#e64340',
          success: (res2) => {
            if (res2.confirm) this.doDeactivate()
          }
        })
      }
    })
  },

  async doDeactivate() {
    if (this.data.deactivateLoading) return
    this.setData({ deactivateLoading: true })
    try {
      const res = await post('/api/account/confirm-deactivate', {})
      if (res && res.success === false) {
        throw { error: res.error || this.data.tProfileDeactivateFail }
      }
      console.log('DEACTIVATE_FIX_V1 注销成功，清理本地状态')
      this._clearAfterDeactivate()
      wx.showToast({ title: this.data.tProfileDeactivateSuccess, icon: 'success', duration: 1500 })
      // 落登录页：该页不自动游客登录，不会立刻被后端 403 拦截刷屏
      setTimeout(() => wx.reLaunch({ url: '/pages/login/login' }), 1200)
    } catch (e) {
      if (e && e.code === 'ACCOUNT_DEACTIVATED') {
        // 已注销：request.js 已清认证并弹一次提示，这里只清理落登录页
        console.log('DEACTIVATE_FIX_V1 账号已注销，落登录页')
        this._clearAfterDeactivate()
        setTimeout(() => wx.reLaunch({ url: '/pages/login/login' }), 2000)
      } else {
        wx.showToast({ title: (e && e.error) || this.data.tProfileDeactivateFail, icon: 'none', duration: 3000 })
      }
    } finally {
      this.setData({ deactivateLoading: false })
    }
  },

  _clearAfterDeactivate() {
    wx.removeStorageSync('token')
    wx.removeStorageSync('user_info')
    wx.removeStorageSync('userInfo')
    wx.removeStorageSync('pending_orders')
    const app = getApp()
    if (app && app.globalData) {
      app.globalData.token = null
      app.globalData.userInfo = null
      app.globalData.isPremium = false
      app.globalData.accountDeactivated = true
    }
    this.setData({ userInfo: {}, isPremium: false, totalHairs: 0 })
  },

  /**
   * 清除数据重新测试（模拟新客户）
   */
  onResetForTest() {
    wx.showModal({
      title: this.data.tProfileConfirmClear,
      content: this.data.tProfileClearContent,
      confirmText: this.data.tProfileConfirmClearBtn,
      cancelText: this.data.tCommonCancel,
      confirmColor: '#ff4d4f',
      success: (res) => {
        if (res.confirm) {
          this.doResetForTest()
        }
      }
    })
  },

  async doResetForTest() {
    this.setData({ resetLoading: true })

    try {
      // 1. 调用后端删除当前用户数据
      const app = getApp()
      const token = app.globalData.token || wx.getStorageSync('token')

      console.log('开始清除测试数据...')
      console.log('当前 token:', token ? token.substring(0, 20) + '...' : '无')

      if (token) {
        await new Promise((resolve, reject) => {
          const fullUrl = API_BASE_URL + '/api/dev/reset-test-user'
          console.log('调用后端删除接口:', fullUrl)

          wx.request({
            url: fullUrl,
            method: 'POST',
            header: {
              'Content-Type': 'application/json',
              'Authorization': `Bearer ${token}`
            },
            success: (res) => {
              console.log('后端删除用户返回:', res.statusCode, res.data)
              if (res.statusCode === 200) {
                resolve(res.data)
              } else {
                reject(new Error(`后端删除失败: ${res.statusCode} - ${JSON.stringify(res.data)}`))
              }
            },
            fail: (err) => reject(new Error(`网络请求失败: ${JSON.stringify(err)}`))
          })
        })
      } else {
        console.warn('没有 token，跳过删除后端用户数据')
      }

      // 2. 清除本地存储和全局状态
      console.log('清除本地存储...')
      wx.removeStorageSync('token')
      wx.removeStorageSync('user_info')
      wx.removeStorageSync('userInfo')
      wx.removeStorageSync('pending_orders')
      app.globalData.token = null
      app.globalData.userInfo = null
      app.globalData.isPremium = false

      wx.showToast({
        title: getApp().t('profile.dataCleared'),
        icon: 'loading',
        duration: 2000
      })

      // 3. 使用 wx.reLaunch 重启小程序（会重新触发 onLaunch 和 guestAutoLogin）
      setTimeout(() => {
        console.log('重启小程序...')
        wx.reLaunch({
          url: '/pages/index/index'
        })
      }, 1000)
    } catch (e) {
      console.error('清除测试数据失败:', e)
      wx.showToast({
        title: getApp().t('profile.clearFail', { msg: e.message }),
        icon: 'none',
        duration: 3000
      })
    } finally {
      this.setData({ resetLoading: false })
    }
  },

  /**
   * EXPERIMENT_V1 实验面板：设总余额（梳子卡槽，剪刀清零）
   */
  async onExperimentBalance(e) {
    const total = Number(e.currentTarget.dataset.total)
    await this._experimentCall('/api/experiment/reset-balance', { comb_hairs: total, scissor_hairs: 0 }, '余额已设为 ' + total)
  },

  onExperimentCustomInput(e) {
    this.setData({ experimentCustomBalance: e.detail.value })
  },

  async onExperimentCustomBalance() {
    const raw = String(this.data.experimentCustomBalance || '').trim()
    if (!/^\d+$/.test(raw)) {
      wx.showToast({ title: '请输入0-1000000整数', icon: 'none' })
      return
    }
    const total = Number(raw)
    if (total < 0 || total > 1000000) {
      wx.showToast({ title: '请输入0-1000000整数', icon: 'none' })
      return
    }
    await this._experimentCall('/api/experiment/reset-balance', { comb_hairs: total, scissor_hairs: 0 }, '余额已设为 ' + total)
  },

  onExperimentScissorInput(e) {
    this.setData({ experimentScissor: e.detail.value })
  },

  onExperimentCombInput(e) {
    this.setData({ experimentComb: e.detail.value })
  },

  // EXPERIMENT_V1 分别设剪刀/梳子卡槽
  async onExperimentSlots() {
    const scissorRaw = String(this.data.experimentScissor || '').trim()
    const combRaw = String(this.data.experimentComb || '').trim()
    const valid = (raw) => /^\d+$/.test(raw) && Number(raw) >= 0 && Number(raw) <= 1000000
    if (!valid(scissorRaw) || !valid(combRaw)) {
      wx.showToast({ title: '剪刀和梳子请输入0-1000000整数', icon: 'none' })
      return
    }
    const scissor = Number(scissorRaw)
    const comb = Number(combRaw)
    await this._experimentCall('/api/experiment/reset-balance', { scissor_hairs: scissor, comb_hairs: comb }, '剪刀' + scissor + ' 梳子' + comb)
  },

  async onExperimentIdentity(e) {
    const identity = e.currentTarget.dataset.identity
    await this._experimentCall('/api/experiment/identity', { identity }, '身份已切换')
  },

  onExperimentRestore() {
    wx.showModal({
      title: '一键恢复',
      content: '恢复到实验前状态（无快照时恢复默认：注册/普通/梳子264）？',
      confirmText: '恢复',
      success: (res) => {
        if (res.confirm) this._experimentCall('/api/experiment/restore', {}, '已恢复')
      }
    })
  },

  // PHONE_UNIQUE_V1 实验账号解绑自己手机号：无参调用，普通客户后端403
  onExperimentUnbindPhone() {
    if (this.data.experimentLoading) return
    wx.showModal({
      title: '解绑手机号（实验账号）',
      content: '只清除实验账号绑定的手机号，余额、历史记录和推广关系都不动；已领取的264发丝不会重发。确定解绑？',
      confirmText: '确定解绑',
      cancelText: '取消',
      confirmColor: '#ff6600',
      success: (res) => {
        if (res.confirm) this.doExperimentUnbindPhone()
      }
    })
  },

  async doExperimentUnbindPhone() {
    if (this.data.experimentLoading) return
    this.setData({ experimentLoading: true })
    try {
      const res = await post('/api/auth/unbind-phone', {})
      if (res && res.success) {
        wx.showToast({ title: res.already_unbound ? '当前未绑定手机号' : '手机号已解绑', icon: 'success' })
        await this.loadUserInfo()
      } else {
        wx.showToast({ title: (res && res.error) || '解绑失败', icon: 'none', duration: 3000 })
      }
    } catch (e) {
      // 403等后端错误由request.js透传e.error
      wx.showToast({ title: (e && e.error) || '解绑失败', icon: 'none', duration: 3000 })
    } finally {
      this.setData({ experimentLoading: false })
    }
  },

  // DEV_BALANCE_V1 开发者双卡槽自由充值/设置（仅 is_developer 显示，后端再判定）
  onDeveloperScissorInput(e) {
    this.setData({ developerScissor: e.detail.value })
  },

  onDeveloperCombInput(e) {
    this.setData({ developerComb: e.detail.value })
  },

  async onDeveloperBalance(e) {
    const mode = e.currentTarget.dataset.mode
    const scissorRaw = String(this.data.developerScissor || '').trim()
    const combRaw = String(this.data.developerComb || '').trim()
    const valid = (raw) => /^\d+$/.test(raw) && Number(raw) >= 0 && Number(raw) <= 1000000
    if (mode === 'set' && (!valid(scissorRaw) || !valid(combRaw))) {
      wx.showToast({ title: '设置时剪刀和梳子都请输入0-1000000整数', icon: 'none' })
      return
    }
    if (mode === 'add' && ((scissorRaw && !valid(scissorRaw)) || (combRaw && !valid(combRaw)) || (!scissorRaw && !combRaw))) {
      wx.showToast({ title: '请输入0-1000000整数', icon: 'none' })
      return
    }
    if (this.data.developerLoading) return
    this.setData({ developerLoading: true })
    try {
      const res = await post('/api/developer/balance', {
        mode,
        scissor_hairs: scissorRaw ? Number(scissorRaw) : 0,
        comb_hairs: combRaw ? Number(combRaw) : 0
      })
      if (res && res.success) {
        wx.showToast({ title: '剪刀' + res.scissor_hairs + '发丝 梳子' + res.comb_hairs + '发丝', icon: 'success' })
        await this.loadUserInfo()
      } else {
        wx.showToast({ title: (res && res.error) || '开发者充值失败', icon: 'none', duration: 3000 })
      }
    } catch (err) {
      wx.showToast({ title: (err && err.error) || '开发者充值失败（开关可能已关）', icon: 'none', duration: 3000 })
      await this.loadUserInfo()
    } finally {
      this.setData({ developerLoading: false })
    }
  },

  // DEV_MEMBER_V1 开发者会员身份切换（仅 is_developer 显示，后端再判定；只改自身）
  async onDeveloperMemberIdentity(e) {
    const identity = e.currentTarget.dataset.identity
    const labels = { member: '会员', normal: '普通用户', expired_member: '过期会员', restore: '原会员状态' }
    if (this.data.developerLoading) return
    this.setData({ developerLoading: true })
    try {
      const res = await post('/api/developer/member-identity', { identity })
      if (res && res.success) {
        wx.showToast({ title: '已切换为' + (labels[identity] || identity), icon: 'success' })
        await this.loadUserInfo()
      } else {
        wx.showToast({ title: (res && res.error) || '身份切换失败', icon: 'none', duration: 3000 })
      }
    } catch (err) {
      wx.showToast({ title: (err && err.error) || '身份切换失败（开关可能已关）', icon: 'none', duration: 3000 })
      await this.loadUserInfo()
    } finally {
      this.setData({ developerLoading: false })
    }
  },

  async _experimentCall(url, data, okTitle) {
    if (this.data.experimentLoading) return
    this.setData({ experimentLoading: true })
    try {
      const res = await post(url, data)
      if (res && res.success) {
        wx.showToast({ title: okTitle, icon: 'success' })
        await this.loadUserInfo()
      } else {
        wx.showToast({ title: (res && res.error) || '实验操作失败', icon: 'none' })
      }
    } catch (e) {
      wx.showToast({ title: (e && e.error) || '实验操作失败（开关可能已关）', icon: 'none' })
      await this.loadUserInfo()
    } finally {
      this.setData({ experimentLoading: false })
    }
  }
})

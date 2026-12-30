// pages/balance/balance.js
import { getUserInfo } from '../../api/user.js'
import { createVirtualPayOrder, getVirtualPayOrderStatus, requestVirtualPay, refreshSessionKey, notifyVirtualPaySuccess } from '../../api/payment.js'
import { getVirtualGoodsKey } from '../../utils/platform.js'
import { onLocaleChange } from '../../utils/i18n.js'
import { refreshUserInfo } from '../../utils/auth.js'
import { ensurePhoneBound } from '../../utils/phoneGate.js'

const app = getApp()

Page({
  data: {
    scissorHairs: 0,
    combHairs: 0,
    totalHairs: 0,
    selectedAmount: null,
    currentOrderNo: null,
    isVip: false,
    // i18n
    tBalanceScissorHairs: '剪刀发丝',
    tBalanceCombHairs: '梳子发丝',
    tBalanceTotal: '总发丝',
    tBalanceSelectAmount: '选择充值金额',
    tBalanceRecommended: '推荐',
    tBalancePayNow: '立即支付',
    tBalanceRechargeDesc: '充值说明：',
    tBalanceRechargeTip1: '充值后发丝立即到账',
    tBalanceRechargeTip2: '剪刀槽发丝优先消费',
    tBalanceRechargeTip3: '如有疑问请联系客服',
    tBalancePleaseSelectAmount: '请选择充值金额',
    tBalanceCreatingOrder: '创建订单中...',
    tBalanceDevModePaySuccess: '开发者模式：充值 {amount} 元成功，头发丝已到账',
    tBalanceSimulatedPay: '模拟支付',
    tBalanceGetPayParamsFail: '获取虚拟支付参数失败',
    tBalancePaySuccess: '支付成功',
    tBalancePayFail: '支付失败',
    tBalancePayCancel: '已取消支付',
    tBalancePayTimeout: '支付处理超时',
    tBalanceQueryFail: '查询订单失败',
    tBalanceProcessing: '处理中...',
    tBalanceCreateOrderFail: '创建订单失败',
    tBalanceVirtualPayFail: '调起支付失败',
    tBalanceVirtualPayTitle: '微信虚拟支付',
    tBalanceVirtualPayNotice: '本商品为虚拟商品，通过微信官方虚拟支付购买',
    tBalanceVipDiscount: '会员专享优惠',
    tBalanceVirtualPay: '虚拟支付',
    tBalanceVirtualPayHint: '通过微信官方虚拟支付完成购买',
    tBalanceHairsNormal10: '',
    tBalanceHairsNormal20: '',
    tBalanceHairsNormal50: '',
    tBalanceHairsNormal100: '',
    tBalanceHairsVip10: '',
    tBalanceHairsVip20: '',
    tBalanceHairsVip50: '',
    tBalanceHairsVip100: ''
  },

  onLoad() {
    this._loadI18n()
    this._setupLocaleListener()
    app.setNavTitle(this, 'balance.title')
    this.loadUserInfo()
  },

  onShow() {
    this._loadI18n()
    app.setNavTitle(this, 'balance.title')
    this.loadUserInfo()
  },

  _setupLocaleListener() {
    onLocaleChange(() => {
      this._loadI18n()
      app.setNavTitle(this, 'balance.title')
    })
  },

  _loadI18n() {
    const t = (key) => app.t(key)
    const amount = this.data.selectedAmount || 0

    this.setData({
      tBalanceScissorHairs: t('profile.scissorHairs'),
      tBalanceCombHairs: t('profile.combHairs'),
      tBalanceTotal: t('index.total'),
      tBalanceSelectAmount: t('balance.selectAmount'),
      tBalanceRecommended: t('balance.recommended'),
      tBalancePayNow: t('balance.payNow'),
      tBalanceRechargeDesc: t('balance.rechargeDesc'),
      tBalanceRechargeTip1: t('balance.rechargeTip1'),
      tBalanceRechargeTip2: t('balance.rechargeTip2'),
      tBalanceRechargeTip3: t('balance.rechargeTip3'),
      tBalancePleaseSelectAmount: t('balance.pleaseSelectAmount'),
      tBalanceCreatingOrder: t('balance.creatingOrder'),
      tBalanceDevModePaySuccess: t('balance.devModePaySuccess').replace('{amount}', String(amount)),
      tBalanceSimulatedPay: t('balance.simulatedPay'),
      tBalanceGetPayParamsFail: t('balance.getPayParamsFail'),
      tBalancePaySuccess: t('balance.paySuccess'),
      tBalancePayFail: t('balance.payFail'),
      tBalancePayCancel: t('balance.payCancel'),
      tBalancePayTimeout: t('balance.payTimeout'),
      tBalanceQueryFail: t('balance.queryFail'),
      tBalanceProcessing: t('balance.processing'),
      tBalanceCreateOrderFail: t('balance.createOrderFail'),
      tBalanceVirtualPayFail: t('balance.virtualPayFail'),
      tBalanceVirtualPayTitle: t('balance.virtualPayTitle'),
      tBalanceVirtualPayNotice: t('balance.virtualPayNotice'),
      tBalanceVipDiscount: t('balance.vipDiscount'),
      tBalanceVirtualPay: t('balance.virtualPay'),
      tBalanceVirtualPayHint: t('balance.virtualPayHint'),
      tBalanceHairsNormal10: t('balance.hairsNormal10'),
      tBalanceHairsNormal20: t('balance.hairsNormal20'),
      tBalanceHairsNormal50: t('balance.hairsNormal50'),
      tBalanceHairsNormal100: t('balance.hairsNormal100'),
      tBalanceHairsVip10: t('balance.hairsVip10'),
      tBalanceHairsVip20: t('balance.hairsVip20'),
      tBalanceHairsVip50: t('balance.hairsVip50'),
      tBalanceHairsVip100: t('balance.hairsVip100')
    })
  },

  /**
   * 加载用户信息
   */
  async loadUserInfo() {
    try {
      const res = await getUserInfo()

      if (res.success) {
        const userInfo = res.user
        const totalHairs = (userInfo.scissor_hairs || 0) + (userInfo.comb_hairs || 0)

        this.setData({
          scissorHairs: userInfo.scissor_hairs || 0,
          combHairs: userInfo.comb_hairs || 0,
          totalHairs: totalHairs,
          isVip: userInfo.member_level === 'vip' && !userInfo.is_member_expired
        })
      }
    } catch (e) {
      console.error('加载用户信息失败:', e)
    }
  },

  /**
   * 手动刷新余额
   */
  async refreshBalance() {
    wx.showLoading({ title: '刷新中...' })
    await this.loadUserInfo()
    wx.hideLoading()
    wx.showToast({ title: '刷新成功', icon: 'success' })
  },

  /**
   * 选择充值金额
   */
  selectAmount(e) {
    const amount = parseInt(e.currentTarget.dataset.amount)
    this.setData({ selectedAmount: amount })
  },

  /**
   * 创建订单并支付
   */
  async createOrder() {
    const amount = this.data.selectedAmount

    if (!amount) {
      wx.showToast({
        title: this.data.tBalancePleaseSelectAmount,
        icon: 'none'
      })
      return
    }

    // PHONE_GATE_V1 充值前查手机号（刷新最新状态；开发者/实验豁免），未绑弹窗引导
    try {
      const r = await refreshUserInfo()
      if (!ensurePhoneBound(r && r.success ? r.user : undefined)) return
    } catch (e) {
      if (!ensurePhoneBound()) return
    }

    try {
      wx.showLoading({ title: this.data.tBalanceCreatingOrder })
      await this.handleVirtualPay(amount)
    } catch (e) {
      console.error('创建订单失败:', e)
      wx.hideLoading()
      // PHONE_GATE_V1 后端 PHONE_REQUIRED 已弹窗引导，不再叠 toast
      if (e && e.phoneRequiredShown) return
      wx.showToast({
        title: e.error || e.message || this.data.tBalanceCreateOrderFail,
        icon: 'none'
      })
    }
  },

  /**
   * 处理虚拟支付（全平台统一）
   */
  async handleVirtualPay(amount) {
    await this.handleVirtualPayFlow(amount)
  },

  /**
   * 虚拟支付流程
   */
  async handleVirtualPayFlow(amount) {
    const goodsKey = getVirtualGoodsKey('recharge', amount)

    // 开发者工具使用沙箱环境（env=1），真机使用正式环境（env=0）
    const env = require('../../utils/platform.js').isDevTools() ? 1 : 0

    // ENTRY_FIX_V1: 先刷新服务端登录态缓存，下单不回传 session_key
    await refreshSessionKey()
    const orderRes = await createVirtualPayOrder('recharge', amount, goodsKey, env)

    if (!orderRes.success) {
      throw new Error(orderRes.error || app.t('balance.createOrderFail'))
    }

    const orderNo = orderRes.order_no
    this.setData({ currentOrderNo: orderNo })

    if (orderRes.is_developer_mode) {
      wx.hideLoading()
      wx.showModal({
        title: this.data.tBalanceSimulatedPay,
        content: this.data.tBalanceDevModePaySuccess.replace('{amount}', String(amount)),
        showCancel: false,
        success: () => {
          this.loadUserInfo()
        }
      })
      return
    }

    const payParams = orderRes.virtual_pay_params
    if (!payParams) {
      throw new Error(this.data.tBalanceGetPayParamsFail)
    }

    wx.hideLoading()

    try {
      const payResult = await requestVirtualPay(payParams)
      console.log('虚拟支付结果:', payResult)

      // 支付成功后，通知后端
      if (payResult && payResult.success) {
        try {
          const transactionId = payResult.data && payResult.data.transactionId ? payResult.data.transactionId : null
          await notifyVirtualPaySuccess(orderNo, transactionId)
          console.log('已通知后端支付成功')
        } catch (notifyErr) {
          console.error('通知后端支付成功失败:', notifyErr)
        }
      }

      this.checkVirtualPayOrderStatus(orderNo)
    } catch (err) {
      console.error('调起虚拟支付失败:', err)
      wx.showToast({
        title: this.data.tBalanceVirtualPayFail,
        icon: 'none'
      })
    }
  },

  /**
   * 查询虚拟支付订单状态
   */
  async checkVirtualPayOrderStatus(orderNo) {
    wx.showLoading({ title: this.data.tBalanceProcessing })

    let count = 0
    const maxCount = 60  // 延长到 60 次（120 秒）
    const timer = setInterval(async () => {
      count++

      try {
        const res = await getVirtualPayOrderStatus(orderNo)

        if (res.success) {
          const paymentStatus = res.payment_status

          if (paymentStatus === 'success') {
            clearInterval(timer)
            wx.hideLoading()

            wx.showToast({
              title: this.data.tBalancePaySuccess,
              icon: 'success'
            })

            setTimeout(() => {
              this.loadUserInfo()
            }, 1500)

          } else if (paymentStatus === 'failed' || paymentStatus === 'cancelled') {
            clearInterval(timer)
            wx.hideLoading()

            wx.showToast({
              title: paymentStatus === 'failed' ? this.data.tBalancePayFail : this.data.tBalancePayCancel,
              icon: 'none'
            })

          } else if (count >= maxCount) {
            clearInterval(timer)
            wx.hideLoading()

            // 超时后提示用户可以稍后查看或手动刷新
            wx.showModal({
              title: '支付处理中',
              content: '支付结果确认中，请稍后在"我的"页面查看余额，或下拉刷新',
              showCancel: false,
              confirmText: '知道了'
            })
          }
        }

      } catch (e) {
        clearInterval(timer)
        wx.hideLoading()
        console.error('查询虚拟支付订单状态失败:', e)
        wx.showToast({
          title: this.data.tBalanceQueryFail,
          icon: 'none'
        })
      }
    }, 2000)
  }
})

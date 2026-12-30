// pages/referral/referral.js
const { post, get } = require('../../utils/request.js')
const { onLocaleChange } = require('../../utils/i18n.js')
const { buildSharePath, buildShareQuery, cacheOwnReferralCode, ensureOwnReferralCode, enableShareMenu, getShareTitle } = require('../../utils/share.js')
const { refreshUserInfo } = require('../../utils/auth.js')
const { ensurePhoneBound } = require('../../utils/phoneGate.js')

const app = getApp()

Page({
  data: {
    qrcodeUrl: '',
    qrcodeProxyUrl: '',
    qrcodeLocalPath: '',
    referralCode: '',
    shareText: '',
    balance: 0,
    totalEarnings: 0,
    referralCount: 0,
    progress: 0,
    localUnlocked: false,
    cashUnlocked: false,
    commissionHistory: [],
    minThreshold: 10,
    isBarberShop: false,
    showConsumeModal: false,
    consumeAmount: '',
    consumeLoading: false,
    showWithdrawModal: false,
    withdrawAmount: '',
    withdrawLoading: false,
    // i18n
    // i18n - WXML UI
    tReferralTitle: '我的惊喜',
    tCommonCancel: '取消',
    tReferralTipText: '朋友绑手机号注册，双方各得176发丝；朋友充值或开通会员，你得实付5%现金佣金。',
    tReferralRuleTitle: '推广规则',
    tReferralRule1: '拉新奖励：朋友绑手机号注册，双方各得176发丝（额外叠加新客户440发丝）',
    tReferralRule2: '消费佣金：朋友充值/会员实付，你得5%现金佣金，累计满10元可提现，退款扣回对应佣金',
    tReferralRule3: '理发师店家：管理员开通后用专属码推广，客户实付得5%，累计满100元可提现，退款扣回',
    tReferralShopBadge: '理发师店家渠道',
    tReferralQrcodeCardTitle: '营销二维码',
    tReferralLoadQrcodeHint: '点击加载推广二维码',
    tReferralSaveQrcode: '保存二维码',
    tReferralShareToFriend: '分享给好友',
    tReferralLongPressTip: '长按图片也可保存到相册',
    tReferralPiggyBank: '存钱罐',
    tReferralTotalEarnings: '累计收益：',
    tReferralRefCount: '推广人数：',
    tReferralPeople: '人',
    tReferralLocalConsumption: '本地消费',
    tReferralAvailable: '可用',
    tReferralLocked: '未解锁',
    tReferralUseBalanceDesc: '用余额购买发丝',
    tReferralCashWithdraw: '提成现金',
    tReferralWithdrawDesc: '提现到微信零钱',
    tReferralCommissionDetail: '佣金明细',
    tReferralEmptyCommission: '暂无佣金记录',
    tReferralEmptyCommissionHint: '朋友充值或开通会员后，实付5%佣金明细将在此显示；退款扣回也会显示',
    tReferralConsumeModalTitle: '购买发丝',
    tReferralConsumeAmountLabel: '消费金额（元）',
    tReferralConsumePlaceholder: '请输入金额',
    tReferralExchangeRate: '兑换比例：1元 = 100发丝',
    tReferralConfirmPurchase: '确认购买',
    tReferralWithdrawModalTitle: '提现到微信零钱',
    tReferralWithdrawAmountLabel: '提现金额（元）',
    tReferralWithdrawPlaceholder: '请输入金额（最低1元）',
    tReferralWithdrawInfo: '提现将到账您的微信零钱，预计即时到账',
    tReferralConfirmWithdraw: '确认提现',
    tReferralUnknownUser: '未知用户',
    tReferralJustNow: '刚刚',
    tReferralMinutesAgo: '{mins}分钟前',
    tReferralHoursAgo: '{hours}小时前',
    tReferralDaysAgo: '{days}天前',
    tReferralDateFormat: '{month}月{day}日',
    tReferralLoading: '加载中...',
    tReferralLoadFail: '加载失败',
    tReferralLoadQrcodeFirst: '请先加载二维码',
    tReferralSaving: '保存中...',
    tReferralNeedAlbumPermission: '需要相册权限',
    tReferralAlbumPermissionContent: '请前往设置允许微信访问相册',
    tReferralGoToSettings: '去设置',
    tReferralSaveSuccess: '保存成功',
    tReferralSavedToAlbum: '二维码已保存到相册',
    tReferralSaveFail: '保存失败',
    tReferralSaveFailContent: '请长按图片选择"保存图片"',
    tReferralImageLoadFail: '图片加载失败',
    tReferralBalanceNotEnough: '余额不足{threshold}元，无法使用',
    tReferralEnterValidAmount: '请输入有效金额',
    tReferralConsumeSuccess: '购买成功，获得{hairs}发丝',
    tReferralConsumeFail: '消费失败',
    tReferralCashNotEnough: '余额不足{threshold}元，无法提现',
    tReferralMinWithdraw: '最低提现金额为1元',
    tReferralWithdrawing: '提现中...',
    tReferralWithdrawSuccess: '提现成功',
    tReferralWithdrawFail: '提现失败',
    tReferralShareTitle: '快来试试发型迁移AI，一键换发型！'
  },

  onLoad() {
    enableShareMenu()
    ensureOwnReferralCode()
    this._loadI18n()
    this._setupLocaleListener()
    app.setNavTitle(this, 'referral.title')
    this.loadPiggyBank()
  },

  onShow() {
    this._loadI18n()
    app.setNavTitle(this, 'referral.title')
    this.loadPiggyBank()
  },

  _setupLocaleListener() {
    onLocaleChange(() => {
      this._loadI18n()
      app.setNavTitle(this, 'referral.title')
    })
  },

  _loadI18n() {
    const t = (key) => app.t(key)
    this.setData({
      // i18n - WXML UI
      tReferralTitle: t('referral.title'),
      tCommonCancel: t('common.cancel'),
      tReferralTipText: t('referral.tipText'),
      tReferralRuleTitle: t('referral.ruleTitle'),
      tReferralRule1: t('referral.rule1'),
      tReferralRule2: t('referral.rule2'),
      tReferralRule3: t('referral.rule3'),
      tReferralShopBadge: t('referral.shopBadge'),
      tReferralQrcodeCardTitle: t('referral.qrcodeCardTitle'),
      tReferralLoadQrcodeHint: t('referral.loadQrcodeHint'),
      tReferralSaveQrcode: t('referral.saveQrcode'),
      tReferralShareToFriend: t('referral.shareToFriend'),
      tReferralLongPressTip: t('referral.longPressTip'),
      tReferralPiggyBank: t('referral.piggyBank'),
      tReferralTotalEarnings: t('referral.totalEarnings'),
      tReferralRefCount: t('referral.refCount'),
      tReferralPeople: t('referral.people'),
      tReferralLocalConsumption: t('referral.localConsumption'),
      tReferralAvailable: t('referral.available'),
      tReferralLocked: t('referral.locked'),
      tReferralUseBalanceDesc: t('referral.useBalanceDesc'),
      tReferralCashWithdraw: t('referral.cashWithdraw'),
      tReferralWithdrawDesc: t('referral.withdrawDesc'),
      tReferralCommissionDetail: t('referral.commissionDetail'),
      tReferralEmptyCommission: t('referral.emptyCommission'),
      tReferralEmptyCommissionHint: t('referral.emptyCommissionHint'),
      tReferralConsumeModalTitle: t('referral.consumeModalTitle'),
      tReferralConsumeAmountLabel: t('referral.consumeAmountLabel'),
      tReferralConsumePlaceholder: t('referral.consumePlaceholder'),
      tReferralExchangeRate: t('referral.exchangeRate'),
      tReferralConfirmPurchase: t('referral.confirmPurchase'),
      tReferralWithdrawModalTitle: t('referral.withdrawModalTitle'),
      tReferralWithdrawAmountLabel: t('referral.withdrawAmountLabel'),
      tReferralWithdrawPlaceholder: t('referral.withdrawPlaceholder'),
      tReferralWithdrawInfo: t('referral.withdrawInfo'),
      tReferralConfirmWithdraw: t('referral.confirmWithdraw'),
      tReferralUnknownUser: t('referral.unknownUser'),
      tReferralJustNow: t('referral.justNow'),
      tReferralMinutesAgo: t('referral.minutesAgo'),
      tReferralHoursAgo: t('referral.hoursAgo'),
      tReferralDaysAgo: t('referral.daysAgo'),
      tReferralDateFormat: t('referral.dateFormat'),
      tReferralLoading: t('referral.loading'),
      tReferralLoadFail: t('referral.loadFail'),
      tReferralLoadQrcodeFirst: t('referral.loadQrcodeFirst'),
      tReferralSaving: t('referral.saving'),
      tReferralNeedAlbumPermission: t('referral.needAlbumPermission'),
      tReferralAlbumPermissionContent: t('referral.albumPermissionContent'),
      tReferralGoToSettings: t('referral.goToSettings'),
      tReferralSaveSuccess: t('referral.saveSuccess'),
      tReferralSavedToAlbum: t('referral.savedToAlbum'),
      tReferralSaveFail: t('referral.saveFail'),
      tReferralSaveFailContent: t('referral.saveFailContent'),
      tReferralImageLoadFail: t('referral.imageLoadFail'),
      tReferralBalanceNotEnough: t('referral.balanceNotEnough'),
      tReferralEnterValidAmount: t('referral.enterValidAmount'),
      tReferralConsumeSuccess: t('referral.consumeSuccess'),
      tReferralConsumeFail: t('referral.consumeFail'),
      tReferralCashNotEnough: t('referral.cashNotEnough'),
      tReferralMinWithdraw: t('referral.minWithdraw'),
      tReferralWithdrawing: t('referral.withdrawing'),
      tReferralWithdrawSuccess: t('referral.withdrawSuccess'),
      tReferralWithdrawFail: t('referral.withdrawFail'),
      tReferralShareTitle: t('referral.shareTitle')
    })
  },

  async loadPiggyBank() {
    try {
      const res = await get('/api/referral/piggy-bank')
      if (res.success) {
        const threshold = res.min_threshold || 10
        const progress = Math.max(0, Math.min((res.balance / threshold) * 100, 100))

        const commissionHistory = (res.commission_history || []).map(item => ({
          ...item,
          amountText: (item.amount >= 0 ? '+¥' : '-¥') + Math.abs(item.amount).toFixed(2),
          formattedTime: this.formatTime(item.created_at),
          refereeNickname: item.referee_nickname || this.data.tReferralUnknownUser
        }))

        this.setData({
          balance: res.balance.toFixed(2),
          totalEarnings: res.total_earnings.toFixed(2),
          referralCount: res.referral_count,
          minThreshold: threshold,
          isBarberShop: !!res.is_barber_shop,
          progress: progress.toFixed(1),
          localUnlocked: res.local_consumption_unlocked,
          cashUnlocked: res.cash_withdrawal_unlocked,
          commissionHistory: commissionHistory
        })
      }
    } catch (e) {
      console.error('加载存钱罐失败:', e)
    }
  },

  formatTime(timeStr) {
    if (!timeStr) return ''
    const date = new Date(timeStr)
    const now = new Date()
    const diffMs = now - date
    const diffMins = Math.floor(diffMs / 60000)
    const diffHours = Math.floor(diffMs / 3600000)
    const diffDays = Math.floor(diffMs / 86400000)

    if (diffMins < 1) return this.data.tReferralJustNow
    if (diffMins < 60) return this.data.tReferralMinutesAgo.replace('{mins}', String(diffMins))
    if (diffHours < 24) return this.data.tReferralHoursAgo.replace('{hours}', String(diffHours))
    if (diffDays < 7) return this.data.tReferralDaysAgo.replace('{days}', String(diffDays))

    const month = date.getMonth() + 1
    const day = date.getDate()
    return this.data.tReferralDateFormat.replace('{month}', String(month)).replace('{day}', String(day))
  },

  async loadQrcode() {
    wx.showLoading({ title: this.data.tReferralLoading })
    try {
      const res = await post('/api/referral/qrcode', {})
      if (res.success) {
        const { API_BASE_URL } = require('../../utils/constants.js')
        // SHARE_ATTR_V2: 代理地址仅在正式 https 域名时使用；局域网 http
        // 不在合法域名内、真机必挂，此时直接用 OSS qrcode_url
        const isLanHttp = /^http:\/\/(192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.|localhost|127\.)/.test(API_BASE_URL)
        const proxyUrl = (!isLanHttp && /^https:\/\//.test(API_BASE_URL))
          ? `${API_BASE_URL}/api/referral/qrcode-image` : ''
        this.setData({
          qrcodeUrl: res.qrcode_url,
          qrcodeProxyUrl: proxyUrl,
          qrcodeLocalPath: '',
          referralCode: res.referral_code,
          shareText: res.share_text
        })
        // SHARE_ATTR_V1 缓存推广码供各页分享 path 带 ref
        if (res.referral_code) cacheOwnReferralCode(res.referral_code)
        this._downloadQrcodeToLocal()
      } else {
        wx.showToast({ title: res.error || this.data.tReferralLoadFail, icon: 'none' })
      }
    } catch (e) {
      wx.showToast({ title: this.data.tReferralLoadFail, icon: 'none' })
    } finally {
      wx.hideLoading()
    }
  },

  // SHARE_ATTR_V2: 先试代理（正式 https 域名），失败回退 OSS qrcode_url
  _qrcodeDownloadUrls() {
    const urls = []
    if (this.data.qrcodeProxyUrl) urls.push(this.data.qrcodeProxyUrl)
    if (this.data.qrcodeUrl && urls.indexOf(this.data.qrcodeUrl) < 0) urls.push(this.data.qrcodeUrl)
    return urls
  },

  _downloadQrcodeToLocal() {
    this.downloadQrcodeImage((err, tempFilePath) => {
      if (!err && tempFilePath) {
        this.setData({ qrcodeLocalPath: tempFilePath })
      } else {
        // 下载全失败不裂图：清本地/代理，image 回退显示 OSS qrcode_url
        console.error('[loadQrcode] 下载图片失败，回退 OSS 显示:', err)
        this.setData({ qrcodeLocalPath: '', qrcodeProxyUrl: '' })
      }
    })
  },

  onQrcodeImageError() {
    // SHARE_ATTR_V2: 本地/代理图加载失败时回退 OSS qrcode_url 显示
    if (this.data.qrcodeLocalPath || this.data.qrcodeProxyUrl) {
      this.setData({ qrcodeLocalPath: '', qrcodeProxyUrl: '' })
    }
  },

  previewQrcode() {
    const url = this.data.qrcodeLocalPath || this.data.qrcodeUrl || this.data.qrcodeProxyUrl
    wx.previewImage({
      current: url,
      urls: [url]
    })
  },

  downloadQrcode() {
    if (!this.data.qrcodeUrl) {
      wx.showToast({ title: this.data.tReferralLoadQrcodeFirst, icon: 'none' })
      return
    }

    wx.showLoading({ title: this.data.tReferralSaving })

    wx.getSetting({
      success: (res) => {
        const auth = res.authSetting['scope.writePhotosAlbum']
        if (auth === false) {
          wx.hideLoading()
          wx.showModal({
            title: this.data.tReferralNeedAlbumPermission,
            content: this.data.tReferralAlbumPermissionContent,
            confirmText: this.data.tReferralGoToSettings,
            success: (r) => { if (r.confirm) wx.openSetting() }
          })
          return
        }
        this._saveToAlbum()
      },
      fail: () => {
        this._saveToAlbum()
      }
    })
  },

  _saveToAlbum() {
    const saveFile = (filePath) => {
      wx.saveImageToPhotosAlbum({
        filePath: filePath,
        success: () => {
          wx.hideLoading()
          wx.showModal({
            title: this.data.tReferralSaveSuccess,
            content: this.data.tReferralSavedToAlbum,
            showCancel: false
          })
        },
        fail: (err) => {
          console.error('保存到相册失败:', err)
          wx.hideLoading()
          wx.showModal({
            title: this.data.tReferralSaveFail,
            content: this.data.tReferralSaveFailContent,
            showCancel: false
          })
        }
      })
    }

    if (this.data.qrcodeLocalPath) {
      saveFile(this.data.qrcodeLocalPath)
    } else {
      this.downloadQrcodeImage((err, tempFilePath) => {
        if (err) {
          console.error('下载二维码图片失败:', err)
          wx.hideLoading()
          wx.showToast({ title: this.data.tReferralImageLoadFail, icon: 'none' })
          return
        }
        saveFile(tempFilePath)
      })
    }
  },

  downloadQrcodeImage(callback) {
    // SHARE_ATTR_V2: 依次试代理与 OSS qrcode_url，任一成功即用
    const token = wx.getStorageSync('token') || ''
    const urls = this._qrcodeDownloadUrls()
    if (!urls.length) {
      callback(new Error('二维码地址为空'))
      return
    }
    const tryNext = (idx) => {
      wx.downloadFile({
        url: urls[idx],
        header: { 'Authorization': `Bearer ${token}` },
        success: (res) => {
          if (res.statusCode === 200 && res.tempFilePath) {
            callback(null, res.tempFilePath)
          } else if (idx + 1 < urls.length) {
            tryNext(idx + 1)
          } else {
            callback(new Error(`下载失败 statusCode=${res.statusCode}`))
          }
        },
        fail: (err) => {
          if (idx + 1 < urls.length) tryNext(idx + 1)
          else callback(err)
        }
      })
    }
    tryNext(0)
  },

  // PHONE_GATE_V1 钱功能点击前查手机号（刷新最新状态；开发者/实验豁免），未绑弹窗引导
  async _ensurePhoneBound() {
    try {
      const r = await refreshUserInfo()
      return ensurePhoneBound(r && r.success ? r.user : undefined)
    } catch (e) {
      return ensurePhoneBound()
    }
  },

  async goConsumeCash() {
    if (!(await this._ensurePhoneBound())) return
    if (!this.data.localUnlocked) {
      wx.showToast({ title: this.data.tReferralBalanceNotEnough.replace('{threshold}', String(this.data.minThreshold)), icon: 'none' })
      return
    }
    this.setData({ showConsumeModal: true, consumeAmount: '' })
  },

  closeConsumeModal() {
    this.setData({ showConsumeModal: false })
  },

  onConsumeInput(e) {
    this.setData({ consumeAmount: e.detail.value })
  },

  async confirmConsume() {
    const amount = parseFloat(this.data.consumeAmount)
    if (!amount || amount <= 0) {
      wx.showToast({ title: this.data.tReferralEnterValidAmount, icon: 'none' })
      return
    }

    this.setData({ consumeLoading: true })
    try {
      const res = await post('/api/referral/consume-cash', { amount })
      if (res.success) {
        wx.showToast({
          title: this.data.tReferralConsumeSuccess.replace('{hairs}', String(res.hairs_received)),
          icon: 'success'
        })
        this.setData({ showConsumeModal: false, consumeAmount: '' })
        this.loadPiggyBank()
      } else {
        wx.showToast({ title: res.error || this.data.tReferralConsumeFail, icon: 'none' })
      }
    } catch (e) {
      // PHONE_GATE_V1 后端 PHONE_REQUIRED 已弹窗引导：关本页弹窗露出引导，不再叠 toast
      if (e && e.phoneRequiredShown) {
        this.setData({ showConsumeModal: false })
        return
      }
      wx.showToast({ title: (e && e.error) || this.data.tReferralConsumeFail, icon: 'none' })
    } finally {
      this.setData({ consumeLoading: false })
    }
  },

  async goWithdraw() {
    if (!(await this._ensurePhoneBound())) return
    if (!this.data.cashUnlocked) {
      wx.showToast({ title: this.data.tReferralCashNotEnough.replace('{threshold}', String(this.data.minThreshold)), icon: 'none' })
      return
    }
    this.setData({ showWithdrawModal: true, withdrawAmount: '' })
  },

  closeWithdrawModal() {
    this.setData({ showWithdrawModal: false })
  },

  onWithdrawInput(e) {
    this.setData({ withdrawAmount: e.detail.value })
  },

  async confirmWithdraw() {
    const amount = parseFloat(this.data.withdrawAmount)
    if (!amount || amount < 1) {
      wx.showToast({ title: this.data.tReferralMinWithdraw, icon: 'none' })
      return
    }

    this.setData({ withdrawLoading: true })
    wx.showLoading({ title: this.data.tReferralWithdrawing })
    try {
      const res = await post('/api/referral/withdraw', { amount })
      wx.hideLoading()
      if (res.success) {
        wx.showToast({ title: this.data.tReferralWithdrawSuccess, icon: 'success' })
        this.setData({ showWithdrawModal: false, withdrawAmount: '' })
        this.loadPiggyBank()
      } else {
        wx.showToast({ title: res.error || this.data.tReferralWithdrawFail, icon: 'none' })
      }
    } catch (e) {
      wx.hideLoading()
      // PHONE_GATE_V1 后端 PHONE_REQUIRED 已弹窗引导：关本页弹窗露出引导，不再叠 toast
      if (e && e.phoneRequiredShown) {
        this.setData({ showWithdrawModal: false })
        return
      }
      wx.showToast({ title: (e && e.error) || this.data.tReferralWithdrawFail, icon: 'none' })
    } finally {
      this.setData({ withdrawLoading: false })
    }
  },

  stopPropagation() {},

  // SHARE_ATTR_V1 推广页分享带 ref（优先本页已拿到的码）；拿不到码照常分享
  onShareAppMessage() {
    if (this.data.referralCode) cacheOwnReferralCode(this.data.referralCode)
    return {
      title: getShareTitle(app),
      path: buildSharePath('/pages/index/index')
    }
  },

  onShareTimeline() {
    if (this.data.referralCode) cacheOwnReferralCode(this.data.referralCode)
    return {
      title: getShareTitle(app),
      query: buildShareQuery()
    }
  }
})

// pages/index/index.js
import { uploadFile } from '../../utils/request.js'
import { optionalLogin, isPremium, checkPremium, refreshUserInfo, guestLogin } from '../../utils/auth.js'
import { setRedirectUrl } from '../../utils/storage.js'
import { PRICING, SERVICE_TYPES, MODEL_VERSIONS, MODEL_VERSION_NAMES, SKETCH_STYLES, API_BASE_URL } from '../../utils/constants.js'
import { transferHair, extractHair, addSketch } from '../../api/hair.js'
import { checkBalance } from '../../api/user.js'
import { getLocale, onLocaleChange } from '../../utils/i18n.js'

const app = getApp()

const I18N_KEYS = [
  'index.comb', 'index.scissor', 'index.total', 'index.vipDiscount',
  'index.guestTip', 'index.loginMore', 'index.myAccount', 'index.deviceName',
  'index.accountId', 'index.showAfterLogin', 'index.accountIdTip',
  'index.hairstyleRef', 'index.customerPhoto', 'index.clickUpload',
  'index.processingMode', 'index.modelVersion', 'index.faceFit', 'index.keepFace',
  'index.faceFusion', 'index.sketchEffect', 'index.sketchStyle',
  'index.comprehensiveMode', 'index.stepByStepMode',
  'index.prepareFirst', 'index.step1Done',
  'index.estimatedCost', 'index.memberDiscount', 'index.hairs',
  'index.extractOnly', 'index.transferOnly', 'index.generateHair',
  'index.sketchOptimize', 'index.memberTip', 'index.upgradeNow',
  'index.processing', 'index.extracting', 'index.transferring',
  'index.sketchOptimizing',
  'index.uploadHairstyleFirst', 'index.uploadBothFirst',
  'index.enableSketchFirst', 'index.sketchSuccess', 'index.transferSuccess',
  'index.imageLoadFail', 'index.balanceNotEnough', 'index.loginPrompt',
  'index.guestBonus', 'index.normalTip1', 'index.normalTip2',
  'index.annualLimitTip', 'index.annualLimitJoke', 'index.generating',
  'index.switchToStep', 'index.switchToComprehensive',
  'index.drawingVideo', 'index.drawingVideoTip',
  'index.drawingVideoConfirm', 'index.drawingVideoProcessing', 'index.drawingVideoNoSketch'
]

Page({
  data: {
    // 余额
    scissorHairs: 0,
    combHairs: 0,
    totalHairs: 0,
    isPremium: false,
    isLoggedIn: false,

    // 账号信息（游客模式）
    accountId: '',
    deviceName: '',
    deviceId: '',

    // 图片
    hairstyleUrl: '',
    customerUrl: '',
    hairstyleHttpUrl: '',
    customerHttpUrl: '',
    resultHttpUrl: '',

    // 参数
    modelVersions: [],
    modelVersionIndex: 0,
    fusionDegree: 70,
    enableSketch: false,
    sketchStyles: [],
    sketchStyleIndex: 3,

    // 消耗
    currentCost: 0,
    allCost: 88,
    extractCost: 10,
    extractCostNormal: 20,
    transferCost: 20,
    transferCostNormal: 40,
    sketchCost: 46,
    sketchCostNormal: 88,
    drawingVideoCost: 100,
    drawingVideoCostNormal: 200,
    drawingVideoAllCost: 146,
    drawingVideoAllCostNormal: 288,

    // 状态
    processing: false,
    processingText: '',

    // 分步模式状态
    modeIndex: 0,
    modeInitialized: false,
    hasResult: false,
    resultUrl: '',
    resultTaskId: '',

    // i18n
    tIndexComb: '梳子',
    tIndexScissor: '剪刀',
    tIndexTotal: '总计',
    tIndexVipDiscount: '会员50%～80%折扣和特权',
    tIndexGuestTip: '游客体验中',
    tIndexLoginMore: '登录查看更多',
    tIndexMyAccount: '我的账号',
    tIndexDeviceName: '设备名称：',
    tIndexAccountId: '账号 ID：',
    tIndexShowAfterLogin: '登录后显示',
    tIndexAccountIdTip: '账号 ID 固定不变，换设备登录数据不丢失',
    tIndexHairstyleRef: '发型参考图',
    tIndexCustomerPhoto: '客户照片',
    tIndexClickUpload: '点击上传图片',
    tIndexAITitle: 'AI一句话生成发型',
    tIndexAIDesc: '上传照片 + 描述发型，AI自动生成',
    tIndexProcessingMode: '处理模式',
    tIndexModelVersion: '模型版本',
    tIndexFaceFusion: '脸型融合度',
    tIndexSketchEffect: '素描效果',
    tIndexSketchStyle: '素描风格',
    tIndexPrepareFirst: '准备：请先生成发型',
    tIndexStep1Done: '第一步：发型迁移完成',
    tIndexEstimatedCostPrefix: '预计消耗',
    tIndexMemberDiscount: '会员优惠',
    tIndexHairs: '发丝',
    tIndexExtractOnly: '仅提取发型',
    tIndexTransferOnly: '仅迁移发型',
    tIndexGenerateHair: '生成发型',
    tIndexSketchOptimize: '素描优化',
    tIndexMemberTip: '升级会员享受50%～80%折扣和特权',
    tIndexUpgradeNow: '立即升级',
    tIndexSwitchToStep: '已切换到分步模式',
    tIndexSwitchToComprehensive: '已切换到综合模式',
    tIndexDrawingVideo: '视频绘制',
    tIndexDrawingVideoTip: '自动完成发型迁移+素描，生成手绘视频',
    tIndexDrawingVideoConfirm: '将自动完成发型迁移和素描（淡彩风格），然后生成手绘视频，共消耗{cost}发丝，确定继续？',
    tIndexDrawingVideoProcessing: '正在生成素描...',
    tIndexDrawingVideoNoSketch: '素描生成失败，请重试',
    // i18n picker ranges
    modePickerRange: [],
    modePickerDisplay: '',
    modelVersionPickerRange: [],
    modelVersionPickerDisplay: ''
  },

  onLoad() {
    this._loadI18n()
    this._setupLocaleListener()
  },

  onShow() {
    this._loadI18n()

    setTimeout(() => {
      this.initAccountInfo()
    }, 300)

    setTimeout(() => {
      this.loadUserInfo()
    }, 1500)

    if (!this.data.modeInitialized) {
      this.setData({
        modeIndex: 0,
        enableSketch: false,
        modeInitialized: true
      })
    }
  },

  _setupLocaleListener() {
    onLocaleChange(() => {
      this._loadI18n()
      this._updateNavTitle()
    })
  },

  _updateNavTitle() {
    const app = getApp()
    app.setNavTitle(this, 'app.name')
  },

  _loadI18n() {
    const app = getApp()
    const t = (key) => app.t(key)

    this.setData({
      tIndexComb: t('index.comb'),
      tIndexScissor: t('index.scissor'),
      tIndexTotal: t('index.total'),
      tIndexVipDiscount: t('index.vipDiscount'),
      tIndexGuestTip: t('index.guestTip'),
      tIndexLoginMore: t('index.loginMore'),
      tIndexMyAccount: t('index.myAccount'),
      tIndexDeviceName: t('index.deviceName'),
      tIndexAccountId: t('index.accountId'),
      tIndexShowAfterLogin: t('index.showAfterLogin'),
      tIndexAccountIdTip: t('index.accountIdTip'),
      tIndexHairstyleRef: t('index.hairstyleRef'),
      tIndexCustomerPhoto: t('index.customerPhoto'),
      tIndexClickUpload: t('index.clickUpload'),
      tIndexAITitle: t('index.aiTitle'),
      tIndexAIDesc: t('index.aiDesc'),
      tIndexProcessingMode: t('index.processingMode'),
      tIndexModelVersion: t('index.modelVersion'),
      tIndexFaceFusion: t('index.faceFusion'),
      tIndexSketchEffect: t('index.sketchEffect'),
      tIndexSketchStyle: t('index.sketchStyle'),
      tIndexPrepareFirst: t('index.prepareFirst'),
      tIndexStep1Done: t('index.step1Done'),
      tIndexEstimatedCostPrefix: t('index.estimatedCost').replace(': {cost}发丝', '').replace(': {cost} hairs', ''),
      tIndexMemberDiscount: t('index.memberDiscount'),
      tIndexHairs: t('index.hairs'),
      tIndexExtractOnly: t('index.extractOnly'),
      tIndexTransferOnly: t('index.transferOnly'),
      tIndexGenerateHair: t('index.generateHair'),
      tIndexSketchOptimize: t('index.sketchOptimize'),
      tIndexMemberTip: t('index.memberTip'),
      tIndexUpgradeNow: t('index.upgradeNow'),
      tIndexSwitchToStep: t('index.switchToStep'),
      tIndexSwitchToComprehensive: t('index.switchToComprehensive'),
      tIndexDrawingVideo: t('index.drawingVideo'),
      tIndexDrawingVideoTip: t('index.drawingVideoTip'),
      tIndexDrawingVideoConfirm: t('index.drawingVideoConfirm'),
      tIndexDrawingVideoProcessing: t('index.drawingVideoProcessing'),
      tIndexDrawingVideoNoSketch: t('index.drawingVideoNoSketch'),
      modePickerRange: [t('index.comprehensiveMode'), t('index.stepByStepMode')],
      modePickerDisplay: this.data.modeIndex === 0 ? t('index.comprehensiveMode') : t('index.stepByStepMode'),
      modelVersionPickerRange: [t('index.faceFit'), t('index.keepFace')],
      modelVersionPickerDisplay: this.data.modelVersionIndex === 0 ? t('index.faceFit') : t('index.keepFace'),
      sketchStyles: [
        { label: t('index.sketchPencil'), value: 'pencil' },
        { label: t('index.sketchAnime'), value: 'anime' },
        { label: t('index.sketchInk'), value: 'ink' },
        { label: t('index.sketchVivid'), value: 'vivid' }
      ],
      modelVersions: [t('index.faceFit'), t('index.keepFace')],
      processingText: this.data.processing ? t('index.processing') : ''
    })

    this._updateNavTitle()
  },

  /**
   * 加载用户信息
   */
  async loadUserInfo() {
    try {
      // 使用 allowGuest: true 让未登录用户可以访问首页
      const res = await refreshUserInfo()

      if (res.success && res.user) {
        const userInfo = res.user
        const isPremium = userInfo.member_level === 'vip'
        const totalHairs = (userInfo.scissor_hairs || 0) + (userInfo.comb_hairs || 0)

        // 计算价格（会员优惠）- PRICING 对象中是 vip 不是 premium
        const pricing = isPremium ? PRICING.vip : PRICING.normal

        this.setData({
          scissorHairs: userInfo.scissor_hairs || 0,
          combHairs: userInfo.comb_hairs || 0,
          totalHairs: totalHairs,
          isPremium: isPremium,
          isLoggedIn: true,
          allCost: pricing.combined,
          extractCost: PRICING.vip.hairSegment,
          extractCostNormal: PRICING.normal.hairSegment,
          transferCost: PRICING.vip.faceMerge,
          transferCostNormal: PRICING.normal.faceMerge,
          sketchCost: PRICING.vip.sketch,
          sketchCostNormal: PRICING.normal.sketch,
          drawingVideoAllCost: pricing.combined + pricing.drawingVideo,
          drawingVideoAllCostNormal: PRICING.normal.combined + PRICING.normal.drawingVideo
        })

        // Feature 1: 游客余额不足，每次进入都弹注册弹窗
        if (userInfo.user_type === 'guest' && totalHairs < pricing.combined) {
          this.showGuestRegisterModal()
        }
      } else {
        // 未登录或获取失败，设置为游客模式
        this.setData({
          scissorHairs: 0,
          combHairs: 0,
          totalHairs: 0,
          isPremium: false,
          isLoggedIn: false,
          allCost: PRICING.normal.combined
        })
      }
    } catch (e) {
      console.error('加载用户信息失败:', e)
      this.setData({
        scissorHairs: 0,
        combHairs: 0,
        totalHairs: 0,
        isPremium: false,
        isLoggedIn: false,
        allCost: PRICING.normal.combined
      })
    }
  },

  /**
   * 选择发型参考图
   */
  async chooseHairstyleImage() {
    const res = await this.chooseImage()
    if (res) {
      this.uploadImage(res, 'hairstyle')
    }
  },

  /**
   * 选择客户照片
   */
  async chooseCustomerImage() {
    const res = await this.chooseImage()
    if (res) {
      this.uploadImage(res, 'customer')
    }
  },

  /**
   * 选择图片
   */
  chooseImage() {
    return new Promise((resolve) => {
      wx.chooseMedia({
        count: 1,
        mediaType: ['image'],
        sourceType: ['album', 'camera'],
        sizeType: ['compressed'],
        success: (res) => {
          resolve(res.tempFiles[0].tempFilePath)
        },
        fail: () => {
          resolve(null)
        }
      })
    })
  },

  /**
   * 上传图片（先压缩再上传）
   */
  async uploadImage(filePath, type) {
    const app = getApp()
    wx.showLoading({ title: app.t('common.uploading') })

    try {
      // 先压缩图片（80%质量，显著减少体积）
      const compressedPath = await new Promise((resolve) => {
        wx.compressImage({
          src: filePath,
          quality: 80,
          success: (res) => resolve(res.tempFilePath),
          fail: () => resolve(filePath)
        })
      })

      const res = await uploadFile(compressedPath)

      if (res.success && res.url) {
        const displayKey = type === 'hairstyle' ? 'hairstyleUrl' : 'customerUrl'
        const httpKey = type === 'hairstyle' ? 'hairstyleHttpUrl' : 'customerHttpUrl'

        // 将相对路径转换为完整 URL（API 调用需要）
        const fullHttpUrl = res.url.startsWith('/static/')
          ? API_BASE_URL + res.url
          : res.url

        console.log('图片上传成功:', { type, url: res.url, fullHttpUrl })

        // 保存 HTTP URL 用于 API 调用
        this.setData({
          [httpKey]: fullHttpUrl
        })

        // 真机显示：下载图片到本地临时文件
        wx.downloadFile({
          url: fullHttpUrl,
          success: (downloadRes) => {
            if (downloadRes.statusCode === 200) {
              console.log('图片下载成功:', downloadRes.tempFilePath)
              this.setData({
                [displayKey]: downloadRes.tempFilePath
              })
            } else {
              console.error('图片下载失败:', downloadRes.statusCode)
              // 下载失败，使用原 URL
              this.setData({
                [displayKey]: fullHttpUrl
              })
            }
            wx.hideLoading()
          },
          fail: (err) => {
            console.error('图片下载失败:', err)
            // 下载失败，使用原 URL
            this.setData({
              [displayKey]: fullHttpUrl
            })
            wx.hideLoading()
          }
        })
      } else {
        throw new Error(res.error || getApp().t('common.uploadFail'))
      }
    } catch (e) {
      console.error('上传图片失败:', e)
      wx.hideLoading()
      wx.showToast({
        title: e.error || getApp().t('common.uploadFail'),
        icon: 'none'
      })
    }
  },

  /**
   * 删除发型参考图
   */
  deleteHairstyleImage() {
    this.setData({
      hairstyleUrl: '',
      hairstyleHttpUrl: ''
    })
  },

  /**
   * 删除客户照片
   */
  deleteCustomerImage() {
    this.setData({
      customerUrl: '',
      customerHttpUrl: ''
    })
  },

  /**
   * 模型版本改变
   */
  onModelVersionChange(e) {
    this.setData({
      modelVersionIndex: parseInt(e.detail.value)
    })
  },

  /**
   * 融合度改变
   */
  onFusionDegreeChange(e) {
    this.setData({
      fusionDegree: e.detail.value
    })
  },

  /**
   * 素描效果开关
   */
  onSketchChange(e) {
    this.setData({
      enableSketch: e.detail.value
    })
  },

  /**
   * 素描风格改变
   */
  onSketchStyleChange(e) {
    this.setData({
      sketchStyleIndex: parseInt(e.detail.value)
    })
  },

  /**
   * 处理模式改变
   */
  onModeChange(e) {
    const newModeIndex = parseInt(e.detail.value)

    // 如果从分步模式切换到综合模式，重置中间结果
    const updateData = { modeIndex: newModeIndex }
    if (this.data.modeIndex === 1 && newModeIndex === 0) {
      updateData.hasResult = false
      updateData.resultUrl = ''
      updateData.resultTaskId = ''
    }

    this.setData(updateData)

    wx.showToast({
      title: newModeIndex === 1 ? this.data.tIndexSwitchToStep : this.data.tIndexSwitchToComprehensive,
      icon: 'none'
    })
  },

  /**
   * 放大图片预览
   */
  enlargeImage(e) {
    const src = e.currentTarget.dataset.src
    wx.previewImage({
      urls: [src],
      current: src
    })
  },

  /**
   * 仅提取发型
   */
  async extractOnly() {
    if (!this.data.hairstyleUrl) {
      wx.showToast({
        title: app.t('index.uploadHairstyleFirst'),
        icon: 'none'
      })
      return
    }

    const cost = this.data.isPremium ? PRICING.vip.hairSegment : PRICING.normal.hairSegment
    if (!await this.checkBalanceAndLogin(cost)) {
      return
    }

    await this.callExtractAPI()
  },

  /**
   * 仅迁移发型
   */
  async transferOnly() {
    if (!this.data.hairstyleUrl || !this.data.customerUrl) {
      wx.showToast({
        title: app.t('index.uploadBothFirst'),
        icon: 'none'
      })
      return
    }

    const cost = this.data.isPremium ? PRICING.vip.faceMerge : PRICING.normal.faceMerge
    if (!await this.checkBalanceAndLogin(cost)) {
      return
    }

    // 分步模式：保存结果用于后续生成素描；综合模式：直接跳转到结果页
    const saveResult = this.data.modeIndex === 1  // 分步模式（modeIndex=1）时保存
    await this.callTransferAPI(false, saveResult)
  },

  /**
   * 素描优化（分步模式第二步）
   */
  async addSketchOnly() {
    if (!this.data.hasResult) {
      wx.showToast({
        title: app.t('index.prepareFirst'),
        icon: 'none'
      })
      return
    }

    const cost = this.data.isPremium ? PRICING.vip.sketch : PRICING.normal.sketch
    if (!await this.checkBalanceAndLogin(cost)) {
      return
    }

    wx.showLoading({ title: app.t('index.sketchOptimizing') })

    try {
      const params = {
        result_url: this.data.resultHttpUrl || this.data.resultUrl,  // 优先使用 HTTP URL
        sketch_style: this.data.sketchStyles[this.data.sketchStyleIndex].value,
        step_by_step: true  // 分步模式第 2 步
      }

      const res = await addSketch(params)

      wx.hideLoading()

      if (res.success) {
        wx.showToast({
          title: app.t('index.sketchSuccess').replace('{cost}', res.cost),
          icon: 'success',
          duration: 2000
        })

        // 将相对路径转换为完整 URL（真机显示需要）
        const fullSketchUrl = res.sketch_url.startsWith('/static/')
          ? API_BASE_URL + res.sketch_url
          : res.sketch_url

        // 跳转到结果页，显示原图和素描
        wx.navigateTo({
          url: `/pages/result/result?resultUrl=${encodeURIComponent(fullSketchUrl)}&originalUrl=${encodeURIComponent(this.data.resultHttpUrl || this.data.resultUrl)}&cost=${res.cost}&mode=sketch&style=${this.data.sketchStyles[this.data.sketchStyleIndex].value}`
        })
      } else {
        throw new Error(res.error || getApp().t('common.processFail'))
      }
    } catch (e) {
      wx.hideLoading()
      console.error('素描优化失败:', e)
      wx.showToast({
        title: e.error || getApp().t('common.processFail'),
        icon: 'none'
      })
    } finally {
      this.setData({
        processing: false
      })
    }
  },

  /**
   * 切换处理模式
   */
  switchMode() {
    const newModeIndex = this.data.modeIndex === 0 ? 1 : 0

    // 如果从分步模式切换到综合模式，重置中间结果
    const updateData = { modeIndex: newModeIndex }
    if (this.data.modeIndex === 1 && newModeIndex === 0) {
      updateData.hasResult = false
      updateData.resultUrl = ''
      updateData.resultTaskId = ''
    }

    this.setData(updateData)

    wx.showToast({
      title: newModeIndex === 1 ? this.data.tIndexSwitchToStep : this.data.tIndexSwitchToComprehensive,
      icon: 'none'
    })
  },

  /**
   * 素描优化（综合模式）
   */
  async processAll() {
    if (!this.data.hairstyleUrl || !this.data.customerUrl) {
      wx.showToast({
        title: app.t('index.uploadBothFirst'),
        icon: 'none'
      })
      return
    }

    // 检查素描效果开关
    if (!this.data.enableSketch) {
      wx.showToast({
        title: app.t('index.enableSketchFirst'),
        icon: 'none'
      })
      return
    }

    const cost = this.data.allCost
    if (!await this.checkBalanceAndLogin(cost)) {
      return
    }

    await this.callTransferAPI(this.data.enableSketch)
  },

  /**
   * 检查余额
   */
  async checkBalance(cost) {
    if (this.data.totalHairs < cost) {
      // 获取用户信息，检查是否为游客
      const userInfo = wx.getStorageSync('user_info')
      const isGuest = userInfo && userInfo.user_type === 'guest'

      if (isGuest) {
        // 游客余额不足
        return new Promise((resolve) => {
          wx.showModal({
            title: app.t('index.balanceNotEnough'),
            content: app.t('index.guestBonus'),
            confirmText: app.t('common.goToRegister'),
            cancelText: app.t('common.later'),
            success: (res) => {
              if (res.confirm) {
                wx.navigateTo({
                  url: '/pages/login/login'
                })
              }
              resolve(false)
            },
            fail: () => resolve(false)
          })
        })
      } else {
        // 普通用户/会员余额不足 - 双重提示
        return new Promise((resolve) => {
          // 第一个标签
          wx.showModal({
            title: app.t('index.balanceNotEnough'),
            content: app.t('index.normalTip1'),
            confirmText: app.t('common.goToRecharge'),
            cancelText: app.t('common.cancel'),
            success: (res1) => {
              if (res1.confirm) {
                wx.navigateTo({
                  url: '/pages/balance/balance'
                })
                resolve(false)
                return
              }

              // 用户点击"取消"后，弹出第二个标签（仅普通用户）
              if (userInfo && userInfo.member_level === 'normal') {
                wx.showModal({
                  title: app.t('common.warmTip'),
                  content: app.t('index.normalTip2'),
                  showCancel: false,
                  success: () => resolve(false),
                  fail: () => resolve(false)
                })
              } else {
                resolve(false)
              }
            },
            fail: () => resolve(false)
          })
        })
      }
    }
    return true
  },

  /**
   * 检查余额并提示登录
   * 如果余额不足或用户未登录，显示相应提示
   */
  async checkBalanceAndLogin(cost) {
    // 1. 先检查余额是否足够（游客模式下余额足够时允许直接体验）
    if (this.data.totalHairs >= cost) {
      return true
    }

    // 2. 余额不足，检查是否已登录
    if (!this.data.isLoggedIn) {
      // 未登录且余额不足，提示登录
      return new Promise((resolve) => {
        wx.showModal({
          title: app.t('common.tip'),
          content: app.t('index.loginPrompt'),
          confirmText: app.t('common.goToLogin'),
          cancelText: app.t('common.notNow'),
          success: (res) => {
            if (res.confirm) {
              setRedirectUrl('/pages/index/index')
              wx.navigateTo({
                url: '/pages/login/login'
              })
              resolve(false)
            } else {
              resolve(false)
            }
          },
          fail: () => resolve(false)
        })
      })
    }

    // 3. 已登录但余额不足，根据用户类型显示不同提示
    // 获取用户信息，检查是否为游客
    const userInfo = wx.getStorageSync('user_info')
    const isGuest = userInfo && userInfo.user_type === 'guest'

    if (isGuest) {
      // 游客余额不足，显示特殊提示
      return new Promise((resolve) => {
        wx.showModal({
          title: app.t('index.balanceNotEnough'),
          content: app.t('index.guestBonus'),
          confirmText: app.t('common.goToRegister'),
          cancelText: app.t('common.later'),
          success: (res) => {
            if (res.confirm) {
              wx.navigateTo({
                url: '/pages/login/login'
              })
            }
            resolve(false)
          },
          fail: () => resolve(false)
        })
      })
    }

    // 普通用户/会员 - 双重提示
    return new Promise((resolve) => {
      // 检查是否达到年度上限
      const annualLimitReached = userInfo && userInfo.registered_bonus_used_count >= 36

      if (annualLimitReached) {
        // 年度上限提示 - 第一个标签
        wx.showModal({
          title: app.t('common.tip'),
          content: app.t('index.annualLimitTip'),
          showCancel: false,
          success: () => {
            // 第二个标签（趣味提示）
            wx.showModal({
              title: app.t('common.warmTip'),
              content: app.t('index.annualLimitJoke'),
              showCancel: false,
              success: () => resolve(false)
            })
          }
        })
      } else {
        // 第一个标签
        wx.showModal({
          title: app.t('index.balanceNotEnough'),
          content: app.t('index.normalTip1'),
          confirmText: app.t('common.goToRecharge'),
          cancelText: app.t('common.cancel'),
          success: (res1) => {
            if (res1.confirm) {
              wx.navigateTo({
                url: '/pages/balance/balance'
              })
              resolve(false)
              return
            }

            // 普通用户双重提示 - 第二个标签
            if (userInfo && userInfo.member_level === 'normal') {
              wx.showModal({
                title: app.t('common.warmTip'),
                content: app.t('index.normalTip2'),
                showCancel: false,
                success: () => resolve(false)
              })
            } else {
              resolve(false)
            }
          },
          fail: () => resolve(false)
        })
      }
    })
  },

  /**
   * 调用提取发型 API
   */
  async callExtractAPI() {
    this.setData({
      processing: true,
      processingText: app.t('index.extracting')
    })

    try {
      const res = await extractHair({
        image_url: this.data.hairstyleHttpUrl
      })

      if (res.success) {
        // 将相对路径转换为完整 URL（真机显示需要）
        const fullResultUrl = res.result_url.startsWith('/static/')
          ? API_BASE_URL + res.result_url
          : res.result_url

        this.navigateToResult(fullResultUrl, res.cost)
      } else {
        throw new Error(res.error || getApp().t('common.processFail'))
      }
    } catch (e) {
      console.error('提取发型失败:', e)
      wx.showToast({
        title: e.error || getApp().t('common.processFail'),
        icon: 'none'
      })
    } finally {
      this.setData({
        processing: false
      })
    }
  },

  /**
   * 调用发型迁移 API
   * @param {boolean} enableSketch - 是否启用素描
   * @param {boolean} saveResult - 是否保存结果用于分步模式
   */
  async callTransferAPI(enableSketch, saveResult = false) {
    const modelVersion = this.data.modelVersionIndex === 0 ? 'v1' : 'v2'
    const fusionDegree = this.data.fusionDegree / 100

    this.setData({
      processing: true,
      processingText: enableSketch ? app.t('index.processing') : app.t('index.transferring')
    })

    try {
      const params = {
        hairstyle_image: this.data.hairstyleHttpUrl,
        customer_image: this.data.customerHttpUrl,
        model_version: modelVersion,
        fusion_degree: fusionDegree,
        step_by_step: this.data.modeIndex === 1
      }

      // 如果启用素描，添加参数
      if (enableSketch) {
        params.enable_sketch = true
        const currentStyle = this.data.sketchStyles[this.data.sketchStyleIndex]
        params.sketch_style = currentStyle ? currentStyle.value : 'vivid'
      }

      console.log('[callTransferAPI] enableSketch=', enableSketch, 'sketch_style=', params.sketch_style, 'enable_sketch=', params.enable_sketch)
      const res = await transferHair(params)
      console.log('[callTransferAPI] 后端返回 sketch_url=', res.sketch_url, 'info=', res.info)

      if (res.success) {
        // 视频绘制模式：跳转到视频页面
        if (this._drawingVideoMode) {
          wx.hideLoading()

          if (!res.sketch_url) {
            console.error('视频绘制流程 - 没有素描URL，返回结果:', res)
            wx.showToast({
              title: app.t('index.drawingVideoNoSketch'),
              icon: 'none'
            })
            return
          }

          let sketchUrl = res.sketch_url
          if (sketchUrl.startsWith('/static/')) {
            sketchUrl = API_BASE_URL + sketchUrl
          }
          if (sketchUrl.startsWith('http')) {
            const pathStart = sketchUrl.indexOf('/', sketchUrl.indexOf('//') + 2)
            if (pathStart !== -1) {
              sketchUrl = API_BASE_URL + sketchUrl.substring(pathStart)
            }
          }

          // 获取原图URL（发型迁移后的结果图）
          let resultUrl = res.result_url || ''
          if (resultUrl.startsWith('/static/')) {
            resultUrl = API_BASE_URL + resultUrl
          }
          if (resultUrl.startsWith('http')) {
            const pathStart = resultUrl.indexOf('/', resultUrl.indexOf('//') + 2)
            if (pathStart !== -1) {
              resultUrl = API_BASE_URL + resultUrl.substring(pathStart)
            }
          }

          const selectedStyle = this.data.sketchStyles[this.data.sketchStyleIndex]?.value || 'vivid'

          const videoParams = encodeURIComponent(JSON.stringify({
            sketchUrl: sketchUrl,
            resultUrl: resultUrl,
            style: selectedStyle,
            cost: this.data.isPremium ? PRICING.vip.drawingVideo : PRICING.normal.drawingVideo
          }))

          wx.navigateTo({
            url: `/pages/drawing-video/drawing-video?data=${videoParams}`
          })
          return
        }

        // 保存结果用于分步模式
        if (saveResult) {
          // 将相对路径转换为完整 URL（真机显示需要）
          const fullResultUrl = res.result_url.startsWith('/static/')
            ? API_BASE_URL + res.result_url
            : res.result_url

          console.log('分步模式 result_url:', res.result_url)
          console.log('分步模式 fullResultUrl:', fullResultUrl)

          // 真机显示：下载图片到本地临时文件
          const self = this
          wx.downloadFile({
            url: fullResultUrl,
            success: (downloadRes) => {
              if (downloadRes.statusCode === 200) {
                self.setData({
                  hasResult: true,
                  resultUrl: downloadRes.tempFilePath,  // 使用临时文件路径显示
                  resultHttpUrl: fullResultUrl,         // 保存 HTTP URL 用于 API 调用
                  resultTaskId: res.task_id,
                  enableSketch: true  // 自动开启素描效果开关
                })
              } else {
                self.setData({
                  hasResult: true,
                  resultUrl: fullResultUrl,  // 下载失败，使用原 URL
                  resultHttpUrl: fullResultUrl,
                  resultTaskId: res.task_id,
                  enableSketch: true
                })
              }
            },
            fail: (err) => {
              console.error('分步模式结果图片下载失败:', err)
              self.setData({
                hasResult: true,
                resultUrl: fullResultUrl,  // 下载失败，使用原 URL
                resultHttpUrl: fullResultUrl,
                resultTaskId: res.task_id,
                enableSketch: true
              })
            }
          })

          // 分步模式：显示原图和扣费信息，不跳转到结果页
          wx.showToast({
            title: app.t('index.transferSuccess').replace('{cost}', res.cost),
            icon: 'success',
            duration: 2000
          })
        } else {
          // 综合模式：直接跳转到结果页
          // 将相对路径转换为完整 URL（真机显示需要）

          // 如果启用了素描且有 sketch_url，跳转到素描结果；否则跳转到原图
          let finalUrl = (enableSketch && res.sketch_url) ? res.sketch_url : res.result_url
          finalUrl = finalUrl.startsWith('/static/') ? API_BASE_URL + finalUrl : finalUrl

          if (enableSketch && res.sketch_url) {
            // 有素描结果：显示原图和素描对比
            const fullSketchUrl = res.sketch_url.startsWith('/static/')
              ? API_BASE_URL + res.sketch_url
              : res.sketch_url
            const fullResultUrl = res.result_url.startsWith('/static/')
              ? API_BASE_URL + res.result_url
              : res.result_url

            wx.navigateTo({
              url: `/pages/result/result?resultUrl=${encodeURIComponent(fullSketchUrl)}&originalUrl=${encodeURIComponent(fullResultUrl)}&cost=${res.cost}&mode=sketch&style=${this.data.sketchStyles[this.data.sketchStyleIndex].value}`
            })
          } else {
            // 没有素描：只显示原图
            this.navigateToResult(finalUrl, res.cost)
          }
        }
      } else {
        throw new Error(res.error || getApp().t('common.processFail'))
      }
    } catch (e) {
      console.error('发型迁移失败:', e)
      wx.showToast({
        title: e.error || getApp().t('common.processFail'),
        icon: 'none'
      })
    } finally {
      this.setData({
        processing: false
      })
    }
  },

  /**
   * 跳转到结果页
   */
  navigateToResult(resultUrl, cost) {
    wx.navigateTo({
      url: `/pages/result/result?resultUrl=${encodeURIComponent(resultUrl)}&cost=${cost}`
    })
  },

  /**
   * 游客余额不足专属注册弹窗
   */
  showGuestRegisterModal() {
    wx.showModal({
      title: app.t('common.tip'),
      content: app.t('index.guestBonus'),
      confirmText: app.t('common.goToRegister'),
      cancelText: app.t('common.later'),
      success: (res) => {
        if (res.confirm) {
          wx.navigateTo({
            url: '/pages/login/login'
          })
        }
      }
    })
  },

  /**
   * 开始手绘视频 — 自动完成发型迁移+素描，然后跳转到视频页面
   */
  async startDrawingVideo() {
    if (this.data.processing) return

    if (!this.data.hairstyleUrl || !this.data.customerUrl) {
      wx.showToast({
        title: app.t('index.uploadBothFirst'),
        icon: 'none'
      })
      return
    }

    const totalCost = this.data.isPremium
      ? (PRICING.vip.combined + PRICING.vip.drawingVideo)
      : (PRICING.normal.combined + PRICING.normal.drawingVideo)

    if (!await this.checkBalanceAndLogin(totalCost)) {
      return
    }

    const self = this
    wx.showModal({
      title: app.t('common.tip'),
      content: app.t('index.drawingVideoConfirm').replace('{cost}', totalCost),
      success: async (modalRes) => {
        if (!modalRes.confirm) return

        self.setData({
          processing: true,
          processingText: app.t('index.drawingVideoProcessing'),
          enableSketch: true
        })
        wx.showLoading({ title: app.t('index.drawingVideoProcessing') })

        self._drawingVideoMode = true

        try {
          await self.callTransferAPI(true, false)
        } catch (e) {
          wx.hideLoading()
          console.error('视频绘制流程失败:', e)
          wx.showToast({
            title: e.error || app.t('common.processFail'),
            icon: 'none'
          })
        } finally {
          self._drawingVideoMode = false
          self.setData({ processing: false })
        }
      }
    })
  },

  /**
   * 跳转到会员中心
   */
  goToMember() {
    wx.navigateTo({
      url: '/pages/member/member'
    })
  },

  /**
   * 跳转到登录页
   */
  goToLogin() {
    wx.navigateTo({
      url: '/pages/login/login'
    })
  },

  goToAIHairstyle() {
    wx.navigateTo({
      url: '/pages/ai-hairstyle/ai-hairstyle'
    })
  },

  /**
   * 初始化账号和设备信息（游客模式）
   */
  initAccountInfo() {
    const app = getApp()

    // 如果完全没有登录信息，先触发登录
    if (!wx.getStorageSync('token')) {
      console.log('检测到未登录，手动触发游客自动登录...')
      app.guestAutoLogin().then(() => {
        console.log('手动登录完成，开始轮询账号 ID...')
      }).catch(e => {
        console.error('手动登录失败:', e)
      })
    }

    const tryInitAccount = (retry = 0) => {
      try {
        const userInfo = wx.getStorageSync('user_info')
        if (userInfo && userInfo.id) {
          // 登录完成，格式化账号 ID：QRQM + 数据库ID + FXQY
          this.setData({
            accountId: `QRQM${userInfo.id}FXQY`
          })
          console.log('账号 ID 初始化成功:', `QRQM${userInfo.id}FXQY`)

          // 重新加载用户信息，更新 isLoggedIn 状态
          this.loadUserInfo()
          return
        }

        console.log(`账号 ID 等待中... (第 ${retry + 1}/30 次重试)`)

        // 登录尚未完成，继续轮询
        if (retry < 30) {
          setTimeout(() => tryInitAccount(retry + 1), 300)
        } else {
          // 30 次重试后仍然超时（9 秒），直接显示兜底
          console.warn('账号 ID 获取超时')
          this.setData({
            accountId: getApp().t('index.fetchTimeout')
          })
        }
      } catch (e) {
        console.error('获取账号信息失败:', e)
        this.setData({
          accountId: getApp().t('index.fetchFail')
        })
      }
    }

    // 同时初始化设备信息
    try {
      const systemInfo = wx.getSystemInfoSync()
      const uniqueStr = `${systemInfo.brand}-${systemInfo.model}-${systemInfo.system}-${systemInfo.platform}`
      let hash = 0
      for (let i = 0; i < uniqueStr.length; i++) {
        const char = uniqueStr.charCodeAt(i)
        hash = ((hash << 5) - hash) + char
        hash = hash & hash
      }
      const deviceId = `device_${Math.abs(hash).toString(16).padStart(8, '0')}`
      const unknown = getApp().t('common.unknown')
      const deviceName = `${systemInfo.brand || unknown} ${systemInfo.model || unknown}`

      this.setData({
        deviceName: deviceName,
        deviceId: deviceId
      })
    } catch (e) {
      console.error('获取设备信息失败:', e)
      this.setData({
        deviceName: getApp().t('index.unknownDevice'),
        deviceId: 'device_unknown'
      })
    }

    // 开始轮询账号 ID
    tryInitAccount()
  },

  /**
   * 图片加载成功
   */
  imageLoad(e) {
  },

  /**
   * 图片加载失败
   */
  imageError(e) {
    wx.showToast({
      title: app.t('index.imageLoadFail'),
      icon: 'none'
    })
  },

  onShareAppMessage() {
    return {
      title: app.t('app.name') || '发型迁移',
      path: '/pages/index/index'
    }
  }
})

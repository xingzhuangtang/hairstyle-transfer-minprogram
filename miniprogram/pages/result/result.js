// pages/result/result.js
import { getUserInfo, checkBalance } from '../../api/user.js'
import { refreshUserInfo } from '../../utils/auth.js'
import { PRICING, API_BASE_URL } from '../../utils/constants.js'
import { onLocaleChange } from '../../utils/i18n.js'
import { startSketchDrama, saveDramaVideoFile } from '../../utils/drama.js'

const app = getApp()

Page({
  data: {
    resultUrl: '',
    originalUrl: '',
    rawResultUrl: '',
    rawOriginalUrl: '',
    cost: 0,
    mode: 'normal',
    sketchStyle: '',
    dramaGenerating: false,
    dramaProgress: 0,
    dramaProgressMessage: '',
    dramaVideoUrl: '',
    showComparison: false,
    combCost: 0,
    scissorCost: 0,
    remainingHairs: 0,
    showSaveSuccess: false,
    // i18n
    tResultSketchSuccess: '素描优化成功',
    tResultProcessSuccess: '处理成功',
    tResultOriginal: '原图',
    tResultSketch: '素描',
    tResultCombSlot: '梳子发丝',
    tResultScissorSlot: '剪刀发丝',
    tResultRemaining: '剩余发丝',
    tResultSaveOriginal: '保存原图',
    tResultSaveSketch: '保存素描',
    tResultSaveAlbum: '保存相册',
    tResultGoHome: '返回首页',
    tResultTip1: '点击图片可放大查看',
    tResultTip2: '历史记录可在"我的"中查看（会员专享）',
    tResultSaveSuccessModal: '保存成功',
    tResultNeedPermission: '需要授权保存权限，是否前往设置？',
    tResultDevToolLimit: '开发者工具限制，请在手机上测试或长按图片保存',
    tResultImageLoadFailTip: '图片加载失败，请尝试长按图片选择保存到手机',
    tResultParamError: '参数错误',
    tResultSaving: '保存中...',
    tResultSaveFail: '保存失败'
  },

  onLoad(options) {
    this._loadI18n()
    this._setupLocaleListener()
    app.setNavTitle(this, 'result.title')
    this._loadResult(options)
  },

  _setupLocaleListener() {
    onLocaleChange(() => {
      this._loadI18n()
      app.setNavTitle(this, 'result.title')
    })
  },

  _loadI18n() {
    const app = getApp()
    const t = (key) => app.t(key)
    this.setData({
      tResultSketchSuccess: t('result.sketchSuccess'),
      tResultProcessSuccess: t('result.processSuccess'),
      tResultOriginal: t('result.original'),
      tResultSketch: t('result.sketch'),
      tResultCombSlot: t('result.combSlot'),
      tResultScissorSlot: t('result.scissorSlot'),
      tResultRemaining: t('result.remaining'),
      tResultSaveOriginal: t('result.saveOriginal'),
      tResultSaveSketch: t('result.saveSketch'),
      tResultSaveAlbum: t('result.saveAlbum'),
      tResultGoHome: t('result.goHome'),
      tResultTip1: t('result.tip1'),
      tResultTip2: t('result.tip2'),
      tResultSaveSuccessModal: t('result.saveSuccessModal'),
      tResultNeedPermission: t('result.needPermission'),
      tResultDevToolLimit: t('result.devToolLimit'),
      tResultImageLoadFailTip: t('result.imageLoadFailTip'),
      tResultParamError: t('result.paramError'),
      tResultSaving: t('result.saving'),
      tResultSaveFail: t('result.saveFail')
    })
  },

  _loadResult(options) {
    // 获取结果 URL、原图 URL、消耗和模式
    const { resultUrl, originalUrl, cost, mode, extractedUrl, style } = options
    this.setData({ sketchStyle: style || '' })

    // 优先使用 resultUrl，如果不存在则使用 extractedUrl（用于发型提取）
    const finalResultUrl = resultUrl || extractedUrl || ''

    if (!finalResultUrl) {
      wx.showToast({
        title: this.data.tResultParamError,
        icon: 'none'
      })
      setTimeout(() => {
        wx.navigateBack()
      }, 1500)
      return
    }

    // 解码 URL
    const decodedResultUrl = decodeURIComponent(finalResultUrl)
    const decodedOriginalUrl = originalUrl ? decodeURIComponent(originalUrl) : ''

    // 将相对路径转换为完整 URL（用于图片显示）
    const displayResultUrl = decodedResultUrl.startsWith('/static/')
      ? API_BASE_URL + decodedResultUrl
      : decodedResultUrl
    const displayOriginalUrl = decodedOriginalUrl.startsWith('/static/')
      ? API_BASE_URL + decodedOriginalUrl
      : decodedOriginalUrl

    // 保存原始 URL 用于保存功能
    this.setData({
      rawResultUrl: decodedResultUrl,
      rawOriginalUrl: decodedOriginalUrl,
      cost: parseInt(cost) || 0,
      mode: mode || 'normal',
      showComparison: !!(mode && originalUrl)
    })

    // 真机显示：下载图片到本地临时文件
    this.downloadImageForDisplay(displayResultUrl, 'resultUrl')
    if (displayOriginalUrl) {
      this.downloadImageForDisplay(displayOriginalUrl, 'originalUrl')
    }

    // 计算消耗明细
    this.calculateCost()

    // 刷新用户信息获取最新余额
    this.loadUserInfo()
  },

  /**
   * 下载图片到本地用于真机显示
   */
  downloadImageForDisplay(url, dataKey) {
    // 先设置 URL 让图片组件渲染
    this.setData({
      [dataKey]: url
    })
    
    // 然后尝试下载到本地临时文件（真机显示更稳定）
    wx.downloadFile({
      url: url,
      success: (res) => {
        if (res.statusCode === 200) {
          console.log('图片下载成功:', dataKey, res.tempFilePath)
          this.setData({
            [dataKey]: res.tempFilePath
          })
        } else {
          console.error('图片下载失败:', dataKey, res.statusCode)
        }
      },
      fail: (err) => {
        console.error('图片下载失败:', dataKey, err)
        // 下载失败，已使用原 URL，无需额外处理
      }
    })
  },

  /**
   * 加载用户信息
   */
  async loadUserInfo() {
    try {
      const res = await refreshUserInfo()
      if (res.success) {
        const userInfo = res.user
        const isPremium = userInfo.member_level === 'vip'
        const totalHairs = (userInfo.scissor_hairs || 0) + (userInfo.comb_hairs || 0)

        this.setData({
          remainingHairs: totalHairs
        })
      }
    } catch (e) {
      console.error('加载用户信息失败:', e)
    }
  },

  /**
   * 计算消耗明细
   */
  calculateCost() {
    const cost = this.data.cost

    // 判断会员身份
    const userInfo = getUserInfo() || {}
    const isPremium = userInfo.member_level === 'vip'

    // 会员折扣
    const actualCost = isPremium ? Math.ceil(cost / 2) : cost

    // 优先从梳子槽扣费
    let combCost = 0
    let scissorCost = 0

    if (userInfo.comb_hairs >= actualCost) {
      combCost = actualCost
    } else {
      combCost = userInfo.comb_hairs || 0
      scissorCost = actualCost - combCost
    }

    this.setData({
      combCost,
      scissorCost
    })
  },

  /**
   * 放大图片
   */
  enlargeImage(e) {
    const src = e.currentTarget.dataset.src
    wx.previewImage({
      urls: [src],
      current: src
    })
  },

  /**
   * 保存图片到相册（通用方法）
   */
  async saveImageToAlbum(imageUrl, successMsg) {
    successMsg = successMsg || this.data.tResultSaveSuccessModal || this.data.tCommonSaveSuccess
    try {
      // 获取完整的图片 URL
      let fullUrl = imageUrl

      // 如果是相对路径，转换为完整 URL
      if (imageUrl && imageUrl.startsWith('/static/')) {
        fullUrl = API_BASE_URL + imageUrl
      }

      // 如果已经是 http 开头，直接使用
      if (fullUrl && !fullUrl.startsWith('http://') && !fullUrl.startsWith('https://')) {
        fullUrl = API_BASE_URL + fullUrl
      }

      wx.showLoading({ title: this.data.tResultSaving })

      // 方法 1: 使用 getImageInfo 获取图片本地路径
      wx.getImageInfo({
        src: fullUrl,
        success: (imageRes) => {
          console.log('图片加载成功，路径:', imageRes.path)

          // 保存到其他相册（使用 saveImageToPhotosAlbum）
          wx.saveImageToPhotosAlbum({
            filePath: imageRes.path,
            success: () => {
              wx.hideLoading()
              wx.showToast({
                title: successMsg,
                icon: 'success'
              })
            },
            fail: (err) => {
              wx.hideLoading()
              console.error('保存到相册失败:', err)

              // 检查是否是权限问题
              if (err.errMsg && err.errMsg.includes('auth deny')) {
                wx.showModal({
                  title: this.data.tCommonTip,
                  content: this.data.tResultNeedPermission,
                  success: (modalRes) => {
                    if (modalRes.confirm) {
                      wx.openSetting()
                    }
                  }
                })
              } else {
                // 开发者工具可能不支持 saveImageToPhotosAlbum
                // 使用长按保存作为备选方案
                wx.showModal({
                  title: this.data.tCommonTip,
                  content: this.data.tResultDevToolLimit,
                  showCancel: false
                })
              }
            }
          })
        },
        fail: (err) => {
          wx.hideLoading()
          console.error('获取图片信息失败:', err)
          wx.showModal({
            title: this.data.tCommonTip,
            content: this.data.tResultImageLoadFailTip,
            showCancel: false
          })
        }
      })
    } catch (e) {
      wx.hideLoading()
      console.error('保存失败:', e)
      wx.showToast({
        title: this.data.tResultSaveFail,
        icon: 'none'
      })
    }
  },

  /**
   * 保存原图到相册
   */
  async saveOriginalToAlbum() {
    this.saveImageToAlbum(this.data.rawOriginalUrl || this.data.originalUrl)
  },

  /**
   * 保存结果到相册
   */
  async saveToAlbum() {
    this.saveImageToAlbum(this.data.rawResultUrl || this.data.resultUrl)
  },

  /**
   * 返回首页
   */
  goHome() {
    wx.switchTab({
      url: '/pages/index/index'
    })
  },

  // 素描图做短剧：传原始 http 地址 + 当前素描风格
  generateSketchDrama() {
    const httpUrl = this.data.rawResultUrl.startsWith('/static/')
      ? API_BASE_URL + this.data.rawResultUrl
      : this.data.rawResultUrl
    startSketchDrama(this, httpUrl, this.data.sketchStyle)
  },

  saveDramaVideo() {
    saveDramaVideoFile(this.data.dramaVideoUrl)
  }
})

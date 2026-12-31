// pages/History/history.js
import { getMemberInfo } from '../../api/member.js'
import { getHistoryRecords } from '../../api/hair.js'
import { API_BASE_URL } from '../../utils/constants.js'
import { onLocaleChange } from '../../utils/i18n.js'
import { startSketchDrama, startDrama, startHairShowcase, saveDramaVideoFile, SKETCH_STYLES, dramaDisplayLabel } from '../../utils/drama.js'

const app = getApp()

Page({
  data: {
    isVip: false,
    remainingDays: 0,
    records: [],
    loading: false,
    dramaGenerating: false,
    dramaProgress: 0,
    dramaProgressMessage: '',
    dramaVideoUrl: '',
    dramaRecordId: null,
    dramaKind: '',
    // DRAMA_LIBRARY_V1 历史图短剧剧情仓库弹层（共用组件 drama-picker）
    showDramaPicker: false,
    dramaPickerRecordId: null,
    dramaTemplate: 'ceo',
    page: 1,
    pageSize: 20,
    hasMore: true,
    countdownTimer: null,
    canvasWidth: 1080,
    canvasHeight: 2000,
    // i18n
    // i18n - WXML UI
    tHistoryTitle: '历史记录',
    tHistoryHeaderDescVip: '保留45天，到期自动清理',
    tHistoryHeaderDescNonVip: '开通会员保留 45 天',
    tHistoryOpenVipNotice: '开通陪跑会员',
    tHistoryVipBenefitDesc: '历史记录保留 45 天，随时查看',
    tHistoryEmptyText: '暂无历史记录',
    tHistoryEmptyDesc: '开始使用发型迁移功能后<br/>历史记录将在这里显示',
    tHistoryLoadingText: '加载中...',
    tHistoryNoSketch: '无素描',
    tHistoryFeature1Title: '查看历史',
    tHistoryFeature1Desc: '随时查看发型迁移历史记录',
    tHistoryFeature2Title: '45 天保留',
    tHistoryFeature2Desc: '历史记录保留 45 天',
    tHistoryFeature3Title: '下载保存',
    tHistoryFeature3Desc: '支持下载高清结果图片',
    tHistoryLoadMore: '加载更多',
    tHistoryServiceHairSegment: '发型提取',
    tHistoryServiceFaceMerge: '发型融合',
    tHistoryServiceSketch: '素描转换',
    tHistoryServiceCombined: '一键生成',
    tHistoryServiceFmStep: '融合步骤',
    tHistoryServiceSkStep: '素描步骤',
    tHistoryServiceAiHairstyle: 'AI发型',
    tHistoryExpired: '已过期',
    tHistoryDaysRemaining: '剩余{days}天',
    tHistoryHoursRemaining: '剩余{hours}小时',
    tHistoryDefaultServiceType: '发型迁移',
    tHistoryLoadFail: '加载失败',
    tHistoryNoMore: '没有更多了',
    tHistoryRecordExpired: '记录已过期',
    tHistoryPreviewAll: '预览所有图片',
    tHistoryDownloadOriginal: '下载原图',
    tHistoryDownloadSketch: '下载素描',
    tHistorySaveCombined: '保存合并图片',
    tHistoryDeleteRecord: '删除记录',
    tHistoryGeneratingCombined: '生成合并图片中...',
    tHistoryResultLabel: '结果',
    tHistorySketchLabel: '素描',
    tHistoryCombinedSaved: '合并图片已保存到相册',
    tHistorySaveFail: '保存失败',
    tHistoryGenerateFail: '生成失败',
    tHistoryExpiredDownload: '记录已过期，无法下载',
    tHistoryNoImage: '暂无图片',
    tHistoryDownloadImage: '下载图片',
    tHistoryDownloadTip: '点击"预览所有图片"后，长按图片即可保存到相册',
    tHistoryGoPreview: '去预览',
    tHistoryGotIt: '知道了',
    tHistoryPreviewImage: '预览图片',
    tHistoryDownloadToPhone: '下载到手机',
    tHistoryDownloading: '下载中...',
    tHistorySavedToAlbum: '{type}图片已保存到相册',
    tHistoryNeedAlbumAuth: '需要授权访问相册',
    tHistoryGoAuth: '去授权',
    tHistoryDownloadFail: '下载失败',
    tHistoryConfirmDelete: '确认删除',
    tHistoryDeleteContent: '删除后无法恢复，是否继续？',
    tHistoryDeleting: '删除中...',
    tHistoryDeleteSuccess: '删除成功',
    tHistoryDeleteFail: '删除失败',
    // HAIR_LIB_EN_V1 短剧入口英文文案
    tDramaGenerating: '', tDramaShowcaseGenerating: '', tDramaShowcaseShort: '',
    tDramaMakeWithPhoto: '', tDramaMakeSketch: '', tDramaSaveAlbum: '', tDramaSaveShowcase: '',
    tDramaHairsVip: '', tDramaHairs: '', tDramaSheetVip: '', tDramaSheet: '',
    tDramaClose: '', tDramaPickTipVip: '', tDramaPickTip: '', tDramaLoading: ''
  },

  onLoad() {
    this._loadI18n()
    this._setupLocaleListener()
    app.setNavTitle(this, 'history.title')
    // HIST_IMG_V2: 只在 onShow 加载，避免 onLoad+onShow 双重加载重复 append
  },

  onShow() {
    this._loadI18n()
    app.setNavTitle(this, 'history.title')
    this.loadMemberInfo()
    this.startCountdownTimer()
  },

  onHide() {
    this.stopCountdownTimer()
  },

  onUnload() {
    this.stopCountdownTimer()
  },

  _setupLocaleListener() {
    onLocaleChange(() => {
      this._loadI18n()
      app.setNavTitle(this, 'history.title')
    })
  },

  _loadI18n() {
    const t = (key, params) => app.t(key, params)
    this.setData({
      // i18n - WXML UI
      tHistoryTitle: t('history.title'),
      tHistoryHeaderDescVip: t('history.headerDescVip'),
      tHistoryHeaderDescNonVip: t('history.headerDescNonVip'),
      tHistoryOpenVipNotice: t('history.openVipNotice'),
      tHistoryVipBenefitDesc: t('history.vipBenefitDesc'),
      tHistoryEmptyText: t('history.emptyText'),
      tHistoryEmptyDesc: t('history.emptyDesc'),
      tHistoryLoadingText: t('history.loadingText'),
      tHistoryNoSketch: t('history.noSketch'),
      tHistoryFeature1Title: t('history.feature1Title'),
      tHistoryFeature1Desc: t('history.feature1Desc'),
      tHistoryFeature2Title: t('history.feature2Title'),
      tHistoryFeature2Desc: t('history.feature2Desc'),
      tHistoryFeature3Title: t('history.feature3Title'),
      tHistoryFeature3Desc: t('history.feature3Desc'),
      tHistoryLoadMore: t('history.loadMore'),
      tHistoryServiceHairSegment: t('history.serviceHairSegment'),
      tHistoryServiceFaceMerge: t('history.serviceFaceMerge'),
      tHistoryServiceSketch: t('history.serviceSketch'),
      tHistoryServiceCombined: t('history.serviceCombined'),
      tHistoryServiceFmStep: t('history.serviceFmStep'),
      tHistoryServiceSkStep: t('history.serviceSkStep'),
      tHistoryServiceAiHairstyle: t('history.serviceAiHairstyle'),
      tHistoryExpired: t('history.expired'),
      tHistoryDaysRemaining: t('history.daysRemaining'),
      tHistoryHoursRemaining: t('history.hoursRemaining'),
      tHistoryDefaultServiceType: t('history.defaultServiceType'),
      tHistoryLoadFail: t('history.loadFail'),
      tHistoryNoMore: t('history.noMore'),
      tHistoryRecordExpired: t('history.recordExpired'),
      tHistoryPreviewAll: t('history.previewAll'),
      tHistoryDownloadOriginal: t('history.downloadOriginal'),
      tHistoryDownloadSketch: t('history.downloadSketch'),
      tHistorySaveCombined: t('history.saveCombined'),
      tHistoryDeleteRecord: t('history.deleteRecord'),
      tHistoryGeneratingCombined: t('history.generatingCombined'),
      tHistoryResultLabel: t('history.resultLabel'),
      tHistorySketchLabel: t('history.sketchLabel'),
      tHistoryCombinedSaved: t('history.combinedSaved'),
      tHistorySaveFail: t('history.saveFail'),
      tHistoryGenerateFail: t('history.generateFail'),
      tHistoryExpiredDownload: t('history.expiredDownload'),
      tHistoryNoImage: t('history.noImage'),
      tHistoryDownloadImage: t('history.downloadImage'),
      tHistoryDownloadTip: t('history.downloadTip'),
      tHistoryGoPreview: t('history.goPreview'),
      tHistoryGotIt: t('history.gotIt'),
      tHistoryPreviewImage: t('history.previewImage'),
      tHistoryDownloadToPhone: t('history.downloadToPhone'),
      tHistoryDownloading: t('history.downloading'),
      tHistorySavedToAlbum: t('history.savedToAlbum'),
      tHistoryNeedAlbumAuth: t('history.needAlbumAuth'),
      tHistoryGoAuth: t('history.goAuth'),
      tHistoryDownloadFail: t('history.downloadFail'),
      tHistoryConfirmDelete: t('history.confirmDelete'),
      tHistoryDeleteContent: t('history.deleteContent'),
      tHistoryDeleting: t('history.deleting'),
      tHistoryDeleteSuccess: t('history.deleteSuccess'),
      tHistoryDeleteFail: t('history.deleteFail'),
      tDramaGenerating: t('drama.generating'), tDramaShowcaseGenerating: t('drama.showcaseGenerating'),
      tDramaShowcaseShort: t('drama.showcaseShort'), tDramaMakeWithPhoto: t('drama.makeWithPhoto', { cost: '' }).replace(' ·  hairs', '').replace(' · 发丝', ''),
      tDramaMakeSketch: t('drama.makeSketch'), tDramaSaveAlbum: t('drama.saveAlbum'),
      tDramaSaveShowcase: t('drama.saveShowcase'),
      tDramaHairsVip: t('drama.hairsSuffix', { cost: 600 }), tDramaHairs: t('drama.hairsSuffix', { cost: 800 }),
      tDramaSheetVip: t('drama.makeWithPhoto', { cost: 600 }), tDramaSheet: t('drama.makeWithPhoto', { cost: 800 }),
      tDramaClose: t('drama.close'),
      tDramaPickTipVip: t('drama.pickTip', { cost: 600 }), tDramaPickTip: t('drama.pickTip', { cost: 800 }),
      tDramaLoading: t('drama.loading')
    })
  },

  _getServiceTypeMap() {
    return {
      hair_segment: this.data.tHistoryServiceHairSegment,
      face_merge: this.data.tHistoryServiceFaceMerge,
      sketch: this.data.tHistoryServiceSketch,
      combined: this.data.tHistoryServiceCombined,
      fm_step: this.data.tHistoryServiceFmStep,
      sk_step: this.data.tHistoryServiceSkStep,
      ai_hairstyle: this.data.tHistoryServiceAiHairstyle
    }
  },

  async loadMemberInfo() {
    if (this._loadingMember) return
    this._loadingMember = true
    try {
      const res = await getMemberInfo()
      console.log('会员信息API返回:', res)
      
      if (res.member_level !== undefined) {
        const isVip = res.member_level === 'vip'
        const remainingDays = res.remaining_days || 0

        this.setData({ isVip, remainingDays })

        if (isVip) {
          // HIST_IMG_V2: 再次进入刷新第一页（已下载本地路径会被保留）
          this.loadHistoryRecords(this.data.records.length > 0)
        }
      }
    } catch (e) {
      console.error('加载会员信息失败:', e)
    } finally {
      this._loadingMember = false
    }
  },

  async loadHistoryRecords(refresh = false) {
    if (this.data.loading) return

    const currentPage = refresh ? 1 : this.data.page

    try {
      this.setData({ loading: true })

      const res = await getHistoryRecords(currentPage, this.data.pageSize)

      if (res.records !== undefined) {
        const SERVICE_TYPE_MAP = this._getServiceTypeMap()
        
        const newRecords = res.records.map(record => {
          const resultImage = record.result_image || record.result_url || ''
          const sketchImage = record.sketch_url || ''
          
          let countdownText = ''
          let countdownClass = 'valid'
          let remainingHours = 0
          
          if (record.expire_at) {
            const expireDate = new Date(record.expire_at)
            const now = new Date()
            const diffMs = expireDate - now
            
            if (diffMs <= 0) {
              countdownText = this.data.tHistoryExpired
              countdownClass = 'expired'
            } else {
              const diffHours = Math.floor(diffMs / (1000 * 60 * 60))
              const diffDays = Math.floor(diffHours / 24)
              remainingHours = diffHours
              
              if (diffDays >= 1) {
                countdownText = this.data.tHistoryDaysRemaining.replace('{days}', String(diffDays))
                if (diffDays <= 3) {
                  countdownClass = 'warning'
                }
              } else {
                countdownText = this.data.tHistoryHoursRemaining.replace('{hours}', String(diffHours))
                countdownClass = 'urgent'
              }
            }
          }
          
          // HIST_IMG_V3: 存量地址可能是旧局域网IP，只要含 /static/ 就用当前 API_BASE_URL 重组
          const toHttp = (u) => {
            if (!u) return u
            const idx = u.indexOf('/static/')
            return idx !== -1 ? API_BASE_URL + u.slice(idx) : u
          }
          // HIST_IMG_V3: 保留的本地路径必须图片后缀且文件存在，mp4等一律丢弃重下
          const validLocal = (p) => {
            if (!p || p.startsWith('http')) return ''
            try {
              const st = wx.getFileSystemManager().statSync(p)
              return st && st.size > 0 ? p : ''
            } catch (e) { return '' }
          }
          const prev = (this.data.records || []).find(r => r.id === record.id)
          return {
            ...record,
            id: record.id,
            result_image: prev ? validLocal(prev.result_image) : '',
            sketch_image: prev ? validLocal(prev.sketch_image) : '',
            result_image_http: toHttp(resultImage),
            sketch_image_http: toHttp(sketchImage),
            has_sketch: !!sketchImage,
            service_type: record.service_type || 'combined',
            service_type_text: SERVICE_TYPE_MAP[record.service_type] || this.data.tHistoryDefaultServiceType,
            is_expired: record.is_expired || false,
            created_at: this.formatDate(record.created_at),
            countdown_text: countdownText,
            countdown_class: countdownClass,
            remaining_hours: remainingHours
          }
        })

        const merged = refresh ? newRecords : [...this.data.records, ...newRecords]
        const seen = new Set()
        const deduped = merged.filter(r => seen.has(r.id) ? false : (seen.add(r.id), true))
        this.setData({
          records: deduped,
          page: currentPage + 1,
          hasMore: res.records.length === this.data.pageSize,
          loading: false
        })
        // http 图片真机 image 组件不加载，下载到本地再显示（原始地址在 *_http）
        this.downloadImagesToLocal(newRecords)
      } else {
        console.error('API返回错误:', res)
        this.setData({ loading: false })
      }
    } catch (e) {
      console.error('加载历史记录失败:', e)
      this.setData({ loading: false })
      wx.showToast({ title: this.data.tHistoryLoadFail, icon: 'none' })
    }
  },

  onImageLoad(e) {
    console.log('历史图片显示成功:', e.currentTarget.dataset.index, e.currentTarget.dataset.type, e.detail.width, e.detail.height)
  },

  downloadImagesToLocal(newRecords) {
    const jobs = []
    newRecords.forEach(record => {
      [['result_image_http', 'result_image'], ['sketch_image_http', 'sketch_image']].forEach(([httpField, displayField]) => {
        const httpUrl = record[httpField]
        if (!httpUrl || !httpUrl.startsWith('http')) return
        if (record[displayField]) return
        jobs.push(new Promise(resolve => {
          // HIST_IMG_V4: 不指定 filePath（指定路径曾出现文件未落盘却 setData 的 404），用临时文件并校验存在
          const attempt = (left) => {
            wx.downloadFile({
              url: httpUrl,
              success: (res) => {
                const p = res.tempFilePath
                let okFile = false
                if (res.statusCode === 200 && p) {
                  try { const st = wx.getFileSystemManager().statSync(p); okFile = st && st.size > 0 } catch (e) {}
                }
                if (okFile) resolve({ id: record.id, displayField, path: p })
                else if (left > 0) attempt(left - 1)
                else { console.error('HIST_IMG_V4 下载失败:', record.id, displayField, res.statusCode, httpUrl); resolve(null) }
              },
              fail: (err) => {
                if (left > 0) attempt(left - 1)
                else { console.error('HIST_IMG_V4 下载失败:', record.id, displayField, err && err.errMsg, httpUrl); resolve(null) }
              }
            })
          }
          attempt(1)
        }))
      })
    })
    if (!jobs.length) return
    Promise.all(jobs).then(results => {
      const ok = results.filter(Boolean)
      if (!ok.length) return
      const records = this.data.records.map(r => {
        const mine = ok.filter(x => x.id === r.id)
        if (!mine.length) return r
        const next = { ...r }
        mine.forEach(x => { next[x.displayField] = x.path })
        return next
      })
      this.setData({ records }, () => {
        console.log('HIST_IMG_V5 本地图片已统一更新:', ok.length, '张') 
      })
    })
  },

  loadMore() {
    if (!this.data.hasMore && !this.data.loading) {
      wx.showToast({ title: this.data.tHistoryNoMore, icon: 'none' })
      return
    }
    this.loadHistoryRecords(false)
  },

  viewDetail(e) {
    const { id } = e.currentTarget.dataset
    
    const record = this.data.records.find(r => r.id === id)
    if (!record) return
    
    if (record.is_expired) {
      wx.showToast({ title: this.data.tHistoryRecordExpired, icon: 'none' })
      return
    }

    const menuItems = [this.data.tHistoryPreviewAll]
    if (record.result_image) menuItems.push(this.data.tHistoryDownloadOriginal)
    if (record.sketch_image) menuItems.push(this.data.tHistoryDownloadSketch)
    if (record.result_image && record.sketch_image) menuItems.push(this.data.tHistorySaveCombined)
    menuItems.push(this.data.tHistoryDeleteRecord)

    wx.showActionSheet({
      itemList: menuItems,
      success: (res) => {
        const action = menuItems[res.tapIndex]
        
        if (action === this.data.tHistoryPreviewAll) {
          const imageUrls = []
          if (record.result_image) imageUrls.push(record.result_image)
          if (record.sketch_image) imageUrls.push(record.sketch_image)
          if (imageUrls.length > 0) {
            wx.previewImage({
              urls: imageUrls,
              current: imageUrls[0]
            })
          }
        } else if (action === this.data.tHistoryDownloadOriginal) {
          this.downloadImage(record.result_image, this.data.tHistoryResultLabel)
        } else if (action === this.data.tHistoryDownloadSketch) {
          this.downloadImage(record.sketch_image, this.data.tHistorySketchLabel)
        } else if (action === this.data.tHistorySaveCombined) {
          this.saveCombinedImage(record)
        } else if (action === this.data.tHistoryDeleteRecord) {
          this.deleteRecord({ currentTarget: { dataset: { id } } })
        }
      }
    })
  },

  saveCombinedImage(record) {
    wx.showLoading({ title: this.data.tHistoryGeneratingCombined })

    const images = []
    if (record.result_image_http) images.push({ url: record.result_image_http, label: this.data.tHistoryResultLabel })
    if (record.sketch_image_http) images.push({ url: record.sketch_image_http, label: this.data.tHistorySketchLabel })

    const TARGET_WIDTH = 1080
    const LABEL_HEIGHT = 60
    const GAP = 20
    const downloaded = []

    let completed = 0
    const checkAllDone = () => {
      completed++
      if (completed < images.length) return

      let totalHeight = 0
      const drawInfos = []
      for (let i = 0; i < downloaded.length; i++) {
        const info = downloaded[i]
        const scale = TARGET_WIDTH / info.width
        const drawHeight = Math.round(info.height * scale)
        drawInfos.push({
          path: info.path,
          label: info.label,
          y: totalHeight,
          drawWidth: TARGET_WIDTH,
          drawHeight: drawHeight
        })
        totalHeight += drawHeight + LABEL_HEIGHT
        if (i < downloaded.length - 1) totalHeight += GAP
      }

      const canvasWidth = TARGET_WIDTH
      const canvasHeight = totalHeight

      this.setData({
        canvasWidth: canvasWidth,
        canvasHeight: canvasHeight
      }, () => {
        const ctx = wx.createCanvasContext('combinedCanvas', this)

        ctx.setFillStyle('#ffffff')
        ctx.fillRect(0, 0, canvasWidth, canvasHeight)

        for (const d of drawInfos) {
          ctx.drawImage(d.path, 0, d.y, d.drawWidth, d.drawHeight)

          ctx.setFillStyle('rgba(0, 0, 0, 0.5)')
          ctx.fillRect(0, d.y + d.drawHeight, canvasWidth, LABEL_HEIGHT)
          ctx.setFillStyle('#ffffff')
          ctx.setFontSize(28)
          ctx.setTextAlign('center')
          ctx.fillText(d.label, canvasWidth / 2, d.y + d.drawHeight + 40)
        }

        ctx.draw(false, () => {
          setTimeout(() => {
            wx.canvasToTempFilePath({
              canvasId: 'combinedCanvas',
              x: 0,
              y: 0,
              width: canvasWidth,
              height: canvasHeight,
              destWidth: canvasWidth,
              destHeight: canvasHeight,
              fileType: 'jpg',
              quality: 0.92,
              success: (res) => {
                wx.saveImageToPhotosAlbum({
                  filePath: res.tempFilePath,
                  success: () => {
                    wx.hideLoading()
                    wx.showToast({ title: this.data.tHistoryCombinedSaved, icon: 'success' })
                  },
                  fail: () => {
                    wx.hideLoading()
                    wx.showToast({ title: this.data.tHistorySaveFail, icon: 'none' })
                  }
                })
              },
              fail: () => {
                wx.hideLoading()
                wx.showToast({ title: this.data.tHistoryGenerateFail, icon: 'none' })
              }
            }, this)
          }, 500)
        })
      })
    }

    images.forEach((img, idx) => {
      wx.downloadFile({
        url: img.url,
        success: (res) => {
          if (res.statusCode !== 200) {
            completed++
            return
          }
          wx.getImageInfo({
            src: res.tempFilePath,
            success: (info) => {
              downloaded[idx] = {
                path: res.tempFilePath,
                width: info.width,
                height: info.height,
                label: img.label
              }
              checkAllDone()
            },
            fail: () => {
              completed++
            }
          })
        },
        fail: () => {
          completed++
        }
      })
    })
  },

  downloadCombinedImage(e) {
    const { id } = e.currentTarget.dataset
    const record = this.data.records.find(r => r.id === id)
    if (!record) return

    if (record.is_expired) {
      wx.showToast({ title: this.data.tHistoryExpiredDownload, icon: 'none' })
      return
    }

    if (!record.result_image && !record.sketch_image) {
      wx.showToast({ title: this.data.tHistoryNoImage, icon: 'none' })
      return
    }

    wx.showModal({
      title: this.data.tHistoryDownloadImage,
      content: this.data.tHistoryDownloadTip,
      confirmText: this.data.tHistoryGoPreview,
      cancelText: this.data.tHistoryGotIt,
      success: (res) => {
        if (res.confirm) {
          this.viewDetail({ currentTarget: { dataset: { id } } })
        }
      }
    })
  },

  // 素描图做短剧：先选风格，再生成
  makeSketchDrama(e) {
    const id = e.currentTarget.dataset.id
    const record = this.data.records.find(r => r.id === id)
    if (!record || !record.sketch_image || this.data.dramaGenerating) return
    wx.showActionSheet({
      itemList: SKETCH_STYLES.map(s => dramaDisplayLabel(s)), // HAIR_LIB_EN_V1
      success: (res) => {
        const style = SKETCH_STYLES[res.tapIndex].value
        let httpUrl = record.sketch_image_http || record.sketch_image
        if (httpUrl.startsWith('/static/')) httpUrl = API_BASE_URL + httpUrl
        this.setData({ dramaRecordId: id, dramaKind: 'sketch' })
        startSketchDrama(this, httpUrl, style)
      }
    })
  },

  // 发型立体展示 HAIR_SHOWCASE_V1：仅发型提取记录（无面容，不做短剧）
  makeHairShowcase(e) {
    const id = e.currentTarget.dataset.id
    const record = this.data.records.find(r => r.id === id)
    if (!record || !record.result_image_http || this.data.dramaGenerating) return
    let httpUrl = record.result_image_http
    if (httpUrl.startsWith('/static/')) httpUrl = API_BASE_URL + httpUrl
    this.setData({ dramaRecordId: id, dramaKind: 'showcase' })
    startHairShowcase(this, httpUrl)
  },

  // 结果图（融合/一键生成）做短剧 FUSION_DRAMA_V1 + DRAMA_LIBRARY_V1：
  // 打开共用剧情仓库弹层（精选10/抽卡/默认/搜索），点选剧情即生成；发型提取走立体展示
  makeResultDrama(e) {
    const id = e.currentTarget.dataset.id
    const record = this.data.records.find(r => r.id === id)
    if (!record || !record.result_image_http || this.data.dramaGenerating) return
    this.setData({ showDramaPicker: true, dramaPickerRecordId: id })
  },

  closeDramaPicker() {
    this.setData({ showDramaPicker: false, dramaPickerRecordId: null })
  },

  // 弹层内点击不冒泡到遮罩，避免误关
  noopDramaPicker() {},

  // 仓库点选（含搜索结果）即按原流程生成，价格预检在 startDrama 内
  onDramaPickerSelect(e) {
    const template = e.detail && e.detail.value
    const id = this.data.dramaPickerRecordId
    const record = this.data.records.find(r => r.id === id)
    if (!template || !record || !record.result_image_http || this.data.dramaGenerating) {
      this.closeDramaPicker()
      return
    }
    let httpUrl = record.result_image_http
    if (httpUrl.startsWith('/static/')) httpUrl = API_BASE_URL + httpUrl
    this.setData({ showDramaPicker: false, dramaPickerRecordId: null, dramaTemplate: template, dramaRecordId: id, dramaKind: 'result' })
    startDrama(this, httpUrl, template, '')
  },

  saveDramaVideo() {
    saveDramaVideoFile(this.data.dramaVideoUrl)
  },

  onImageError(e) { this._handleImgError(e, 'result_image') },

  onSketchError(e) { this._handleImgError(e, 'sketch_image') },

  // HIST_IMG_V4: 显示失败清空坏路径并重新下载一次，防毒化
  _handleImgError(e, displayField) {
    const index = e.currentTarget.dataset.index
    const record = this.data.records[index]
    console.error('HIST_IMG_V4 图片显示失败:', index, displayField, e.detail && e.detail.errMsg)
    if (!record) return
    const key = record.id + '_' + displayField
    this._imgRetry = this._imgRetry || {}
    const records = this.data.records.map(r => r.id === record.id ? { ...r, [displayField]: '' } : r)
    this.setData({ records })
    if (this._imgRetry[key]) return
    this._imgRetry[key] = true
    const fresh = records.find(r => r.id === record.id)
    if (fresh) this.downloadImagesToLocal([fresh])
  },

  showDownloadMenu(e) {
    const { id, type } = e.currentTarget.dataset
    const record = this.data.records.find(r => r.id === id)
    if (!record) return

    if (record.is_expired) {
      wx.showToast({ title: this.data.tHistoryExpiredDownload, icon: 'none' })
      return
    }

    const imageUrl = type === 'sketch' ? record.sketch_image : record.result_image
    if (!imageUrl) {
      wx.showToast({ title: this.data.tHistoryNoImage, icon: 'none' })
      return
    }

    wx.showActionSheet({
      itemList: [this.data.tHistoryPreviewImage, this.data.tHistoryDownloadToPhone],
      success: (res) => {
        if (res.tapIndex === 0) {
          wx.previewImage({
            urls: [imageUrl],
            current: imageUrl
          })
        } else if (res.tapIndex === 1) {
          this.downloadImage(imageUrl, type === 'sketch' ? this.data.tHistorySketchLabel : this.data.tHistoryResultLabel)
        }
      }
    })
  },

  downloadImage(imageUrl, imageType) {
    // 已下载到本地的图片直接存相册
    if (imageUrl && !imageUrl.startsWith('http')) {
      wx.saveImageToPhotosAlbum({
        filePath: imageUrl,
        success: () => wx.showToast({ title: this.data.tHistorySavedToAlbum.replace('{type}', imageType), icon: 'success' }),
        fail: () => wx.showToast({ title: this.data.tHistorySaveFail, icon: 'none' })
      })
      return
    }
    wx.showLoading({ title: this.data.tHistoryDownloading })
    
    wx.downloadFile({
      url: imageUrl,
      success: (res) => {
        if (res.statusCode === 200) {
          wx.saveImageToPhotosAlbum({
            filePath: res.tempFilePath,
            success: () => {
              wx.hideLoading()
              wx.showToast({
                title: this.data.tHistorySavedToAlbum.replace('{type}', imageType),
                icon: 'success'
              })
            },
            fail: (err) => {
              wx.hideLoading()
              if (err.errMsg && err.errMsg.includes('auth deny')) {
                wx.showModal({
                  title: app.t('common.tip'),
                  content: this.data.tHistoryNeedAlbumAuth,
                  confirmText: this.data.tHistoryGoAuth,
                  success: (modalRes) => {
                    if (modalRes.confirm) {
                      wx.openSetting()
                    }
                  }
                })
              } else {
                wx.showToast({ title: this.data.tHistorySaveFail, icon: 'none' })
              }
            }
          })
        } else {
          wx.hideLoading()
          wx.showToast({ title: this.data.tHistoryDownloadFail, icon: 'none' })
        }
      },
      fail: () => {
        wx.hideLoading()
        wx.showToast({ title: this.data.tHistoryDownloadFail, icon: 'none' })
      }
    })
  },

  goToMember() {
    wx.switchTab({ url: '/pages/profile/profile' })
  },

  startCountdownTimer() {
    this.stopCountdownTimer()
    
    this.data.countdownTimer = setInterval(() => {
      this.updateCountdowns()
    }, 60 * 60 * 1000)
  },

  stopCountdownTimer() {
    if (this.data.countdownTimer) {
      clearInterval(this.data.countdownTimer)
      this.setData({ countdownTimer: null })
    }
  },

  updateCountdowns() {
    const records = this.data.records.map(record => {
      if (record.expire_at) {
        const expireDate = new Date(record.expire_at)
        const now = new Date()
        const diffMs = expireDate - now
        
        let countdownText = ''
        let countdownClass = 'valid'
        let remainingHours = 0
        
        if (diffMs <= 0) {
          countdownText = this.data.tHistoryExpired
          countdownClass = 'expired'
        } else {
          const diffHours = Math.floor(diffMs / (1000 * 60 * 60))
          const diffDays = Math.floor(diffHours / 24)
          remainingHours = diffHours
          
          if (diffDays >= 1) {
            countdownText = this.data.tHistoryDaysRemaining.replace('{days}', String(diffDays))
            if (diffDays <= 3) {
              countdownClass = 'warning'
            }
          } else {
            countdownText = this.data.tHistoryHoursRemaining.replace('{hours}', String(diffHours))
            countdownClass = 'urgent'
          }
        }
        
        return {
          ...record,
          countdown_text: countdownText,
          countdown_class: countdownClass,
          remaining_hours: remainingHours
        }
      }
      return record
    })
    
    this.setData({ records })
  },

  deleteRecord(e) {
    const { id } = e.currentTarget.dataset
    
    wx.showModal({
      title: this.data.tHistoryConfirmDelete,
      content: this.data.tHistoryDeleteContent,
      confirmColor: '#ff3b30',
      success: (res) => {
        if (res.confirm) {
          this.executeDelete(id)
        }
      }
    })
  },

  executeDelete(recordId) {
    wx.showLoading({ title: this.data.tHistoryDeleting })
    
    const token = wx.getStorageSync('token')
    
    wx.request({
      url: `${API_BASE_URL}/api/history/delete`,
      method: 'DELETE',
      data: { record_id: recordId },
      header: {
        'Content-Type': 'application/json',
        'Authorization': `Bearer ${token}`
      },
      success: (res) => {
        wx.hideLoading()
        
        if (res.statusCode === 200) {
          wx.showToast({ title: this.data.tHistoryDeleteSuccess, icon: 'success' })
          
          const records = this.data.records.filter(r => r.id !== recordId)
          this.setData({ records })
        } else {
          wx.showToast({ 
            title: res.data.error || this.data.tHistoryDeleteFail, 
            icon: 'none' 
          })
        }
      },
      fail: () => {
        wx.hideLoading()
        wx.showToast({ title: this.data.tHistoryDeleteFail, icon: 'none' })
      }
    })
  },

  formatDate(dateStr) {
    if (!dateStr) return ''
    const d = new Date(dateStr)
    const year = d.getFullYear()
    const month = String(d.getMonth() + 1).padStart(2, '0')
    const day = String(d.getDate()).padStart(2, '0')
    const hour = String(d.getHours()).padStart(2, '0')
    const minute = String(d.getMinutes()).padStart(2, '0')
    return `${year}-${month}-${day} ${hour}:${minute}`
  }
})

import { uploadFile } from '../../utils/request.js'
import { isPremium, refreshUserInfo } from '../../utils/auth.js'
import { API_BASE_URL } from '../../utils/constants.js'
import { generateAIHairstyle, getHairstyleSuggestions, addHairstyleSuggestion, updateHairstyleSuggestion, deleteHairstyleSuggestion, hideDefaultHairstyle, generateDrama, getDramaStatus } from '../../api/hair.js'

const app = getApp()

Page({
  data: {
    customerUrl: '',
    customerHttpUrl: '',
    description: '',
    referenceImage: '',
    referenceDisplayUrl: '',
    suggestions: [],
    generating: false,
    genProgress: 0,
    resultUrl: '',
    isPremium: false,
    cost: 88,
    // i18n
    tTitle: '',
    tUploadPhoto: '',
    tUploadTip: '',
    tInputLabel: '',
    tInputPlaceholder: '',
    tGenerate: '',
    tGenerating: '',
    tGeneratingTip: '',
    tCost: '',
    tCostVip: '',
    tSuggestions: '',
    tReferencePhoto: '',
    tReferenceTip: '',
    tUploadReference: '',
    tResultTitle: '',
    tOriginalTitle: '',
    tSaveResult: '',
    tRegenerate: '',
    tBackHome: '',
    tNoDescription: '',
    tNoPhoto: '',
    tSuccess: '',
    tFail: '',
    tAddCustom: '',
    tEditHairstyle: '',
    tDeleteHairstyle: '',
    tInputHairstyleName: '',
    tInputHairstylePlaceholder: '',
    tConfirmDelete: '',
    tMaxCustomReached: '',
    tNameTooLong: '',
    showEditDialog: false,
    editingSuggestion: null,
    editName: '',
    editReferenceImage: '',
    editReferenceDisplayUrl: '',
    editOverridesDefault: null,
    inputFocus: false,
    // 短剧主角
    showDramaPanel: false,
    dramaTemplate: 'ceo',
    dramaTemplates: [
      { key: 'ceo', name: '霸总办公室' },
      { key: 'ancient', name: '古装江湖' },
      { key: 'workplace', name: '职场逆袭' },
      { key: 'city_night', name: '都市夜景' }
    ],
    dramaGenerating: false,
    dramaVideoUrl: '',
    dramaProgress: 0,
    dramaProgressMessage: ''
  },

  onLoad() {
    this._loadI18n()
    this.loadSuggestions()
    this.setData({
      isPremium: isPremium(),
      cost: isPremium() ? 46 : 88
    })
  },

  _loadI18n() {
    const t = (key) => app.t(key)
    const isVip = isPremium()

    this.setData({
      tTitle: t('aiHairstyle.title'),
      tUploadPhoto: t('aiHairstyle.uploadPhoto'),
      tUploadTip: t('aiHairstyle.uploadTip'),
      tInputLabel: t('aiHairstyle.inputLabel'),
      tInputPlaceholder: t('aiHairstyle.inputPlaceholder'),
      tGenerate: t('aiHairstyle.generate'),
      tGenerating: t('aiHairstyle.generating'),
      tGeneratingTip: t('aiHairstyle.generatingTip'),
      tCost: t('aiHairstyle.cost'),
      tCostVip: t('aiHairstyle.costVip'),
      tSuggestions: t('aiHairstyle.suggestions'),
      tReferencePhoto: t('aiHairstyle.referencePhoto'),
      tReferenceTip: t('aiHairstyle.referenceTip'),
      tUploadReference: t('aiHairstyle.uploadReference'),
      tResultTitle: t('aiHairstyle.resultTitle'),
      tOriginalTitle: t('aiHairstyle.originalTitle'),
      tSaveResult: t('aiHairstyle.saveResult'),
      tRegenerate: t('aiHairstyle.regenerate'),
      tBackHome: t('aiHairstyle.backHome'),
      tNoDescription: t('aiHairstyle.noDescription'),
      tNoPhoto: t('aiHairstyle.noPhoto'),
      tSuccess: t('aiHairstyle.success'),
      tFail: t('aiHairstyle.fail'),
      tAddCustom: t('aiHairstyle.addCustom'),
      tEditHairstyle: t('aiHairstyle.editHairstyle'),
      tDeleteHairstyle: t('aiHairstyle.deleteHairstyle'),
      tInputHairstyleName: t('aiHairstyle.inputHairstyleName'),
      tInputHairstylePlaceholder: t('aiHairstyle.inputHairstylePlaceholder'),
      tConfirmDelete: t('aiHairstyle.confirmDelete'),
      tMaxCustomReached: t('aiHairstyle.maxCustomReached'),
      tNameTooLong: t('aiHairstyle.nameTooLong'),
      isVip: isVip
    })
  },

  async loadSuggestions() {
    try {
      const res = await getHairstyleSuggestions()
      if (res.success) {
        this.setData({ suggestions: res.suggestions })
      }
    } catch (e) {
      console.error('加载推荐发型失败:', e)
      this.setData({ suggestions: [] })
    }
  },

  showAddDialog() {
    this.setData({
      showEditDialog: true,
      editingSuggestion: null,
      editName: '',
      editReferenceImage: '',
      editReferenceDisplayUrl: '',
      editOverridesDefault: null,
      inputFocus: true
    })
  },

  showEditDialog(e) {
    const dataset = e.currentTarget.dataset
    console.log('[showEditDialog] dataset:', dataset)
    const item = {
      id: dataset.id,
      name: dataset.name,
      reference_image: dataset.reference || '',
      is_custom: dataset.isCustom,
      overrides_default: dataset.overridesDefault || null
    }
    console.log('[showEditDialog] item:', item)
    this.setData({
      showEditDialog: true,
      editingSuggestion: item,
      editName: item.name,
      editReferenceImage: item.reference_image || '',
      editReferenceDisplayUrl: item.reference_image || '',
      editOverridesDefault: item.is_custom ? (item.overrides_default || null) : item.name,
      inputFocus: true
    })
  },

  closeEditDialog() {
    this.setData({
      showEditDialog: false,
      editingSuggestion: null,
      editName: '',
      editReferenceImage: '',
      editReferenceDisplayUrl: '',
      editOverridesDefault: null,
      inputFocus: false
    })
  },

  onEditNameInput(e) {
    this.setData({ editName: e.detail.value })
  },

  chooseEditReferenceImage() {
    wx.chooseMedia({
      count: 1,
      mediaType: ['image'],
      sourceType: ['album', 'camera'],
      sizeType: ['compressed'],
      success: async (res) => {
        const tempFilePath = res.tempFiles[0].tempFilePath
        await this.uploadEditReferenceImage(tempFilePath)
      }
    })
  },

  async uploadEditReferenceImage(filePath) {
    wx.showLoading({ title: app.t('common.uploading') })

    try {
      const compressedPath = await new Promise((resolve) => {
        wx.compressImage({
          src: filePath,
          quality: 80,
          success: (res) => resolve(res.tempFilePath),
          fail: () => resolve(filePath)
        })
      })

      // 先显示本地预览
      this.setData({
        editReferenceDisplayUrl: compressedPath
      })

      const res = await uploadFile(compressedPath)

      if (res.success && res.url) {
        const fullHttpUrl = res.url.startsWith('/static/')
          ? API_BASE_URL + res.url
          : res.url

        console.log('[上传参考图] 服务器返回 URL:', fullHttpUrl)

        this.setData({
          editReferenceImage: fullHttpUrl
        })
        wx.hideLoading()
      } else {
        throw new Error(res.error || app.t('common.uploadFail'))
      }
    } catch (e) {
      console.error('上传参考图失败:', e)
      wx.hideLoading()
      wx.showToast({ title: e.message || app.t('common.uploadFail'), icon: 'none' })
    }
  },

  deleteEditReferenceImage() {
    this.setData({
      editReferenceImage: '',
      editReferenceDisplayUrl: ''
    })
  },

  async confirmEdit() {
    const name = this.data.editName.trim()
    if (!name) {
      wx.showToast({ title: this.data.tInputHairstyleName, icon: 'none' })
      return
    }
    if (name.length > 20) {
      wx.showToast({ title: this.data.tNameTooLong, icon: 'none' })
      return
    }

    const data = {
      name,
      reference_image: this.data.editReferenceImage || '',
      overrides_default: this.data.editOverridesDefault || null
    }

    console.log('[confirmEdit] editingSuggestion:', this.data.editingSuggestion)
    console.log('[confirmEdit] data:', data)

    try {
      // 项目自带发型没有 id：编辑它 = 新建一条覆盖记录（overrides_default 已带原名），走 POST
      // 自定义/已覆盖发型有 id：走 PUT 更新
      if (this.data.editingSuggestion && this.data.editingSuggestion.id) {
        const suggestionId = this.data.editingSuggestion.id
        console.log('[confirmEdit] PUT to ID:', suggestionId)
        const res = await updateHairstyleSuggestion(suggestionId, data)
        console.log('[confirmEdit] response:', res)
        if (res.success) {
          wx.showToast({ title: app.t('common.saveSuccess'), icon: 'success' })
          this.closeEditDialog()
          await this.loadSuggestions()
        }
      } else {
        const res = await addHairstyleSuggestion(data)
        if (res.success) {
          wx.showToast({ title: app.t('common.saveSuccess'), icon: 'success' })
          this.closeEditDialog()
          await this.loadSuggestions()
        } else {
          wx.showToast({ title: res.error || this.data.tMaxCustomReached, icon: 'none' })
        }
      }
    } catch (e) {
      console.error('保存发型失败:', e)
      wx.showToast({ title: e.message || '保存失败', icon: 'none' })
    }
  },

  async deleteSuggestion(e) {
    const dataset = e.currentTarget.dataset
    const item = {
      id: dataset.id,
      name: dataset.name,
      is_custom: dataset.isCustom,
      overrides_default: dataset.overridesDefault || null
    }

    wx.showModal({
      title: this.data.tDeleteHairstyle,
      content: `${this.data.tConfirmDelete}"${item.name}"？`,
      success: async (res) => {
        if (res.confirm) {
          try {
            // 自带发型（含已编辑覆盖的）：仅对自己隐藏；纯自定义：直接删除
            const result = item.overrides_default
              ? await hideDefaultHairstyle(item.overrides_default)
              : (item.id ? await deleteHairstyleSuggestion(item.id) : await hideDefaultHairstyle(item.name))
            if (result.success) {
              wx.showToast({ title: app.t('common.deleteSuccess') || '已删除', icon: 'success' })
              if (this.data.description === item.name) {
                this.setData({ description: '' })
              }
              await this.loadSuggestions()
            }
          } catch (e) {
            console.error('删除发型失败:', e)
            wx.showToast({ title: '删除失败', icon: 'none' })
          }
        }
      }
    })
  },

  onSuggestionLongPress(e) {
    // 自带发型和自定义发型都可以编辑、删除
    const menuItems = [this.data.tEditHairstyle, this.data.tDeleteHairstyle]

    wx.showActionSheet({
      itemList: menuItems,
      success: (res) => {
        if (res.tapIndex === 0) {
          this.showEditDialog(e)
        } else if (res.tapIndex === 1) {
          this.deleteSuggestion(e)
        }
      }
    })
  },

  chooseImage() {
    wx.chooseMedia({
      count: 1,
      mediaType: ['image'],
      sourceType: ['album', 'camera'],
      sizeType: ['compressed'],
      success: async (res) => {
        const tempFilePath = res.tempFiles[0].tempFilePath
        await this.uploadImage(tempFilePath)
      }
    })
  },

  async uploadImage(filePath) {
    wx.showLoading({ title: app.t('common.uploading') })

    try {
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
        const fullHttpUrl = res.url.startsWith('/static/')
          ? API_BASE_URL + res.url
          : res.url

        this.setData({ customerHttpUrl: fullHttpUrl })

        wx.downloadFile({
          url: fullHttpUrl,
          success: (downloadRes) => {
            if (downloadRes.statusCode === 200) {
              this.setData({ customerUrl: downloadRes.tempFilePath })
            } else {
              this.setData({ customerUrl: fullHttpUrl })
            }
            wx.hideLoading()
          },
          fail: () => {
            this.setData({ customerUrl: fullHttpUrl })
            wx.hideLoading()
          }
        })
      } else {
        throw new Error(res.error || app.t('common.uploadFail'))
      }
    } catch (e) {
      console.error('上传图片失败:', e)
      wx.hideLoading()
      wx.showToast({ title: e.message || app.t('common.uploadFail'), icon: 'none' })
    }
  },

  deleteImage() {
    this.setData({ customerUrl: '', customerHttpUrl: '' })
  },

  onDescriptionInput(e) {
    this.setData({ description: e.detail.value })
  },

  selectSuggestion(e) {
    const name = e.currentTarget.dataset.name
    const reference = e.currentTarget.dataset.reference || ''
    this.setData({
      description: name,
      referenceImage: reference,
      referenceDisplayUrl: reference
    })
  },

  chooseReferenceImage() {
    wx.chooseMedia({
      count: 1,
      mediaType: ['image'],
      sourceType: ['album', 'camera'],
      sizeType: ['compressed'],
      success: async (res) => {
        const tempFilePath = res.tempFiles[0].tempFilePath
        await this.uploadReferenceImage(tempFilePath)
      }
    })
  },

  async uploadReferenceImage(filePath) {
    wx.showLoading({ title: app.t('common.uploading') })

    try {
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
        const fullHttpUrl = res.url.startsWith('/static/')
          ? API_BASE_URL + res.url
          : res.url

        this.setData({ referenceImage: fullHttpUrl })

        wx.downloadFile({
          url: fullHttpUrl,
          success: (downloadRes) => {
            if (downloadRes.statusCode === 200) {
              this.setData({ referenceDisplayUrl: downloadRes.tempFilePath })
            } else {
              this.setData({ referenceDisplayUrl: fullHttpUrl })
            }
            wx.hideLoading()
          },
          fail: () => {
            this.setData({ referenceDisplayUrl: fullHttpUrl })
            wx.hideLoading()
          }
        })
      } else {
        throw new Error(res.error || app.t('common.uploadFail'))
      }
    } catch (e) {
      console.error('上传参考图失败:', e)
      wx.hideLoading()
      wx.showToast({ title: e.message || app.t('common.uploadFail'), icon: 'none' })
    }
  },

  deleteReferenceImage() {
    this.setData({ referenceImage: '', referenceDisplayUrl: '' })
  },

  async generate() {
    if (!this.data.customerHttpUrl) {
      wx.showToast({ title: this.data.tNoPhoto, icon: 'none' })
      return
    }
    if (!this.data.description.trim()) {
      wx.showToast({ title: this.data.tNoDescription, icon: 'none' })
      return
    }

    this.setData({ generating: true, resultUrl: '', genProgress: 0 })
    // 进度条：按约60秒估算推进，封顶95%，成功后跳100%
    const startTime = Date.now()
    this._genTimer = setInterval(() => {
      const elapsed = (Date.now() - startTime) / 1000
      const p = Math.min(95, Math.floor(95 * (1 - Math.exp(-elapsed / 35))))
      this.setData({ genProgress: p })
    }, 500)

    try {
      const res = await generateAIHairstyle({
        customer_image: this.data.customerHttpUrl,
        description: this.data.description.trim(),
        reference_image: this.data.referenceImage || ''
      })

      if (res.success) {
        // 结果图是 http 地址，image 组件真机不加载，先下载到本地再显示
        const httpUrl = res.result_url.startsWith('/static/')
          ? API_BASE_URL + res.result_url
          : res.result_url
        this.setData({ resultHttpUrl: httpUrl })
        wx.downloadFile({
          url: httpUrl,
          success: (downloadRes) => {
            this.setData({ resultUrl: downloadRes.statusCode === 200 ? downloadRes.tempFilePath : httpUrl })
          },
          fail: () => {
            this.setData({ resultUrl: httpUrl })
          }
        })
        wx.showToast({ title: this.data.tSuccess, icon: 'success' })
        refreshUserInfo()
      } else {
        wx.showToast({ title: res.error || this.data.tFail, icon: 'none' })
      }
    } catch (e) {
      console.error('AI发型生成失败:', e)
      wx.showToast({ title: e.message || this.data.tFail, icon: 'none' })
    } finally {
      clearInterval(this._genTimer)
      this.setData({ genProgress: 100 })
      setTimeout(() => this.setData({ generating: false }), 400)
    }
  },

  previewImage(e) {
    const url = e.currentTarget.dataset.url
    if (!url) return
    wx.previewImage({
      current: url,
      urls: [url]
    })
  },

  saveResult() {
    if (!this.data.resultUrl) return
    wx.downloadFile({
      url: this.data.resultHttpUrl || this.data.resultUrl,
      success: (res) => {
        wx.saveImageToPhotosAlbum({
          filePath: res.tempFilePath,
          success: () => {
            wx.showToast({ title: app.t('common.saveSuccess'), icon: 'success' })
          },
          fail: () => {
            wx.showToast({ title: app.t('common.saveFail'), icon: 'none' })
          }
        })
      },
      fail: () => {
        wx.showToast({ title: app.t('common.saveFail'), icon: 'none' })
      }
    })
  },

  regenerate() {
    this.setData({ resultUrl: '', dramaVideoUrl: '', showDramaPanel: false })
    this.generate()
  },

  // 短剧主角
  toggleDramaPanel() {
    this.setData({ showDramaPanel: !this.data.showDramaPanel })
  },

  selectDramaTemplate(e) {
    this.setData({ dramaTemplate: e.currentTarget.dataset.key })
  },

  async generateDramaVideo() {
    if (!this.data.resultUrl || this.data.dramaGenerating) return
    this.setData({ 
      dramaGenerating: true,
      dramaProgress: 0,
      dramaProgressMessage: '任务已提交，等待处理...',
      dramaVideoUrl: ''
    })
    
    try {
      // 提交任务，获取 task_id
      const submitResult = await generateDrama({
        image_url: this.data.resultHttpUrl || this.data.resultUrl,
        template: this.data.dramaTemplate
      })
      
      if (!submitResult.success || !submitResult.task_id) {
        throw new Error(submitResult.error || '任务提交失败')
      }
      
      const taskId = submitResult.task_id
      
      // 开始轮询任务状态
      await this.pollDramaStatus(taskId)
      
    } catch (e) {
      console.error('短剧生成失败详情:', e)
      const msg = (e && (e.detail || e.error || e.message)) || '短剧主角即将上线，敬请期待'
      wx.showModal({ title: '短剧生成失败', content: String(msg).slice(0, 500), showCancel: false })
      this.setData({ dramaGenerating: false })
    }
  },

  // 轮询短剧任务状态
  async pollDramaStatus(taskId) {
    const maxAttempts = 120 // 最多轮询 120 次（约 10 分钟）
    let attempts = 0
    
    const poll = async () => {
      attempts++
      if (attempts > maxAttempts) {
        this.setData({ 
          dramaGenerating: false,
          dramaProgressMessage: '任务超时，请稍后重试'
        })
        return
      }
      
      try {
        const statusResult = await getDramaStatus(taskId)
        
        if (statusResult.error) {
          throw new Error(statusResult.error)
        }
        
        const { status, progress, message, video_url, hairs_consumed, remaining_total } = statusResult
        
        // 更新进度
        this.setData({
          dramaProgress: progress || 0,
          dramaProgressMessage: message || '处理中...'
        })
        
        if (status === 'completed') {
          // 完成
          this.setData({ 
            dramaVideoUrl: video_url,
            dramaGenerating: false,
            dramaProgress: 100,
            dramaProgressMessage: '视频生成完成'
          })
          wx.showToast({ title: '短剧生成成功', icon: 'success' })
          refreshUserInfo()
          return
        } else if (status === 'failed') {
          // 失败
          this.setData({ 
            dramaGenerating: false,
            dramaProgressMessage: message || '生成失败'
          })
          wx.showModal({ title: '短剧生成失败', content: String(message).slice(0, 500), showCancel: false })
          return
        }
        
        // 继续轮询（每 5 秒一次）
        setTimeout(poll, 5000)
        
      } catch (e) {
        console.error('轮询状态失败:', e)
        setTimeout(poll, 5000)
      }
    }
    
    // 开始第一次轮询
    setTimeout(poll, 2000)
  },

  saveDramaVideo() {
    if (!this.data.dramaVideoUrl) return
    wx.showLoading({ title: '保存中...' })
    wx.downloadFile({
      url: this.data.dramaVideoUrl,
      filePath: wx.env.USER_DATA_PATH + '/drama_' + Date.now() + '.mp4',
      success: (res) => {
        wx.saveVideoToPhotosAlbum({
          filePath: res.filePath || res.tempFilePath,
          success: () => wx.showToast({ title: '已保存到相册', icon: 'success' }),
          fail: () => wx.showToast({ title: '保存失败，请检查相册权限', icon: 'none' })
        })
      },
      fail: () => wx.showToast({ title: '下载失败', icon: 'none' }),
      complete: () => wx.hideLoading()
    })
  }
})

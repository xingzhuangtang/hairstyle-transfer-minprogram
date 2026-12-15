import { uploadFile } from '../../utils/request.js'
import { isPremium, refreshUserInfo } from '../../utils/auth.js'
import { API_BASE_URL } from '../../utils/constants.js'
import { generateAIHairstyle, getHairstyleSuggestions, addHairstyleSuggestion, updateHairstyleSuggestion, deleteHairstyleSuggestion } from '../../api/hair.js'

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
    inputFocus: false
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
      if (this.data.editingSuggestion) {
        const suggestionId = this.data.editingSuggestion.id
        console.log('[confirmEdit] PUT to ID:', suggestionId)
        if (!suggestionId) {
          wx.showToast({ title: '发型 ID 丢失，请重新操作', icon: 'none' })
          return
        }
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
      is_custom: dataset.isCustom
    }
    if (!item.is_custom) return

    wx.showModal({
      title: this.data.tDeleteHairstyle,
      content: `${this.data.tConfirmDelete}"${item.name}"？`,
      success: async (res) => {
        if (res.confirm) {
          try {
            const result = await deleteHairstyleSuggestion(item.id)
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
    const dataset = e.currentTarget.dataset
    const isCustom = dataset.isCustom

    const menuItems = [this.data.tEditHairstyle]
    if (isCustom) {
      menuItems.push(this.data.tDeleteHairstyle)
    }

    wx.showActionSheet({
      itemList: menuItems,
      success: (res) => {
        if (res.tapIndex === 0) {
          this.showEditDialog(e)
        } else if (res.tapIndex === 1 && isCustom) {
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

    this.setData({ generating: true, resultUrl: '' })

    try {
      const res = await generateAIHairstyle({
        customer_image: this.data.customerHttpUrl,
        description: this.data.description.trim(),
        reference_image: this.data.referenceImage || ''
      })

      if (res.success) {
        this.setData({ resultUrl: res.result_url })
        wx.showToast({ title: this.data.tSuccess, icon: 'success' })
        refreshUserInfo()
      } else {
        wx.showToast({ title: res.error || this.data.tFail, icon: 'none' })
      }
    } catch (e) {
      console.error('AI发型生成失败:', e)
      wx.showToast({ title: e.message || this.data.tFail, icon: 'none' })
    } finally {
      this.setData({ generating: false })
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
      url: this.data.resultUrl,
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
    this.setData({ resultUrl: '' })
    this.generate()
  }
})

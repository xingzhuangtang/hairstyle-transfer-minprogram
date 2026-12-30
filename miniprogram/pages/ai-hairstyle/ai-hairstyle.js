import { uploadFile } from '../../utils/request.js'
import { isPremium, refreshUserInfo } from '../../utils/auth.js'
import { ensureBalance, handleBalanceError } from '../../utils/balanceCheck.js'
import { API_BASE_URL } from '../../utils/constants.js'
import { HAIR_LIBRARY, HAIR_COLOR_LIBRARY } from '../../utils/hairLibrary.js' // HAIR_COLOR_LIB_V2 色彩库与发型库同构
import { generateAIHairstyle, sendReferenceFeedback, getHairstyleSuggestions, addHairstyleSuggestion, updateHairstyleSuggestion, deleteHairstyleSuggestion, hideDefaultHairstyle, generateDrama, getDramaStatus, getHairstylePreferences, updateHairstylePreferences, setHairstylePreferenceIcon } from '../../api/hair.js'
import { getLocale } from '../../utils/i18n.js'
import { buildSharePath, buildShareQuery, ensureOwnReferralCode, enableShareMenu, getShareTitle, truncateShareDesc } from '../../utils/share.js'

const app = getApp()

Page({
  data: {
    customerUrl: '',
    customerHttpUrl: '',
    description: '',
    referenceImage: '',
    referenceDisplayUrl: '',
    // SCAN_ANALYSIS_V1 上传完成后自动扫描；点选自带/自定义参考图不自动扫（面板可手动开始）
    scanFaceAuto: false,
    scanRefAuto: false,
    suggestions: [],
    featuredSuggestions: [],
    // HAIR_LIB_V1 发型库
    showHairLib: false,
    showLibTags: true,
    libGender: '男',
    libCategories: [],
    libCategory: '全部',
    libKeyword: '',
    libItems: [],
    libTagGroups: [],
    selectedLibName: '',
    selectedLibGender: '',
    selectedTags: [],
    // HAIR_LIB_CUSTOM_V1 发型库自定义门类（复用自定义发型 suggestions 数据）
    libSection: 'style',
    customLibItems: [],
    selectedCustomName: '',
    // HAIR_COLOR_LIB_V2 色彩库（结构同发型库：热门精选默认展示+更多展开+分类+搜索+置顶+自定义）
    showColorCard: false,
    colorCategories: [],
    colorCategory: '全部',
    colorKeyword: '',
    colorItems: [],
    featuredColors: [],
    customColors: [],
    selectedColorName: '',
    selectedColorHex: '',
    showColorEditDialog: false,
    editColorName: '',
    editColorHex: '#8A6642',
    editColorImage: '',
    // HAIR_PREF_V1 发型库自定义：置顶(最多5)+自定义图标，接口失败不阻塞默认热门
    pinnedIds: [],
    prefIcons: {},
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
    // DRAMA_LIBRARY_V1 剧情仓库由共用组件 drama-picker 提供，页面只持有选中 key
    dramaTemplate: 'ceo',
    dramaGenerating: false,
    dramaVideoUrl: '',
    dramaProgress: 0,
    dramaProgressMessage: '',
    // SHARE_ATTR_V1 分享同款
    fromShareDesc: '',
    tShareSameStyle: '分享给朋友试同款',
    tShareDrama: '分享短剧给朋友',
    tSharePrefilled: '已带入同款发型描述，上传照片后可修改再生成',
    tShareFromFriendTip: ''
  },

  onLoad(options) {
    enableShareMenu()
    ensureOwnReferralCode()
    this._loadI18n()
    // SHARE_ATTR_V1 好友分享落地：只预填发型描述+提示可改，不自动生成、不扣费
    if (options && options.desc) {
      let desc = options.desc
      if (/%[0-9A-Fa-f]{2}/.test(desc)) {
        try { desc = decodeURIComponent(desc) } catch (e) {}
      }
      desc = truncateShareDesc(desc, 100)
      if (desc) {
        this.setData({
          description: desc,
          fromShareDesc: desc,
          tShareFromFriendTip: app.t('share.fromFriendTip', { desc: desc })
        })
        wx.showToast({ title: this.data.tSharePrefilled, icon: 'none', duration: 2500 })
      }
    }
    this.loadSuggestions()
    this.loadPreferences()
    this._initHairLib()
    this._initColorLib() // HAIR_COLOR_LIB_V2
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
      tShareSameStyle: t('share.shareSameStyle'),
      tShareDrama: t('share.shareDrama'),
      tSharePrefilled: t('share.prefilledTip'),
      tShareFromFriendTip: this.data.fromShareDesc ? t('share.fromFriendTip').replace('{desc}', this.data.fromShareDesc) : '',
      isVip: isVip
    })
  },

  async loadSuggestions() {
    try {
      const res = await getHairstyleSuggestions()
      if (res.success) {
        this.setData({ suggestions: res.suggestions || [] }, () => this._rebuildFeatured())
      } else {
        this._rebuildFeatured()
      }
    } catch (e) {
      console.error('加载推荐发型失败:', e)
      this.setData({ suggestions: [] }, () => this._rebuildFeatured())
    }
  },

  // HAIR_PREF_V1 偏好加载：失败静默，默认热门照常
  async loadPreferences() {
    try {
      const res = await getHairstylePreferences()
      if (!res || res.success === false) return
      const pinned = (res.pinned || []).slice()
        .sort((a, b) => (a.pin_order || 0) - (b.pin_order || 0))
        .map(i => i.hairstyle_id).filter(Boolean).slice(0, 5)
      const prefIcons = {}
      Object.keys(res.icons || {}).forEach(id => {
        if (res.icons[id]) prefIcons[id] = this._fullIconUrl(res.icons[id])
      })
      ;(res.pinned || []).forEach(i => {
        if (i.hairstyle_id && i.custom_icon_url) prefIcons[i.hairstyle_id] = this._fullIconUrl(i.custom_icon_url)
      })
      this.setData({ pinnedIds: pinned, prefIcons }, () => {
        this._rebuildFeatured()
        this._refreshLibItems()
      })
    } catch (e) {
      console.error('HAIR_PREF_V1 加载发型偏好失败，沿用默认热门:', e)
    }
  },

  _fullIconUrl(url) {
    if (!url) return ''
    return url.startsWith('/static/') ? API_BASE_URL + url : url
  },

  // HAIR_PREF_V1 热门区：置顶(带note/图标)最前，再接自定义、默认凑12
  _rebuildFeatured() {
    const pinnedIds = this.data.pinnedIds || []
    const prefIcons = this.data.prefIcons || {}
    const pinnedCards = pinnedIds.map(id => {
      const name = id.startsWith('lib:') ? id.slice(4) : id
      const lib = HAIR_LIBRARY.find(i => i.type === '款式' && i.name === name)
      if (!lib) return null
      return {
        name: lib.name,
        note: lib.note || '',
        is_pinned: true,
        is_lib: true,
        is_custom: false,
        custom_icon_url: prefIcons[id] || '',
        // 图标只显示，绝不作 reference_image
        reference_image: ''
      }
    }).filter(Boolean)
    const pinnedNames = pinnedCards.map(i => i.name)
    const all = (this.data.suggestions || []).filter(i => !pinnedNames.includes(i.name))
    const featured = pinnedCards
      .concat(all.filter(i => i.is_custom))
      .concat(all.filter(i => !i.is_custom))
      .slice(0, 12)
    this.setData({ featuredSuggestions: featured })
    this._refreshCustomLibItems() // HAIR_LIB_CUSTOM_V1 自定义门类与热门同源同步
  },

  // HAIR_LIB_CUSTOM_V1 自定义门类：只取客户自存发型（is_custom），受发型库搜索词过滤
  _refreshCustomLibItems() {
    const kw = (this.data.libKeyword || '').trim().toLowerCase()
    const items = (this.data.suggestions || []).filter(i => i.is_custom)
      .filter(i => !kw || (i.name || '').toLowerCase().includes(kw))
    this.setData({ customLibItems: items })
  },

  // HAIR_LIB_CUSTOM_V1 门类切换：style=男/女款式，custom=我的自定义
  selectLibSection(e) {
    this.setData({ libSection: e.currentTarget.dataset.section }, () => this._refreshCustomLibItems())
  },

  _applyPrefState(pinnedIds, prefIcons) {
    this.setData({ pinnedIds, prefIcons }, () => {
      this._rebuildFeatured()
      this._refreshLibItems()
    })
  },

  // HAIR_PREF_V1 置顶/取消置顶（最多5，乐观更新、失败回滚）
  async _togglePin(name) {
    const id = 'lib:' + name
    const prev = (this.data.pinnedIds || []).slice()
    const isPinned = prev.includes(id)
    if (!isPinned && prev.length >= 5) {
      wx.showToast({ title: '最多置顶5个发型，先取消一个再置顶', icon: 'none', duration: 2500 })
      return
    }
    const next = isPinned ? prev.filter(x => x !== id) : prev.concat([id])
    this._applyPrefState(next, this.data.prefIcons)
    try {
      const res = await updateHairstylePreferences(next)
      if (res && res.success === false) throw new Error(res.error || '保存置顶失败')
      wx.showToast({ title: isPinned ? '已取消置顶' : '已置顶到热门', icon: 'success' })
    } catch (e) {
      console.error('HAIR_PREF_V1 保存置顶失败，已回滚:', e)
      this._applyPrefState(prev, this.data.prefIcons)
      wx.showToast({ title: (e && e.error) || (e && e.message) || '保存置顶失败', icon: 'none' })
    }
  },

  // HAIR_PREF_V1 上传/更换图标：选图压缩、本地预览、失败回滚；图标不作 reference_image
  _choosePrefIcon(name) {
    wx.chooseMedia({
      count: 1,
      mediaType: ['image'],
      sourceType: ['album', 'camera'],
      sizeType: ['compressed'],
      success: async (res) => {
        const tempFilePath = res.tempFiles[0].tempFilePath
        await this._uploadPrefIcon(name, tempFilePath)
      }
    })
  },

  async _uploadPrefIcon(name, filePath) {
    const id = 'lib:' + name
    const prevIcons = Object.assign({}, this.data.prefIcons)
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
      // 先本地预览
      const previewIcons = Object.assign({}, prevIcons, { [id]: compressedPath })
      this._applyPrefState(this.data.pinnedIds, previewIcons)
      const up = await uploadFile(compressedPath)
      if (!up || !up.success || !up.url) throw new Error((up && up.error) || app.t('common.uploadFail'))
      const fullHttpUrl = this._fullIconUrl(up.url)
      const res = await setHairstylePreferenceIcon(id, fullHttpUrl)
      if (res && res.success === false) throw new Error(res.error || '保存图标失败')
      this._applyPrefState(this.data.pinnedIds, Object.assign({}, prevIcons, { [id]: fullHttpUrl }))
      wx.hideLoading()
      wx.showToast({ title: '图标已更新', icon: 'success' })
    } catch (e) {
      console.error('HAIR_PREF_V1 上传图标失败，已回滚:', e)
      this._applyPrefState(this.data.pinnedIds, prevIcons)
      wx.hideLoading()
      wx.showToast({ title: (e && e.error) || (e && e.message) || app.t('common.uploadFail'), icon: 'none' })
    }
  },

  // HAIR_PREF_V1 删除图标（custom_icon_url 传空，乐观更新、失败回滚）
  async _deletePrefIcon(name) {
    const id = 'lib:' + name
    const prevIcons = Object.assign({}, this.data.prefIcons)
    const nextIcons = Object.assign({}, prevIcons)
    delete nextIcons[id]
    this._applyPrefState(this.data.pinnedIds, nextIcons)
    try {
      const res = await setHairstylePreferenceIcon(id, '')
      if (res && res.success === false) throw new Error(res.error || '删除图标失败')
      wx.showToast({ title: '图标已删除', icon: 'success' })
    } catch (e) {
      console.error('HAIR_PREF_V1 删除图标失败，已回滚:', e)
      this._applyPrefState(this.data.pinnedIds, prevIcons)
      wx.showToast({ title: (e && e.error) || (e && e.message) || '删除图标失败', icon: 'none' })
    }
  },

  // HAIR_PREF_V1 发型库卡/置顶卡共用长按菜单（不走自定义编辑/删除）
  _showPrefMenu(name) {
    const id = 'lib:' + name
    const isPinned = (this.data.pinnedIds || []).includes(id)
    const hasIcon = !!(this.data.prefIcons || {})[id]
    const actions = [
      { label: isPinned ? '取消置顶' : '置顶到热门', run: () => this._togglePin(name) },
      { label: hasIcon ? '更换图标' : '上传图标', run: () => this._choosePrefIcon(name) }
    ]
    if (hasIcon) actions.push({ label: '删除图标', run: () => this._deletePrefIcon(name) })
    wx.showActionSheet({
      itemList: actions.map(a => a.label),
      success: (res) => { if (actions[res.tapIndex]) actions[res.tapIndex].run() }
    })
  },

  onLibItemLongPress(e) {
    this._showPrefMenu(e.currentTarget.dataset.name)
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
    // HAIR_PREF_V1 置顶卡长按：取消置顶/上传图标，不走编辑删除
    const ds = e.currentTarget.dataset
    if (ds.isPinned === true || ds.isPinned === 'true') {
      this._showPrefMenu(ds.name)
      return
    }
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

        this.setData({ customerHttpUrl: fullHttpUrl, scanFaceAuto: true }) // SCAN_ANALYSIS_V1 蓝色扫描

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
    this._faceSegment = ''
    this.setData({ customerUrl: '', customerHttpUrl: '', scanFaceAuto: false, description: this._composeDescription() })
  },

  // DESC_AUTO_FILL_V1 描述分段：发型名段/标签/发色/脸型关键句/发型分析关键句/客户手写段
  _extractScanKey(text, type) {
    const lines = String(text || '').split(/[\n。；;]/).map(x => x.trim()).filter(Boolean)
    let picked
    if (type === 'face') {
      picked = lines.filter(x => /脸型|修饰|避免|适合|轮廓|额头|脸颊/.test(x)).slice(0, 2)
      if (!picked.length) picked = lines.slice(0, 1)
    } else {
      picked = lines.slice(0, 2)
    }
    let out = picked.join('，')
    const cap = type === 'face' ? 60 : 70
    if (out.length > cap) out = out.slice(0, cap)
    return out
  },

  _applyScanSegment(text, type, silent) {
    const key = this._extractScanKey(text, type)
    if (!key) return
    if (type === 'face') this._faceSegment = '脸型适配：' + key
    else this._hairScanSegment = '参考发型特点：' + key
    this.setData({ description: this._composeDescription() })
    if (!silent) wx.showToast({ title: app.t('scan.applied'), icon: 'none' })
    console.log('DESC_AUTO_FILL_V1 applied type=' + type)
  },

  // 分析完成自动填入关键句，不需客户点击
  onScanAnalyzed(e) {
    const d = e.detail || {}
    this._applyScanSegment(d.text, d.type === 'hairstyle' ? 'hairstyle' : 'face', true)
  },

  _stripKnownSegments(value) {
    let v = String(value || '')
    ;[this._libBase, this._colorSegment, this._faceSegment, this._hairScanSegment].concat(this.data.selectedTags || [])
      .filter(Boolean).forEach(seg => { v = v.split(seg).join('') })
    return v.replace(/^[，,、\s]+|[，,、\s]+$/g, '').replace(/[，,]{2,}/g, '，')
  },

  onDescriptionInput(e) {
    const value = e.detail.value
    this._manualSegment = this._stripKnownSegments(value)
    if (this.data.selectedColorName && !value.includes(this.data.selectedColorName)) {
      this._colorSegment = ''
      this.setData({ description: value, selectedColorName: '', selectedColorHex: '' })
      return
    }
    this.setData({ description: value })
  },

  selectSuggestion(e) {
    const name = e.currentTarget.dataset.name
    // HAIR_PREF_V1 置顶卡点选与发型库一致：带note进描述，图标只显示不作reference_image
    const ds = e.currentTarget.dataset
    if (ds.isPinned === true || ds.isPinned === 'true') {
      const item = HAIR_LIBRARY.find(i => i.type === '款式' && i.name === name)
      if (!item) return
      this._libBase = item.note ? `${item.name}，${item.note}` : item.name
      this.setData({
        selectedLibName: item.name,
        selectedLibGender: item.gender || '',
        selectedCustomName: '',
        description: this._composeDescription(),
        referenceImage: '',
        referenceDisplayUrl: '',
        scanRefAuto: false
      })
      wx.showToast({ title: `已选「${item.name}」`, icon: 'none' })
      return
    }
    const reference = e.currentTarget.dataset.reference || ''
    this._libBase = name
    this.setData({
      description: this._composeDescription(),
      selectedLibName: '',
      selectedLibGender: '',
      selectedCustomName: name,
      referenceImage: reference,
      referenceDisplayUrl: reference,
      scanRefAuto: false
    })
  },

  // HAIR_LIB_V1 发型库：男/女+分类+别名搜索+叠加标签，只选不删
  _initHairLib() {
    this.setData({ libTagGroups: this._buildLibTagGroups() }, () => this._refreshLibItems())
  },

  // HAIR_PERM_DYE_GENDER_V1 烫发/染发按性别拆分：男士烫发设计/女士烫发设计、
  // 男士染发设计/女士染发设计。按194条 gender 字段过滤，gender=通用 的两边都显示并标「通用」。
  // 现有数据：烫发工艺 男10+通用4（无女专用条目，女士烫卷款式在女士「烫卷造型」分类点选）；
  // 染发工艺 通用9（男女同款展示）；剪裁结构 男10（女士下不展示）；刘海 通用15。
  _buildLibTagGroups(tagsOverride) {
    const gender = this.data.libGender
    const selectedTags = tagsOverride || this.data.selectedTags || []
    const genderWord = gender === '女' ? '女士' : '男士'
    const defs = [
      { type: '刘海', title: '刘海' },
      { type: '剪裁结构', title: '剪裁结构' },
      { type: '烫发工艺', title: genderWord + '烫发设计', note: '通用款男女都可做；女士烫卷款式在上方女士「烫卷造型」分类里点选' },
      { type: '染发工艺', title: genderWord + '染发设计', note: '现有染发工艺为通用款，男女都显示；发色在下方色彩卡选' }
    ]
    return defs.map(d => ({
      type: d.type,
      title: d.title,
      note: d.note || '',
      items: HAIR_LIBRARY
        .filter(i => i.type === d.type && (i.gender === gender || i.gender === '通用'))
        .map(i => ({ name: i.name, selected: selectedTags.includes(i.name), isCommon: i.gender === '通用' }))
    })).filter(g => g.items.length)
  },

  _refreshLibItems() {
    const { libGender, libCategory, libKeyword } = this.data
    const styles = HAIR_LIBRARY.filter(i => i.type === '款式' && i.gender === libGender)
    const cats = []
    styles.forEach(i => { if (!cats.includes(i.subcategory)) cats.push(i.subcategory) })
    const kw = (libKeyword || '').trim().toLowerCase()
    const pinnedIds = this.data.pinnedIds || []
    const prefIcons = this.data.prefIcons || {}
    const libItems = styles.filter(i => {
      if (libCategory !== '全部' && i.subcategory !== libCategory) return false
      if (!kw) return true
      return i.name.toLowerCase().includes(kw) || (i.aliases || '').toLowerCase().includes(kw)
    }).map(i => Object.assign({}, i, {
      is_pinned: pinnedIds.includes('lib:' + i.name),
      custom_icon_url: prefIcons['lib:' + i.name] || ''
    }))
    this.setData({ libCategories: ['全部'].concat(cats), libItems })
  },

  toggleHairLib() {
    this.setData({ showHairLib: !this.data.showHairLib })
  },

  toggleLibTags() {
    this.setData({ showLibTags: !this.data.showLibTags })
  },

  selectLibGender(e) {
    // HAIR_PERM_DYE_GENDER_V1 切性别时烫/染分组标题与条目随之切换，已选标签保留
    this.setData({ libGender: e.currentTarget.dataset.gender, libCategory: '全部', libSection: 'style' }, () => {
      this.setData({ libTagGroups: this._buildLibTagGroups() })
      this._refreshLibItems()
    })
  },

  selectLibCategory(e) {
    this.setData({ libCategory: e.currentTarget.dataset.category }, () => this._refreshLibItems())
  },

  onLibSearchInput(e) {
    this.setData({ libKeyword: e.detail.value }, () => {
      this._refreshLibItems()
      this._refreshCustomLibItems() // HAIR_LIB_CUSTOM_V1
    })
  },

  _composeDescription() {
    const parts = []
    if (this._libBase) parts.push(this._libBase)
    ;(this.data.selectedTags || []).forEach(t => parts.push(t))
    if (this._colorSegment) parts.push(this._colorSegment)
    if (this._hairScanSegment) parts.push(this._hairScanSegment)
    if (this._faceSegment) parts.push(this._faceSegment)
    if (this._manualSegment) parts.push(this._manualSegment)
    let out = parts.filter(Boolean).join('，')
    if (out.length > 200) out = out.slice(0, 200)
    return out
  },

  // HAIR_COLOR_CARD_V1 发色段：带色名+色值进生成描述，生成时头发变所选色彩
  _colorSegmentOf(color) {
    return color ? `发色染成${color.name}（色值${color.hex}），${color.note || ''}，头发整体呈现${color.name}，发色均匀自然` : ''
  },

  // HAIR_COLOR_LIB_V2 色彩库：热门精选默认展示，更多展开分类/搜索/自定义，逻辑同发型库
  _initColorLib() {
    try {
      this._colorPinnedIds = wx.getStorageSync('colorPinnedIds') || []
      this._customColors = wx.getStorageSync('customColors') || []
    } catch (e) { this._colorPinnedIds = []; this._customColors = [] }
    this._refreshColors()
  },

  _allColors() {
    return HAIR_COLOR_LIBRARY.concat(this._customColors || [])
  },

  _refreshColors() {
    const pinned = this._colorPinnedIds || []
    const kw = (this.data.colorKeyword || '').trim().toLowerCase()
    const cats = []
    HAIR_COLOR_LIBRARY.forEach(c => { if (!cats.includes(c.category)) cats.push(c.category) })
    const decorate = c => Object.assign({}, c, { is_pinned: pinned.includes(c.id), is_custom: !!c.is_custom })
    let items
    if (this.data.colorCategory === '我的自定义') {
      items = (this._customColors || []).map(decorate)
    } else {
      items = HAIR_COLOR_LIBRARY
        .filter(c => this.data.colorCategory === '全部' || c.category === this.data.colorCategory)
        .map(decorate)
    }
    if (kw) items = items.filter(c => c.name.toLowerCase().includes(kw) || (c.aliases || '').toLowerCase().includes(kw) || (c.hex || '').toLowerCase().includes(kw))
    const all = this._allColors().map(decorate)
    const pinnedCards = pinned.map(id => all.find(c => c.id === id)).filter(Boolean)
    const featured = pinnedCards.concat(all.filter(c => c.hot && !pinned.includes(c.id))).slice(0, 12)
    this.setData({ colorCategories: ['全部'].concat(cats).concat(['我的自定义']), colorItems: items, featuredColors: featured, customColors: this._customColors || [] })
  },

  toggleColorCard() {
    this.setData({ showColorCard: !this.data.showColorCard })
  },

  selectColorCategory(e) {
    this.setData({ colorCategory: e.currentTarget.dataset.category }, () => this._refreshColors())
  },

  onColorSearchInput(e) {
    this.setData({ colorKeyword: e.detail.value }, () => this._refreshColors())
  },

  // HAIR_COLOR_LIB_V2 长按置顶到热门（最多5个，与发型置顶同口径，本地保存不占发型置顶名额）
  onColorLongPress(e) {
    const id = e.currentTarget.dataset.id
    const color = this._allColors().find(c => c.id === id)
    if (!color) return
    const pinned = (this._colorPinnedIds || []).slice()
    const isPinned = pinned.includes(id)
    const actions = [{ label: isPinned ? '取消置顶' : '置顶到热门', run: () => {
      if (!isPinned && pinned.length >= 5) { wx.showToast({ title: '最多置顶5个发色，先取消一个再置顶', icon: 'none', duration: 2500 }); return }
      this._colorPinnedIds = isPinned ? pinned.filter(x => x !== id) : pinned.concat([id])
      try { wx.setStorageSync('colorPinnedIds', this._colorPinnedIds) } catch (err) {}
      this._refreshColors()
      wx.showToast({ title: isPinned ? '已取消置顶' : '已置顶到热门发色', icon: 'success' })
    } }]
    if (color.is_custom) actions.push({ label: '删除自定义颜色', run: () => {
      this._customColors = (this._customColors || []).filter(c => c.id !== id)
      this._colorPinnedIds = (this._colorPinnedIds || []).filter(x => x !== id)
      try { wx.setStorageSync('customColors', this._customColors); wx.setStorageSync('colorPinnedIds', this._colorPinnedIds) } catch (err) {}
      if (this.data.selectedColorName === color.name) this.clearHairColor()
      this._refreshColors()
    } })
    wx.showActionSheet({ itemList: actions.map(a => a.label), success: res => { if (actions[res.tapIndex]) actions[res.tapIndex].run() } })
  },

  // HAIR_COLOR_LIB_V2 自定义颜色：名称+色值+可选上传图片，存本地「我的自定义」
  showAddColorDialog() {
    this.setData({ showColorEditDialog: true, editColorName: '', editColorHex: '#8A6642', editColorImage: '' })
  },
  closeColorEditDialog() { this.setData({ showColorEditDialog: false }) },
  onEditColorNameInput(e) { this.setData({ editColorName: e.detail.value }) },
  onEditColorHexInput(e) { this.setData({ editColorHex: e.detail.value }) },
  chooseColorImage() {
    wx.chooseMedia({ count: 1, mediaType: ['image'], sourceType: ['album', 'camera'], sizeType: ['compressed'],
      success: async res => {
        try {
          const up = await uploadFile(res.tempFiles[0].tempFilePath)
          if (up && up.success && up.url) this.setData({ editColorImage: up.url.startsWith('/static/') ? API_BASE_URL + up.url : up.url })
          else this.setData({ editColorImage: res.tempFiles[0].tempFilePath })
        } catch (e) { this.setData({ editColorImage: res.tempFiles[0].tempFilePath }) }
      } })
  },
  confirmAddColor() {
    const name = (this.data.editColorName || '').trim()
    let hex = (this.data.editColorHex || '').trim()
    if (!name) { wx.showToast({ title: '请填写颜色名称', icon: 'none' }); return }
    if (!/^#[0-9A-Fa-f]{6}$/.test(hex)) { wx.showToast({ title: '色值格式如 #8A6642', icon: 'none' }); return }
    hex = hex.toUpperCase()
    const item = { id: 'color-custom-' + Date.now(), name, aliases: '', gender: '通用', type: '发色', category: '我的自定义', subcategory: '自定义', note: name + '，客户自定义发色', hex, hot: false, is_custom: true, image: this.data.editColorImage || '' }
    this._customColors = (this._customColors || []).concat([item])
    try { wx.setStorageSync('customColors', this._customColors) } catch (e) {}
    this.setData({ showColorEditDialog: false, colorCategory: '我的自定义' }, () => this._refreshColors())
    wx.showToast({ title: '已保存到我的自定义', icon: 'success' })
  },

  // 点选色彩：带名称+色值+note进描述，与已选发型/标签叠加；再点同一色取消
  selectHairColor(e) {
    const id = e.currentTarget.dataset.id
    const name = e.currentTarget.dataset.name
    const color = this._allColors().find(c => (id && c.id === id) || c.name === name)
    if (!color) return
    const isCancel = this.data.selectedColorName === color.name
    const prevSegment = this._colorSegment || ''
    this._colorSegment = isCancel ? '' : this._colorSegmentOf(color)
    let description
    if (this._libBase || this._faceSegment || this._hairScanSegment) {
      description = this._composeDescription()
    } else {
      const segs = (this.data.description || '').split('，').map(x => x.trim()).filter(Boolean)
        .filter(x => x !== prevSegment && !(prevSegment && prevSegment.split('，').includes(x)))
      if (this._colorSegment) segs.push(this._colorSegment)
      description = segs.join('，')
    }
    this.setData({ selectedColorName: isCancel ? '' : color.name, selectedColorHex: isCancel ? '' : color.hex, description })
    wx.showToast({ title: isCancel ? '已取消发色' : `已选发色「${color.name}」`, icon: 'none' })
  },

  clearHairColor() {
    if (!this.data.selectedColorName) return
    this.selectHairColor({ currentTarget: { dataset: { name: this.data.selectedColorName } } })
  },

  selectLibItem(e) {
    const name = e.currentTarget.dataset.name
    const item = HAIR_LIBRARY.find(i => i.type === '款式' && i.name === name)
    if (!item) return
    // 点选带要点进描述，解决只填名字、描述被丢弃
    this._libBase = item.note ? `${item.name}，${item.note}` : item.name
    // RESULT_GUARD_V1 发型库款式无参考图：清掉旧参考图残留，避免拿上一款的
    // 参考图生成这一款（与置顶卡点选口径一致）
    this.setData({
      selectedLibName: item.name,
      selectedLibGender: item.gender || '',
      selectedCustomName: '',
      description: this._composeDescription(),
      referenceImage: '',
      referenceDisplayUrl: '',
      scanRefAuto: false
    })
    wx.showToast({ title: `已选「${item.name}」`, icon: 'none' })
  },

  toggleLibTag(e) {
    const name = e.currentTarget.dataset.name
    let selectedTags = (this.data.selectedTags || []).slice()
    const idx = selectedTags.indexOf(name)
    if (idx >= 0) selectedTags.splice(idx, 1)
    else selectedTags.push(name)
    // HAIR_PERM_DYE_GENDER_V1 重建分组保留性别标题/通用标记
    const libTagGroups = this._buildLibTagGroups(selectedTags)
    // 有已选款式时按 base+标签+发色重组（HAIR_COLOR_CARD_V1）；没有时在现有描述上增删该标签段
    let description
    if (this._libBase || this._faceSegment || this._hairScanSegment) {
      description = this._composeDescriptionWithTags(selectedTags)
    } else {
      const segs = (this.data.description || '').split('，').map(x => x.trim()).filter(Boolean)
      const filtered = segs.filter(x => x !== name)
      if (idx < 0) filtered.push(name)
      description = filtered.join('，')
    }
    this.setData({ selectedTags, libTagGroups, description })
  },

  _composeDescriptionWithTags(tags) {
    const keep = this.data.selectedTags
    this.data.selectedTags = tags || []
    const out = this._composeDescription()
    this.data.selectedTags = keep
    return out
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

        this.setData({ referenceImage: fullHttpUrl, scanRefAuto: true }) // SCAN_ANALYSIS_V1 红色扫描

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
    this._hairScanSegment = ''
    this.setData({ referenceImage: '', referenceDisplayUrl: '', scanRefAuto: false, description: this._composeDescription() })
  },

  // REGEN_FORCE_V1 生成按钮走缓存（force_regenerate=false）；再次生成按钮传 true 绕过缓存。
  // bindtap 传入的是事件对象，只有严格 === true 才算再次生成。
  async generate(forceRegenerate) {
    const force_regenerate = forceRegenerate === true
    if (!this.data.customerHttpUrl) {
      wx.showToast({ title: this.data.tNoPhoto, icon: 'none' })
      return
    }
    if (!this.data.description.trim()) {
      wx.showToast({ title: this.data.tNoDescription, icon: 'none' })
      return
    }
    // HAIR_AUTO_REF_V1 点选发型库无参考图也可生成：后台按发型名+描述
    // 自动配参考图（缓存复用），客户无感；失败后端不扣费。
    // BALANCE_POPUP_V1 提交前预检88/46
    if (!await ensureBalance({ normalCost: 88, vipCost: 46, serviceName: '一句话生成发型' })) return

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
        reference_image: this.data.referenceImage || '',
        hairstyle_name: this.data.selectedLibName || this.data.selectedCustomName || '', // GEN_FIX_V1 热门卡点选也带发型名
        hairstyle_gender: this.data.selectedLibGender || '',
        force_regenerate // REGEN_FORCE_V1 再次生成=true 绕过缓存，普通生成=false 走缓存
      })

      if (res.success) {
        // HAIR_EVOLVE_V2 保存/分享/再次生成时回传候选加权
        this._refFeedback = res.reference_candidate_id ? {
          candidate_id: res.reference_candidate_id,
          hairstyle_name: res.reference_hairstyle_name || this.data.selectedLibName || '',
          description: this.data.description.trim()
        } : null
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
      } else if (res.code === 'RESULT_INVALID' || res.code === 'REFERENCE_IMAGE_REQUIRED' || res.code === 'REFERENCE_AUTO_FAILED' || res.code === 'GENERATE_FAILED' || res.code === 'DOWNLOAD_TIMEOUT' || res.code === 'RUNNINGHUB_KEY_INVALID') {
        wx.showModal({ title: '未扣费', content: res.error || res.message, showCancel: false, confirmText: '知道了' })
      } else if (!handleBalanceError(res, { serviceName: '一句话生成发型', vipCost: 46 })) {
        wx.showToast({ title: res.error || this.data.tFail, icon: 'none' })
      }
    } catch (e) {
      console.error('AI发型生成失败:', e)
      const bizCode = e.businessCode || (e.data && e.data.code)
      if (bizCode === 'RESULT_INVALID' || bizCode === 'REFERENCE_IMAGE_REQUIRED' || bizCode === 'REFERENCE_AUTO_FAILED' || bizCode === 'GENERATE_FAILED' || bizCode === 'DOWNLOAD_TIMEOUT' || bizCode === 'RUNNINGHUB_KEY_INVALID') {
        wx.showModal({ title: '未扣费', content: e.error || e.message, showCancel: false, confirmText: '知道了' })
      } else if (!handleBalanceError(e, { serviceName: '一句话生成发型', vipCost: 46 })) {
        wx.showToast({ title: e.error || e.message || this.data.tFail, icon: 'none' })
      }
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

  // HAIR_EVOLVE_V2 候选参考图正反馈（静默，失败不打扰客户）
  sendRefFeedback(event) {
    if (!this._refFeedback) return
    sendReferenceFeedback({ event, ...this._refFeedback }).catch(() => {})
  },

  saveResult() {
    if (!this.data.resultUrl) return
    wx.downloadFile({
      url: this.data.resultHttpUrl || this.data.resultUrl,
      success: (res) => {
        wx.saveImageToPhotosAlbum({
          filePath: res.tempFilePath,
          success: () => {
            this.sendRefFeedback('save') // HAIR_EVOLVE_V2 保存加权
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
    this.sendRefFeedback('regenerate') // HAIR_EVOLVE_V2 再次生成加权
    this.setData({ resultUrl: '', dramaVideoUrl: '', showDramaPanel: false })
    this.generate(true) // REGEN_FORCE_V1 再次生成绕过缓存
  },

  // 短剧主角
  toggleDramaPanel() {
    this.setData({ showDramaPanel: !this.data.showDramaPanel })
  },

  // DRAMA_LIBRARY_V1 共用组件点选（含搜索结果）后，点生成按钮生成
  selectDramaTemplate(e) {
    const value = e.detail && e.detail.value
    if (value) this.setData({ dramaTemplate: value })
  },

  async generateDramaVideo() {
    if (!this.data.resultUrl || this.data.dramaGenerating) return
    // BALANCE_POPUP_V1 提交前预检800/600
    if (!await ensureBalance({ normalCost: 800, vipCost: 600, serviceName: '短剧主角' })) return
    this.setData({ 
      dramaGenerating: true,
      dramaProgress: 0,
      dramaProgressMessage: app.t('aiHairstyle.videoGenerating'), // RH_PROGRESS_TEXT_V1
      dramaVideoUrl: ''
    })
    
    try {
      // 提交任务，获取 task_id
      const submitResult = await generateDrama({
        image_url: this.data.resultHttpUrl || this.data.resultUrl,
        template: this.data.dramaTemplate,
        lang: getLocale() // DRAMA_LANG_V1 按界面语言
      })
      
      if (!submitResult.success || !submitResult.task_id) {
        throw new Error(submitResult.error || '任务提交失败')
      }
      
      const taskId = submitResult.task_id
      
      // 开始轮询任务状态
      await this.pollDramaStatus(taskId)
      
    } catch (e) {
      if (handleBalanceError(e, { serviceName: '短剧主角', vipCost: 600 })) { this.setData({ dramaGenerating: false }); return }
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
          dramaProgressMessage: (status === 'completed' || status === 'failed') ? (message || app.t('aiHairstyle.videoGenerating')) : app.t('aiHairstyle.videoGenerating') // RH_PROGRESS_TEXT_V1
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
  },

  // SHARE_ATTR_V1 一句话结果/短剧结果分享：path 带 ref+desc(截断)，好友落地预填描述可改
  onShareAppMessage(res) {
    this.sendRefFeedback('share') // HAIR_EVOLVE_V2 分享加权
    const kind = res && res.target && res.target.dataset && res.target.dataset.shareKind
    const share = {
      title: getShareTitle(app, this.data.description, kind === 'drama' ? 'drama' : 'result'),
      path: buildSharePath('/pages/ai-hairstyle/ai-hairstyle', this.data.description)
    }
    if (kind !== 'drama' && this.data.resultUrl) share.imageUrl = this.data.resultUrl
    return share
  },

  onShareTimeline() {
    this.sendRefFeedback('share') // HAIR_EVOLVE_V2 朋友圈分享加权
    return {
      title: getShareTitle(app, this.data.description, this.data.dramaVideoUrl ? 'drama' : 'result'),
      query: buildShareQuery(this.data.description)
    }
  }
})

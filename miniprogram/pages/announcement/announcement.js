// pages/announcement/announcement.js — ANNOUNCE_V1 公告列表 + 管理员发布
import { fetchAnnouncements, markAnnouncementRead } from '../../utils/announcement.js'
import { get, post, del } from '../../utils/request.js'
import { onLocaleChange } from '../../utils/i18n.js'

const app = getApp()

Page({
  data: {
    announcements: [],
    isAdmin: false,
    loading: false,
    form: { title: '', content: '', title_en: '', content_en: '', is_pinned: false, expire_days: '0' },
    t: {}
  },

  onLoad(options) {
    this._adminEntry = !!(options && options.admin === '1') // ANNOUNCE_FIX_V1
    this._loadI18n()
    onLocaleChange(() => { this._loadI18n(); this.loadList() })
    app.setNavTitle(this, 'announcement.title')
  },

  async onShow() {
    this._loadI18n()
    app.setNavTitle(this, 'announcement.title')
    // ANNOUNCE_FIX_V3: 只靠 admin=1 入口参数区分，公告入口只看列表，公告管理入口才显表单/下线
    const cached = wx.getStorageSync('userInfo') || {}
    this.setData({ isAdmin: this._adminEntry === true })
    try {
      const res = await get('/api/user/info') // ANNOUNCE_FIX_V2
      const user = (res && (res.user || res.data)) || {}
      if (user && Object.keys(user).length) {
        wx.setStorageSync('userInfo', { ...cached, ...user })
      }
    } catch (e) { /* 拉取失败不影响入口判定，发布时后端鉴权 */ }
    this.loadList()
  },

  _loadI18n() {
    const t = (k) => app.t(k)
    this.setData({ t: {
      empty: t('announcement.empty'), pinned: t('announcement.pinned'),
      adminTitle: t('announcement.adminTitle'), publish: t('announcement.publish'),
      titlePlaceholder: t('announcement.titlePlaceholder'),
      contentPlaceholder: t('announcement.contentPlaceholder'),
      titleEnPlaceholder: t('announcement.titleEnPlaceholder'),
      contentEnPlaceholder: t('announcement.contentEnPlaceholder'),
      pin: t('announcement.pin'), expireDays: t('announcement.expireDays'),
      deleteBtn: t('announcement.delete'), unread: t('announcement.unread')
    } })
  },

  async loadList() {
    const list = this.data.isAdmin
      ? await get('/api/admin/announcements').then(r => (r.announcements || []).map(a => ({ // ANNOUNCE_FIX_V2
          ...a, displayTitle: a.title, displayContent: a.content,
          displayDate: a.created_at ? String(a.created_at).slice(0, 10) : ''
        }))).catch(() => fetchAnnouncements())
      : await fetchAnnouncements()
    this.setData({ announcements: list })
  },

  async onTapAnnouncement(e) {
    const id = e.currentTarget.dataset.id
    await markAnnouncementRead(id)
    this.setData({
      announcements: this.data.announcements.map(a => a.id === id ? { ...a, is_read: true } : a)
    })
  },

  onFormInput(e) {
    const field = e.currentTarget.dataset.field
    this.setData({ [`form.${field}`]: e.detail.value })
  },

  onPinChange(e) { this.setData({ 'form.is_pinned': !!e.detail.value }) },

  async onPublish() {
    const f = this.data.form
    if (!f.title.trim() || !f.content.trim()) {
      wx.showToast({ title: app.t('announcement.required'), icon: 'none' })
      return
    }
    this.setData({ loading: true })
    try {
      await post('/api/admin/announcements', { // ANNOUNCE_FIX_V2
        title: f.title.trim(), content: f.content.trim(),
        title_en: f.title_en.trim(), content_en: f.content_en.trim(),
        is_pinned: f.is_pinned, expire_days: parseInt(f.expire_days, 10) || 0
      })
      wx.showToast({ title: app.t('announcement.publishSuccess'), icon: 'success' })
      this.setData({ form: { title: '', content: '', title_en: '', content_en: '', is_pinned: false, expire_days: '0' } })
      this.loadList()
    } catch (e) {
      wx.showToast({ title: (e && e.error) || app.t('announcement.publishFail'), icon: 'none' })
    } finally {
      this.setData({ loading: false })
    }
  },

  async onDelete(e) {
    const id = e.currentTarget.dataset.id
    try {
      await del(`/api/admin/announcements/${id}`) // ANNOUNCE_FIX_V2
      wx.showToast({ title: app.t('announcement.deleteSuccess'), icon: 'success' })
      this.loadList()
    } catch (err) {
      wx.showToast({ title: app.t('announcement.publishFail'), icon: 'none' })
    }
  }
})

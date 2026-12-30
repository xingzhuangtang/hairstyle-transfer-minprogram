// utils/announcement.js — ANNOUNCE_V1 系统公告
import { get, post } from './request.js'
import { getLocale } from './i18n.js'

const DISMISSED_KEY = 'announcement_dismissed_ids'

function dismissedIds() {
  try { return wx.getStorageSync(DISMISSED_KEY) || [] } catch (e) { return [] }
}

export function localizeAnnouncement(a) {
  const en = String(getLocale() || '').startsWith('en')
  return {
    ...a,
    displayTitle: (en && a.title_en) ? a.title_en : a.title,
    displayContent: (en && a.content_en) ? a.content_en : a.content,
    displayDate: a.created_at ? String(a.created_at).slice(0, 10) : ''
  }
}

export async function fetchAnnouncements() {
  try {
    const res = await get('/api/announcements') // ANNOUNCE_FIX_V2
    const list = (res && res.announcements) || []
    const dismissed = dismissedIds()
    return list.map(a => localizeAnnouncement({
      ...a, is_read: !!a.is_read || dismissed.includes(a.id)
    }))
  } catch (e) {
    return []
  }
}

export async function markAnnouncementRead(id) {
  const dismissed = dismissedIds()
  if (!dismissed.includes(id)) {
    dismissed.push(id)
    try { wx.setStorageSync(DISMISSED_KEY, dismissed.slice(-100)) } catch (e) {}
  }
  if (wx.getStorageSync('token')) {
    try { await post(`/api/announcements/${id}/read`, {}) } catch (e) {} // ANNOUNCE_FIX_V2
  }
}

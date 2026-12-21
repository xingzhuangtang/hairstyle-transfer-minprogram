// utils/drama.js 短剧主角共用逻辑（素描结果页/历史记录共用）
import { generateDrama, getDramaStatus } from '../api/hair.js'
import { refreshUserInfo } from './auth.js'

export const SKETCH_STYLES = [
  { label: '铅笔素描', value: 'pencil' },
  { label: '水墨', value: 'ink' },
  { label: '日式动漫', value: 'anime' },
  { label: '淡彩素描', value: 'vivid' }
]

// page 需有 data: dramaGenerating/dramaProgress/dramaProgressMessage/dramaVideoUrl
// imageUrl 传原始 http 地址；style 合法时后端走素描风格剧情
// onDone(videoUrl) 可选回调（历史页按记录存视频用）
export async function startSketchDrama(page, imageUrl, style, onDone) {
  if (!imageUrl || page.data.dramaGenerating) return
  page.setData({ dramaGenerating: true, dramaProgress: 0, dramaProgressMessage: '任务已提交，等待处理...', dramaVideoUrl: '' })
  try {
    const submit = await generateDrama({ image_url: imageUrl, template: 'ceo', style: style || '' })
    if (!submit.success || !submit.task_id) throw new Error(submit.error || '任务提交失败')
    poll(page, submit.task_id, 0, onDone)
  } catch (e) {
    const msg = (e && (e.detail || e.error || e.message)) || '短剧生成失败'
    wx.showModal({ title: '短剧生成失败', content: String(msg).slice(0, 500), showCancel: false })
    page.setData({ dramaGenerating: false })
  }
}

function poll(page, taskId, attempts, onDone) {
  if (attempts > 120) {
    page.setData({ dramaGenerating: false, dramaProgressMessage: '任务超时，请稍后重试' })
    return
  }
  setTimeout(async () => {
    try {
      const r = await getDramaStatus(taskId)
      if (r.error) throw new Error(r.error)
      page.setData({ dramaProgress: r.progress || 0, dramaProgressMessage: r.message || '处理中...' })
      if (r.status === 'completed') {
        page.setData({ dramaVideoUrl: r.video_url, dramaGenerating: false, dramaProgress: 100, dramaProgressMessage: '视频生成完成' })
        wx.showToast({ title: '短剧生成成功', icon: 'success' })
        refreshUserInfo()
        if (onDone) onDone(r.video_url)
        return
      }
      if (r.status === 'failed') {
        page.setData({ dramaGenerating: false, dramaProgressMessage: r.message || '生成失败' })
        wx.showModal({ title: '短剧生成失败', content: String(r.message || '生成失败').slice(0, 500), showCancel: false })
        return
      }
      poll(page, taskId, attempts + 1, onDone)
    } catch (e) {
      poll(page, taskId, attempts + 1, onDone)
    }
  }, attempts === 0 ? 2000 : 5000)
}

export function saveDramaVideoFile(videoUrl) {
  if (!videoUrl) return
  wx.showLoading({ title: '保存中...' })
  wx.downloadFile({
    url: videoUrl,
    filePath: wx.env.USER_DATA_PATH + '/drama_' + Date.now() + '.mp4',
    success: (res) => {
      wx.saveVideoToPhotosAlbum({
        filePath: res.filePath || res.tempFilePath,
        success: () => wx.showToast({ title: '已保存到相册', icon: 'success' }),
        fail: () => wx.showToast({ title: '保存失败', icon: 'none' })
      })
    },
    fail: () => wx.showToast({ title: '保存失败', icon: 'none' }),
    complete: () => wx.hideLoading()
  })
}

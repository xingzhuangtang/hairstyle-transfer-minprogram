/**
 * 发型迁移相关API
 * REGEN_FORCE_V1 再次生成绕过缓存：extractHair / transferHair / addSketch /
 * generateAIHairstyle 的 data 均透传 force_regenerate（普通生成=false 走缓存，
 * 再次生成=true 绕过缓存），本层不改写该字段。
 */
import { post, get, put, del } from '../utils/request.js'

/**
 * 提取发型
 */
export function extractHair(data) {
    return post('/api/extract-hair', data, { timeout: 120000 }) // 2分钟超时
}

/**
 * 发型迁移（耗时操作，需要更长的超时时间）
 */
export function transferHair(data) {
    // 启用素描时需要更长的超时时间（5分钟）
    const timeout = data.enable_sketch ? 300000 : 120000
    // 添加 step_by_step 参数，支持分步模式
    const params = {
        ...data,
        step_by_step: data.step_by_step || false
    }
    return post('/api/transfer', params, { timeout: timeout })
}

/**
 * 在已有结果基础上生成素描
 * 支持分步处理：用户可以先进行发型迁移，然后再生成素描
 */
export function addSketch(data) {
    return post('/api/add-sketch', data, { timeout: 300000 }) // 5分钟超时
}

/**
 * 获取历史记录列表
 */
export function getHistoryList(page = 1, page_size = 10) {
    return get('/api/history/list', { page, page_size })
}

/**
 * 获取历史记录（别名）
 */
export const getHistoryRecords = getHistoryList

/**
 * 下载历史记录图片
 */
export function downloadHistoryImage(recordId) {
    return get('/api/history/download', { record_id: recordId })
}

/**
 * 获取最近一次素描结果（用于手绘视频）
 */
export function getLatestSketch() {
    return get('/api/drawing-video/latest-sketch')
}

/**
 * 生成手绘视频
 */
export function generateDrawingVideo(data) {
    return post('/api/drawing-video/generate', data, { timeout: 300000 })
}

/**
 * AI一句话生成发型
 */
export function generateAIHairstyle(data) {
    return post('/api/ai-hairstyle/generate', data, { timeout: 300000 })
}

/**
 * 短剧主角：以新发型结果图生成5秒短剧
 */
export function generateDrama(data) {
    return post('/api/ai-hairstyle/drama', data, { timeout: 30000 })
}

/**
 * 查询短剧生成任务状态
 */
export function getDramaStatus(taskId) {
    return get(`/api/ai-hairstyle/drama/status/${taskId}`)
}

/**
 * 获取推荐发型列表
 */
export function getHairstyleSuggestions() {
    return get('/api/ai-hairstyle/suggestions')
}

/**
 * 添加自定义发型
 */
export function addHairstyleSuggestion(data) {
    return post('/api/ai-hairstyle/suggestions', data)
}

/**
 * 修改自定义发型
 */
export function updateHairstyleSuggestion(id, data) {
    return put(`/api/ai-hairstyle/suggestions/${id}`, data)
}

/**
 * 删除自定义发型
 */
export function deleteHairstyleSuggestion(id) {
    return del(`/api/ai-hairstyle/suggestions/${id}`)
}

/**
 * 删除项目自带发型（仅对自己隐藏）
 */
export function hideDefaultHairstyle(name) {
    return post('/api/ai-hairstyle/suggestions/hide-default', { name })
}

/**
 * HAIR_EVOLVE_V2 保存/分享/再次生成正反馈：候选参考图加权（失败静默）
 */
export function sendReferenceFeedback(data) {
    return post('/api/ai-hairstyle/reference-feedback', data)
}

/**
 * HAIR_PREF_V1 发型库自定义偏好：置顶+自定义图标
 * hairstyle_id 形如 lib:<发型名>
 */
export function getHairstylePreferences() {
    return get('/api/ai-hairstyle/preferences')
}

export function updateHairstylePreferences(pinned) {
    return put('/api/ai-hairstyle/preferences', { pinned })
}

export function setHairstylePreferenceIcon(hairstyleId, customIconUrl) {
    return post('/api/ai-hairstyle/preferences/icon', {
        hairstyle_id: hairstyleId,
        custom_icon_url: customIconUrl || ''
    })
}

/**
 * 获取短剧视频历史记录
 */
export function getDramaHistory(page = 1, pageSize = 20) {
    return get('/api/drama-history/list', { page, page_size: pageSize })
}

/**
 * 删除短剧视频历史记录
 */
export function deleteDramaHistory(id) {
    return del(`/api/drama-history/delete?record_id=${id}`)
}

export default {
    extractHair,
    transferHair,
    addSketch,
    getHistoryList,
    getHistoryRecords,
    downloadHistoryImage,
    getLatestSketch,
    generateDrawingVideo,
    generateAIHairstyle,
    sendReferenceFeedback,
    getHairstyleSuggestions,
    addHairstyleSuggestion,
    updateHairstyleSuggestion,
    deleteHairstyleSuggestion,
    hideDefaultHairstyle,
    getHairstylePreferences,
    updateHairstylePreferences,
    setHairstylePreferenceIcon,
    getDramaHistory,
    deleteDramaHistory
}

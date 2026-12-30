/**
 * SCAN_ANALYSIS_V1 扫描分析 API（免费，不消耗发丝）
 * 后端契约（SCAN_KB_V1，2026-12-30 前后端对齐核查后按实测返回修正）：
 * POST /api/scan/analyze {type:'hairstyle'|'face', image_url}
 *   -> {success:true, data:{...}, ...同内容顶层字段}
 *      内容含 summary_lines(数组)/summary(多行字符串)/fields(对象)/
 *      confidence(0-1)/unknowns(字段名数组)/privacy_notice/
 *      cached/charged_hairs(0)/free(true)；没有 short_text
 *   失败为非 200 {success:false, error, code, charged_hairs:0}
 * POST /api/scan/tts {text, lang:'zh'|'en'}
 *   -> {success:true, audio_url(顶层完整URL), audio_path, cached, format}
 *      没有 data 包裹；失败 code=TTS_UNAVAILABLE 等（非 200）
 * lang 只接受 zh/en：前端 locale(zh-CN/en-US) 在此映射，en* -> en，其余 -> zh
 */
import { post } from '../utils/request.js'

export function analyzeScanImage(type, imageUrl) {
  return post('/api/scan/analyze', { type: type, image_url: imageUrl }, { timeout: 60000 })
}

export function synthesizeScanSpeech(text, lang) {
  const normalized = String(lang || '').toLowerCase().startsWith('en') ? 'en' : 'zh'
  return post('/api/scan/tts', { text: text, lang: normalized }, { timeout: 120000 }) // TTS_TIMEOUT_V1
}

export default { analyzeScanImage, synthesizeScanSpeech }

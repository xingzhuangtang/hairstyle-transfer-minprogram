// utils/drama.js 短剧主角共用逻辑（素描结果页/历史记录共用）
import { generateDrama, getDramaStatus } from '../api/hair.js'
import { refreshUserInfo } from './auth.js'
import { ensureBalance, handleBalanceError } from './balanceCheck.js'
import { t, getLocale } from './i18n.js'

// RH_PROGRESS_TEXT_V1 所有 RunningHub 视频生成进度小字统一文案
function videoGeneratingText() {
  const text = t('aiHairstyle.videoGenerating')
  return text === 'aiHairstyle.videoGenerating' ? '欣喜视频生成中……' : text
}

// DRAMA_LIBRARY_V1 短剧剧情仓库：77个主题与后端 DRAMA_THEMES keys 一一对应（后端 DRAMA_REPO_V1）
// 默认精选10顺序固定；抽卡从全仓库随机10；搜索按名称/关键词/分类/key匹配
export const DRAMA_TEMPLATES = [
  { label: '霸总办公室', value: 'ceo', keywords: '霸总办公室 都市爽剧 霸总 总裁 办公室 商战' },
  { label: '古装江湖', value: 'ancient', keywords: '古装江湖 古装武侠 古装 江湖 武侠 侠客' },
  { label: '职场逆袭', value: 'workplace', keywords: '职场逆袭 都市爽剧 职场 逆袭 升职 打工' },
  { label: '都市夜景', value: 'city_night', keywords: '都市夜景 都市情感 都市 夜景 霓虹 夜晚' },
  { label: '美发传奇', value: 'barber_legend', keywords: '理发师传奇 行业逆袭 美发 理发 发型师 剪发 传奇' },
  { label: '穿越八零', value: 'time_travel_80s', keywords: '重生八零 年代重生 穿越 重生 八零 八十年代 复古' },
  { label: '甜宠闪婚', value: 'sweet_marriage', keywords: '先婚后爱 甜宠爱情 甜宠 闪婚 恋爱 结婚' },
  { label: '系统觉醒', value: 'system_awaken', keywords: '系统觉醒 系统爽剧 系统 觉醒 金手指 升级' },
  { label: '同学会打脸', value: 'class_reunion', keywords: '同学聚会 打脸爽剧 同学会 打脸 老同学 聚会' },
  { label: '明星红毯', value: 'red_carpet', keywords: '红毯封神 星光舞台 明星 红毯 颁奖 影星 封神' },
  { label: '走出国门融入国际舞台', value: 'global_stage', keywords: '走出国门 国际舞台 国际 舞台 全球 国门 世界 出国' },
  { label: '巴黎时装周', value: 'paris_fashion', keywords: '巴黎时装周 国际舞台 巴黎 时装周 时尚 国际' },
  { label: '好莱坞试镜', value: 'hollywood_star', keywords: '好莱坞试镜 国际舞台 好莱坞 明星 试镜 国际' },
  { label: '外交风采', value: 'diplomat', keywords: '外交风采 国际舞台 外交 国际 使节' },
  { label: '环球旅行家', value: 'travel_world', keywords: '环球旅行家 国际舞台 环游世界 旅行 各国 出国' },
  { label: '隐藏继承人', value: 'hidden_heir', keywords: '隐藏继承人 身份反转' },
  { label: '真假千金', value: 'fake_heiress_swap', keywords: '真假千金 身份反转' },
  { label: '离婚逆袭', value: 'divorce_rebirth', keywords: '离婚逆袭 女性成长' },
  { label: '过气明星翻红', value: 'comeback_star', keywords: '过气明星翻红 星光舞台' },
  { label: '小镇青年进城', value: 'village_to_city', keywords: '小镇青年进城 励志逆袭' },
  { label: '夜市摊王', value: 'street_vendor_king', keywords: '夜市摊王 市井逆袭' },
  { label: '骑手逆袭', value: 'delivery_hero', keywords: '骑手逆袭 市井逆袭 外卖 骑手 逆袭' },
  { label: '隐藏高手保安', value: 'security_guard', keywords: '隐藏高手保安 都市爽剧 保安 高手 守护' },
  { label: '平凡英雄', value: 'ordinary_hero', keywords: '平凡英雄 市井逆袭' },
  { label: '重生复仇', value: 'rebirth_revenge', keywords: '重生复仇 重生爽剧' },
  { label: '锦鲤体质', value: 'lucky_star', keywords: '锦鲤体质 轻松喜剧' },
  { label: '宫斗上位', value: 'palace_intrigue', keywords: '宫斗上位 古装宫斗 宫斗 宫廷 皇宫' },
  { label: '帝王归来', value: 'emperor_return', keywords: '帝王归来 古装爽剧' },
  { label: '仙侠问道', value: 'cultivation', keywords: '仙侠问道 仙侠玄幻 仙侠 修仙 问道' },
  { label: '武道宗师', value: 'martial_master', keywords: '武道宗师 武侠爽剧 武道 功夫 宗师 武侠' },
  { label: '神医下山', value: 'doctor_genius', keywords: '神医下山 都市爽剧 神医 医生' },
  { label: '玄学大师', value: 'metaphysics_master', keywords: '玄学大师 玄学爽剧' },
  { label: '民国风云', value: 'republican_era', keywords: '民国风云 年代传奇 民国 旗袍 老上海' },
  { label: '军旅荣光', value: 'war_hero', keywords: '军旅荣光 热血军旅 军旅 军人 战场 英雄' },
  { label: '理发大赛冠军', value: 'barber_competition', keywords: '理发大赛冠军 行业逆袭 理发 美发 大赛 冠军 发型师' },
  { label: '美发帝国', value: 'hair_salon_empire', keywords: '美发帝国 行业逆袭 美发 理发 沙龙 帝国 发型' },
  { label: '形象改造师', value: 'image_consultant', keywords: '形象改造师 行业逆袭 形象 改造 发型 造型' },
  { label: '时尚设计师', value: 'fashion_designer', keywords: '时尚设计师 行业精英' },
  { label: '厨神争霸', value: 'chef_master', keywords: '厨神争霸 行业精英 厨神 美食 厨师' },
  { label: '律政精英', value: 'lawyer_elite', keywords: '律政精英 行业精英 律师 法庭' },
  { label: '悬疑探案', value: 'detective_mystery', keywords: '悬疑探案 悬疑推理 侦探 悬疑 破案' },
  { label: '创业融资', value: 'startup_founder', keywords: '创业融资 商战传奇 创业 融资 公司 老板' },
  { label: '投资大佬', value: 'investor_legend', keywords: '投资大佬 商战传奇' },
  { label: '科学家突破', value: 'scientist', keywords: '科学家突破 行业精英 科学家 实验 突破' },
  { label: '航天梦想', value: 'astronaut', keywords: '航天梦想 热血梦想 航天 太空 宇航员' },
  { label: '乡村教师', value: 'teacher_mentor', keywords: '乡村教师 温情励志 教师 老师 乡村' },
  { label: '消防英雄', value: 'firefighter', keywords: '消防英雄 热血职业 消防 英雄 救援' },
  { label: '警察荣光', value: 'police_officer', keywords: '警察荣光 热血职业 警察 英雄' },
  { label: '机长风采', value: 'pilot_captain', keywords: '机长风采 行业精英' },
  { label: '大国工匠', value: 'craftsman', keywords: '大国工匠 行业精英' },
  { label: '乡村致富', value: 'rural_riches', keywords: '乡村致富 乡村振兴 乡村 农村 致富 振兴' },
  { label: '青春校园', value: 'campus_youth', keywords: '青春校园 校园 青春 学校 学生' },
  { label: '初恋重逢', value: 'first_love', keywords: '初恋重逢 都市情感 初恋 重逢 恋爱' },
  { label: '青梅竹马', value: 'childhood_sweetheart', keywords: '青梅竹马 甜宠爱情 初恋' },
  { label: '契约恋人', value: 'contract_lover', keywords: '契约恋人 甜宠爱情 契约 恋人 假恋爱' },
  { label: '婚礼当天', value: 'wedding_day', keywords: '婚礼当天 情感反转 婚礼 结婚 新娘 新郎' },
  { label: '家长里短', value: 'family_drama', keywords: '家长里短 家庭温情 家庭 家人 亲情' },
  { label: '银发优雅', value: 'silver_hair_elegance', keywords: '银发优雅 温情励志 银发 老年 优雅' },
  { label: '萌宠治愈', value: 'pet_companion', keywords: '萌宠治愈 温情治愈 萌宠 宠物 治愈' },
  { label: '歌手舞台', value: 'singer_stage', keywords: '歌手舞台 星光舞台 歌手 唱歌 演唱会' },
  { label: '舞者高光', value: 'dancer_spotlight', keywords: '舞者高光 星光舞台' },
  { label: '超模T台', value: 'model_runway', keywords: '超模T台 星光舞台 模特 超模 走秀 T台' },
  { label: '偶像出道', value: 'idol_debut', keywords: '偶像出道 星光舞台 偶像 出道 明星' },
  { label: '体育冠军', value: 'sports_champion', keywords: '体育冠军 热血竞技 体育 冠军 比赛' },
  { label: '拳王归来', value: 'boxing_champion', keywords: '拳王归来 热血竞技' },
  { label: '电竞封神', value: 'esports_king', keywords: '电竞封神 热血竞技 电竞 游戏 冠军' },
  { label: '赛车手', value: 'racing_driver', keywords: '赛车手 热血竞技' },
  { label: '直播爆红', value: 'livestream_star', keywords: '直播爆红 网红经济 直播 网红 带货 爆红' },
  { label: '短剧演员', value: 'short_video_creator', keywords: '短剧演员 网红经济 短剧 短视频 演员 网红' },
  { label: '网文作家', value: 'writer_hit', keywords: '网文作家 行业精英 网文 小说 作家' },
  { label: '画家成名', value: 'painter_genius', keywords: '画家成名 艺术人生' },
  { label: '未来科幻', value: 'sci_fi_future', keywords: '未来科幻 科幻冒险 科幻 未来 太空' },
  { label: '赛博都市', value: 'cyberpunk', keywords: '赛博都市 科幻冒险 赛博 朋克 霓虹' },
  { label: '末世求生', value: 'apocalypse_survivor', keywords: '末世求生 末世冒险' },
  { label: '荒岛求生', value: 'island_adventure', keywords: '荒岛求生 冒险求生' },
  { label: '寻宝冒险', value: 'treasure_hunt', keywords: '寻宝冒险 冒险求生 寻宝 宝藏 冒险' },
  { label: '特工任务', value: 'spy_mission', keywords: '特工任务 动作悬疑 特工 谍战 间谍' }
]

// 默认精选10（顺序固定，勿随意调换）
export const DRAMA_FEATURED_KEYS = [
  'ceo', 'ancient', 'workplace', 'city_night', 'barber_legend',
  'time_travel_80s', 'sweet_marriage', 'system_awaken', 'class_reunion', 'red_carpet'
]

export function getFeaturedDramaTemplates() {
  return DRAMA_FEATURED_KEYS
    .map(key => DRAMA_TEMPLATES.find(item => item.value === key))
    .filter(Boolean)
}

// 抽卡：从全仓库随机抽10个（不重复）
export function drawDramaTemplates(count) {
  const pool = DRAMA_TEMPLATES.slice()
  for (let i = pool.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    const tmp = pool[i]
    pool[i] = pool[j]
    pool[j] = tmp
  }
  return pool.slice(0, count || 10)
}

// 搜索：按名称/关键词/key匹配，空格分隔多词需同时命中
export function searchDramaTemplates(keyword) {
  const words = String(keyword || '').trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return getFeaturedDramaTemplates()
  return DRAMA_TEMPLATES.filter(item => {
    const haystack = (item.label + ' ' + (item.keywords || '') + ' ' + item.value).toLowerCase()
    return words.every(word => haystack.indexOf(word) !== -1)
  })
}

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
  return startDrama(page, imageUrl, 'ceo', style, onDone)
}

// 发型立体展示 HAIR_SHOWCASE_V1：提取发型360度展示，给发型师研究
// 保存按钮文案由页面区分；生成/轮询/扣费与短剧一致
export async function startHairShowcase(page, imageUrl, onDone) {
  console.log('HAIR_SHOWCASE_V1 发型立体展示提交')
  return startDrama(page, imageUrl, 'ceo', 'hair_showcase', onDone)
}

// 通用短剧（融合图/一句话图/历史图）：template 为剧情仓库 key，style 为空走场景剧情
// FUSION_DRAMA_V1
export async function startDrama(page, imageUrl, template, style, onDone) {
  if (!imageUrl || page.data.dramaGenerating) return
  // BALANCE_POPUP_V1 提交前预检800/600
  const serviceName = style === 'hair_showcase' ? '发型立体展示' : '短剧主角'
  if (!await ensureBalance({ normalCost: 800, vipCost: 600, serviceName })) return
  page.setData({ dramaGenerating: true, dramaProgress: 0, dramaProgressMessage: videoGeneratingText(), dramaVideoUrl: '' })
  try {
    const submit = await generateDrama({ image_url: imageUrl, template: template || 'ceo', style: style || '', lang: getLocale() }) // DRAMA_LANG_V1
    if (!submit.success || !submit.task_id) throw new Error(submit.error || '任务提交失败')
    poll(page, submit.task_id, 0, onDone)
  } catch (e) {
    if (handleBalanceError(e, { serviceName, vipCost: 600 })) { page.setData({ dramaGenerating: false }); return }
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
      page.setData({ dramaProgress: r.progress || 0, dramaProgressMessage: (r.status === 'completed' || r.status === 'failed') ? (r.message || videoGeneratingText()) : videoGeneratingText() })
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

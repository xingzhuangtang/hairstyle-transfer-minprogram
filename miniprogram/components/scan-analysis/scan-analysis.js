/**
 * SCAN_ANALYSIS_V1 可复用扫描分析组件
 * - type='face' 客户照片：蓝色光波；type='hairstyle' 发型参考图：红色光波
 * - autoAnalyze=true 且 imageUrl 就绪时自动分析（上传完成后由页面置位）；
 *   非上传来源（如点选自带发型参考图）页面传 false，面板显示手动「开始分析」
 * - 免费分析，不消耗发丝；朗读只在客户点按时才请求 TTS
 * 事件：tapimage（点图片，页面重新选图）、delete（删除）、analyzed（分析完成，页面自动填入关键句）
 */
import { analyzeScanImage, synthesizeScanSpeech } from '../../api/scan.js'
import { API_BASE_URL } from '../../utils/constants.js'
import { getLocale } from '../../utils/i18n.js'

function tr(key, fallback) {
  try {
    const v = getApp().t(key)
    return v && v !== key ? v : fallback
  } catch (e) {
    return fallback
  }
}

// TTS_QUEUE_V1 全局朗读队列：所有扫描组件共用，同一时间只播一个，后完成排队
const ttsQueue = []
let ttsCurrent = null
const ttsInstances = new Set()

function valueText(v) {
  if (v === null || v === undefined) return ''
  if (Array.isArray(v)) return v.map(valueText).filter(Boolean).join('、')
  if (typeof v === 'object') {
    return Object.keys(v).map(k => valueText(v[k])).filter(Boolean).join('、')
  }
  return String(v).trim()
}

Component({
  properties: {
    // 显示用图片地址（本地临时路径或 http）
    src: { type: String, value: '' },
    // 分析用图片地址（上传后的 http url）
    imageUrl: { type: String, value: '' },
    // 'face' | 'hairstyle'
    type: { type: String, value: 'face' },
    autoAnalyze: { type: Boolean, value: false },
    // 图片高度，如 '400rpx'；为空则 widthFix 自适应高度
    imageHeight: { type: String, value: '' }
  },

  data: {
    // idle | scanning | analyzing | done | error
    status: 'idle',
    shortText: '',
    fieldRows: [],
    confidenceText: '',
    unknownsText: '',
    privacyNotice: '',
    errorText: '',
    expanded: false,
    // idle | loading | playing
    ttsState: 'idle',
    ttsMsg: '',
    ttsEnabled: true,
    labels: {}
  },

  lifetimes: {
    attached() {
      this._attached = true
      ttsInstances.add(this)
      try { const v = wx.getStorageSync('scanTtsEnabled'); if (v === false) this.setData({ ttsEnabled: false }) } catch (e) {}
      this._refreshLabels()
      this._maybeAutoAnalyze()
    },
    detached() {
      this._seq = (this._seq || 0) + 1
      if (this._phaseTimer) clearTimeout(this._phaseTimer)
      this._stopAudio(true)
      ttsInstances.delete(this)
    }
  },

  pageLifetimes: {
    show() {
      this._refreshLabels()
    }
  },

  observers: {
    'imageUrl, autoAnalyze': function () {
      if (!this._attached) return
      // 图片换了：旧结果作废，避免张冠李戴
      if (this.properties.imageUrl !== this._lastUrl) {
        this._seq = (this._seq || 0) + 1
        this._stopAudio(true)
        this.setData({
          status: 'idle', shortText: '', fieldRows: [], confidenceText: '',
          unknownsText: '', privacyNotice: '', errorText: '', expanded: false,
          ttsState: 'idle', ttsMsg: ''
        })
      }
      this._maybeAutoAnalyze()
    }
  },

  methods: {
    _refreshLabels() {
      const isFace = this.properties.type !== 'hairstyle'
      this.setData({
        labels: {
          title: isFace ? tr('scan.titleFace', '脸型扫描分析') : tr('scan.titleHairstyle', '发型扫描分析'),
          scanning: isFace ? tr('scan.scanningFace', '蓝色光波扫描中…') : tr('scan.scanningHairstyle', '红色光波扫描中…'),
          analyzing: tr('scan.analyzing', '分析中，请稍候…'),
          freeNote: tr('scan.freeNote', '免费分析，不消耗发丝'),
          start: tr('scan.start', '开始分析'),
          retry: tr('scan.retry', '重试'),
          failed: tr('scan.failed', '分析失败，请重试'),
          expand: tr('scan.expand', '展开详细'),
          collapse: tr('scan.collapse', '收起详细'),
          listen: tr('scan.listen', '开启朗读'),
          stopListen: tr('scan.stopListen', '关闭朗读'),
          ttsLoading: tr('scan.ttsLoading', '语音生成中…'),
          confidence: tr('scan.confidence', '可信度'),
          unknowns: tr('scan.unknowns', '看不清的部分'),
          privacy: tr('scan.privacy', '仅用于发型适配分析，不做身份识别、不做美丑评价；可随时删除本页照片，如需彻底删除已上传文件请联系客服。')
        }
      })
    },

    _maybeAutoAnalyze() {
      if (this.properties.autoAnalyze && this.properties.imageUrl) {
        this._analyze(false)
      }
    },

    onTapImage() {
      this.triggerEvent('tapimage')
    },

    onDelete() {
      this._seq = (this._seq || 0) + 1
      this._stopAudio(true)
      this.triggerEvent('delete')
    },

    onStartTap() {
      this._analyze(true)
    },

    onRetryTap() {
      this._analyze(true)
    },

    async _analyze(force) {
      const url = this.properties.imageUrl
      if (!url) return
      if (!force && this._lastUrl === url &&
        (this.data.status === 'scanning' || this.data.status === 'analyzing' || this.data.status === 'done')) {
        return
      }
      this._lastUrl = url
      const seq = (this._seq = (this._seq || 0) + 1)
      this._stopAudio(true)
      this.setData({
        status: 'scanning', errorText: '', shortText: '', fieldRows: [],
        confidenceText: '', unknownsText: '', expanded: false, ttsMsg: '', ttsState: 'idle'
      })
      // 光波先扫过图片，再转「分析中」文案；请求本身并行发出，不额外等待
      if (this._phaseTimer) clearTimeout(this._phaseTimer)
      this._phaseTimer = setTimeout(() => {
        if (this._seq === seq && this.data.status === 'scanning') {
          this.setData({ status: 'analyzing' })
        }
      }, 1400)

      try {
        const res = await analyzeScanImage(this.properties.type === 'hairstyle' ? 'hairstyle' : 'face', url)
        if (this._seq !== seq) return
        if (!res || res.success === false) {
          throw new Error((res && res.error) || this.data.labels.failed)
        }
        // SCAN_KB_V1 后端顶层与 data 同内容、无 short_text：两种形态都兼容，
        // 正文取 short_text -> summary -> summary_lines 逐行拼接
        const d = (res.data && typeof res.data === 'object') ? res.data : res
        const pick = (key) => (d[key] !== undefined && d[key] !== null && d[key] !== '') ? d[key] : res[key]
        const lines = pick('summary_lines')
        const shortText = valueText(pick('short_text')) ||
          valueText(pick('summary')) ||
          (Array.isArray(lines) ? lines.map(valueText).filter(Boolean).join('\n') : valueText(lines))
        if (!shortText) throw new Error(this.data.labels.failed)
        this.setData({
          status: 'done',
          shortText: shortText,
          fieldRows: this._normalizeFields(pick('fields')),
          confidenceText: this._formatConfidence(pick('confidence')),
          unknownsText: this._formatUnknowns(pick('unknowns')),
          privacyNotice: valueText(pick('privacy_notice'))
        })
        this.triggerEvent('analyzed', { text: shortText, type: this.properties.type })
        if (this.data.ttsEnabled) this._speak(seq)
      } catch (e) {
        if (this._seq !== seq) return
        console.error('SCAN_ANALYSIS_V1 分析失败:', e)
        this.setData({
          status: 'error',
          errorText: (e && (e.error || e.message)) || this.data.labels.failed
        })
      } finally {
        if (this._phaseTimer) clearTimeout(this._phaseTimer)
      }
    },

    _normalizeFields(fields) {
      const rows = []
      const push = (key, val) => {
        const text = valueText(val)
        // 后端看不清的字段填 'unknown' 并列入 unknowns，详细里不重复展示
        if (!text || text.toLowerCase() === 'unknown') return
        const label = tr('scan.fields.' + key, String(key).replace(/_/g, ' '))
        rows.push({ label: label, value: text })
      }
      if (Array.isArray(fields)) {
        fields.forEach(item => {
          if (item && typeof item === 'object') {
            push(item.key || item.label || item.name || '', item.value !== undefined ? item.value : item.text)
          }
        })
      } else if (fields && typeof fields === 'object') {
        Object.keys(fields).forEach(k => push(k, fields[k]))
      }
      return rows
    },

    // unknowns 是后端字段名数组（如 matched_name），翻成客户看得懂的标签
    _formatUnknowns(unknowns) {
      if (!Array.isArray(unknowns)) return valueText(unknowns)
      const seen = {}
      return unknowns.map(k => {
        const key = String(k || '').trim()
        if (!key || seen[key]) return ''
        seen[key] = true
        return tr('scan.fields.' + key, key.replace(/_/g, ' '))
      }).filter(Boolean).join('、')
    },

    _formatConfidence(c) {
      if (c === null || c === undefined || c === '') return ''
      const n = Number(c)
      if (isNaN(n)) return valueText(c)
      const pct = n <= 1 ? Math.round(n * 100) : Math.round(n)
      return pct + '%'
    },

    onToggleExpand() {
      this.setData({ expanded: !this.data.expanded })
    },

    // TTS_QUEUE_V1 朗读开关：默认开启自动朗读；关闭停全部并清队列，两组件同步
    onListenTap() {
      if (this.data.ttsEnabled) {
        try { wx.setStorageSync('scanTtsEnabled', false) } catch (e) {}
        this._stopAllAudio()
        ttsInstances.forEach(inst => {
          try { inst.setData({ ttsEnabled: false, ttsState: 'idle', ttsMsg: '' }) } catch (e) {}
        })
        return
      }
      try { wx.setStorageSync('scanTtsEnabled', true) } catch (e) {}
      ttsInstances.forEach(inst => {
        try { inst.setData({ ttsEnabled: true }) } catch (e) {}
      })
      this._speak(this._seq || 0)
    },

    _stopAllAudio() {
      ttsQueue.forEach(job => { job.cancelled = true })
      ttsQueue.length = 0
      if (ttsCurrent) {
        ttsCurrent.cancelled = true
        const owner = ttsCurrent.owner
        ttsCurrent = null
        if (owner) owner._destroyAudio()
      }
      console.log('TTS_QUEUE_V1 stop_all')
    },

    _speak(seq) {
      if (!this.data.shortText || !this.data.ttsEnabled) return
      const dup = (ttsCurrent && ttsCurrent.owner === this && ttsCurrent.seq === seq) ||
        ttsQueue.some(job => job.owner === this && job.seq === seq)
      if (dup) return
      const job = { owner: this, seq: seq, text: this.data.shortText, cancelled: false }
      ttsQueue.push(job)
      console.log('TTS_QUEUE_V1 enqueue type=' + this.properties.type + ' queue=' + ttsQueue.length + ' busy=' + !!ttsCurrent)
      if (ttsCurrent) this.setData({ ttsState: 'loading', ttsMsg: tr('scan.ttsQueued', '排队朗读中…') })
      this._processQueue()
    },

    _processQueue() {
      if (ttsCurrent) return
      let job = null
      while (ttsQueue.length) {
        const next = ttsQueue.shift()
        if (!next.cancelled && next.owner.data.ttsEnabled &&
          (next.owner._seq || 0) === next.seq) { job = next; break }
      }
      if (!job) return
      ttsCurrent = job
      console.log('TTS_QUEUE_V1 play type=' + job.owner.properties.type)
      job.owner._runSpeak(job)
    },

    _finishJob(job) {
      if (ttsCurrent === job) ttsCurrent = null
      this._processQueue()
    },

    async _runSpeak(job) {
      const seq = job.seq
      this.setData({ ttsState: 'loading', ttsMsg: '' })
      try {
        const res = await synthesizeScanSpeech(job.text, getLocale())
        if (job.cancelled || (this._seq || 0) !== seq) { this._finishJob(job); return }
        const audioUrl = res && (res.audio_url ||
          (res.data && res.data.audio_url) || res.audio_path ||
          (res.data && res.data.audio_path))
        if (!res || res.success === false || !audioUrl || typeof audioUrl !== 'string') {
          const code = res && res.code
          throw { code: code, businessCode: code, error: res && res.error }
        }
        const fullUrl = audioUrl.startsWith('/') ? API_BASE_URL + audioUrl : audioUrl
        this._playAudio(fullUrl, job)
      } catch (e) {
        if (job.cancelled || (this._seq || 0) !== seq) { this._finishJob(job); return }
        console.error('SCAN_ANALYSIS_V1 TTS 失败:', e)
        const code = e && (e.businessCode || (e.data && e.data.code) || e.code)
        this.setData({
          ttsState: 'idle',
          ttsMsg: code === 'TTS_UNAVAILABLE'
            ? tr('scan.ttsUnavailable', '朗读暂时不可用，你可以先看文字描述')
            : tr('scan.ttsFailed', '朗读失败，请稍后再试')
        })
        this._finishJob(job)
      }
    },

    _playAudio(url, job) {
      this._destroyAudio()
      const ctx = wx.createInnerAudioContext()
      this._audio = ctx
      ctx.obeyMuteSwitch = false
      ctx.src = url
      ctx.onPlay(() => { if (!job.cancelled) this.setData({ ttsState: 'playing', ttsMsg: '' }) })
      ctx.onEnded(() => {
        this.setData({ ttsState: 'idle' })
        this._finishJob(job)
      })
      ctx.onError((err) => {
        console.error('SCAN_ANALYSIS_V1 播放失败:', err)
        this.setData({
          ttsState: 'idle',
          ttsMsg: tr('scan.ttsFailed', '朗读失败，请稍后再试')
        })
        this._finishJob(job)
      })
      ctx.play()
    },

    _destroyAudio() {
      if (this._audio) {
        try { this._audio.stop() } catch (e) {}
        try { this._audio.destroy() } catch (e) {}
        this._audio = null
      }
    },

    // 只取消本组件排队/正在播的朗读；若正在播，播完位置让给队列下一个
    _stopAudio(destroy) {
      for (let i = ttsQueue.length - 1; i >= 0; i--) {
        if (ttsQueue[i].owner === this) {
          ttsQueue[i].cancelled = true
          ttsQueue.splice(i, 1)
        }
      }
      if (ttsCurrent && ttsCurrent.owner === this) {
        const job = ttsCurrent
        job.cancelled = true
        ttsCurrent = null
        this._destroyAudio()
        this._processQueue()
      } else if (destroy) {
        this._destroyAudio()
      }
    }
  }
})

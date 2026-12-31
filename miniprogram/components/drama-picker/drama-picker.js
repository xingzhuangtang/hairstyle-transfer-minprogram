// components/drama-picker/drama-picker.js
// DRAMA_LIBRARY_V1 短剧剧情仓库共用组件：一句话/结果融合/历史三入口共用
// 默认精选10 / 抽卡随机10 / 默认恢复精选 / 搜索名称·关键词·key
import { DRAMA_TEMPLATES, getFeaturedDramaTemplates, drawDramaTemplates, searchDramaTemplates, withDramaDisplayLabels } from '../../utils/drama.js'

// HAIR_LIB_EN_V1 客户可见文案走 i18n，中文仅作缺键兜底
function tr(key, fallback, params) {
  try {
    const v = getApp().t(key, params)
    return v && v !== key ? v : fallback
  } catch (e) { return fallback }
}

Component({
  properties: {
    // 当前选中剧情 key（页面持有，生成时传后端 template）
    selected: { type: String, value: 'ceo' },
    // 生成中禁用点选
    disabled: { type: Boolean, value: false }
  },

  data: {
    dramaTotal: DRAMA_TEMPLATES.length,
    dramaMode: 'featured', // featured 精选 / draw 抽卡 / search 搜索
    dramaKeyword: '',
    dramaVisible: withDramaDisplayLabels(getFeaturedDramaTemplates()),
    labels: {}
  },

  lifetimes: {
    attached() { this._refreshLabels() }
  },

  pageLifetimes: {
    show() { this._refreshLabels() }
  },

  methods: {
    _refreshLabels() {
      this.setData({
        labels: {
          title: tr('dramaPicker.title', '选择短剧剧情'),
          total: tr('dramaPicker.total', '剧情仓库共' + DRAMA_TEMPLATES.length + '个', { total: DRAMA_TEMPLATES.length }),
          searchPlaceholder: tr('dramaPicker.searchPlaceholder', '搜剧情：如理发、穿越、打脸、国际'),
          clear: tr('dramaPicker.clear', '清除'),
          draw: tr('dramaPicker.draw', '🎲 抽卡换一批'),
          featured: tr('dramaPicker.featured', '默认精选'),
          featuredMode: tr('dramaPicker.featuredMode', '默认精选10个'),
          drawMode: tr('dramaPicker.drawMode', '抽卡随机10个，再点抽卡换一批'),
          searchMode: tr('dramaPicker.searchMode', '搜索到' + this.data.dramaVisible.length + '个剧情，点选后生成', { count: this.data.dramaVisible.length }),
          empty: tr('dramaPicker.empty', '没搜到这个剧情，换个关键词试试，或点默认精选')
        },
        dramaVisible: withDramaDisplayLabels(this.data.dramaVisible)
      })
    },
    // 抽卡：随机选10展示
    onDrawDrama() {
      if (this.data.disabled) return
      this.setData({
        dramaMode: 'draw',
        dramaKeyword: '',
        dramaVisible: withDramaDisplayLabels(drawDramaTemplates(10))
      })
    },

    // 默认：恢复精选10
    onDefaultDrama() {
      if (this.data.disabled) return
      this.setData({
        dramaMode: 'featured',
        dramaKeyword: '',
        dramaVisible: withDramaDisplayLabels(getFeaturedDramaTemplates())
      })
    },

    // 搜索：按名称/关键词搜剧情，清空恢复精选10
    onDramaSearchInput(e) {
      const keyword = (e.detail && e.detail.value) || ''
      if (!keyword.trim()) {
        this.setData({
          dramaMode: 'featured',
          dramaKeyword: keyword,
          dramaVisible: withDramaDisplayLabels(getFeaturedDramaTemplates())
        })
        return
      }
      this.setData({
        dramaMode: 'search',
        dramaKeyword: keyword,
        dramaVisible: withDramaDisplayLabels(searchDramaTemplates(keyword))
      }, () => this._refreshLabels())
    },

    onClearDramaSearch() {
      this.onDefaultDrama()
    },

    // 点选剧情（含搜索结果）：只上报 key，生成由页面原按钮/流程触发
    onSelectDrama(e) {
      if (this.data.disabled) return
      const value = e.currentTarget.dataset.value
      const label = e.currentTarget.dataset.label
      if (!value) return
      this.triggerEvent('select', { value: value, label: label })
    }
  }
})

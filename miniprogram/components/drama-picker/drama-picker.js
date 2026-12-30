// components/drama-picker/drama-picker.js
// DRAMA_LIBRARY_V1 短剧剧情仓库共用组件：一句话/结果融合/历史三入口共用
// 默认精选10 / 抽卡随机10 / 默认恢复精选 / 搜索名称·关键词·key
import { DRAMA_TEMPLATES, getFeaturedDramaTemplates, drawDramaTemplates, searchDramaTemplates } from '../../utils/drama.js'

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
    dramaVisible: getFeaturedDramaTemplates()
  },

  methods: {
    // 抽卡：随机选10展示
    onDrawDrama() {
      if (this.data.disabled) return
      this.setData({
        dramaMode: 'draw',
        dramaKeyword: '',
        dramaVisible: drawDramaTemplates(10)
      })
    },

    // 默认：恢复精选10
    onDefaultDrama() {
      if (this.data.disabled) return
      this.setData({
        dramaMode: 'featured',
        dramaKeyword: '',
        dramaVisible: getFeaturedDramaTemplates()
      })
    },

    // 搜索：按名称/关键词搜剧情，清空恢复精选10
    onDramaSearchInput(e) {
      const keyword = (e.detail && e.detail.value) || ''
      if (!keyword.trim()) {
        this.setData({
          dramaMode: 'featured',
          dramaKeyword: keyword,
          dramaVisible: getFeaturedDramaTemplates()
        })
        return
      }
      this.setData({
        dramaMode: 'search',
        dramaKeyword: keyword,
        dramaVisible: searchDramaTemplates(keyword)
      })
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

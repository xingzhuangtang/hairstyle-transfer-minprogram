// pages/about/about.js — ABOUT_V2 结合现行功能重写，中英文 i18n
import { onLocaleChange } from '../../utils/i18n.js'
import { APP_VERSION } from '../../utils/constants.js'
const app = getApp()

Page({
  data: { version: APP_VERSION, t: {} },

  onLoad() {
    this._loadI18n()
    onLocaleChange(() => { this._loadI18n(); app.setNavTitle(this, 'about.title') })
    app.setNavTitle(this, 'about.title')
  },

  onShow() {
    this._loadI18n()
    app.setNavTitle(this, 'about.title')
  },

  _loadI18n() {
    const t = (key) => app.t(key)
    this.setData({ t: {
      appName: t('app.name'), intro: t('about.intro'),
      featuresTitle: t('about.featuresTitle'),
      feature1: t('about.feature1'), feature2: t('about.feature2'),
      feature3: t('about.feature3'), feature4: t('about.feature4'),
      feature5: t('about.feature5'),
      barberTitle: t('about.barberTitle'), barber: t('about.barber'),
      notice: t('about.notice')
    } })
  }
})

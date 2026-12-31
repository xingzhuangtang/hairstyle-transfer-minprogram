// pages/drama-history/drama-history.js
var hair = require('../../api/hair.js')
var constants = require('../../utils/constants.js')
var i18n = require('../../utils/i18n.js')
var shareUtil = require('../../utils/share.js')

var app = getApp()

Page({
  data: {
    records: [],
    loading: false,
    page: 1,
    pageSize: 20,
    hasMore: true,
    videoErrors: {},
    tTitle: '短剧历史',
    tEmptyText: '暂无短剧记录',
    tEmptyDesc: '生成短剧视频后，记录将在这里显示',
    tLoadingText: '加载中...',
    tLoadMore: '加载更多',
    tNoMore: '没有更多了',
    tLoadFail: '加载失败',
    tExpired: '已过期',
    tDaysRemaining: '剩余{days}天',
    tConfirmDelete: '确认删除',
    tDeleteContent: '删除后无法恢复，是否继续？',
    tDeleting: '删除中...',
    tDeleteSuccess: '删除成功',
    tDeleteFail: '删除失败',
    tPlay: '播放',
    tSave: '保存到相册',
    tTemplate: '模板',
    tCreated: '创建时间',
    tCost: '消耗',
    tShareDrama: '分享短剧给朋友'
  },

  onLoad: function() {
    shareUtil.enableShareMenu()
    shareUtil.ensureOwnReferralCode()
    this._loadI18n()
    this._setupLocaleListener()
    app.setNavTitle(this, 'dramaHistory.title')
    this.loadRecords()
  },

  onShow: function() {
    this._loadI18n()
    app.setNavTitle(this, 'dramaHistory.title')
  },

  _setupLocaleListener: function() {
    var self = this
    i18n.onLocaleChange(function() {
      self._loadI18n()
      app.setNavTitle(self, 'dramaHistory.title')
    })
  },

  _loadI18n: function() {
    var self = this
    var t = function(key) { return app.t(key) }
    this.setData({
      tTitle: t('dramaHistory.title') || '短剧历史',
      tEmptyText: t('dramaHistory.emptyText') || '暂无短剧记录',
      tEmptyDesc: t('dramaHistory.emptyDesc') || '生成短剧视频后，记录将在这里显示',
      tLoadingText: t('common.loading') || '加载中...',
      tLoadMore: t('common.loadMore') || '加载更多',
      tNoMore: t('common.noMore') || '没有更多了',
      tLoadFail: t('common.loadFail') || '加载失败',
      tExpired: t('history.expired') || '已过期',
      tDaysRemaining: t('history.daysRemaining') || '剩余{days}天',
      tConfirmDelete: t('history.confirmDelete') || '确认删除',
      tDeleteContent: t('history.deleteContent') || '删除后无法恢复，是否继续？',
      tDeleting: t('history.deleting') || '删除中...',
      tDeleteSuccess: t('history.deleteSuccess') || '删除成功',
      tDeleteFail: t('history.deleteFail') || '删除失败',
      tPlay: t('dramaHistory.play') || '播放',
      tSave: t('dramaHistory.save') || '保存到相册',
      tTemplate: t('dramaHistory.template') || '模板',
      tCreated: t('dramaHistory.created') || '创建时间',
      tCost: t('dramaHistory.cost') || '消耗',
      tShareDrama: t('share.shareDrama')
    })
  },

  loadRecords: function(refresh) {
    var self = this
    if (this.data.loading) return

    var currentPage = refresh ? 1 : this.data.page

    this.setData({ loading: true })

    hair.getDramaHistory(currentPage, this.data.pageSize).then(function(res) {
      if (res.success && res.records) {
        var newRecords = res.records.map(function(record) {
          var countdownText = ''
          var countdownClass = 'valid'

          if (record.expire_at) {
            var expireDate = new Date(record.expire_at)
            var now = new Date()
            var diffMs = expireDate - now

            if (diffMs <= 0) {
              countdownText = self.data.tExpired
              countdownClass = 'expired'
            } else {
              var diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))
              countdownText = self.data.tDaysRemaining.replace('{days}', String(diffDays))
              if (diffDays <= 3) {
                countdownClass = 'warning'
              }
            }
          }

          // 视频URL处理：始终通过代理服务器访问（解决域名白名单问题）
          var videoUrl = record.video_url
          console.log('原始视频URL:', videoUrl)
          // 原始地址是 https，直接播放；局域网 http 代理地址 video 组件播不了（黑屏）
          var playUrl = videoUrl
          console.log('播放视频URL:', playUrl)

          return Object.assign({}, record, {
            video_url: videoUrl,
            play_url: playUrl,
            created_at: self.formatDate(record.created_at),
            countdown_text: countdownText,
            countdown_class: countdownClass
          })
        })

        var allRecords = refresh ? newRecords : self.data.records.concat(newRecords)

        console.log('设置 records 数据:', allRecords.length, '条')
        console.log('第一条记录的 video_url:', allRecords[0] && allRecords[0].video_url)

        self.setData({
          records: allRecords,
          page: currentPage + 1,
          hasMore: res.has_more,
          loading: false
        })
        // 下载到本地临时文件再播（远程直链在模拟器/真机常黑屏）
        self.downloadVideosToLocal(newRecords)
      } else {
        self.setData({ loading: false })
      }
    }).catch(function(e) {
      console.error('加载短剧历史失败:', e)
      self.setData({ loading: false })
      wx.showToast({ title: self.data.tLoadFail, icon: 'none' })
    })
  },

  downloadVideosToLocal: function(records) {
    var self = this
    records.forEach(function(record) {
      if (!record.video_url || record.local_video_path) return

      var videoUrl = record.video_url
      // 开发环境用代理下载（绕过 http 限制），生产环境直接下载
      var downloadUrl = videoUrl

      console.log('下载视频到本地:', record.id, downloadUrl)
      wx.downloadFile({
        url: downloadUrl,
        success: function(res) {
          if (res.statusCode === 200) {
            console.log('视频下载成功:', record.id, res.tempFilePath)
            // 检查文件大小
            var fs = wx.getFileSystemManager()
            var stats = fs.statSync(res.tempFilePath)
            console.log('视频文件大小:', record.id, stats.size, 'bytes', (stats.size / 1024 / 1024).toFixed(2), 'MB')

            // 直接用临时文件路径，不转存
            var records = self.data.records.map(function(r) {
              if (r.id === record.id) {
                return Object.assign({}, r, { play_url: res.tempFilePath, local_ready: true })
              }
              return r
            })
            self.setData({ records: records }, function() {
              console.log('setData 完成，local_ready:', self.data.records[0] && self.data.records[0].local_ready)
            })
          } else {
            console.error('视频下载失败:', record.id, res.statusCode)
          }
        },
        fail: function(err) {
          console.error('视频下载失败:', record.id, err)
        }
      })
    })
  },

  loadMore: function() {
    if (!this.data.hasMore && !this.data.loading) {
      wx.showToast({ title: this.data.tNoMore, icon: 'none' })
      return
    }
    this.loadRecords(false)
  },

  saveVideo: function(e) {
    var url = e.currentTarget.dataset.url
    var id = e.currentTarget.dataset.id
    if (!url) return

    var record = this.data.records.find(function(r) { return r.id === id })
    if (record && record.is_expired) {
      wx.showToast({ title: this.data.tExpired, icon: 'none' })
      return
    }

    // 检测是否在开发者工具（Mac/Windows）上运行
    var systemInfo = wx.getSystemInfoSync()
    var isDevTools = systemInfo.platform === 'devtools'

    wx.showLoading({ title: '下载中...' })
    wx.downloadFile({
      url: url,
      filePath: wx.env.USER_DATA_PATH + '/drama_' + Date.now() + '.mp4',
      success: function(res) {
        if (res.statusCode === 200) {
          if (isDevTools) {
            // 开发者工具：使用 openDocument 打开文件，用户可手动保存
            wx.hideLoading()
            wx.openDocument({
              filePath: res.filePath,
              fileType: 'mp4',
              showMenu: true,  // 显示菜单，用户可"另存为"
              success: function() {
                wx.showToast({ title: '视频已打开，可右键保存', icon: 'none', duration: 3000 })
              },
              fail: function() {
                // openDocument 不支持视频时，提示用户直接使用下载链接
                wx.showModal({
                  title: '提示',
                  content: '开发者工具不支持直接保存视频。请使用以下链接在浏览器中下载：\n' + url,
                  showCancel: false
                })
              }
            })
          } else {
            // 真机：保存到相册
            wx.saveVideoToPhotosAlbum({
              filePath: res.filePath || res.tempFilePath,
              success: function() {
                wx.hideLoading()
                wx.showToast({ title: '已保存到相册', icon: 'success' })
              },
              fail: function(err) {
                wx.hideLoading()
                if (err.errMsg && err.errMsg.includes('auth deny')) {
                  wx.showModal({
                    title: '提示',
                    content: '需要授权访问相册',
                    confirmText: '去授权',
                    success: function(modalRes) {
                      if (modalRes.confirm) {
                        wx.openSetting()
                      }
                    }
                  })
                } else {
                  wx.showToast({ title: '保存失败', icon: 'none' })
                }
              }
            })
          }
        }
      },
      fail: function() {
        wx.hideLoading()
        wx.showToast({ title: '下载失败', icon: 'none' })
      }
    })
  },

  deleteRecord: function(e) {
    var self = this
    var id = e.currentTarget.dataset.id

    wx.showModal({
      title: this.data.tConfirmDelete,
      content: this.data.tDeleteContent,
      confirmColor: '#ff3b30',
      success: function(res) {
        if (res.confirm) {
          wx.showLoading({ title: self.data.tDeleting })

          hair.deleteDramaHistory(id).then(function(result) {
            wx.hideLoading()

            if (result.success) {
              wx.showToast({ title: self.data.tDeleteSuccess, icon: 'success' })
              var records = self.data.records.filter(function(r) { return r.id !== id })
              self.setData({ records: records })
            } else {
              wx.showToast({ title: result.error || self.data.tDeleteFail, icon: 'none' })
            }
          }).catch(function(e) {
            wx.hideLoading()
            wx.showToast({ title: self.data.tDeleteFail, icon: 'none' })
          })
        }
      }
    })
  },

  formatDate: function(dateStr) {
    if (!dateStr) return ''
    var d = new Date(dateStr)
    var year = d.getFullYear()
    var month = String(d.getMonth() + 1).padStart(2, '0')
    var day = String(d.getDate()).padStart(2, '0')
    var hour = String(d.getHours()).padStart(2, '0')
    var minute = String(d.getMinutes()).padStart(2, '0')
    return year + '-' + month + '-' + day + ' ' + hour + ':' + minute
  },

  onReachBottom: function() {
    this.loadMore()
  },

  onPullDownRefresh: function() {
    var self = this
    this.setData({ page: 1, records: [], hasMore: true })
    this.loadRecords(true)
    setTimeout(function() {
      wx.stopPullDownRefresh()
    }, 1000)
  },

  onVideoPlay: function(e) {
    console.log('视频开始播放:', e.currentTarget.dataset.id)
  },

  onVideoLoaded: function(e) {
    console.log('视频元数据加载:', e.currentTarget.dataset.id, e.detail)
  },

  onVideoError: function(e) {
    var id = e.currentTarget.dataset.id
    var url = e.currentTarget.dataset.url
    var errMsg = e.detail && e.detail.errMsg
    
    console.error('视频加载错误:', {
      id: id,
      url: url,
      error: errMsg
    })
    
    var videoErrors = this.data.videoErrors
    videoErrors[id] = {
      url: url,
      error: errMsg || '未知错误'
    }
    
    this.setData({
      videoErrors: videoErrors
    })
  },

  // SHARE_ATTR_V1 短剧结果分享：path 带 ref+desc(模板名)，好友落地首页
  onShareAppMessage: function(res) {
    var desc = res && res.target && res.target.dataset ? res.target.dataset.desc : ''
    return {
      title: shareUtil.getShareTitle(app, desc, 'drama'),
      path: shareUtil.buildSharePath('/pages/index/index', desc)
    }
  },

  onShareTimeline: function() {
    return {
      title: shareUtil.getShareTitle(app, '', 'drama'),
      query: shareUtil.buildShareQuery()
    }
  }
})
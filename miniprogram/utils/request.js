/**
 * 网络请求封装
 * 提供统一的 HTTP 请求接口，自动处理 Token、错误等
 */

import { API_BASE_URL } from './constants.js'
import { getToken, clearAuthInfo } from './storage.js'
import { getDeviceId } from './device.js'
import { handlePhoneRequiredError } from './phoneGate.js'

/**
 * DEACTIVATE_FIX_V1 注销账号拦截：清认证、不静默重登、只弹一次提示
 */
let _deactivatedModalShown = false
function handleAccountDeactivated() {
  console.log('DEACTIVATE_FIX_V1 账号已注销，清除认证信息')
  clearAuthInfo()
  try {
    wx.removeStorageSync('userInfo')
    wx.removeStorageSync('pending_orders')
    const app = getApp()
    if (app && app.globalData) {
      app.globalData.token = null
      app.globalData.userInfo = null
      app.globalData.isPremium = false
      app.globalData.accountDeactivated = true
    }
  } catch (e) {}
  // 与 app.js 共用 globalData 标志，两路只弹一次
  try {
    const app2 = getApp()
    if (app2 && app2.globalData) {
      if (app2.globalData._deactivatedModalShown) return
      app2.globalData._deactivatedModalShown = true
    }
  } catch (e) {}
  if (_deactivatedModalShown) return
  _deactivatedModalShown = true
  let title = '注销账号'
  let content = '账号已注销，原余额和历史无法恢复'
  let confirmText = '确定'
  try {
    const t = (key) => getApp().t(key)
    if (t('profile.deactivateAccount') !== 'profile.deactivateAccount') title = t('profile.deactivateAccount')
    if (t('profile.deactivatedNotice') !== 'profile.deactivatedNotice') content = t('profile.deactivatedNotice')
    if (t('common.confirm') !== 'common.confirm') confirmText = t('common.confirm')
  } catch (e) {}
  wx.showModal({ title, content, showCancel: false, confirmText })
}
function isDeactivatedResponse(statusCode, data) {
  return statusCode === 403 && data && data.code === 'ACCOUNT_DEACTIVATED'
}

/**
 * SEC_JWT_V1 静默重登：wx.login 换新 token（7天有效期，过期自动续）
 */
let _reloginPromise = null
function silentRelogin() {
  if (_reloginPromise) return _reloginPromise
  _reloginPromise = new Promise((resolve) => {
    wx.login({
      success: (loginRes) => {
        if (!loginRes.code) return resolve(false)
        wx.request({
          url: API_BASE_URL + '/api/auth/wechat/login',
          method: 'POST',
          data: { code: loginRes.code },
          header: { 'Content-Type': 'application/json', 'X-Device-ID': getDeviceId() },
          success: (res) => {
            if (res.statusCode === 200 && res.data && res.data.token) {
              wx.setStorageSync('token', res.data.token)
              if (res.data.user) wx.setStorageSync('user_info', res.data.user)
              console.log('SEC_JWT_V1 静默重登成功')
              // SHARE_ATTR_V1 重登后补报分享归因 pending
              try {
                const app = getApp()
                if (app && app.trackPendingReferral) app.trackPendingReferral()
              } catch (e) {}
              resolve(true)
            } else if (isDeactivatedResponse(res.statusCode, res.data)) {
              // DEACTIVATE_FIX_V1 已注销：不重试、不再静默重登
              handleAccountDeactivated()
              resolve(false)
            } else resolve(false)
          },
          fail: () => resolve(false)
        })
      },
      fail: () => resolve(false)
    })
  }).then((ok) => { _reloginPromise = null; return ok })
  return _reloginPromise
}

/**
 * 网络请求基础函数
 */
function request(options) {
  return new Promise((resolve, reject) => {
    // 获取 Token
    const token = getToken()

    // 构建请求头
    const header = {
      'Content-Type': 'application/json',
      'X-Device-ID': getDeviceId()  // 始终附加设备 ID
    }

    // 添加 Token
    if (token) {
      header['Authorization'] = `Bearer ${token}`
    }

    // 合并自定义请求头
    if (options.header) {
      Object.assign(header, options.header)
    }

    // 发起请求
    console.log('[wx.request] 发起请求:', API_BASE_URL + options.url)
    wx.request({
      url: API_BASE_URL + options.url,
      method: options.method || 'GET',
      data: options.data || {},
      header: header,
      timeout: options.timeout || 30000,
      dataType: options.dataType || 'json',
      success: (res) => {
        // HTTP 状态码 200
        if (res.statusCode === 200) {
          // PHONE_GATE_V1 个别接口以 200 + success:false 返回未绑手机，同样弹窗引导
          if (res.data && res.data.success === false && res.data.code === 'PHONE_REQUIRED') {
            const shown = handlePhoneRequiredError({ data: res.data })
            reject({
              error: res.data.error || '请先绑定手机号',
              code: 'PHONE_REQUIRED',
              statusCode: 403,
              data: res.data,
              phoneRequired: true,
              phoneRequiredShown: shown
            })
            return
          }
          resolve(res.data)
        }
        // 401 未授权
        else if (res.statusCode === 401) {
          console.error('Token 已过期或无效')

          // SEC_JWT_V1：静默重登后重试一次（登录接口本身/已重试过除外）
          if (!options._retried && !options.allowGuest && options.url.indexOf('/auth/wechat/login') === -1) {
            silentRelogin().then((ok) => {
              if (ok) request({ ...options, _retried: true }).then(resolve, reject)
              else reject({ error: getApp().t('common.sessionExpired'), code: 401 })
            })
            return
          }

          // 清除认证信息
          clearAuthInfo()

          const t = (key) => getApp().t(key)

          // 检查是否允许访客访问（不强制跳转登录页）
          if (options.allowGuest) {
            reject({
              error: t('common.pleaseLogin'),
              code: 401,
              needLogin: true
            })
            return
          }

          // 跳转到登录页
          const pages = getCurrentPages()
          const currentPage = pages[pages.length - 1]
          const currentUrl = '/' + currentPage.route

          // 保存当前路径
          if (currentUrl !== '/pages/login/login') {
            wx.setStorageSync('redirect_url', currentUrl)
          }

          // 跳转登录
          wx.reLaunch({
            url: '/pages/login/login'
          })

          reject({
            error: t('common.sessionExpired'),
            code: 401
          })
        }
        // 403 禁止访问
        else if (res.statusCode === 403) {
          const t = (key) => getApp().t(key)
          // DEACTIVATE_FIX_V1 已注销账号：清认证、不静默重登、只弹一次
          if (isDeactivatedResponse(res.statusCode, res.data)) {
            handleAccountDeactivated()
            reject({
              error: (res.data && res.data.error) || '账号已注销，原余额和历史无法恢复',
              code: 'ACCOUNT_DEACTIVATED',
              statusCode: 403,
              data: res.data
            })
            return
          }
          // PHONE_GATE_V1 未绑手机号：弹窗引导去绑手机，不只 toast 报错
          if (res.data && res.data.code === 'PHONE_REQUIRED') {
            const shown = handlePhoneRequiredError({ data: res.data })
            reject({
              error: res.data.error || '请先绑定手机号',
              code: 'PHONE_REQUIRED',
              statusCode: 403,
              data: res.data,
              phoneRequired: true,
              phoneRequiredShown: shown
            })
            return
          }
          reject({
            error: (res.data && res.data.error) || t('common.noPermission'),
            code: 403,
            // RESULT_GUARD_V1 业务 code 透传（code 保持状态码兼容旧逻辑）
            businessCode: res.data && res.data.code,
            data: res.data
          })
        }
        // 404 未找到
        else if (res.statusCode === 404) {
          reject({
            error: getApp().t('common.resourceNotFound'),
            code: 404
          })
        }
        // 500 服务器错误
        else if (res.statusCode >= 500) {
          reject({
            error: (res.data && res.data.error) || getApp().t('common.serverError'),
            detail: res.data && res.data.detail,
            code: res.statusCode,
            businessCode: res.data && res.data.code,
            data: res.data
          })
        }
        // 其他错误
        else {
          const t = (key) => getApp().t(key)
          reject({
            error: res.data.error || res.data.message || t('common.requestFail'),
            code: res.statusCode,
            // RESULT_GUARD_V1 如 RESULT_INVALID/REFERENCE_IMAGE_REQUIRED，
            // 页面凭此全文弹窗显示未扣费文案，不被状态码吞掉
            businessCode: res.data && res.data.code,
            data: res.data
          })
        }
      },
      fail: (err) => {
        console.error('[wx.request fail] 错误:', err)
        console.error('网络请求失败:', err)

        const t = (key) => getApp().t(key)

        // 判断错误类型
        let errorMsg = t('common.networkRequestFail')

        if (err.errMsg.includes('timeout')) {
          errorMsg = t('common.requestTimeout')
        } else if (err.errMsg.includes('fail')) {
          errorMsg = t('common.networkDisconnected')
        }

        reject({
          error: errorMsg,
          detail: err.errMsg
        })
      }
    })
  })
}

/**
 * GET 请求
 */
export function get(url, data = {}, options = {}) {
  return request({
    url: url,
    method: 'GET',
    data: data,
    ...options
  })
}

/**
 * POST 请求
 */
export function post(url, data = {}, options = {}) {
  console.log('[POST] 请求 URL:', url)
  console.log('[POST] 请求数据:', data)
  return request({
    url: url,
    method: 'POST',
    data: data,
    ...options
  })
}

/**
 * PUT 请求
 */
export function put(url, data = {}, options = {}) {
  return request({
    url: url,
    method: 'PUT',
    data: data,
    ...options
  })
}

/**
 * DELETE 请求
 */
export function del(url, data = {}, options = {}) {
  return request({
    url: url,
    method: 'DELETE',
    data: data,
    ...options
  })
}

/**
 * 上传文件
 */
export function uploadFile(filePath, formData = {}) {
  return new Promise((resolve, reject) => {
    const token = getToken()

    const header = {}

    // 添加 Token
    if (token) {
      header['Authorization'] = `Bearer ${token}`
    } else {
      // 没有 token 时，传递 allowGuest 标志
      formData.allowGuest = true
    }

    wx.uploadFile({
      url: API_BASE_URL + '/api/upload',
      filePath: filePath,
      name: 'file',
      formData: formData,
      header: header,
      timeout: 60000,
      success: (res) => {
        console.log('[wx.request success] 响应 statusCode:', res.statusCode, 'data:', res.data)
        const t = (key) => getApp().t(key)
        if (res.statusCode === 200) {
          try {
            const data = JSON.parse(res.data)
            resolve(data)
          } catch (e) {
            reject({
              error: t('common.parseResponseFail')
            })
          }
        } else if (res.statusCode === 401) {
          // 访客模式下不强制跳转
          if (formData.allowGuest) {
            clearAuthInfo()
            reject({
              error: t('common.pleaseLogin'),
              code: 401,
              needLogin: true
            })
            return
          }
          clearAuthInfo()
          wx.reLaunch({
            url: '/pages/login/login'
          })
          reject({
            error: t('common.sessionExpired'),
            code: 401
          })
        } else if (res.statusCode === 403) {
          // DEACTIVATE_FIX_V1 上传遇已注销账号同样拦截
          let data = null
          try { data = JSON.parse(res.data) } catch (e) {}
          if (isDeactivatedResponse(res.statusCode, data)) {
            handleAccountDeactivated()
            reject({ error: (data && data.error) || '账号已注销，原余额和历史无法恢复', code: 'ACCOUNT_DEACTIVATED', statusCode: 403, data })
          } else {
            reject({ error: t('common.uploadFail'), code: 403, data })
          }
        } else {
          reject({
            error: t('common.uploadFail'),
            code: res.statusCode
          })
        }
      },
      fail: (err) => {
        console.error('上传文件失败:', err)
        reject({
          error: getApp().t('common.uploadFailNetwork')
        })
      }
    })
  })
}

/**
 * 下载文件
 */
export function downloadFile(url) {
  return new Promise((resolve, reject) => {
    wx.downloadFile({
      url: url,
      timeout: 60000,
      success: (res) => {
        console.log('[wx.request success] 响应 statusCode:', res.statusCode, 'data:', res.data)
        if (res.statusCode === 200) {
          resolve(res.tempFilePath)
        } else {
          reject({
            error: getApp().t('common.downloadFailNetwork'),
            code: res.statusCode
          })
        }
      },
      fail: (err) => {
        console.error('下载文件失败:', err)
        reject({
          error: getApp().t('common.downloadFailNetwork')
        })
      }
    })
  })
}

export default {
  get,
  post,
  put,
  del,
  uploadFile,
  downloadFile
}

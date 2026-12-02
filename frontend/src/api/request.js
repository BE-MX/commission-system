import { msgError } from '@/utils/feedback'
import axios from 'axios'

import { useLoading } from '@/composables/useLoading'
import { getAccessToken, getAuthEpoch, clearAuthState } from '@/stores/auth'
import { isFxSettlementPath } from '@/router/fxSettlementRoute'
import { isDocumentScanPath, isFactoryInboundScanPath } from '@/router/documentScanRoute'

const loading = useLoading()

/**
 * 创建一个共享拦截器配置的 axios client。
 *
 * 拦截器统一处理:
 *   - loading: 通过 config.showLoading (默认 true) 与 config.loadingText 控制
 *   - 注入 Bearer Token: 从 @/stores/auth.getAccessToken() 同步读取
 *   - 401: 清除认证状态并跳转 /login
 *   - 404 + config.suppressNotFound: 静默 reject (调用方自处理)
 *   - blob response: 直接返回完整 response (调用方可拿 headers + blob)
 *   - 业务码: response.data.code 非 2xx 时弹错误
 *
 * @param {{ baseURL: string, timeout?: number, getAuthorization?: Function, getBaseURL?: Function,
 *   redirectOnUnauthorized?: boolean }} options
 * @returns {import('axios').AxiosInstance}
 */
export function createApiClient({
  baseURL,
  timeout = 60000,
  getAuthorization = null,
  getBaseURL = null,
  redirectOnUnauthorized = true,
} = {}) {
  const service = axios.create({ baseURL, timeout })

  function currentAuthorization() {
    if (getAuthorization) return getAuthorization() || null
    const token = getAccessToken()
    return token ? `Bearer ${token}` : null
  }

  function ownsCurrentAuthentication(config) {
    return config?._arkAuthEpoch !== undefined
      && config._arkAuthEpoch === getAuthEpoch()
      && config._arkAuthorization === currentAuthorization()
  }

  function releaseLoading(config) {
    if (!config?._arkLoadingStarted) return
    config._arkLoadingStarted = false
    loading.hide()
  }

  service.interceptors.request.use(config => {
    if (getBaseURL) config.baseURL = getBaseURL(config) || config.baseURL
    if (getAuthorization) {
      const authorization = getAuthorization()
      if (authorization === undefined) {
        const token = getAccessToken()
        if (token) config.headers.Authorization = `Bearer ${token}`
      } else if (typeof config.headers?.set === 'function'
          && typeof config.headers?.delete === 'function') {
        if (authorization) config.headers.set('Authorization', authorization)
        else config.headers.delete('Authorization')
      } else if (authorization) {
        delete config.headers.authorization
        config.headers.Authorization = authorization
      } else {
        delete config.headers.Authorization
        delete config.headers.authorization
      }
    } else {
      const token = getAccessToken()
      if (token) config.headers.Authorization = `Bearer ${token}`
    }
    config._arkAuthorization = typeof config.headers?.get === 'function'
      ? config.headers.get('Authorization') || null
      : config.headers?.Authorization || config.headers?.authorization || null
    config._arkAuthEpoch = getAuthEpoch()
    if (config.showLoading !== false) {
      loading.show(config.loadingText || '')
      config._arkLoadingStarted = true
      // Axios serialization can throw before it attaches config to the error.
      // Release only this request's slot, without hiding other pending requests.
      const transforms = config.transformRequest
      if (transforms) config.transformRequest = [transforms].flat().map(transform => function (...args) {
        try {
          return transform.apply(this, args)
        } catch (error) {
          releaseLoading(config)
          throw error
        }
      })
    }
    return config
  })

  service.interceptors.response.use(
    response => {
      releaseLoading(response.config)
      if (response.config.responseType === 'blob') {
        return response
      }
      const res = response.data
      // 业务码校验: text response (string) 跳过, JSON 才进入此分支
      if (res && typeof res === 'object' && res.code !== undefined
          && (typeof res.code !== 'number' || res.code < 200 || res.code >= 300)) {
        const failure = new Error(res.message || '请求失败')
        failure.config = response.config
        failure.response = response
        if (!response.config.suppressToast) {
          msgError({ message: failure.message, grouping: true })
          failure._arkFeedbackHandled = true
        }
        return Promise.reject(failure)
      }
      return res
    },
    error => {
      releaseLoading(error.config)
      // Changing filters or leaving a page can intentionally cancel a request.
      if (axios.isCancel(error)) {
        error._arkFeedbackHandled = true
        return Promise.reject(error)
      }
      // 调用方主动 suppress 404 (例如"暂无日报"页)
      if (error.response?.status === 404 && error.config?.suppressNotFound) {
        return Promise.reject(error)
      }
      const detail = error.response?.data?.detail
      const shouldRedirectOnUnauthorized = error.config?.redirectOnUnauthorized
        ?? redirectOnUnauthorized
      if (shouldRedirectOnUnauthorized && (error.response?.status === 401
          || (error.response?.status === 403 && detail === 'Not authenticated'))) {
        // An older request cannot invalidate a later login or refreshed token.
        // Unbound errors have no authority to clear the current credentials.
        if (!ownsCurrentAuthentication(error.config)) return Promise.reject(error)
        clearAuthState()
        const returnTo = window.location.pathname + window.location.search + window.location.hash
        window.location.href = (isFxSettlementPath(window.location.pathname) || isDocumentScanPath(window.location.pathname)
          || isFactoryInboundScanPath(window.location.pathname) || window.location.pathname.startsWith('/client-desk')
          || /^\/invoice\/perf-goals\/reports\/\d+\/board\/?$/.test(window.location.pathname))
          ? '/login?redirect=' + encodeURIComponent(returnTo)
          : '/login'
        return Promise.reject(error)
      }
      // 调用方自行处理错误 UI（如对外公开页，不能弹中文 toast）
      if (error.config?.suppressToast) {
        return Promise.reject(error)
      }
      let msg = detail || error.response?.data?.message
        || error.message || '网络错误'
      if (typeof msg === 'object' && msg !== null) {
        msg = msg.message || JSON.stringify(msg)
      }
      msgError({ message: msg, grouping: true })
      error._arkFeedbackHandled = true
      return Promise.reject(error)
    }
  )

  return service
}

// 默认 client: /api/v1 (向后兼容,旧代码 `import service from '@/api/request'` 不需改)
const v1Client = createApiClient({ baseURL: '/api/v1' })
export default v1Client

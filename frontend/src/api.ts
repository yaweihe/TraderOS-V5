import axios from 'axios'
import type { InternalAxiosRequestConfig } from 'axios'

export const api = axios.create({ baseURL: '/api/v1' })
type RetryableRequest = InternalAxiosRequestConfig & { _retry?: boolean }
let refreshRequest: Promise<string> | undefined

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('accessToken')
  if (token) config.headers.Authorization = `Bearer ${token}`
  // 浏览器先生成链路标识，便于从开发者工具直接关联后端与量化服务日志。
  if (!config.headers['X-Request-ID']) config.headers['X-Request-ID'] = crypto.randomUUID()
  if (!config.headers['X-Task-ID']) config.headers['X-Task-ID'] = `task-${crypto.randomUUID()}`
  return config
})

api.interceptors.response.use((response) => response, async (error) => {
  const request = error.config as RetryableRequest | undefined
  const isAuthRequest = typeof request?.url === 'string' && request.url.startsWith('/auth/')
  if (error.response?.status === 401 && request && !request._retry && !isAuthRequest) {
    request._retry = true
    try {
      // 多个并发请求同时遇到 401 时只轮换一次刷新令牌，避免其余请求重放旧令牌。
      refreshRequest ??= axios.post('/api/v1/auth/refresh').then((response) => {
        const accessToken = response.data.data.accessToken as string
        localStorage.setItem('accessToken', accessToken)
        localStorage.setItem('roles', JSON.stringify(response.data.data.roles || []))
        return accessToken
      }).finally(() => { refreshRequest = undefined })
      const accessToken = await refreshRequest
      request.headers.Authorization = `Bearer ${accessToken}`
      return api(request)
    } catch {
      localStorage.removeItem('accessToken')
      localStorage.removeItem('roles')
      if (location.pathname !== '/login') location.assign('/login')
    }
  } else if (error.response?.status === 401 && !isAuthRequest) {
    localStorage.removeItem('accessToken')
    localStorage.removeItem('roles')
    if (location.pathname !== '/login') location.assign('/login')
  }
  return Promise.reject(error)
})

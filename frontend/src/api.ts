import axios from 'axios'

export const api = axios.create({ baseURL: '/api/v1' })

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('accessToken')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use((response) => response, (error) => {
  if (error.response?.status === 401) {
    // 短期访问令牌失效后立即清理本地状态，避免页面停留在“假登录”状态。
    localStorage.removeItem('accessToken')
    if (location.pathname !== '/login') location.assign('/login')
  }
  return Promise.reject(error)
})

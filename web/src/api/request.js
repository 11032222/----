import axios from 'axios'
import { ElMessage } from 'element-plus'

export const API_BASE_URL = import.meta.env.VITE_API_BASE || 'http://127.0.0.1:8000/api/v1'

const request = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
})

function clearAuthAndRedirect() {
  localStorage.removeItem('jobflow_token')
  localStorage.removeItem('jobflow_user')
  if (!location.hash.includes('/login')) {
    location.hash = '#/login'
  }
}

request.interceptors.request.use((config) => {
  const token = localStorage.getItem('jobflow_token')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

request.interceptors.response.use(
  (res) => res.data,
  (err) => {
    const status = err.response?.status
    const detail = err.response?.data?.detail
    const msg =
      typeof detail === 'string'
        ? detail
        : detail?.[0]?.msg || err.message || '请求失败'
    if (status === 401) {
      clearAuthAndRedirect()
    } else if (status === 400 || status === 403 || status === 404 || status === 500) {
      ElMessage.error(msg)
    }
    return Promise.reject(err)
  },
)

export async function streamJsonLines(path, { params = {}, signal, onEvent } = {}) {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value))
    }
  })
  const query = search.toString()
  const token = localStorage.getItem('jobflow_token')
  const response = await fetch(`${API_BASE_URL.replace(/\/$/, '')}${path}${query ? `?${query}` : ''}`, {
    method: 'GET',
    headers: {
      Accept: 'application/x-ndjson',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    cache: 'no-store',
    signal,
  })

  if (!response.ok) {
    let detail = ''
    try {
      const payload = await response.json()
      detail = typeof payload.detail === 'string' ? payload.detail : payload.detail?.[0]?.msg || ''
    } catch {
      detail = ''
    }
    if (response.status === 401) {
      clearAuthAndRedirect()
    }
    throw new Error(detail || `请求失败（HTTP ${response.status}）`)
  }
  if (!response.body) {
    throw new Error('当前运行环境不支持流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  const consumeLine = async (line) => {
    const trimmed = line.trim()
    if (!trimmed) return
    let event
    try {
      event = JSON.parse(trimmed)
    } catch {
      throw new Error('推荐服务返回了无法解析的流式数据')
    }
    await onEvent?.(event)
  }

  while (true) {
    const { done, value } = await reader.read()
    buffer += decoder.decode(value, { stream: !done })
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''
    for (const line of lines) {
      await consumeLine(line)
    }
    if (done) break
  }
  await consumeLine(buffer)
}

export default request

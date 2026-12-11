import axios from 'axios'

// Token key shared by the authentication system.
export const TOKEN_STORAGE_KEY = 'smartpay_access_token'

// Require an explicitly configured HTTPS API URL in production.
const configuredApiUrl = import.meta.env.VITE_API_BASE_URL?.trim()

if (import.meta.env.PROD && !configuredApiUrl) {
  throw new Error('VITE_API_BASE_URL must be configured in production.')
}

const API_BASE_URL = configuredApiUrl || 'http://127.0.0.1:8000'

let parsedApiUrl

try {
  parsedApiUrl = new URL(API_BASE_URL)
} catch {
  throw new Error('VITE_API_BASE_URL must be a valid absolute URL.')
}

if (!['http:', 'https:'].includes(parsedApiUrl.protocol)) {
  throw new Error('VITE_API_BASE_URL must use HTTP or HTTPS.')
}

if (import.meta.env.PROD && parsedApiUrl.protocol !== 'https:') {
  throw new Error('Production API URLs must use HTTPS.')
}

const normalizedApiUrl = API_BASE_URL.replace(/\/+$/, '')

// Create one reusable Axios instance.
const api = axios.create({
  baseURL: `${normalizedApiUrl}/api/v1`,
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json',
    Accept: 'application/json',
  },
})

// Attach the JWT token automatically when available.
api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem(TOKEN_STORAGE_KEY)

    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }

    return config
  },
  (error) => Promise.reject(error),
)

// Centralized response error handling.
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response) {
      // Never log response bodies because they may contain sensitive data.
      console.error('API request failed with status:', error.response.status)

      if (
        error.response.status === 401 &&
        !['/auth/login', '/auth/register'].some((path) =>
          error.config?.url?.includes(path),
        ) &&
        typeof window !== 'undefined'
      ) {
        window.dispatchEvent(new Event('smartpay:unauthorized'))
      }
    } else if (error.request) {
      console.error('API is not reachable.')
    } else {
      console.error('API request could not be configured.')
    }

    return Promise.reject(error)
  },
)

export default api

export function getApiErrorMessage(
  error,
  fallback = 'Something went wrong. Please try again.',
) {
  const status = error.response?.status

  if (!error.response) {
    return 'Unable to reach SmartPay. Check your internet connection and try again.'
  }

  if (status >= 500) {
    return 'SmartPay is temporarily unavailable. Please try again later.'
  }

  if (status === 401) {
    return 'Your session has expired. Please log in again.'
  }

  const detail = error.response?.data?.detail

  if (
    typeof detail === 'string' &&
    detail.trim() &&
    detail.length <= 200
  ) {
    return detail
  }

  return fallback
}

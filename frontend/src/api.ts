import { t } from './language'
import axios from 'axios'
import type { EditEvent } from './types'

export const readTimeout = 15_000

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1', withCredentials: true,
})
let token: string | null = null
export type User = { _id: string; name: string; email: string; role: 'admin' | 'supervisor' | 'manager' | 'farmer'; language?: string;
  staff_code?:string;job_title?:string;work_phone?:string;base_district?:string;start_date?:string|null;
  profile_version?:number;profile_history?:EditEvent[] }
type Session = { user: User; access_token: string }
let renewing: Promise<User> | null = null
export function refreshSession() {
  renewing ??= api.post<Session>('/auth/refresh', undefined, {timeout: readTimeout}).then(({ data }) => {
    token = data.access_token
    return data.user
  }).finally(() => { renewing = null })
  return renewing
}
api.interceptors.request.use(config => {
  if (token) config.headers.Authorization = 'Bearer ' + token
  return config
})
api.interceptors.response.use(response => response, async error => {
  const config = error.config as typeof error.config & { retried?: boolean }
  if (error.response?.status !== 401 || !config || config.retried || config.url?.includes('/auth/')) throw error
  config.retried = true
  try { await refreshSession() } catch {
    token = null
    window.dispatchEvent(new Event('plantation:expired'))
    throw error
  }
  return api.request(config)
})
export async function login(identifier: string, password: string) {
  const username = identifier.trim().toLowerCase()
  const email = ['admin','supervisor','manager'].includes(username) ? `${username}@plantation.local` : identifier
  const { data } = await api.post<Session>('/auth/login', { email, password }, {timeout: readTimeout})
  token = data.access_token
  return data.user
}
export async function logout() {
  await api.post('/auth/logout')
  token = null
}
function describeError(error: unknown) {
  if (axios.isAxiosError(error)) {
    if (error.code==='ECONNABORTED') return 'The backend did not respond. Check that it is running, then try again.'
    const detail: unknown = error.response?.data?.detail
    return typeof detail === 'string' ? detail : Array.isArray(detail)
      ? detail.map(item => t(String(item.msg).replace(/^Value error, /,''))).join(' ') : 'The application server could not be reached.'
  }
  return error instanceof Error ? error.message : 'The action could not be completed.'
}
export function errorMessage(error: unknown) { return t(describeError(error)) }

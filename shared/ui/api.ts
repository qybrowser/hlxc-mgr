import { shallowRef } from 'vue'

export interface Device {
  id: number
  name: string
  enabled: boolean
  seen: number
  capabilities: Record<string, string>
  issues: Record<string, string>
}
export interface Account {
  platform_name?: string
  id: number
  name: string
  platform: string
  device_id: number
  external_id: string
}
export interface Param {
  type: string
  label: string
  default: string | number | boolean | string[]
  custom: boolean
  required: boolean
  choices: string[]
  min: number
  max: number
  source: string
}
export interface Entry {
  id: number
  category: string
  code: string
  name: string
  value: string
  kernel: string
  enabled: boolean
}
export interface Env {
  id: number
  account_id: number | null
  device_id: number
  platform: string
  kernel: string
  version: string
  proxy: string
  connected: boolean
  login: string
  preparing: boolean
  desired: string
  message: string
}
export interface Module {
  requires_login: boolean
  long_running: boolean
  id: string
  name: string
  description: string
  version: string
  revision: string
  platforms: string[]
  output: string
  params: Record<string, Param>
  table: string
  // Set by the admin in 模板管理: disabled templates are hidden and take no new tasks.
  enabled: boolean
  position: number | null
}
export interface Preset {
  name: string
  workflow: string
  revision: string
  params: Record<string, any>
}
export interface Task extends Preset {
  id: number
  accounts: number[]
  version: string
  due: number | null
  interval: number
  mode: string
  enabled: boolean
}
export interface Run {
  latest_failure?: boolean
  task_id: number
  id: number
  account: Account
  name: string
  version: string
  revision: string
  workflow: string
  device_id: number
  created: number
  message: string
  status: string
  batch: string
  // Live state reported by a running worker; `online` is false while the account needs a person.
  progress?: { online: boolean | null; message: string; at: number } | null
}
export interface Row {
  id: number
  data: Record<string, any>
  created: number
  run_id: number
  account_id: number
}
export interface RecordPage {
  items: Row[]
  page: number
  page_size: number
  total: number
  pages: number
  meta: Record<string, any>
}
export type RecordFilters = Record<string, string | number>
export function recordPage(
  workflow: string,
  page: number,
  size: number,
  filters: RecordFilters = {}
): Promise<RecordPage> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value !== '') params.set(key, String(value))
  }
  params.set('page', String(page))
  params.set('page_size', String(size))
  return api('records/' + workflow + '?' + params)
}
export interface LoginUser {
  id: number
  username: string
  user_type: 'client' | 'server'
  device_id: number | null
}
export interface State {
  user: LoginUser
  dictionary: Entry[]
  browsers: Env[]
  login_platforms: string[]
  device: number
  time: number
  devices: Device[]
  accounts: Account[]
  platforms: Record<string, string>
  modules: Module[]
  issues: Record<string, string>
  tasks: Task[]
  runs: Run[]
  presets: Preset[]
}
export const session = shallowRef<{ token: string } | { admin: number }>()
export const client = location.pathname === '/client'
sessionStorage.removeItem('hlxc')
if (location.hash) history.replaceState(null, '', location.pathname)

export async function api(path: string, data?: unknown) {
  return (await apiResponse(path, data)).json()
}
export async function apiResponse(path: string, data?: unknown) {
  const key = session.value
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (key && 'token' in key) headers.Authorization = 'Bearer ' + key.token
  else if (!client)
    headers['X-HLXC-Web'] =
      key && 'admin' in key ? 'server.' + key.admin : path === 'state' ? 'restore' : 'server'
  if (data instanceof File) headers['Content-Type'] = 'application/octet-stream'
  const response = await fetch('/api/' + path, {
    headers,
    credentials: client ? 'omit' : 'same-origin',
    method: data === undefined ? 'GET' : 'POST',
    body: data instanceof File ? data : JSON.stringify(data),
  })
  if (!response.ok) {
    const result = await response.json()
    if (response.status === 401 && key && session.value === key && path !== 'auth/logout')
      window.dispatchEvent(new Event('session-expired'))
    const message = result.detail
    throw Object.assign(new Error(Array.isArray(message) ? message[0].msg : message || '操作失败'), {
      status: response.status,
    })
  }
  return response
}

export function date(value: number | null) {
  return value
    ? new Date(value * 1000).toLocaleString('zh-CN', {
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
    : '—'
}

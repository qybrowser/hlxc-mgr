import { onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { api, client, session, type State } from './api'

export interface Bridge {
  activate: (token: string) => Promise<boolean>
  restore: () => Promise<{ token?: string; retry?: boolean; expired?: boolean }>
  forget: (token: string) => Promise<boolean>
}

async function desktop(native?: () => Bridge | undefined) {
  if (!client || native?.()?.restore || !new URLSearchParams(location.search).has('desktop'))
    return native?.()
  // WebView2 may inject its bridge after Vue mounts.
  await new Promise<void>((resolve) => {
    const done = () => {
      clearTimeout(timeout)
      window.removeEventListener('pywebviewready', done)
      resolve()
    }
    const timeout = window.setTimeout(done, 5000)
    window.addEventListener('pywebviewready', done)
  })
  if (!native?.()?.restore) throw new Error('桌面连接尚未就绪，请重新打开客户端')
  return native()
}

export function useSession(native: (() => Bridge | undefined) | undefined, reset: () => void) {
  const s = shallowRef<State>()
  const error = ref(''),
    busy = ref(false),
    loading = ref(false),
    restoring = ref(true),
    retry = ref(false)
  let signingOut = false

  async function refresh(silent = false) {
    if (loading.value || !session.value || signingOut) return
    loading.value = true
    const key = session.value
    try {
      const state: State = await api('state')
      if (key !== session.value) return
      s.value = state
      error.value = ''
    } catch (e: any) {
      if (key === session.value && (!silent || s.value)) error.value = e.message
    } finally {
      loading.value = false
    }
  }

  async function restore() {
    if (busy.value) return
    restoring.value = true
    retry.value = false
    error.value = ''
    try {
      if (client) {
        const result = await (await desktop(native))?.restore()
        if (result?.retry) throw new Error('暂时无法校验登录，请检查服务连接后重试')
        if (result?.expired) error.value = '登录已失效，请重新登录'
        if (!result?.token) return
        session.value = { token: result.token }
      }
      const state: State = await api('state')
      if (!client) session.value = { admin: state.user.id }
      s.value = state
    } catch (e: any) {
      if (e.status !== 401) {
        retry.value = true
        error.value = e.message
      }
    } finally {
      restoring.value = false
    }
  }

  async function signIn(username: string, password: string) {
    if (busy.value || restoring.value) return
    busy.value = true
    error.value = ''
    retry.value = false
    try {
      const bridge = await desktop(native)
      if (client && session.value && 'token' in session.value) await bridge?.forget(session.value.token)
      session.value = undefined
      const role = client ? 'client' : 'server'
      const result = await api('auth/' + role + '/login', { username, password })
      session.value = client ? { token: result.token } : { admin: result.user.id }
      if (bridge && !(await bridge.activate(result.token))) {
        await logout()
        throw new Error('设备端暂时无法启动，请稍后重试')
      }
      await refresh()
      if (!s.value && session.value) retry.value = true
    } catch (e: any) {
      error.value = e.message
    } finally {
      busy.value = false
    }
  }

  async function logout(expired = false) {
    const previous = session.value
    if (!previous || signingOut) return
    signingOut = busy.value = true
    let message = expired ? '登录已失效，请重新登录' : ''
    try {
      if ('token' in previous) await native?.()?.forget(previous.token)
      if (!expired) await api('auth/logout', {})
    } catch (e: any) {
      if (e.status !== 401) {
        if (!client) {
          error.value = '退出未完成，请检查服务连接并重试'
          return
        }
        message = '退出未完全确认，请检查服务连接后重新登录'
      }
    } finally {
      signingOut = busy.value = false
    }
    session.value = undefined
    s.value = undefined
    reset()
    retry.value = false
    error.value = message
  }

  const expired = () => void logout(true)
  window.addEventListener('session-expired', expired)
  onMounted(restore)
  onUnmounted(() => window.removeEventListener('session-expired', expired))
  return { s, error, busy, loading, restoring, retry, restore, refresh, signIn, logout }
}

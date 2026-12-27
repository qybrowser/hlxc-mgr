<script setup lang="ts">
// Desktop client shell (pywebview). Owns its navigation, home page and device settings; business pages
// come from shared/ui. Templates are listed in the order, and only when enabled, as set on the server.
import { computed, ref, onUnmounted, watch } from 'vue'
import {
  Monitor,
  Users,
  LogOut,
  LoaderCircle,
  RefreshCw,
  Plus,
  X,
  ChevronRight,
  ArrowRight,
  CircleCheck,
  Clock,
  KeyRound,
  LayoutDashboard,
  Settings,
  FileArchive,
  FolderOpen,
} from 'lucide-vue-next'
import BrowserPanel from '../../shared/ui/BrowserPanel.vue'
import LoginForm from '../../shared/ui/LoginForm.vue'
import RunHistory from '../../shared/ui/RunHistory.vue'
import TasksPage from '../../shared/ui/TasksPage.vue'
import IndustryFilter from '../../shared/ui/IndustryFilter.vue'
import { useIndustries } from '../../shared/ui/industries'
import TemplatesPage from '../../shared/ui/TemplatesPage.vue'
import RecordsPage from '../../shared/ui/RecordsPage.vue'
import Insights from '../../shared/ui/insights/Insights.vue'
import type { Source } from '../../shared/ui/insights/types'
import TaskForm from '../../shared/ui/TaskForm.vue'
import { businessPages } from '../../shared/ui/navigation'
import { useSession } from '../../shared/ui/session'
import { api, type Preset, type Module, type Device } from '../../shared/ui/api'

const native = () => (window as any).pywebview?.api
const nav = [
  { id: 'home', label: '工作台', icon: LayoutDashboard },
  ...businessPages,
  { id: 'settings', label: '系统设置', icon: Settings },
]
const locationOrigin = location.origin
const page = ref('home'),
  dialog = ref(''),
  toast = ref(''),
  newPassword = ref(''),
  currentPassword = ref('')
const initial = ref<Preset>()
const insightsView = ref<InstanceType<typeof Insights>>()
const initialSource = ref<Source>()
function inspectRecords(value: Source) {
  initialSource.value = value
  page.value = 'insights'
}
watch(page, (next) => {
  if (next !== 'insights') initialSource.value = undefined
})
const recordsView = ref<InstanceType<typeof RecordsPage>>()
const { s, error, busy, loading, restoring, retry, restore, refresh, signIn, logout } = useSession(
  native,
  () => {
    page.value = 'home'
    dialog.value = currentPassword.value = newPassword.value = toast.value = ''
    initial.value = undefined
  }
)
const { selected: industry, industries, current, visible, usable } = useIndustries(s, page)
const taskChoices = ref<Module[]>()
const heading = computed(() => nav.find((x) => x.id === page.value)?.label)
const devices = computed(() => s.value?.devices || [])
const device = computed(() => devices.value[0])
const online = (d: Device) => d.enabled && s.value!.time - d.seen < 30
const accountName = (id: number) => s.value?.accounts.find((a) => a.id === id)?.name || '—'
const recent = computed(() => s.value?.runs || [])
const stats = computed(() => [
  { icon: Monitor, label: '在线设备', value: devices.value.filter(online).length, link: 'settings' },
  { icon: Users, label: '平台账号', value: s.value?.accounts.length, link: 'accounts' },
  {
    icon: Clock,
    label: '待领取 / 执行中',
    value: recent.value.filter((r) => ['queued', 'running', 'stopping'].includes(r.status)).length,
    link: 'runs',
  },
  {
    icon: CircleCheck,
    label: '已完成',
    value: recent.value.filter((r) => r.status === 'completed').length,
    link: 'runs',
  },
])
let timer: number, noticeTimer: number
function notify(message: string) {
  toast.value = message
  clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => (toast.value = ''), 3200)
}
function open(id: string, preset?: Preset) {
  taskChoices.value = page.value === 'apps' && id === '新建任务' && industry.value ? usable.value : undefined
  initial.value = preset
  currentPassword.value = newPassword.value = ''
  dialog.value = id
}
function start(m: Module) {
  open('新建任务', { workflow: m.id, name: m.name, params: {}, revision: m.revision })
}
async function done(message: string) {
  dialog.value = ''
  page.value = 'tasks'
  notify(message)
  await refresh()
}
async function change(path: string, payload: unknown = {}) {
  if (busy.value) return
  busy.value = true
  try {
    await api(path, payload)
    notify('操作成功')
    await refresh()
  } catch (e: any) {
    notify(e.message)
  } finally {
    busy.value = false
  }
}
async function savePassword() {
  try {
    await api('auth/password', { current: currentPassword.value, password: newPassword.value })
    await logout(true)
    error.value = '密码已更新，请重新登录'
  } catch (e: any) {
    notify(e.message)
  }
}
// Local actions of the desktop window: open the data folder, export logs.
const nativeBusy = ref('')
async function call(method: string) {
  const bridge = native()
  if (!bridge?.[method]) return notify('请重启桌面客户端')
  nativeBusy.value = method
  try {
    const r = await bridge[method]()
    if (r?.error) notify(r.error)
    else if (r?.filename) notify(`已导出 ${r.filename}`)
  } finally {
    nativeBusy.value = ''
  }
}
const preparing = computed(
  () =>
    s.value?.browsers.filter(
      (b) => b.preparing && devices.value.some((d) => d.id === b.device_id && online(d))
    ) || []
)
function scheduleRefresh() {
  clearTimeout(timer)
  timer = window.setTimeout(
    async () => {
      if (s.value) await refresh(true)
      scheduleRefresh()
    },
    preparing.value.length ? 1500 : 6000
  )
}
watch(() => preparing.value.length, scheduleRefresh, { immediate: true })
onUnmounted(() => {
  clearTimeout(timer)
  clearTimeout(noticeTimer)
})
function refreshPage() {
  void refresh()
  recordsView.value?.reload()
  insightsView.value?.reload()
}
</script>
<template>
  <div v-if="restoring" class="login" role="status">正在恢复登录…</div>
  <LoginForm
    v-else-if="!s"
    :busy="busy || loading"
    :error="error"
    :retry="retry"
    @retry="restore"
    @login="signIn"
  />
  <div v-else class="layout">
    <aside>
      <div class="brand"><img class="mark" src="../../shared/ui/brand.svg" alt="" />智能运营工作台</div>
      <small>工作空间</small>
      <nav>
        <button v-for="item in nav" :class="{ active: page === item.id }" @click="page = item.id">
          <component :is="item.icon" />{{ item.label }}
        </button>
      </nav>
      <div class="profile">
        <span class="avatar">端</span>
        <b>{{ s.user.username }}</b>
        <button class="plain" title="退出" @click="logout()"><LogOut /></button>
      </div>
    </aside>
    <main>
      <header>
        <span>设备端</span><ChevronRight />{{ heading }}
        <button class="plain" title="刷新" @click="refreshPage">
          <RefreshCw :class="{ spin: loading }" />
        </button>
      </header>
      <article>
        <div v-for="b in preparing" :key="b.id" class="runtime-notice" role="status" aria-live="polite">
          <LoaderCircle class="spin" :size="21" />
          <div>
            <strong
              >{{ b.account_id ? accountName(b.account_id) : s.platforms[b.platform] }} ·
              {{ b.kernel === 'firefox' ? 'Firefox' : 'Chromium' }}</strong
            >
            <span>{{ b.message }}，请稍候</span>
          </div>
          <button v-if="page !== 'accounts'" class="link" @click="page = 'accounts'">查看账号</button>
        </div>
        <div
          class="warning login-note"
          v-if="page !== 'accounts' && s.browsers.some((b) => b.login === 'waiting' || b.login === 'mismatch')"
        >
          请在启元浏览器中手动登录对应账号。<button class="link" @click="page = 'accounts'">
            查看账号状态
          </button>
        </div>
        <div v-if="error" class="warning">{{ error }}</div>
        <div class="title">
          <div>
            <h1>{{ page === 'home' ? '运营概览' : heading }}</h1>
            <p v-if="page === 'home'">本机与账号实时状态 · 运行统计取最近 200 条记录</p>
            <p v-if="page === 'apps'">选择行业和模板，为一个或多个账号创建任务。</p>
          </div>
          <div v-if="['home', 'tasks', 'apps'].includes(page)" class="split">
            <button :disabled="!usable.length" @click="open('新建任务')"><Plus />新建任务</button>
          </div>
        </div>
        <div v-if="Object.keys(s.issues).length" class="warning">
          <div v-for="(msg, key) in s.issues">{{ key }} · {{ msg }}</div>
        </div>
        <div v-if="page === 'home'" class="stats">
          <button v-for="x in stats" @click="page = x.link">
            <component :is="x.icon" /><span>{{ x.label }}</span
            ><strong>{{ x.value }}</strong>
          </button>
        </div>
        <section v-if="page === 'home' && !s.accounts.length" class="guide">
          <div>
            <h3>绑定第一个平台账号</h3>
            <p>在账号管理中添加平台账号，随后就能创建任务。</p>
          </div>
          <button @click="page = 'accounts'">账号管理<ArrowRight /></button>
        </section>
        <section v-if="page === 'settings'">
          <h3>本机设备</h3>
          <dl class="device">
            <dt>设备</dt>
            <dd>
              {{ device?.name }}
              <em :class="device?.enabled ? 'completed' : 'queued'">{{ device?.enabled ? '已启用' : '已停用' }}</em>
            </dd>
            <dt>数据目录</dt>
            <dd>
              <span>%APPDATA%\hlxc_mgr</span>
              <button class="outline" :disabled="!!nativeBusy" @click="call('open_data_dir')">
                <FolderOpen />打开目录
              </button>
            </dd>
            <dt>执行日志</dt>
            <dd>
              <span>logs\client.log 等最近 7 天日志</span>
              <button class="outline" :disabled="!!nativeBusy" @click="call('export_logs')">
                <FileArchive />{{ nativeBusy === 'export_logs' ? '正在导出…' : '导出 ZIP' }}
              </button>
            </dd>
          </dl>
          <p class="hint">
            遇到问题时导出日志 ZIP 发给技术支持。日志可能含有店铺名、商品和订单信息，请只发给可信的人。
          </p>
        </section>
        <section v-if="page === 'settings'" class="info">
          <h3>运行设置</h3>
          <p>服务地址　{{ locationOrigin }}</p>
          <p>执行策略　本机串行领取任务，常驻任务（如智能客服）单独运行</p>
          <p>登录用户　{{ s.user.username }} · {{ device?.name || '—' }}</p>
          <button class="outline" @click="open('修改密码')"><KeyRound />修改密码</button>
        </section>
        <BrowserPanel
          v-if="page === 'accounts'"
          :key="page"
          :state="s"
          @reload="refresh()"
          @notice="notify"
        />
        <TasksPage
          @edit="open('编辑任务', $event)"
          v-if="page === 'tasks'"
          :s="s"
          :change="change"
          :notify="notify"
        />
        <RunHistory
          :key="page"
          v-if="page === 'home' || page === 'runs'"
          :s="s"
          :page="page"
          :change="change"
          @all="page = 'runs'"
        />
        <IndustryFilter
          v-if="(page === 'apps' || page === 'data') && industries.length"
          v-model="industry"
          :items="industries"
        />
        <section
          class="empty"
          v-if="(page === 'apps' && current && !usable.length) || (page === 'data' && current && !visible.length)"
        >
          {{ current?.name }} 暂未关联流程模板
          <button class="link" @click="industry = ''">查看全部行业</button>
        </section>
        <TemplatesPage
          :key="page + industry"
          v-if="page === 'home' || (page === 'apps' && (!current || usable.length))"
          :s="{ ...s, modules: usable }"
          :industries="industries"
          :page="page"
          @start="start"
          @preset="open('新建任务', $event)"
        />
        <RecordsPage
          v-if="page === 'data' && visible.length"
          ref="recordsView"
          :s="{ ...s, modules: visible }"
          @inspect="inspectRecords"
        />
        <Insights v-if="page === 'insights'" ref="insightsView" :s="s" :initial="initialSource" />
      </article>
    </main>
    <div v-if="dialog" class="shade">
      <div class="dialog" role="dialog">
        <div class="row">
          <h2>{{ dialog }}</h2>
          <button class="plain" @click="dialog = ''"><X /></button>
        </div>
        <TaskForm
          v-if="dialog === '新建任务' || dialog === '编辑任务'"
          :editing="dialog === '编辑任务'"
          :state="s"
          :initial="initial"
          :choices="taskChoices"
          @done="done"
        />
        <form v-else @submit.prevent="savePassword">
          <label
            >当前密码<input
              required
              type="password"
              v-model="currentPassword"
              autocomplete="current-password"
          /></label>
          <label
            >新密码<input
              required
              type="password"
              autocomplete="new-password"
              minlength="10"
              maxlength="128"
              v-model="newPassword"
              placeholder="至少 10 个字符"
          /></label>
          <footer><button :disabled="busy">保存</button></footer>
        </form>
      </div>
    </div>
    <div v-if="toast" class="toast">{{ toast }}</div>
  </div>
</template>
<style scoped>
.device {
  display: grid;
  grid-template-columns: 96px minmax(0, 1fr);
  margin: 0 21px;
  border-top: 1px solid var(--line);
}
dt,
dd {
  margin: 0;
  padding: 14px 0;
  border-bottom: 1px solid var(--line);
  display: flex;
  align-items: center;
  min-height: 62px;
}
dt {
  color: var(--muted);
  font-size: 13px;
}
dd {
  gap: 12px;
  justify-content: space-between;
}
dd span {
  overflow-wrap: anywhere;
}
dd button {
  padding: 7px 13px;
  flex: none;
}
.hint {
  padding: 14px 21px 0;
}
</style>

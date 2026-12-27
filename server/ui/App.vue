<script setup lang="ts">
// Admin console shell. Owns its navigation, home page and settings; business pages come from shared/ui.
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
  Boxes,
  ListOrdered,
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
import AddDevice from './AddDevice.vue'
import UserPanel from './UserPanel.vue'
import DictionaryPanel from './DictionaryPanel.vue'
import DevicePanel from './DevicePanel.vue'
import ModulePanel from './ModulePanel.vue'
import LlmPanel from './LlmPanel.vue'

const nav = [
  { id: 'home', label: '首页', icon: LayoutDashboard },
  { id: 'devices', label: '设备管理', icon: Monitor },
  { id: 'users', label: '用户管理', icon: KeyRound },
  ...businessPages,
  { id: 'modules', label: '模板管理', icon: ListOrdered },
  { id: 'dictionary', label: '数据字典', icon: Boxes },
  { id: 'settings', label: '系统管理', icon: Settings },
]
const locationOrigin = location.origin
const page = ref('home'),
  dialog = ref(''),
  toast = ref(''),
  newPassword = ref(''),
  currentPassword = ref('')
const importFile = ref<HTMLInputElement>()
async function loadPreset(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    if (file.size > 262144) throw new Error('参数文件不能超过 256 KB')
    const preset = JSON.parse(await file.text())
    if (!preset || typeof preset !== 'object' || Array.isArray(preset))
      throw new Error('请选择预设 JSON 文件')
    await change('presets', preset)
  } catch (e: any) {
    notify(e.message)
  }
}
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
  undefined,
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
const online = (d: Device) => d.enabled && s.value!.time - d.seen < 30
const accountName = (id: number) => s.value?.accounts.find((a) => a.id === id)?.name || '—'
const recent = computed(() => s.value?.runs || [])
const stats = computed(() => [
  { icon: Monitor, label: '在线设备', value: devices.value.filter(online).length, link: 'devices' },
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
  page.value = message === '已保存参数预设' ? 'apps' : 'tasks'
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
      <small>管理后台</small>
      <nav>
        <button v-for="item in nav" :class="{ active: page === item.id }" @click="page = item.id">
          <component :is="item.icon" />{{ item.label }}
        </button>
      </nav>
      <div class="profile">
        <span class="avatar">管</span>
        <b>{{ s.user.username }}</b>
        <button class="plain" title="退出" @click="logout()"><LogOut /></button>
      </div>
    </aside>
    <main>
      <header>
        <span>管理后台</span><ChevronRight />{{ heading }}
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
        <div v-if="error" class="warning">{{ error }}</div>
        <div class="title">
          <div>
            <h1>{{ page === 'home' ? '运营概览' : heading }}</h1>
            <p v-if="page === 'home'">设备与账号实时状态 · 运行统计取最近 200 条记录</p>
            <p v-if="page === 'apps'">选择行业和模板，为一个或多个账号创建任务。</p>
            <p v-if="page === 'modules'">调整流程模板的展示顺序和启用状态，客户端按此展示。</p>
          </div>
          <AddDevice v-if="page === 'devices'" @done="refresh()" />
          <div v-if="['home', 'tasks', 'apps'].includes(page)" class="split">
            <template v-if="page === 'apps'">
              <input hidden type="file" accept=".json" ref="importFile" @change="loadPreset" />
              <button class="outline" @click="importFile?.click()">导入预设</button>
            </template>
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
            <h3>{{ devices.length ? '绑定第一个平台账号' : '连接第一台设备' }}</h3>
            <p>
              {{
                devices.length
                  ? '为账号分配执行设备，随后就能创建任务。'
                  : '添加设备并设置客户端用户名和密码，然后在该设备上登录。'
              }}
            </p>
          </div>
          <button @click="page = devices.length ? 'accounts' : 'devices'">
            {{ devices.length ? '账号管理' : '设备管理' }}<ArrowRight />
          </button>
        </section>
        <DevicePanel v-if="page === 'devices' || page === 'settings'" :s="s" :change="change" />
        <UserPanel v-if="page === 'users'" :state="s" />
        <ModulePanel v-if="page === 'modules'" :state="s" @reload="refresh()" @notice="notify" />
        <DictionaryPanel v-if="page === 'dictionary'" :state="s" @reload="refresh()" @notice="notify" />
        <section v-if="page === 'settings'" class="info">
          <h3>运行设置</h3>
          <p>服务地址　{{ locationOrigin }}</p>
          <p>加载策略　启动时扫描，替换模块后重启生效</p>
          <p>执行策略　每台设备串行领取，多个设备并行执行</p>
          <p>版本策略　任务绑定版本和源码摘要，升级需在任务管理中确认</p>
          <p>登录用户　{{ s.user.username }} · 服务端</p>
          <button class="outline" @click="open('修改密码')"><KeyRound />修改密码</button>
        </section>
        <LlmPanel v-if="page === 'settings'" @notice="notify" />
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

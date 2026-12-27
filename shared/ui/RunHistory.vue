<script setup lang="ts">
import Pagination from './Pagination.vue'
import { computed, ref, watch } from 'vue'
import { api, date, type State, type Run, type Device } from './api'
import { ChevronRight, History } from 'lucide-vue-next'
const props = defineProps<{ s: State; page: string; change: (path: string) => void }>()
defineEmits<{ all: [] }>()
const top = ref<InstanceType<typeof Pagination>>()
const result = ref<{ items: Run[]; total: number; page: number; page_size: number }>({
  items: [],
  total: 0,
  page: 1,
  page_size: 10,
})
const items = computed(() => (props.page === 'home' ? props.s.runs.slice(0, 5) : result.value.items))
const busy = ref(false)
const failure = ref('')
const controls = computed(() => ({
  total: result.value.total,
  page: result.value.page,
  size: result.value.page_size,
  busy: busy.value,
  sizes: [10, 20, 50, 100],
  label: '任务记录',
}))
let request = 0
async function load(page = result.value.page, size = result.value.page_size, background = false) {
  if (props.page !== 'runs' || (background && busy.value)) return
  const id = ++request
  if (!background) busy.value = true
  try {
    const data = await api('runs?page=' + page + '&page_size=' + size)
    if (id !== request) return
    result.value = data
    failure.value = ''
    if (!background) top.value?.reveal()
  } catch (err: any) {
    if (id === request) failure.value = err.message
  } finally {
    if (id === request) busy.value = false
  }
}
watch(
  () => props.page,
  () => load(1),
  { immediate: true }
)
watch(
  () => props.s,
  () => load(undefined, undefined, true)
)
const devices = computed(() => props.s.devices)
const online = (d: Device) => d.enabled && props.s.time - d.seen < 30
const deviceName = (id: number) => props.s.devices.find((d) => d.id === id)?.name || '—'
const moduleFor = (id: string) => props.s.modules.find((m) => m.id === id)
const labels: Record<string, string> = {
  queued: '待领取',
  running: '执行中',
  completed: '完成',
  failed: '失败',
  uncertain: '待核验',
  cancelled: '已关闭',
  stopping: '停止中',
}
// A report older than three heartbeats means the device stopped hearing from the worker.
const live = (r: Run) =>
  r.status === 'running' && r.progress && r.progress.online !== null && props.s.time - r.progress.at < 40
    ? r.progress
    : null
function stopRun(r: Run) {
  const long = moduleFor(r.workflow)?.long_running
  const note = long
    ? '设备将在约 12 秒内收到停止指令，当前步骤完成后退出。'
    : '此流程不支持中途保存，停止后约 10 秒强制结束，已提交到平台的内容不会撤回。'
  if (confirm('停止「' + accountName(r) + '」的运行记录 #' + r.id + '？' + note)) props.change('runs/' + r.id + '/stop')
}
const accountName = (r: Run) => props.s.accounts.find((a) => a.id === r.account.id)?.name ?? r.account.name
function retry(r: Run) {
  if (
    confirm('仅重试「' + accountName(r) + '」的失败记录 #' + r.id + '？将按原参数执行，可能向平台提交内容。')
  )
    props.change('runs/' + r.id + '/retry')
}
function explain(r: Run) {
  if (r.status !== 'queued') return r.message
  const d = devices.value.find((d) => d.id === r.device_id)
  if (moduleFor(r.workflow)?.revision !== r.revision) return '旧版本等待关闭，请重新绑定任务'
  if (!d || !online(d)) return '等待设备上线'
  return d.capabilities[r.workflow] === r.revision ? r.message : '设备缺少此版本，请同步文件并重启'
}
</script>
<template>
  <section>
    <div class="row">
      <h3>{{ page === 'home' ? '最近运行' : '执行明细' }}</h3>
      <button v-if="page === 'home'" class="link" @click="$emit('all')">查看全部 <ChevronRight /></button>
    </div>
    <Pagination v-if="page === 'runs'" ref="top" class="list-top" v-bind="controls" @change="load" />
    <div class="warning" v-if="failure && page === 'runs'">
      {{ failure }} <button class="link" @click="load()">重新加载</button>
    </div>
    <table>
      <thead>
        <tr>
          <th>任务 / 批次</th>
          <th>执行账号</th>
          <th>设备</th>
          <th>创建时间</th>
          <th>状态</th>
          <th>结果</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="r in items" :key="r.id">
          <td>
            {{ r.name }}<small>#{{ r.id }} · {{ r.batch.slice(0, 8) }} · v{{ r.version }}</small>
          </td>
          <td>{{ accountName(r) }}</td>
          <td>{{ deviceName(r.device_id) }}</td>
          <td>{{ date(r.created) }}</td>
          <td>
            <em :class="r.status">{{ labels[r.status] }}</em>
          </td>
          <td>
            <span v-if="live(r)" class="live" :class="{ offline: !live(r)!.online }">{{
              live(r)!.online ? '在线' : '离线'
            }}</span>
            <span class="run-message">{{ explain(r) }}</span>
            <button v-if="page !== 'home' && r.status === 'running'" class="link" @click="stopRun(r)">停止</button>
            <button
              class="link"
              v-if="page !== 'home' && r.status === 'failed' && r.latest_failure"
              @click="retry(r)"
            >
              重试
            </button>
            <button
              v-if="['queued', 'uncertain'].includes(r.status)"
              class="link"
              @click="change('runs/' + r.id + '/cancel')"
            >
              {{ r.status === 'queued' ? '取消' : '已核验，关闭' }}
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <div v-if="!items.length && !failure" class="empty">
      <History />{{ busy ? '正在加载…' : '暂无运行记录' }}
    </div>
    <Pagination
      v-if="page === 'runs' && result.total > result.page_size"
      class="list-bottom"
      v-bind="controls"
      @change="load"
    />
  </section>
</template>

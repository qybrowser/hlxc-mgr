<script setup lang="ts">
import { computed, ref, onMounted, nextTick, watch } from 'vue'
import {
  Plus,
  ChartNoAxesCombined,
  SlidersHorizontal,
  ArrowUp,
  BookmarkPlus,
  MessageSquare,
  Trash2,
  Pencil,
  X,
  LoaderCircle,
  ChevronRight,
} from 'lucide-vue-next'
import { api, date, type State } from '../api'
import {
  emptyScope,
  blankSource,
  summary,
  type Shortcut,
  type Hub,
  type Chat,
  type Source,
  type Scope,
} from './types'
import ScopePanel from './ScopePanel.vue'
import Report from './Report.vue'
import { suggestions } from './questions'
const props = defineProps<{ s: State; initial?: Source }>()
const hub = ref<Hub>({ totals: {}, history: [], shortcuts: [], configured: false })
const scope = ref(emptyScope()),
  chat = ref<Chat>(),
  panel = ref(false),
  shortcut = ref<Shortcut>()
const cards = computed(() =>
  suggestions(scope.value.sources.length === 1 ? scope.value.sources[0].workflow : undefined)
)
const busy = ref(false),
  loading = ref(false),
  ready = ref(false),
  checking = ref(false)
const error = ref(''),
  editError = ref(''),
  text = ref(''),
  excerpts = ref(false),
  ai = ref(false)
const totals = ref<Record<string, number>>({})
const names = computed(() => Object.fromEntries(props.s.modules.map((m) => [m.id, m.output])))
const count = computed(() => Object.values(totals.value).reduce((a, b) => a + b, 0))
const blocked = computed(
  () => busy.value || loading.value || !ready.value || (!chat.value && (checking.value || !count.value))
)
const stage = ref<HTMLElement>()
let generation = 0
async function preview() {
  const token = ++generation
  checking.value = true
  totals.value = {}
  try {
    const v = scope.value.sources.length ? await api('insights/scope', scope.value) : {}
    if (token === generation) totals.value = v
  } catch (e: any) {
    if (token === generation) error.value = e.message
  } finally {
    if (token === generation) checking.value = false
  }
}
function adjust(v: Scope) {
  scope.value = v
  panel.value = false
  error.value = ''
  void preview()
}
function switchTo(workflow: string) {
  const src = scope.value.sources.find((v) => v.workflow === workflow)
  if (src && scope.value.sources.length === 1) return
  adjust({ ...emptyScope(), sources: [src || blankSource(workflow)] })
}
function reset(initial?: Source) {
  chat.value = undefined
  text.value = ''
  error.value = ''
  excerpts.value = false
  const first = Object.keys(hub.value.totals).find((k) => hub.value.totals[k] > 0) || props.s.modules[0]?.id
  adjust({ ...emptyScope(), sources: initial ? [initial] : first ? [blankSource(first)] : [] })
  stage.value?.scrollIntoView({ block: 'nearest' })
}
async function updateHub() {
  const result: Hub = await api('insights').catch((e) => {
    if (e.status === 404) throw new Error('服务端尚未加载业务分析，请在空闲时重启服务端和桌面端。')
    throw e
  })
  if (!ready.value || !result.configured) ai.value = result.configured
  hub.value = result
}
async function reload() {
  if (loading.value || busy.value) return
  loading.value = true
  error.value = ''
  try {
    await updateHub()
    if (!ready.value) reset(props.initial)
    else if (chat.value) chat.value = await api('insights/history/' + chat.value.id)
    else await preview()
    ready.value = true
  } catch (e: any) {
    error.value = e.message
    chat.value = undefined
    ready.value = false
  } finally {
    loading.value = false
  }
}
onMounted(reload)
defineExpose({ reload })
watch(
  () => props.s.accounts.map((a) => a.id).join(','),
  () => {
    if (chat.value) {
      chat.value = undefined
      reset()
    }
    void reload()
  }
)
async function open(id: number) {
  error.value = ''
  loading.value = true
  try {
    const result: Chat = await api('insights/history/' + id)
    chat.value = result
    scope.value = result.scope
    text.value = ''
    await nextTick()
    const reports = stage.value?.querySelectorAll('.response')
    if (reports?.length) reports[reports.length - 1].scrollIntoView({ block: 'start' })
  } catch (e: any) {
    chat.value = undefined
    error.value = e.message
  } finally {
    loading.value = false
  }
}
async function ask(q: string, focus = 'general') {
  if (!q.trim() || blocked.value) return
  error.value = ''
  busy.value = true
  const data = chat.value ? { session: chat.value.id, version: chat.value.version } : { scope: scope.value }
  try {
    const result = await api('insights/ask', {
      ...data,
      question: q.trim(),
      focus,
      ai: ai.value,
      excerpts: ai.value && excerpts.value,
    })
    await open(result.id)
    await updateHub()
  } catch (e: any) {
    error.value = e.message
    text.value = q
  } finally {
    busy.value = false
  }
}
function edit(v: Shortcut) {
  editError.value = ''
  shortcut.value = { ...v }
}
async function save() {
  try {
    await api('insights/shortcuts', shortcut.value)
    await updateHub()
    shortcut.value = undefined
  } catch (e: any) {
    editError.value = e.message
  }
}
const removal = ref<{ kind: 'history' | 'shortcuts'; id: number }>()
async function remove() {
  if (!removal.value) return
  const { kind, id } = removal.value
  removal.value = undefined
  try {
    await api('insights/' + kind + '/' + id + '/delete', {})
    if (kind === 'history' && chat.value?.id === id) reset()
    await updateHub()
  } catch (e: any) {
    error.value = e.message
  }
}
</script>
<template>
  <div class="studio">
    <div class="rail">
      <button :disabled="busy || loading || !ready" @click="reset()"><Plus />新建分析</button>
      <div class="rail-label">
        <b>历史分析</b><small>{{ hub.history.length }}</small>
      </div>
      <small v-if="!hub.history.length">提问后自动保存到这里</small>
      <div class="history">
        <div class="entry" v-for="h of hub.history" :key="h.id" :class="{ current: chat?.id === h.id }">
          <button class="plain thread" :title="h.title" :disabled="busy || loading" @click="open(h.id)">
            <span>{{ h.title }}</span><small>{{ date(h.updated) }} · {{ h.version }} 轮</small>
          </button>
          <button
            class="plain"
            title="删除对话"
            :disabled="busy"
            @click="removal = { kind: 'history', id: h.id }"
          >
            <Trash2 />
          </button>
        </div>
      </div>
    </div>
    <div class="stage" ref="stage">
      <div v-if="!ready" role="status">
        {{ loading ? '正在准备数据…' : '暂时无法加载' }}
        <button class="link" @click="reload">重新加载</button>
      </div>
      <template v-else>
        <div class="range">
          <div>
            <small>{{
              chat
                ? '本轮范围 · 追问按相同条件重新统计'
                : '分析范围 · ' + (checking ? '统计中…' : count.toLocaleString() + ' 条记录')
            }}</small>
            <b>{{ summary(scope, names) || '请选择数据源' }}</b>
          </div>
          <button class="outline" :disabled="busy || loading" @click="chat ? reset() : (panel = true)">
            <SlidersHorizontal />{{ chat ? '新分析' : '调整范围' }}
          </button>
        </div>
        <div class="mode">
          <label v-if="hub.configured" class="inline"
            ><input type="checkbox" :disabled="busy" v-model="ai" />AI 解读</label
          >
          <label v-if="ai" class="inline"
            ><input type="checkbox" :disabled="busy" v-model="excerpts" />附带脱敏片段</label
          >
          <small v-if="ai"
            >点击分析会发送问题、近期 AI 对话摘要和汇总统计，可能产生模型费用。{{
              excerpts ? '另附最多 30 条文本片段，自动脱敏可能不完整。' : '不会附带业务原文。'
            }}</small
          >
          <small v-else>{{
            hub.configured ? '只在服务端统计，不调用模型。' : '尚未配置 AI，当前使用本地统计。'
          }}</small>
        </div>
        <template v-if="!chat">
          <div class="pills">
            <button
              v-for="m in s.modules.filter(
                (m) => hub.totals[m.id] || scope.sources.some((v) => v.workflow === m.id)
              )"
              :key="m.id"
              :disabled="busy"
              :class="{ on: scope.sources.some((v) => v.workflow === m.id) }"
              @click="switchTo(m.id)"
            >
              {{ m.output }} · {{ (totals[m.id] ?? hub.totals[m.id] ?? 0).toLocaleString() }}
            </button>
          </div>
          <small v-if="scope.sources.length > 1">分别统计各来源，不合并用户或记录。</small>
          <div v-if="!checking && !count" class="warning">
            这个范围没有可分析的记录，请选择其他来源或调整范围。
          </div>
          <h2>{{ ai ? '今天想了解什么？' : '查看数据分布' }}</h2>
          <p>
            {{
              ai
                ? '直接选一个方向。想针对自己的产品提问，可以在下方补充产品、目标客户和当前难题。'
                : '当前仅做本地统计。可以用引号指定检索词，如“自动化”、“提效”。'
            }}
          </p>
          <div v-if="ai" class="quick">
            <button v-for="c in cards" :key="c.title" :disabled="blocked" @click="ask(c.q, c.focus)">
              <component :is="c.icon" /><span
                ><b>{{ c.title }}</b
                ><small>{{ c.text }}</small></span
              ><ChevronRight />
            </button>
          </div>
          <button v-else class="stat" :disabled="blocked" @click="ask('查看各维度统计和可核对的样本')">
            <ChartNoAxesCombined />生成统计报告
          </button>
          <div v-if="hub.shortcuts.length" class="favorites">
            <div v-for="item in hub.shortcuts" :key="item.id">
              <button class="link" :disabled="blocked" :title="item.question" @click="ask(item.question)">
                <MessageSquare />{{ item.name }}
              </button>
              <button class="plain" aria-label="修改常用问题" @click="edit(item)"><Pencil /></button
              ><button
                class="plain"
                aria-label="移除常用问题"
                @click="removal = { kind: 'shortcuts', id: item.id! }"
              >
                <X />
              </button>
            </div>
          </div>
        </template>
        <Report
          v-for="turn of chat?.turns"
          :key="chat!.id + '-' + turn.number"
          :turn="turn"
          :session="chat!.id"
          :disabled="blocked"
          :can-analyze="ai"
          @ask="ask"
          @save="(q) => edit({ name: '', question: q })"
        />
        <p v-if="chat">
          {{ ai ? '继续使用 AI，追问会重新统计。' : '当前仅查询统计。'
          }}<button class="link" @click="stage?.scrollIntoView()">查看分析设置</button>
        </p>
        <form class="compose" @submit.prevent="ask(text)">
          <textarea
            :disabled="busy"
            v-model="text"
            aria-label="分析问题"
            rows="3"
            maxlength="1200"
            :placeholder="
              chat ? '继续追问，例如「哪项最值得先验证？」' : '输入你想了解的问题，按 Ctrl + Enter 发送'
            "
            @keydown.ctrl.enter.prevent="ask(text)"
          />
          <div class="row">
            <button type="button" class="link" @click="edit({ name: '', question: text })">
              <BookmarkPlus />存为常用
            </button>
            <button :disabled="blocked || !text.trim()">
              <ArrowUp />{{ chat ? '继续追问' : '开始分析' }}
            </button>
          </div>
        </form>
      </template>
      <div v-if="busy" class="progress" role="status">
        <LoaderCircle class="spin" :size="18" />正在核对数据并生成报告，完成后自动保存…
      </div>
      <div v-if="error" class="warning" role="alert">{{ error }}</div>
    </div>
  </div>
  <ScopePanel
    v-if="panel"
    :scope="scope"
    :s="s"
    :names="names"
    :totals="hub.totals"
    @close="panel = false"
    @apply="adjust"
  />
  <div v-if="shortcut" class="shade">
    <form class="dialog" @submit.prevent="save" role="dialog">
      <h2>常用问题</h2>
      <p>保存后，点击快捷入口即可对当前选择的数据进行分析。</p>
      <label
        >入口名称<input v-model.trim="shortcut.name" required maxlength="36" placeholder="例如，寻找软件商机"
      /></label>
      <label>问题<textarea v-model.trim="shortcut.question" rows="5" required maxlength="1200" /></label>
      <p v-if="editError" class="warning">{{ editError }}</p>
      <footer>
        <button type="button" class="outline" @click="shortcut = undefined">取消</button><button>保存</button>
      </footer>
    </form>
  </div>
  <div v-if="removal" class="shade">
    <div class="dialog" role="alertdialog">
      <h3>{{ removal.kind === 'history' ? '删除本次对话和全部报告？' : '移除这个常用问题？' }}</h3>
      <footer>
        <button class="outline" @click="removal = undefined">取消</button
        ><button @click="remove">确认删除</button>
      </footer>
    </div>
  </div>
</template>
<style scoped src="./studio.css"></style>

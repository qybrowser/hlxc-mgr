<script setup lang="ts">
import { computed, ref, watch, defineAsyncComponent, onUnmounted } from 'vue'
import { date, recordPage, type State, type Row, type RecordFilters } from './api'
import { Sparkles } from 'lucide-vue-next'
import type { Source } from './insights/types'
import ExportRecords from './ExportRecords.vue'
import Pagination from './Pagination.vue'
const emit = defineEmits<{ inspect: [Source] }>()
const props = defineProps<{ s: State }>()
const modules = computed(() =>
  [...props.s.modules].sort(
    (a, b) => Number(b.id === 'boss.recruitment') - Number(a.id === 'boss.recruitment')
  )
)
const active = ref(''),
  data = ref<Row[]>([])
const accountName = (id: number) => props.s.accounts.find((a) => a.id === id)?.name || '—'
const moduleFor = (id: string) => props.s.modules.find((m) => m.id === id)
// Generic table: what people scan first goes left, free text goes right, and nothing empty or
// repeated takes a column.
const FIRST = ['平台', '标题', '商品', '商品名称', '名称', '状态', '结果', '操作', '售价', '价格', '库存', '数量', '类目']
const LAST = ['说明', '备注', '原因', '失败原因', '错误', '详情']
const ACCOUNT_KEYS = ['账号', '店铺', '账号名称']
const LONG = 24
const blank = (v: unknown) => v === null || v === undefined || v === ''
const text = (v: unknown) => (blank(v) ? '' : typeof v === 'object' ? JSON.stringify(v) : String(v))
const isLink = (v: unknown) => typeof v === 'string' && /^https?:\/\/\S+$/.test(v)
const fields = computed(() => {
  const keys = Array.from(new Set(data.value.flatMap((r) => Object.keys(r.data))))
  const rank = (k: string) =>
    FIRST.includes(k) ? FIRST.indexOf(k) : LAST.includes(k) ? 1000 + LAST.indexOf(k) : 100 + keys.indexOf(k)
  return keys
    .filter((k) => data.value.some((r) => !blank(r.data[k])))
    .filter(
      (k) =>
        !ACCOUNT_KEYS.includes(k) ||
        !data.value.every((r) => blank(r.data[k]) || text(r.data[k]) === accountName(r.account_id))
    )
    .sort((a, b) => rank(a) - rank(b))
})
const long = computed(
  () => new Set(fields.value.filter((k) => data.value.some((r) => !isLink(r.data[k]) && text(r.data[k]).length > LONG)))
)
const opened = ref(new Set<string>())
function toggle(id: number, key: string) {
  const cell = `${id}:${key}`
  const next = new Set(opened.value)
  next.has(cell) ? next.delete(cell) : next.add(cell)
  opened.value = next
}
const custom = Object.entries(import.meta.glob('../../apps/*/*/frontend/Records.vue')).reduce(
  (all, [path, load]) => {
    all[path.split('/').slice(-4, -2).join('.')] = defineAsyncComponent(load as any)
    return all
  },
  {} as Record<string, any>
)
const page = ref(1),
  size = ref(20),
  total = ref(0),
  loading = ref(false)
const filters = ref<RecordFilters>({}),
  meta = ref<Record<string, any>>({})
const container = ref<HTMLElement>()
const failure = ref('')
let sequence = 0
let timer: number | undefined

async function load(background = false) {
  if (!active.value || (background && (loading.value || page.value !== 1))) return
  const id = ++sequence
  if (!background) loading.value = true
  try {
    const result = await recordPage(active.value, page.value, size.value, filters.value)
    if (id !== sequence) return
    data.value = result.items
    page.value = result.page
    total.value = result.total
    meta.value = result.meta
    failure.value = ''
  } catch (error: any) {
    if (id !== sequence) return
    failure.value = error.message
    if (!background) data.value = []
  } finally {
    if (id === sequence) loading.value = false
  }
}
function inspect() {
  const params = Object.fromEntries(Object.entries(filters.value).filter(([, value]) => value !== ''))
  emit('inspect', { workflow: active.value, filters: params, ids: [] })
}
function selectPage(next: number, count: number) {
  page.value = next
  size.value = count
  if (container.value && container.value.getBoundingClientRect().top < 0)
    container.value.scrollIntoView({ block: 'start' })
  reload()
}
function reload() {
  window.clearTimeout(timer)
  void load()
}
function filter(next: RecordFilters) {
  const typing = (next.q || '') !== (filters.value.q || '')
  filters.value = next
  page.value = 1
  ++sequence
  loading.value = true
  window.clearTimeout(timer)
  timer = window.setTimeout(() => void load(), typing ? 300 : 0)
}
watch(active, () => {
  data.value = []
  meta.value = {}
  failure.value = ''
  total.value = 0
  if (active.value) filter({})
  else {
    ++sequence
    loading.value = false
    window.clearTimeout(timer)
  }
})
watch(
  modules,
  (modules) => {
    if (!modules.some((m) => m.id === active.value)) active.value = modules[0]?.id || ''
  },
  { immediate: true }
)
// A workspace heartbeat alone should not re-fetch a large table or move a user off an older page.
watch(
  () => props.s.runs.find((r) => r.workflow === active.value),
  (run, old) => {
    if (run && (run.id !== old?.id || run.message !== old?.message || run.status !== old?.status))
      void load(true)
  }
)
onUnmounted(() => {
  ++sequence
  window.clearTimeout(timer)
})
defineExpose({ reload })
</script>
<template>
  <div class="tabs">
    <button v-for="m in modules" :key="m.id" :class="{ outline: m.id !== active }" @click="active = m.id">
      {{ m.output }}
    </button>
  </div>
  <section v-if="active" ref="container" :aria-busy="loading">
    <div class="row top">
      <div class="split">
        <h3>{{ moduleFor(active)?.output }}</h3>
        <ExportRecords
          :key="active"
          :workflow="active"
          :name="moduleFor(active)?.output || active"
          :disabled="loading || !!failure || (!total && !custom[active])"
        />
        <button class="outline inspect" :disabled="loading || !!failure" @click="inspect">
          <Sparkles />业务分析
        </button>
      </div>
      <Pagination
        :page="page"
        :size="size"
        :total="total"
        :unit="meta.unit"
        :busy="loading"
        @change="selectPage"
      />
    </div>
    <div v-if="failure" class="warning">
      {{ failure }} <button type="button" class="link" @click="reload">重试</button>
    </div>
    <div class="content" :class="{ loading }">
      <component
        v-if="custom[active]"
        :key="active"
        :is="custom[active]"
        :records="data"
        :meta="meta"
        @filter="filter"
        @reload="reload"
      />
      <table v-else class="records">
        <thead>
          <tr>
            <th>记录</th>
            <th>账号</th>
            <th v-for="key in fields" :key="key" :class="{ long: long.has(key) }">{{ key }}</th>
            <th>运行编号</th>
            <th>写入时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in data" :key="item.id">
            <td>#{{ item.id }}</td>
            <td>{{ accountName(item.account_id) }}</td>
            <td v-for="key in fields" :key="key" :class="{ long: long.has(key) }">
              <a v-if="isLink(item.data[key])" :href="item.data[key]" target="_blank" rel="noreferrer">打开</a>
              <div
                v-else-if="long.has(key) && text(item.data[key]).length > LONG"
                class="clamp"
                :class="{ open: opened.has(`${item.id}:${key}`) }"
                :title="text(item.data[key])"
                @click="toggle(item.id, key)"
              >
                {{ text(item.data[key]) }}
              </div>
              <template v-else>{{ text(item.data[key]) || '—' }}</template>
            </td>
            <td>#{{ item.run_id }}</td>
            <td>{{ date(item.created) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div
      v-if="!loading && !failure && !total && active === 'boss.jobs' && moduleFor('boss.recruitment')"
      class="empty"
    >
      这里仅显示手动导入后按关键词筛选的岗位。
      <button type="button" class="link" @click="active = 'boss.recruitment'">
        查看 BOSS 采集的岗位和公司
      </button>
    </div>
    <div v-else-if="!data.length && !failure" class="empty" role="status">
      {{
        loading
          ? '正在加载…'
          : Object.values(filters).some(Boolean)
            ? '当前条件下没有匹配记录'
            : '暂无业务数据'
      }}
    </div>
    <div class="bottom" v-if="total > size">
      <Pagination
        :page="page"
        :size="size"
        :total="total"
        :unit="meta.unit"
        :busy="loading"
        @change="selectPage"
      />
    </div>
  </section>
</template>

<style scoped>
.inspect {
  color: var(--teal);
  padding: 7px 12px;
  background: #f0faf8;
  border-color: #bbe2db;
}
.top .split,
.top {
  flex-wrap: wrap;
}
.bottom {
  display: flex;
  justify-content: flex-end;
  border-top: 1px solid var(--line);
  padding: 16px 21px 0;
}
.content {
  overflow-x: auto;
}
/* Columns size to their content (the page scrolls sideways when needed) instead of all being
   squeezed to one character wide. Only free-text columns wrap, up to three lines. */
.records {
  width: max-content;
  min-width: 100%;
}
.records th,
.records td {
  white-space: nowrap;
  max-width: none;
  overflow-wrap: normal;
  vertical-align: top;
}
.records td.long,
.records th.long {
  white-space: normal;
  min-width: 220px;
  max-width: 360px;
  overflow-wrap: anywhere;
}
.clamp {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  line-height: 1.55;
  cursor: pointer;
}
.clamp.open {
  display: block;
}
.loading :deep(tbody),
.loading :deep(.body),
.loading :deep(article) {
  opacity: 0.55;
  pointer-events: none;
}
</style>

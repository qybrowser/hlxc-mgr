<script setup lang="ts">
import { computed, ref } from 'vue'
import { X } from 'lucide-vue-next'
import type { State } from '../api'
import { blankSource, type Scope, summary } from './types'
import RecordSelect from './RecordSelect.vue'
const props = defineProps<{
  s: State
  totals: Record<string, number>
  scope: Scope
  names: Record<string, string>
}>()
const emit = defineEmits<{ close: []; apply: [Scope] }>()
const draft = ref<Scope>(JSON.parse(JSON.stringify(props.scope)))
const selected = computed(() => draft.value.sources.map((v) => v.workflow))
const pick = ref('')
function resetFilters(src: Scope['sources'][number], event?: Event) {
  src.filters = event ? { ...src.filters, account: Number((event.target as HTMLSelectElement).value) } : {}
  src.ids = []
}
function toggle(id: string) {
  if (selected.value.includes(id)) draft.value.sources = draft.value.sources.filter((v) => v.workflow !== id)
  else draft.value.sources.push(blankSource(id))
  draft.value.task = null
}
function inputDate(t: number) {
  if (!t) return ''
  const d = new Date(t * 1000)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}
function fromDate(text: string, end = false) {
  if (!text) return 0
  const d = new Date(text + 'T00:00:00')
  if (end) d.setDate(d.getDate() + 1)
  return d.getTime() / 1000
}
const start = ref(inputDate(draft.value.start)),
  end = ref(inputDate(draft.value.end ? draft.value.end - 1 : 0))
function apply() {
  draft.value.start = fromDate(start.value)
  draft.value.end = fromDate(end.value, true)
  if (!draft.value.run) draft.value.run = null
  emit('apply', draft.value)
}
</script>
<template>
  <div class="shade" @click.self="emit('close')">
    <div class="dialog scope" role="dialog" aria-label="调整分析范围">
      <div class="row">
        <h2>调整分析范围</h2>
        <button class="plain" aria-label="关闭" @click="emit('close')"><X /></button>
      </div>
      <p>可多选，每个来源独立统计。右侧数量为可查看的原始记录总数。</p>
      <div class="sources">
        <label v-for="m in s.modules" :key="m.id" :class="{ chosen: selected.includes(m.id) }">
          <input type="checkbox" :checked="selected.includes(m.id)" @change="toggle(m.id)" />{{ m.output }}
          <small>{{ totals[m.id] || 0 }} 条</small></label
        >
      </div>
      <div class="grid">
        <label>写入起始日期<input type="date" v-model="start" /></label>
        <label>截至日期<input type="date" v-model="end" :min="start" /></label>
        <label
          >指定任务<select v-model="draft.task">
            <option :value="null">全部任务</option>
            <option
              v-for="t in s.tasks.filter((t) => selected.includes(t.workflow))"
              :key="t.id"
              :value="t.id"
            >
              #{{ t.id }} {{ t.name }}
            </option>
          </select></label
        >
        <label
          >运行编号<input type="number" min="1" v-model.number="draft.run" placeholder="全部运行"
        /></label>
      </div>
      <div class="source" v-for="src in draft.sources" :key="src.workflow">
        <div class="row">
          <b>{{ summary({ ...draft, start: 0, end: 0, task: null, run: null, sources: [src] }, names) }}</b>
          <button class="link" @click="resetFilters(src)">重置条件</button>
        </div>
        <div class="row">
          <select aria-label="限定账号" :value="src.filters.account || 0" @change="resetFilters(src, $event)">
            <option :value="0">全部账号</option>
            <option v-for="a in s.accounts" :key="a.id" :value="a.id">{{ a.name }}</option>
          </select>
          <button class="outline" @click="pick = pick === src.workflow ? '' : src.workflow">
            {{ pick === src.workflow ? '收起' : '勾选记录' }}
          </button>
        </div>
        <RecordSelect v-if="pick === src.workflow" v-model="src.ids" :source="src" />
      </div>
      <p v-if="end && start > end" class="warning">截至日期不能早于起始日期</p>
      <footer>
        <button class="outline" @click="emit('close')">取消</button
        ><button :disabled="!selected.length || !!(end && start > end)" @click="apply">使用所选范围</button>
      </footer>
    </div>
  </div>
</template>
<style scoped>
.scope {
  width: min(710px, 100%);
}
.sources,
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(225px, 1fr));
  gap: 10px;
  margin: 18px 0;
}
.sources label {
  border: 1px solid var(--line);
  border-radius: 8px;
  flex-direction: row;
  align-items: center;
  padding: 10px;
  cursor: pointer;
}
.sources small {
  margin-left: auto;
}
.sources .chosen {
  background: #ecf9f5;
  border-color: #85c9bf;
}
.source {
  border-top: 1px solid var(--line);
  padding: 14px 0;
  display: grid;
  gap: 8px;
  grid-template-columns: minmax(0, 1fr);
}
.source b {
  overflow-wrap: anywhere;
  font-size: 13px;
}
.source button {
  white-space: nowrap;
}
</style>

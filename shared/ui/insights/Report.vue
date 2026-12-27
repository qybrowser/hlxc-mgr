<script setup lang="ts">
import { ref, computed } from 'vue'
import { X, ArrowRight, BookmarkPlus, Lightbulb } from 'lucide-vue-next'
import { api, date } from '../api'
import type { Turn, Reference, Output } from './types'
import Chart from './Chart.vue'
const props = defineProps<{ session: number; turn: Turn; disabled: boolean; canAnalyze: boolean }>()
const emit = defineEmits<{ ask: [string, string?]; save: [string] }>()
const report = computed(() => props.turn.report)
const expanded = ref(false)
const requested = computed(() => report.value.requested_ai || report.value.ai)
const headings: Record<string, string> = {
  opportunity: '值得验证的商机',
  detail: '容易忽略的细节',
  operations: '运营改进建议',
  action: '优先行动',
  general: '分析结论',
}
const heading = computed(() => headings[report.value.focus || 'general'])
const showStats = ref(false)
const refGroup = ref<Reference>()
const selected = ref<number>()
const row = ref<{ data: Record<string, unknown>; run: number; changed: boolean; created: number }>()
const error = ref('')
function ordered(src: Output) {
  const rank = (id: string) => {
    const i = report.value.display.indexOf(id)
    if (i !== -1) return i
    const title = src.charts.find((c) => c.id === id)?.title
    return title === '两词对照' ? 97 : title === '关键词命中' ? 98 : 99
  }
  return [...src.charts]
    .sort((a, b) => rank(a.id) - rank(b.id))
    .slice(0, expanded.value ? undefined : Math.max(2, src.charts.filter((c) => rank(c.id) < 97).length))
}
async function inspect(group: Reference, id = group.ids[0]) {
  refGroup.value = group
  selected.value = id
  row.value = undefined
  error.value = ''
  try {
    const data = await api(
      'insights/history/' + props.session + '/' + props.turn.number + '/' + group.workflow + '/' + id
    )
    if (id === selected.value && group.workflow === refGroup.value?.workflow) row.value = data
  } catch (e: any) {
    if (id === selected.value) error.value = e.message
  }
}
</script>
<template>
  <div class="response">
    <div class="row asked">
      <strong>{{ turn.question }}</strong><button class="link" @click="emit('save', turn.question)">
        <BookmarkPlus />存为常用
      </button>
    </div>
    <div class="row">
      <small>第 {{ turn.number }} 轮 · {{ new Date(turn.created * 1000).toLocaleString('zh-CN') }}</small
      ><small>{{ report.ai ? 'AI 解读' : requested ? '未生成结论' : '数据库统计' }}</small>
    </div>
    <div v-if="requested && !report.ai" class="warning">
      <b>这次未生成可核实的 AI 结论</b>
      <div>{{ report.notice || '可在下方查看统计依据，或重新生成解读。' }}</div>
      <button
        v-if="canAnalyze"
        class="outline"
        :disabled="disabled"
        @click="emit('ask', turn.question, report.focus)"
      >
        重新分析
      </button>
      <span v-else>开启 AI 解读后可以重新分析。</span>
    </div>
    <div class="topic" v-if="report.ai"><Lightbulb :size="19" />{{ heading }}</div>
    <div class="idea" v-for="(f, i) in report.findings" :key="i">
      <h3>
        <span v-if="report.findings.length > 1">{{ i + 1 }}.</span>{{ f.title }}
      </h3>
      <div>{{ f.detail }}</div>
      <div><b>建议行动</b>　{{ f.action }}</div>
      <p><b>判断边界</b>　{{ f.caution }}</p>
      <small>点击依据查看对应的原始记录</small>
      <div class="flex">
        <button class="link note" v-for="r in f.refs" @click="inspect(r)">{{ r.caption }} ↗</button>
      </div>
    </div>
    <details v-if="report.review" class="review">
      <summary>已核对依据 · 查看原始回答</summary>
      <p>{{ report.review.note }}</p>
      <div v-for="(old, i) of report.review.original" :key="i">
        <b>{{ old.title }}</b>
        <p>{{ old.detail }}</p>
        <p>{{ old.action }}</p>
        <p>{{ old.caution }}</p>
      </div>
    </details>
    <button
      class="outline disclosure"
      v-if="requested"
      :aria-expanded="showStats"
      @click="showStats = !showStats"
    >
      {{ showStats ? '收起统计与图表' : '查看统计与图表' }} ·
      {{ report.sources.map((s) => s.name + ' ' + s.metrics['记录'] + ' 条').join(' / ') }}
    </button>
    <template v-if="!requested || showStats">
      <div class="block" v-for="src in report.sources" :key="src.workflow">
        <div class="row">
          <h3>{{ src.name }}</h3>
          <small>点击图表查看对应样本</small>
        </div>
        <div class="metrics">
          <div v-for="(v, k) of src.metrics">
            <small>{{ k }}</small><strong>{{ v.toLocaleString() }}</strong>
          </div>
        </div>
        <p v-if="!src.metrics['记录']">这个来源在所选范围内没有记录。</p>
        <div class="plots">
          <Chart
            v-for="c in ordered(src)"
            :key="c.id"
            :data="c"
            :total="Number(src.metrics['记录'])"
            @open="(ids, caption) => inspect({ workflow: src.workflow, ids, caption })"
          />
        </div>
        <small
          v-if="
            src.terms.length &&
            src.metrics['记录'] &&
            ['boss.recruitment', 'social.prospects', 'media.drafts', 'boss.jobs', 'pdd.appeals'].includes(
              src.workflow
            )
          "
          >检索词　{{ src.terms.join('、')
          }}{{ src.charts.some((c) => c.title === '关键词命中') ? '' : ' · 均未命中' }}</small
        >
      </div>
      <button
        v-if="report.sources.some((s) => s.charts.length > 2)"
        class="outline"
        @click="expanded = !expanded"
      >
        {{ expanded ? '收起图表' : '查看全部维度' }}
      </button>
    </template>
    <div class="flex" v-if="report.next.length">
      <button class="link note" v-for="q of report.next" :disabled="disabled" @click="emit('ask', q)">
        {{ q }} <ArrowRight />
      </button>
    </div>
  </div>
  <div v-if="refGroup" class="shade" @click.self="refGroup = undefined">
    <div class="dialog evidence" role="dialog">
      <div class="row">
        <h2>原始依据</h2>
        <button class="plain" @click="refGroup = undefined"><X /></button>
      </div>
      <b>{{ refGroup.caption }}</b>
      <p>展示生成报告时选取的代表记录，最多 3 条。</p>
      <div class="flex">
        <button
          v-for="id of refGroup.ids"
          :class="{ outline: id !== selected }"
          @click="inspect(refGroup, id)"
        >
          #{{ id }}
        </button>
      </div>
      <p v-if="error" class="warning">{{ error }}</p>
      <template v-else-if="row">
        <p>运行 #{{ row.run }} · {{ date(row.created) }}</p>
        <div v-if="row.changed" class="warning">这条记录在报告生成后有变动。下方显示当前内容。</div>
        <dl>
          <template v-for="(value, k) in row.data"
            ><dt>{{ k }}</dt>
            <dd>{{ typeof value === 'object' ? JSON.stringify(value, null, 2) : value }}</dd></template
          >
        </dl>
      </template>
      <p v-else>读取中…</p>
    </div>
  </div>
</template>
<style scoped>
.review {
  font-size: 13px;
  color: #56707a;
}
.review summary {
  cursor: pointer;
  color: var(--teal);
}
.review p,
.review div {
  margin-top: 8px;
}

.topic {
  display: flex;
  gap: 8px;
  align-items: center;
  color: #05766b;
  font-weight: 600;
  font-size: 15px;
}
.disclosure {
  justify-content: flex-start;
  color: #486476;
  font-size: 13px;
}
.warning button,
.warning div {
  margin-top: 8px;
}
.idea h3 {
  font-size: 18px;
}
.idea .flex {
  margin-top: -7px;
}

.response,
.block,
.idea {
  display: grid;
  gap: 15px;
  grid-template-columns: minmax(0, 1fr);
}
.response {
  overflow-wrap: anywhere;
  scroll-margin-top: 20px;
  padding: 0 0 20px;
}
.asked {
  padding: 10px 14px;
  border-radius: 10px;
  background: #edf5f6;
  white-space: pre-wrap;
}
.idea {
  background: linear-gradient(110deg, #f0faf6, #f7fafc);
  border-left: 3px solid #1a9786;
  border-radius: 4px 12px 12px 4px;
  padding: 18px;
  gap: 10px;
  line-height: 1.75;
}
.idea h3 {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #066e64;
}
.idea svg {
  width: 18px;
  flex: none;
}
.idea p {
  color: #566571;
}
.flex {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.note {
  white-space: normal !important;
  text-align: left;
  background: white !important;
  border: 1px solid #d3e4e3;
  padding: 7px 10px !important;
}
.plots,
.metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(280px, 100%), 1fr));
  gap: 12px;
}
.metrics {
  grid-template-columns: repeat(auto-fit, minmax(104px, 1fr));
  background: #f5f8fb;
  padding: 16px;
  border-radius: 10px;
}
.metrics strong {
  font-size: 22px;
  font-variant-numeric: tabular-nums;
}
.evidence {
  width: min(730px, 100%);
  overflow-wrap: anywhere;
}
.evidence .flex {
  margin: 15px 0;
}
dl {
  display: grid;
  grid-template-columns: 110px 1fr;
  font-size: 13px;
}
dt,
dd {
  padding: 8px;
  border-top: 1px solid var(--line);
  margin: 0;
  white-space: pre-wrap;
}
dt {
  color: var(--muted);
}
</style>

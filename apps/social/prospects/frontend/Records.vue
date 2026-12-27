<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, type Row, type RecordFilters } from '../../../../shared/ui/api'
const props = defineProps<{ records: Row[]; meta: { counts?: Record<string, number> } }>()
const emit = defineEmits<{ filter: [RecordFilters]; reload: [] }>()
const status = ref('intent'),
  platform = ref(''),
  query = ref(''),
  error = ref('')
const labels: Record<string, string> = {
  intent: '意向用户',
  review: '待判断',
  excluded: '已排除',
  all: '全部评论',
}
watch(
  [status, platform, query],
  () => emit('filter', { status: status.value, platform: platform.value, q: query.value }),
  { immediate: true }
)
function grouped(key: string) {
  const map = new Map<string, Row[]>()
  for (const r of props.records) {
    if (key !== 'all' && r.data.status !== key) continue
    const k = key === 'intent' ? [r.account_id, r.data.platform, r.data.uid].join('/') : String(r.id)
    if (!map.has(k)) map.set(k, [])
    map.get(k)!.push(r)
  }
  return Array.from(map.values())
}
const groups = computed(() => grouped(status.value))
async function review(r: Row, ev: Event) {
  const el = ev.target as HTMLSelectElement
  const value = el.value
  el.disabled = true
  error.value = ''
  try {
    await api('prospects/' + r.id + '/review', { status: value })
    emit('reload')
  } catch (e: any) {
    error.value = e.message
    el.value = r.data.status
  } finally {
    el.disabled = false
  }
}
</script>
<template>
  <div class="split">
    <select v-model="platform">
      <option value="">全部平台</option>
      <option value="xiaohongshu">小红书</option>
      <option value="douyin">抖音</option>
    </select>
    <input v-model.trim="query" placeholder="搜索用户、账号、作品或评论" />
  </div>
  <div class="tabs">
    <button v-for="(v, k) in labels" :class="{ outline: k !== status }" @click="status = String(k)">
      {{ v }} · {{ meta.counts?.[k] ?? 0 }}
    </button>
  </div>
  <p v-if="error" class="error">{{ error }}</p>
  <article v-for="group in groups" :key="group[0].id">
    <b
      ><a :href="group[0].data.profile" target="_blank" rel="noopener noreferrer">{{
        group[0].data.name || group[0].data.uid
      }}</a></b
    >
    <small
      >{{ group[0].data.platform === 'douyin' ? '抖音' : '小红书' }} · {{ group[0].data.account }} ·
      {{ group.length }} 条</small
    >
    <div v-for="{ data: d, id, run_id } in group">
      <p v-if="d.parent">回复 {{ d.parent }}</p>
      <p>{{ d.content }}</p>
      <small
        >{{ d.region }}
        {{ d.published || (d.timestamp ? new Date(d.timestamp * 1000).toLocaleString() : '') }} · #{{
          run_id
        }}
        · {{ d.reason }}</small
      >
      <details>
        <summary>{{ d.title }}</summary>
        <p>{{ d.body }}</p>
        <a :href="d.url" target="_blank" rel="noopener noreferrer">查看原作 · {{ d.author || d.source }}</a>
      </details>
      <select
        aria-label="人工判断"
        :value="d.status"
        @change="
          review(
            group.find((r) => r.id === id)!,
            $event
          )
        "
      >
        <option value="intent">有意向</option>
        <option value="review">待判断</option>
        <option value="excluded">排除</option>
      </select>
    </div>
  </article>
</template>
<style scoped>
article {
  padding: 18px 24px;
  border-top: 1px solid #dde7ed;
  overflow-wrap: anywhere;
}
article div {
  display: grid;
  grid-template-columns: 1fr auto;
  gap: 6px 18px;
  margin-top: 12px;
}
article div > * {
  grid-column: 1;
}
article select {
  grid-column: 2;
  grid-row: 1/3;
  align-self: start;
  width: auto;
}
p {
  white-space: pre-wrap;
  margin: 0;
}
a,
summary {
  cursor: pointer;
  color: #087d74;
}
b {
  margin-right: 12px;
}
.split,
.tabs {
  margin: 12px 20px;
}
</style>

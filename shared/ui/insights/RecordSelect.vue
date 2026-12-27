<script setup lang="ts">
import { ref, watch } from 'vue'
import { recordPage, type Row } from '../api'
import Pagination from '../Pagination.vue'
import type { Source } from './types'
const props = defineProps<{ source: Source }>()
const ids = defineModel<number[]>({ required: true })
const page = ref(1),
  size = ref(20),
  total = ref(0),
  items = ref<Row[]>([]),
  busy = ref(false),
  error = ref('')
function label(row: Row) {
  const d = row.data
  return String(
    d.title || d.content || d.标题 || d.order_id || d.订单号 || d.岗位描述 || Object.values(d)[0] || '记录'
  ).slice(0, 76)
}
watch(
  [page, size, () => props.source.workflow, () => props.source.filters],
  async (_, __, cleanup) => {
    let live = true
    cleanup(() => {
      live = false
    })
    busy.value = true
    items.value = []
    error.value = ''
    try {
      const result = await recordPage(props.source.workflow, page.value, size.value, {
        ...props.source.filters,
        view: '',
      })
      if (live) {
        page.value = result.page
        total.value = result.total
        items.value = result.items
      }
    } catch (e: any) {
      if (live) error.value = e.message
    } finally {
      if (live) busy.value = false
    }
  },
  { immediate: true, deep: true }
)
</script>
<template>
  <div class="pick">
    <div class="row">
      <small>从来源中勾选，最多 200 条。留空使用全部匹配记录。</small
      ><button class="link" @click="ids = []">清空 {{ ids.length }} 条</button>
    </div>
    <div class="checks">
      <p v-if="error || !items.length">{{ error || (busy ? '正在加载…' : '暂无记录') }}</p>
      <label v-for="r in items" :key="r.id"
        ><input
          type="checkbox"
          v-model="ids"
          :value="r.id"
          :disabled="ids.length >= 200 && !ids.includes(r.id)"
        />#{{ r.id }} · {{ label(r) }}</label
      >
    </div>
    <Pagination
      :page="page"
      :total="total"
      :size="size"
      :busy="busy"
      @change="
        (p, n) => {
          page = p
          size = n
        }
      "
    />
  </div>
</template>
<style scoped>
.pick {
  display: grid;
  gap: 8px;
  min-width: 0;
}
.checks label {
  flex-direction: row;
  align-items: center;
  overflow-wrap: anywhere;
}
input {
  flex-shrink: 0;
}
</style>

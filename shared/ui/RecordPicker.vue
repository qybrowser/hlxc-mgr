<script setup lang="ts">
import { ref, watch } from 'vue'
import { recordPage, type Row } from './api'
import Pagination from './Pagination.vue'
const props = defineProps<{ source: string; account?: number; label: string }>()
const selected = defineModel<number | ''>({ required: true })
const items = ref<Row[]>([])
const page = ref(1),
  size = ref(20),
  total = ref(0)
const loading = ref(false),
  error = ref('')
function selectPage(next: number, count: number) {
  page.value = next
  size.value = count
}
watch(
  () => props.account,
  () => {
    selected.value = ''
    page.value = 1
    total.value = 0
  }
)
watch(
  [() => props.account, () => props.source, page, size],
  async ([account, source, current, count], _, cleanup) => {
    let active = true
    cleanup(() => {
      active = false
    })
    error.value = ''
    items.value = []
    loading.value = !!account
    if (!account) return
    try {
      const result = await recordPage(source, current, count, { account })
      if (active) {
        items.value = result.items
        total.value = result.total
        page.value = result.page
      }
    } catch (e: any) {
      if (active) error.value = e.message
    } finally {
      if (active) loading.value = false
    }
  },
  { immediate: true }
)
</script>
<template>
  <div class="record-picker">
    <label
      >{{ label }}
      <select required v-model="selected">
        <option disabled value="">
          {{ loading ? '加载中…' : items.length ? '请选择记录' : '先选择账号，确认有上游记录' }}
        </option>
        <option v-if="selected && !items.some((r) => r.id === selected)" :value="selected">
          #{{ selected }} · 已选记录
        </option>
        <option v-for="row in items" :key="row.id" :value="row.id">
          #{{ row.id }} · {{ Object.values(row.data).join(' / ').slice(0, 90) }}
        </option>
      </select>
    </label>
    <span v-if="error" class="error">{{ error }}</span>
    <Pagination
      v-if="total > 20"
      :page="page"
      :size="size"
      :total="total"
      :busy="loading"
      @change="selectPage"
    />
  </div>
</template>
<style scoped>
.record-picker {
  display: grid;
  gap: 8px;
  min-width: 0;
}
.record-picker label {
  min-width: 0;
}
</style>

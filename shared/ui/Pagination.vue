<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'

const props = defineProps<{
  page: number
  size: number
  total: number
  unit?: string
  busy?: boolean
  sizes?: number[]
  label?: string
}>()
const emit = defineEmits<{ change: [page: number, size: number] }>()
const pages = computed(() => Math.max(1, Math.ceil(props.total / props.size)))
const root = ref<HTMLElement>()
function reveal() {
  if (root.value && root.value.getBoundingClientRect().top < 70) root.value.scrollIntoView({ block: 'start' })
}
defineExpose({ reveal })
const target = ref<HTMLInputElement>()
const numbers = computed(() => {
  const last = pages.value
  if (last <= 7) return Array.from({ length: last }, (_, i) => i + 1)
  const start = Math.max(2, Math.min(props.page - 1, last - 3))
  return [1, ...(start > 2 ? [0] : []), start, start + 1, start + 2, ...(start + 3 < last ? [0] : []), last]
})
function move(page: number) {
  if (props.busy || !Number.isInteger(page)) return
  const next = Math.min(pages.value, Math.max(1, page))
  if (next !== props.page) emit('change', next, props.size)
}
function jump() {
  if (!target.value?.value) return
  move(Number(target.value.value))
  target.value.value = ''
}
</script>

<template>
  <div ref="root" role="navigation" :aria-label="(label ?? '业务数据') + '分页'" class="pagination">
    <span class="total" aria-live="polite">共 {{ total.toLocaleString('zh-CN') }} {{ unit || '条' }}</span>
    <select
      aria-label="每页数量"
      :value="size"
      :disabled="busy"
      @change="emit('change', 1, Number(($event.target as HTMLSelectElement).value))"
    >
      <option v-for="n in sizes ?? [20, 50, 100]" :key="n" :value="n">{{ n }} / 页</option>
    </select>
    <div class="pages" v-if="pages > 1">
      <button
        type="button"
        class="outline"
        aria-label="上一页"
        :disabled="busy || page === 1"
        @click="move(page - 1)"
      >
        <ChevronLeft />
      </button>
      <template v-for="(n, i) in numbers" :key="i">
        <button
          v-if="n"
          type="button"
          :class="{ outline: n !== page }"
          :aria-current="n === page ? 'page' : undefined"
          :disabled="busy"
          @click="move(n)"
        >
          {{ n }}
        </button>
        <span v-else>…</span>
      </template>
      <button
        type="button"
        class="outline"
        aria-label="下一页"
        :disabled="busy || page === pages"
        @click="move(page + 1)"
      >
        <ChevronRight />
      </button>
    </div>
    <div class="jump" v-if="pages > 1">
      <span>{{ page }} / {{ pages }} 页</span>
      <input
        ref="target"
        type="number"
        aria-label="跳转到页码"
        :disabled="busy"
        @keydown.enter.prevent="jump"
      />
      <button type="button" class="outline" :disabled="busy" @click="jump">跳转</button>
    </div>
  </div>
</template>
<style scoped>
.list-top {
  margin-bottom: 14px;
  scroll-margin-top: 88px;
}
.list-bottom {
  margin-top: 14px;
}
section > .list-top,
section > .list-bottom {
  margin-inline: 20px;
}
.pagination,
.pages,
.jump {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.pagination {
  color: var(--muted);
  font-size: 13px;
  gap: 10px;
  font-variant-numeric: tabular-nums;
  background: transparent;
  padding: 0;
}
.total {
  color: #40596b;
  font-weight: 500;
}
.pagination button,
.pagination select,
.pagination input {
  height: 32px;
  border-radius: 6px;
  font-size: 13px;
  width: auto;
  padding: 0 9px;
}
.pagination button {
  min-width: 32px;
  padding: 0 7px;
}
.pagination input[type='number'] {
  width: 62px;
  padding: 0 6px;
}
.pages span {
  padding: 0 2px;
}
.jump {
  white-space: nowrap;
}
</style>

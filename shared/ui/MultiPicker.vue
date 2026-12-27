<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Param } from './api'
const props = defineProps<{ param: Param }>()
const values = defineModel<string[]>({ required: true })
const query = ref('')
const options = computed(() =>
  props.param.choices.filter((x) => x.toLowerCase().includes(query.value.trim().toLowerCase()))
)
function toggle(x: string) {
  values.value = values.value.includes(x) ? values.value.filter((v) => v !== x) : [...values.value, x]
}
function add() {
  if (!props.param.custom) return
  const names = query.value
    .split(/[,，、]/)
    .map((x) => x.trim())
    .filter(Boolean)
  values.value = [...new Set([...values.value, ...names])]
  query.value = ''
}
</script>
<template>
  <details class="multi">
    <summary>
      {{ param.label }} <span>{{ values.length ? values.join('、') : '不限' }}</span>
    </summary>
    <div class="search" v-if="param.choices.length > 10 || param.custom">
      <input
        v-model="query"
        :placeholder="param.custom ? '搜索或输入名称，按回车添加' : '搜索选项'"
        @keydown.enter.prevent="add"
      />
      <button v-if="param.custom" type="button" class="outline" @click="add">添加</button>
    </div>
    <div class="options">
      <button type="button" class="link" @click="values = []">清空</button>
      <button
        v-for="x in [...new Set([...values, ...options])]"
        :key="x"
        type="button"
        :class="{ outline: !values.includes(x) }"
        :aria-pressed="values.includes(x)"
        @click="toggle(x)"
      >
        {{ x }}
      </button>
    </div>
  </details>
</template>
<style scoped>
.multi {
  border: 1px solid var(--line);
  padding: 10px 12px;
  border-radius: 8px;
}
summary {
  font-weight: 500;
}
summary span {
  color: var(--teal);
  font-size: 13px;
  margin-left: 12px;
}
.search,
.options {
  display: flex;
  gap: 6px;
  margin-top: 10px;
}
.options {
  flex-wrap: wrap;
  max-height: 180px;
  overflow: auto;
}
.multi button {
  white-space: nowrap;
  font-size: 13px;
  padding: 5px 9px;
}
</style>

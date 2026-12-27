<script setup lang="ts">
import { ListFilter } from 'lucide-vue-next'
defineProps<{ modelValue: string; items: { code: string; name: string }[] }>()
defineEmits<{ 'update:modelValue': [code: string] }>()
</script>

<template>
  <div class="industries" role="group" aria-label="行业分类">
    <span><ListFilter :size="16" />行业</span>
    <button
      v-for="item in [{ code: '', name: '全部' }, ...items]"
      :key="item.code"
      type="button"
      :aria-pressed="modelValue === item.code"
      @click="$emit('update:modelValue', item.code)"
    >
      {{ item.name }}
    </button>
  </div>
</template>

<style scoped>
.industries {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 7px;
  margin-bottom: 18px;
  padding: 10px 14px;
  background: #fff;
  border: 1px solid var(--line);
  border-radius: 11px;
}
span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-right: 9px;
  color: var(--muted);
  font-size: 13px;
}
button {
  padding: 6px 12px;
  background: transparent;
  color: #455866;
  font-size: 14px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
button:hover {
  background: #f1f7f6;
}
button[aria-pressed='true'] {
  color: #066d64;
  background: #def3ef;
  font-weight: 600;
}
</style>

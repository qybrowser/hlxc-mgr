<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Pagination from './Pagination.vue'

const props = defineProps<{ total: number; label: string; sizes?: number[]; disabled?: boolean }>()
const page = ref(1)
const size = ref(props.sizes?.[0] ?? 10)
const last = computed(() => Math.max(1, Math.ceil(props.total / size.value)))
const start = computed(() => (props.disabled ? 0 : (page.value - 1) * size.value))
const end = computed(() => (props.disabled ? props.total : start.value + size.value))
const top = ref<InstanceType<typeof Pagination>>()
const controls = computed(() => ({
  page: page.value,
  size: size.value,
  total: props.total,
  label: props.label,
  sizes: props.sizes ?? [10, 20, 50, 100],
}))
watch(last, (n) => {
  page.value = Math.min(page.value, n)
})
function select(n: number, count: number) {
  page.value = n
  size.value = count
  top.value?.reveal()
}
</script>

<template>
  <Pagination v-if="!disabled" ref="top" v-bind="controls" @change="select" class="list-top" />
  <slot :start="start" :end="end" />
  <Pagination v-if="!disabled && last > 1" v-bind="controls" @change="select" class="list-bottom" />
</template>

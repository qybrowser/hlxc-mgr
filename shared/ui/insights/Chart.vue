<script setup lang="ts">
import { computed, ref } from 'vue'
import { Table2, ChartColumn } from 'lucide-vue-next'
import type { Chart } from './types'
const props = defineProps<{ data: Chart; total: number }>()
const emit = defineEmits<{ open: [number[], string] }>()
const table = ref(false)
const max = computed(() => Math.max(1, ...props.data.items.map((d) => d.value)))
</script>
<template>
  <div class="graph">
    <div class="row">
      <b>{{ data.title }}</b><button class="link" @click="table = !table">
        <component :is="table ? ChartColumn : Table2" />{{ table ? '图表' : '明细' }}
      </button>
    </div>
    <div v-if="table">
      <table>
        <thead>
          <tr>
            <th>类别</th>
            <th>数量</th>
            <th>记录占比</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in data.items" :key="item.label">
            <td>
              <button class="link" @click="emit('open', item.refs, item.label)">{{ item.label }}</button>
            </td>
            <td>{{ item.value }}</td>
            <td>{{ ((100 * item.value) / total).toFixed(1) }}%</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else-if="data.kind === 'trend' && data.items.length > 1" class="trend">
      <button
        v-for="d in data.items"
        :key="d.label"
        :title="d.label + ' · ' + d.value + ' 条'"
        @click="emit('open', d.refs, d.label)"
      >
        <span>{{ d.value }}</span><i
          :style="{ height: Math.max(2, (110 * d.value) / max) + 'px' }"
        /><small>{{ d.label.slice(5) }}</small>
      </button>
    </div>
    <div v-else>
      <button
        class="bar"
        v-for="d in data.items"
        :key="d.label"
        :title="d.label + ' · 点击查看依据'"
        @click="emit('open', d.refs, d.label)"
      >
        <span>{{ d.label }}</span>
        <div><i :style="{ width: (100 * d.value) / max + '%' }" /></div>
        <strong>{{ d.value.toLocaleString() }}</strong>
      </button>
    </div>
    <small v-if="data.omitted"
      >仅显示{{ data.kind === 'trend' ? '最近 14 个有记录的日期' : '数量前 10 项' }}，还有
      {{ data.omitted }} 项</small
    >
    <small v-if="data.title === '关键词命中'">同一条记录可以命中多个词。</small>
  </div>
</template>
<style scoped>
.graph {
  border: 1px solid var(--line);
  border-radius: 12px;
  padding: 12px 16px 16px;
  min-width: 0;
}
.graph > .row {
  margin-bottom: 10px;
}
.bar,
.trend button {
  background: none;
  color: #324954;
  font-size: 13px;
  padding: 6px 3px;
}
.bar {
  display: grid;
  grid-template-columns: minmax(0, 35%) 1fr auto;
  gap: 10px;
  text-align: left;
  width: 100%;
}
.bar:hover,
.trend button:hover {
  background: #edf7f5;
}
.bar span {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.bar div {
  background: #ecf2f4;
  border-radius: 6px;
}
i {
  display: block;
  border-radius: 4px;
  background: #1b9789;
}
.bar i {
  height: 9px;
  min-width: 3px;
}
.bar strong {
  font-variant-numeric: tabular-nums;
}
.trend {
  display: flex;
  overflow: auto;
  gap: 6px;
}
.trend button {
  flex-direction: column;
  justify-content: flex-end;
  flex: 1;
}
.trend i {
  width: 20px;
  background: #5282be;
}
.trend small {
  white-space: nowrap;
}
th,
td {
  padding: 6px;
  font-size: 12px;
}
td button.link {
  white-space: normal;
  text-align: left;
  overflow-wrap: anywhere;
}
</style>

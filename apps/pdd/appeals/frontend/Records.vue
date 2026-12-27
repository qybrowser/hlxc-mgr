<script setup lang="ts">
import { watch, ref } from 'vue'
import { date, type Row, type RecordFilters } from '../../../../shared/ui/api'
defineProps<{ records: Row[]; meta: { pending?: boolean } }>()
const emit = defineEmits<{ filter: [RecordFilters] }>()
const status = ref(''),
  query = ref('')
const labels: Record<string, string> = {
  processing: '处理中',
  ready: '待提交',
  preview: '仅预览',
  skipped: '已跳过',
  failed: '失败',
  pending: '待核验',
  verified: '已受理',
  passed: '申诉通过',
  rejected: '未通过',
}
watch([query, status], () => emit('filter', { q: query.value.trim(), status: status.value }))
</script>
<template>
  <div class="filter">
    <input v-model="query" type="search" placeholder="查找店铺或订单号" />
    <select v-model="status">
      <option value="">全部状态</option>
      <option v-for="(label, key) in labels" :value="key">{{ label }}</option>
    </select>
  </div>
  <p v-if="meta.pending">有提交结果尚未核验的订单。请选择同一店铺运行「同步申诉结果」，请勿重复提交。</p>
  <table>
    <thead>
      <tr>
        <th>店铺 / 订单号</th>
        <th>状态</th>
        <th>原因 / 说明</th>
        <th>凭证</th>
        <th>执行记录</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="{ id, data: d, run_id, created } in records" :key="id">
        <td>
          {{ d.shop }}<small>{{ d.order_id }}</small>
        </td>
        <td>
          <em
            :class="{
              completed: ['verified', 'passed'].includes(d.status),
              failed: ['failed', 'rejected'].includes(d.status),
            }"
            >{{ labels[d.status] }}</em><small>{{ d.mode }}</small>
        </td>
        <td class="summary">
          {{ d.reason }} {{ d.summary }}<small>{{ d.message }}</small>
        </td>
        <td>{{ d.pictures ? d.pictures + ' 张' : '—' }}<small v-if="d.chat_empty">未查到聊天</small></td>
        <td>
          #{{ run_id }} · {{ date(created) }}<small v-if="d.sync_run">同步 #{{ d.sync_run }}</small>
        </td>
      </tr>
    </tbody>
  </table>
</template>
<style scoped>
.filter {
  display: flex;
  gap: 12px;
  margin: 0 20px 12px;
}
.summary {
  max-width: 340px;
  overflow-wrap: anywhere;
}
</style>

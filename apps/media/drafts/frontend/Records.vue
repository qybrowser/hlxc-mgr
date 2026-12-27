<script setup lang="ts">
import { watch, ref } from 'vue'
import { date, type Row, type RecordFilters } from '../../../../shared/ui/api'
defineProps<{ records: Row[]; meta: { states?: string[] } }>()
const emit = defineEmits<{ filter: [RecordFilters] }>()
const keyword = ref(''),
  status = ref('')
watch([keyword, status], () => emit('filter', { q: keyword.value, status: status.value }))
const links: Record<string, string> = {
  xiaohongshu: 'https://creator.xiaohongshu.com/new/note-manager',
  douyin: 'https://creator.douyin.com/creator-micro/content/manage',
}
</script>
<template>
  <div class="split filters">
    <input v-model.trim="keyword" placeholder="搜索标题、正文或账号" /><select v-model="status">
      <option value="">全部结果</option>
      <option v-for="s in meta.states">{{ s }}</option>
    </select>
  </div>
  <table>
    <thead>
      <tr>
        <th>账号 / 执行</th>
        <th>作品</th>
        <th>结果</th>
        <th>完成时间</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="{ id, data: d, run_id, created } in records" :key="id">
        <td>
          {{ d.目标账号
          }}<small
            >{{ d.目标平台 === 'douyin' ? '抖音' : d.目标平台 === 'xiaohongshu' ? '小红书' : d.目标平台 }} ·
            #{{ run_id }}</small
          >
        </td>
        <td>
          <details>
            <summary>{{ d.标题 }}</summary>
            <p>{{ d.正文 }}</p>
            <p>{{ d.话题 }}</p>
          </details>
          <small>{{ d.类型 || '文本' }} · {{ d.字数 }} 字</small>
        </td>
        <td>
          <em :class="['未提交', '准备失败', '待核验'].includes(d.状态) ? 'failed' : 'completed'">{{
            d.状态
          }}</em><small>{{ d.说明 }}</small>
          <a
            v-if="links[d.目标平台] && d.状态 !== '待审核'"
            :href="links[d.目标平台]"
            target="_blank"
            rel="noopener noreferrer"
            >创作后台</a
          >
        </td>
        <td>{{ date(created) }}</td>
      </tr>
    </tbody>
  </table>
</template>
<style scoped>
.filters {
  padding: 12px 20px;
}
summary,
a {
  cursor: pointer;
  color: #087d74;
}
p {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-width: 450px;
}
small {
  display: block;
}
</style>

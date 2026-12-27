<script setup lang="ts">
import { date, type State } from '../../shared/ui/api'
defineProps<{ s: State; change: (path: string) => void }>()
</script>
<template>
  <section>
    <h3>设备与执行能力</h3>
    <table>
      <thead>
        <tr>
          <th>设备</th>
          <th>连接状态</th>
          <th>最后在线</th>
          <th>流程版本匹配</th>
          <th>管理</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="d in s.devices">
          <td>{{ d.name }}</td>
          <td>
            <em :class="{ completed: d.enabled && s.time - d.seen < 30 }">{{
              !d.enabled ? '停用' : d.enabled && s.time - d.seen < 30 ? '在线' : '离线'
            }}</em>
          </td>
          <td>{{ date(d.seen) }}</td>
          <td>
            <details>
              <summary>
                {{ s.modules.filter((m) => m.revision === d.capabilities[m.id]).length }} /
                {{ s.modules.length }} 个流程
              </summary>
              <p v-for="m in s.modules">
                {{ m.name }} · {{ d.capabilities[m.id] === m.revision ? '已匹配' : '缺失或版本不符' }}
              </p>
              <p v-for="(msg, k) in d.issues" class="error">{{ k }} {{ msg }}</p>
            </details>
          </td>
          <td>
            <button class="link" @click="change('devices/' + d.id + '/toggle')">
              {{ d.enabled ? '停用' : '启用' }}
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    <div class="empty" v-if="!s.devices.length">还没有设备，请先添加设备。</div>
  </section>
</template>

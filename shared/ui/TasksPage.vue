<script setup lang="ts">
import PagedList from './PagedList.vue'
import { date, type Task, type State } from './api'
defineEmits<{ edit: [task: Task] }>()
const props = defineProps<{ s: State; change: (path: string) => void; notify: (msg: string) => void }>()
const accountName = (id: number) => props.s.accounts.find((a) => a.id === id)?.name || '—'
const moduleFor = (id: string) => props.s.modules.find((m) => m.id === id)
function runTask(t: Task) {
  if (t.workflow === 'media.drafts' && t.params.online && t.params.submit) {
    if (
      !confirm('确认向 ' + t.accounts.map(accountName).join('、') + ' 正式发布《' + t.params.title + '》？')
    )
      return
  }
  props.change('tasks/' + t.id + '/run')
}
function upgrade(id: number, workflow: string) {
  const mod = moduleFor(workflow)
  if (!mod) return props.notify('请先恢复此流程模块')
  if (
    confirm(
      '确认将任务绑定到 ' +
        mod.name +
        ' v' +
        mod.version +
        '（' +
        mod.revision.slice(0, 8) +
        '）？系统将重新校验参数。'
    )
  )
    props.change('tasks/' + id + '/upgrade')
}
</script>
<template>
  <section>
    <PagedList :total="s.tasks.length" label="任务管理" v-slot="{ start, end }">
      <table>
        <thead>
          <tr>
            <th>任务 / 模板</th>
            <th>账号</th>
            <th>执行计划</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="t in s.tasks.slice(start, end)" :key="t.id">
            <td>
              {{ t.name }}<small>{{ t.workflow }} · {{ t.version }}</small>
            </td>
            <td>{{ t.accounts.map(accountName).join('、') }}</td>
            <td>
              {{
                t.mode === 'once'
                  ? '定时一次'
                  : t.mode === 'interval'
                    ? '每 ' + t.interval + ' 分钟'
                    : '手动执行'
              }}<small v-if="t.due">下次 {{ date(t.due) }}</small>
            </td>
            <td>
              <em :class="{ completed: t.enabled }">{{ t.enabled ? '启用' : '停用' }}</em>
            </td>
            <td>
              <button
                type="button"
                class="link"
                :disabled="
                  !moduleFor(t.workflow) ||
                  s.runs.some(
                    (r) => r.task_id === t.id && ['queued', 'running', 'stopping', 'uncertain'].includes(r.status)
                  )
                "
                @click="$emit('edit', t)"
              >
                编辑
              </button>
              <button
                class="link"
                v-if="moduleFor(t.workflow)?.revision !== t.revision"
                @click="upgrade(t.id, t.workflow)"
              >
                确认绑定新版
              </button>
              <button v-else class="link" :disabled="!t.enabled" @click="runTask(t)">
                {{
                  t.workflow === 'media.drafts' && t.params.online && t.params.submit
                    ? '一键发布'
                    : '立即运行'
                }}
              </button>
              <button class="link" @click="change('tasks/' + t.id + '/toggle')">
                {{ t.enabled ? '停用' : '启用' }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </PagedList>
    <div class="empty" v-if="!s.tasks.length">还没有任务，选择流程模板创建一个任务。</div>
  </section>
</template>

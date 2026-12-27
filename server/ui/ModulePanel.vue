<script setup lang="ts">
// Order and enable installed templates. Clients list only enabled templates, in this order.
import { computed, ref, watch } from 'vue'
import { ArrowDown, ArrowUp, RotateCcw } from 'lucide-vue-next'
import { api, type State } from '../../shared/ui/api'
import { industryMembers } from '../../shared/ui/industries'
import PlatformIcons from '../../shared/ui/PlatformIcons.vue'

const props = defineProps<{ state: State }>()
const emit = defineEmits<{ reload: []; notice: [string] }>()
type Item = { id: string; name: string; version: string; platforms: string[]; enabled: boolean }
const snapshot = () =>
  props.state.modules.map((m) => ({
    id: m.id,
    name: m.name,
    version: m.version,
    platforms: m.platforms,
    enabled: m.enabled,
  }))
const items = ref<Item[]>(snapshot())
const key = (list: Item[]) => JSON.stringify(list.map((i) => [i.id, i.enabled]))
const saved = ref(key(items.value))
const dirty = computed(() => key(items.value) !== saved.value)
// A background refresh must not wipe unsaved changes.
watch(
  () => props.state.modules,
  () => {
    if (!dirty.value) {
      items.value = snapshot()
      saved.value = key(items.value)
    }
  }
)
const busy = ref(false)
const industries = (id: string) =>
  props.state.dictionary
    .filter((e) => e.category === 'industry' && e.enabled && industryMembers(e).includes(id))
    .map((e) => e.name)
    .join(' · ') || '未分类'
const tasks = (id: string) => props.state.tasks.filter((t) => t.workflow === id).length
function move(i: number, step: number) {
  const list = [...items.value]
  const [item] = list.splice(i, 1)
  list.splice(i + step, 0, item)
  items.value = list
}
function reset() {
  items.value = snapshot()
}
async function save() {
  busy.value = true
  try {
    await api('modules/settings', { items: items.value.map((i) => ({ workflow: i.id, enabled: i.enabled })) })
    saved.value = key(items.value)
    emit('notice', '已保存模板顺序和启用状态')
    emit('reload')
  } catch (e: any) {
    emit('notice', e.message)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="row panel-head">
    <p>
      停用的模板不在客户端和流程模板页显示，也不能新建任务；已有任务照常执行。顺序从上到下即客户端的展示顺序。
    </p>
    <div class="split">
      <button class="outline" :disabled="!dirty || busy" @click="reset"><RotateCcw />还原</button>
      <button :disabled="!dirty || busy" @click="save">{{ busy ? '正在保存…' : '保存' }}</button>
    </div>
  </div>
  <section>
    <table>
      <thead>
        <tr>
          <th>顺序</th>
          <th>流程模板</th>
          <th>平台</th>
          <th>行业</th>
          <th>任务数</th>
          <th>启用</th>
          <th>调整</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(m, i) in items" :key="m.id" :class="{ off: !m.enabled }">
          <td class="num">{{ i + 1 }}</td>
          <td>
            {{ m.name }}<small>{{ m.id }} · v{{ m.version }}</small>
          </td>
          <td><PlatformIcons :codes="m.platforms" :names="state.platforms" /></td>
          <td>{{ industries(m.id) }}</td>
          <td class="num">{{ tasks(m.id) }}</td>
          <td>
            <label class="inline"
              ><input type="checkbox" v-model="m.enabled" />{{ m.enabled ? '启用' : '停用' }}</label
            >
          </td>
          <td class="moves">
            <button class="plain" title="上移" :disabled="i === 0" @click="move(i, -1)"><ArrowUp /></button>
            <button class="plain" title="下移" :disabled="i === items.length - 1" @click="move(i, 1)">
              <ArrowDown />
            </button>
          </td>
        </tr>
        <tr v-if="!items.length">
          <td colspan="7" class="empty">暂无已安装模板</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>
<style scoped>
.panel-head {
  flex-wrap: wrap;
  margin: -4px 0 16px;
}
.num {
  width: 64px;
  font-variant-numeric: tabular-nums;
}
small {
  margin-top: 4px;
  overflow-wrap: anywhere;
}
tr.off td {
  color: #8899a6;
}
.moves {
  white-space: nowrap;
}
td {
  --icon-size: 22px;
}
</style>

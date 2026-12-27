<script setup lang="ts">
import { defineAsyncComponent, computed, reactive, ref, watch } from 'vue'
import RecordPicker from './RecordPicker.vue'
import MultiPicker from './MultiPicker.vue'
import TreePicker from './TreePicker.vue'
import { api, type Task, type Module, type Preset, type State } from './api'
const props = defineProps<{ state: State; choices?: Module[]; initial?: Preset; editing?: boolean }>()
const emit = defineEmits<{ done: [message: string] }>()
// Disabled templates are not offered, except the one an existing task already uses.
const choices = computed(
  () => props.choices || props.state.modules.filter((m) => m.enabled || m.id === props.initial?.workflow)
)
const chosen = ref(props.initial?.workflow || choices.value[0]?.id)
const flow = computed(() => choices.value.find((m) => m.id === chosen.value)!)
const custom = Object.entries(import.meta.glob('../../apps/*/*/frontend/TaskFields.vue')).reduce(
  (all, [path, load]) => {
    all[path.split('/').slice(-4, -2).join('.')] = defineAsyncComponent(load as any)
    return all
  },
  {} as Record<string, any>
)
const trees = import.meta.glob<Record<string, Record<string, string[] | Record<string, string[]>>>>(
  '../../apps/*/*/frontend/filters.json',
  { eager: true, import: 'default' }
)
const groups = computed(
  () => trees['../../apps/' + chosen.value.replace('.', '/') + '/frontend/filters.json'] || {}
)
const catalogOnly = computed(() => {
  const options = groups.value._options
  return Array.isArray(options?.catalogOnly) ? options.catalogOnly : []
})
const accounts = computed(() =>
  props.state.accounts.filter(
    (a) =>
      flow.value.platforms.includes(a.platform) &&
      (!flow.value.requires_login ||
        (props.state.login_platforms.includes(a.platform) &&
          props.state.browsers.some((b) => b.account_id === a.id && b.desired !== 'delete') &&
          (['xiaohongshu', 'douyin'].includes(a.platform)
            ? /^[\w-]{6,120}$/.test(a.external_id) && a.external_id !== 'local-63303'
            : /^[1-9]\d*$/.test(a.external_id))))
  )
)
const form = reactive({
  name: '',
  accounts: [] as number[],
  params: {} as Record<string, any>,
  mode: 'manual',
  interval: 60,
})
const fieldsBusy = ref(false)
const when = ref(''),
  error = ref(''),
  busy = ref(false)
const hasRecord = computed(() => Object.values(flow.value.params).some((p) => p.type === 'record'))
watch(
  () => [flow.value.id, flow.value.revision].join(':'),
  () => {
    const m = flow.value
    form.name = m.name
    form.accounts = []
    form.params = Object.fromEntries(
      Object.entries(m.params).map(([k, p]) => [k, Array.isArray(p.default) ? [...p.default] : p.default])
    )
    error.value = ''
  },
  { immediate: true }
)
if (props.initial) {
  form.name = props.initial.name
  Object.assign(form.params, JSON.parse(JSON.stringify(props.initial.params)))
  if (props.editing) {
    const task = props.initial as Task
    form.accounts = [...task.accounts]
    form.mode = task.mode
    form.interval = task.interval
    if (task.mode === 'once') {
      if (task.due && task.due > props.state.time) {
        const d = new Date(task.due * 1000)
        when.value = new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
      } else form.mode = 'manual'
    }
  }
}
const combinations = computed(() =>
  Object.entries(flow.value.params).reduce(
    (n, [k, p]) => n * (p.type === 'multi' ? form.params[k]?.length || 1 : 1),
    1
  )
)
// Only the desktop client can browse the executing PC; in the web console the path is typed in.
const folderPicker = !!(window as any).pywebview?.api?.choose_folder
async function pickFolder(key: string) {
  error.value = ''
  const result = await (window as any).pywebview.api.choose_folder()
  if (result?.error) error.value = result.error
  else if (result?.path) form.params[key] = result.path
}
async function save(preset: boolean) {
  if (busy.value || fieldsBusy.value) return
  busy.value = true
  error.value = ''
  try {
    const base = {
      workflow: flow.value.id,
      revision: flow.value.revision,
      name: form.name,
      params: form.params,
    }
    if (
      !preset &&
      base.workflow === 'media.drafts' &&
      form.params.online &&
      form.params.submit &&
      form.mode !== 'manual' &&
      !confirm('该计划到期时会自动向已选账号正式发布。确认保存？')
    )
      return
    if (preset) await api('presets', base)
    else
      await api(props.editing ? 'tasks/' + (props.initial as Task).id + '/edit' : 'tasks', {
        ...form,
        ...base,
        due: form.mode === 'once' ? Math.floor(Date.parse(when.value) / 1000) : null,
      })
    emit('done', preset ? '已保存参数预设' : props.editing ? '任务已修改' : '任务已创建')
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <form @submit.prevent="save(false)">
    <label
      >流程模板<select :disabled="editing || fieldsBusy" v-model="chosen">
        <option v-for="m in choices" :key="m.id" :value="m.id">{{ m.name }} · v{{ m.version }}</option>
      </select></label
    >
    <p>{{ flow.description }}</p>
    <label>任务名称<input required maxlength="80" v-model.trim="form.name" /></label>
    <p v-if="flow.requires_login">运行前会打开对应浏览器并核对登录身份。若登录已失效，请在设备端手动登录。</p>
    <component
      v-if="custom[chosen]"
      :is="custom[chosen]"
      @busy="fieldsBusy = $event"
      :state="state"
      :accounts="accounts"
      :form="form"
      :flow="flow"
    />
    <template v-else>
      <b>{{ flow.requires_login ? '执行账号' : '业务数据归属' }}{{ hasRecord ? ' · 请选择一个账号' : '' }}</b>
      <div class="checks">
        <label v-for="account in accounts" class="inline"
          ><input type="checkbox" :value="account.id" v-model="form.accounts" />
          {{ state.platforms[account.platform] }} · {{ account.name }}
          <small>{{ state.devices.find((d) => d.id === account.device_id)?.name }}</small>
        </label>
        <p v-if="!accounts.length">
          请先到账号管理添加{{ flow.platforms.map((code) => state.platforms[code]).join('、') }}账号。
        </p>
      </div>
      <h4>流程参数</h4>
      <template v-for="(p, key) in flow.params" :key="chosen + key">
        <TreePicker
          v-if="p.type === 'multi' && groups[key]"
          :param="p"
          :groups="groups[key]"
          :catalog-only="catalogOnly.includes(String(key))"
          v-model="form.params[key]"
        />
        <MultiPicker v-else-if="p.type === 'multi'" :param="p" v-model="form.params[key]" />
        <RecordPicker
          v-else-if="p.type === 'record'"
          :source="p.source"
          :label="p.label"
          :account="form.accounts.length === 1 ? form.accounts[0] : undefined"
          v-model="form.params[key]"
        />
        <label v-else :class="{ inline: p.type === 'switch' }">
          {{ p.label }}
          <textarea
            v-if="p.type === 'textarea'"
            rows="4"
            :required="p.required"
            v-model="form.params[key]"
          ></textarea>
          <input
            v-else-if="p.type === 'number'"
            type="number"
            :min="p.min"
            :max="p.max"
            required
            v-model.number="form.params[key]"
          />
          <input v-else-if="p.type === 'switch'" type="checkbox" v-model="form.params[key]" />
          <select v-else-if="p.type === 'select'" required v-model="form.params[key]">
            <option v-for="c in p.choices">{{ c }}</option>
          </select>
          <span v-else-if="p.type === 'folder'" class="folder">
            <input
              v-model.trim="form.params[key]"
              :required="p.required"
              placeholder="执行电脑上的文件夹路径，如 D:\商品\保温杯\主图"
            />
            <button v-if="folderPicker" type="button" class="outline" @click="pickFolder(String(key))">
              选择…
            </button>
          </span>
          <input v-else v-model="form.params[key]" :required="p.required" />
        </label>
      </template>
      <p
        v-if="Object.values(flow.params).some((p) => p.type === 'multi')"
        :class="{ error: combinations > 100 }"
      >
        每个账号将依次搜索 {{ combinations }} 组条件，未选条件沿用网站默认值。每次最多 100 组。
      </p>
    </template>
    <h4>执行计划</h4>
    <div class="split">
      <select v-model="form.mode">
        <option value="manual">手动执行</option>
        <option value="once">定时一次</option>
        <option value="interval">间隔执行</option>
      </select>
      <input v-if="form.mode === 'once'" type="datetime-local" required v-model="when" />
      <label class="inline" v-if="form.mode === 'interval'"
        >每 <input type="number" required min="1" max="525600" v-model.number="form.interval" /> 分钟</label
      >
    </div>
    <span v-if="error" class="error">{{ error }}</span>
    <footer>
      <button v-if="!state.device" class="outline" type="button" @click="save(true)">保存参数预设</button>
      <button
        :disabled="
          busy ||
          fieldsBusy ||
          combinations > 100 ||
          !form.accounts.length ||
          (hasRecord && form.accounts.length !== 1)
        "
      >
        {{ editing ? '保存修改' : '创建任务' }}
      </button>
    </footer>
  </form>
</template>
<style scoped>
.folder {
  display: flex;
  gap: 8px;
}
.folder input {
  flex: 1;
}
</style>

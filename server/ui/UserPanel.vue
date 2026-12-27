<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { api, date, type State, type LoginUser } from '../../shared/ui/api'
const props = defineProps<{ state: State }>()
const list = ref<(LoginUser & { enabled: boolean; last_login: number | null })[]>([])
const current = ref<LoginUser>()
const title = ref(''),
  name = ref(''),
  password = ref(''),
  role = ref('server'),
  device = ref(0)
const error = ref(''),
  busy = ref(false)
const free = computed(() =>
  props.state.devices.filter((d) => d.enabled && !list.value.some((u) => u.device_id === d.id))
)
async function load() {
  try {
    list.value = await api('users')
  } catch (e: any) {
    error.value = e.message
  }
}
onMounted(load)
function open(user?: LoginUser) {
  current.value = user
  name.value = user?.username || ''
  password.value = error.value = ''
  role.value = 'server'
  device.value = free.value[0]?.id || 0
  title.value = user ? '重置密码' : '添加用户'
}
async function submit(path: string, body: unknown) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api(path, body)
    title.value = ''
    password.value = ''
    await load()
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
function close() {
  title.value = ''
  password.value = ''
}
function save() {
  if (current.value) return submit('users/' + current.value.id + '/reset', { password: password.value })
  submit('users', {
    username: name.value,
    password: password.value,
    user_type: role.value,
    device_id: role.value === 'client' ? device.value : null,
  })
}
</script>
<template>
  <div class="row" style="margin-bottom: 16px">
    <p>服务端用户管理所有设备。客户端用户仅可操作绑定的设备。</p>
    <button @click="open()"><Plus />添加用户</button>
  </div>
  <div class="warning" v-if="error && !title">{{ error }}</div>
  <section>
    <table>
      <thead>
        <tr>
          <th>用户名</th>
          <th>登录入口</th>
          <th>绑定设备</th>
          <th>最近登录</th>
          <th>状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="u in list" :key="u.id">
          <td>{{ u.username }}</td>
          <td>{{ u.user_type === 'client' ? '客户端' : '服务端' }}</td>
          <td>{{ state.devices.find((d) => d.id === u.device_id)?.name || '—' }}</td>
          <td>{{ date(u.last_login) }}</td>
          <td>
            <em :class="{ completed: u.enabled }">{{ u.enabled ? '正常' : '已停用' }}</em>
          </td>
          <td v-if="u.id === state.user.id">当前用户</td>
          <td v-else>
            <button class="link" @click="open(u)">重置密码</button
            ><button class="link" :disabled="busy" @click="submit('users/' + u.id + '/toggle', null)">
              {{ u.enabled ? '停用' : '启用' }}
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
  <div v-if="title" class="shade">
    <div class="dialog" role="dialog">
      <div class="row">
        <h2>{{ title }}</h2>
        <button class="plain" @click="close"><X /></button>
      </div>
      <form @submit.prevent="save">
        <label
          >用户名<input autocomplete="off" v-model.trim="name" :disabled="!!current" required maxlength="64"
        /></label>
        <template v-if="!current">
          <label
            >用户类型<select v-model="role">
              <option value="server">服务端</option>
              <option value="client">客户端</option>
            </select></label
          >
          <label v-if="role === 'client'"
            >绑定设备<select v-model="device" required>
              <option v-for="d in free" :value="d.id">{{ d.name }}</option>
            </select></label
          >
          <p v-if="role === 'client' && !free.length">暂无未绑定设备。新增设备时可以一并创建客户端用户。</p>
        </template>
        <label
          >新密码<input
            required
            autocomplete="new-password"
            type="password"
            v-model="password"
            minlength="10"
            maxlength="128"
            placeholder="至少 10 个字符"
        /></label>
        <p v-if="current">重置后，此用户需要重新登录。</p>
        <div class="warning" v-if="error">{{ error }}</div>
        <footer><button :disabled="busy || (!current && role === 'client' && !device)">保存</button></footer>
      </form>
    </div>
  </div>
</template>

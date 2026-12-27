<script setup lang="ts">
import { ref } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { api } from '../../shared/ui/api'
const emit = defineEmits<{ done: [] }>()
const opened = ref(false),
  name = ref(''),
  username = ref(''),
  password = ref(''),
  error = ref(''),
  busy = ref(false)
function close() {
  opened.value = false
  password.value = username.value = name.value = error.value = ''
}
async function save() {
  if (busy.value) return
  busy.value = true
  try {
    await api('devices', { name: name.value, username: username.value, password: password.value })
    close()
    emit('done')
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <button @click="opened = true"><Plus />添加设备</button>
  <div v-if="opened" class="shade">
    <div class="dialog" role="dialog">
      <div class="row">
        <h2>添加设备</h2>
        <button class="plain" :disabled="busy" @click="close"><X /></button>
      </div>
      <form @submit.prevent="save">
        <label>设备名称<input required v-model.trim="name" maxlength="80" /></label>
        <label
          >客户端用户名<input required v-model.trim="username" autocomplete="off" maxlength="64"
        /></label>
        <label
          >客户端登录密码<input
            type="password"
            required
            autocomplete="new-password"
            minlength="10"
            maxlength="128"
            placeholder="至少 10 个字符"
            v-model="password"
        /></label>
        <p v-if="error" class="warning">{{ error }}</p>
        <footer><button :disabled="busy">保存</button></footer>
      </form>
    </div>
  </div>
</template>

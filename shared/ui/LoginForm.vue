<script setup lang="ts">
import { ref } from 'vue'
import { ArrowRight } from 'lucide-vue-next'
import { client } from './api'
defineProps<{ busy: boolean; error: string; retry: boolean }>()
const emit = defineEmits<{ login: [string, string]; retry: [] }>()
const username = ref(''),
  password = ref('')
function signIn() {
  emit('login', username.value, password.value)
  password.value = ''
}
</script>
<template>
  <div class="login">
    <form @submit.prevent="signIn" :class="{ desktop: client }">
      <div class="row">
        <img class="mark" src="./brand.svg" alt="" />
        <span class="role">{{ client ? '桌面客户端' : '服务端管理' }}</span>
      </div>
      <h1>智能运营工作台</h1>
      <p>{{ client ? '使用绑定设备的客户端账号登录' : '使用服务端账号登录管理后台' }}</p>
      <label
        >用户名<input
          required
          autofocus
          autocomplete="username"
          v-model.trim="username"
          maxlength="64"
          placeholder="请输入用户名"
      /></label>
      <label
        >密码<input
          required
          type="password"
          autocomplete="current-password"
          maxlength="128"
          v-model="password"
          placeholder="请输入密码"
      /></label>
      <span class="error" v-if="error">{{ error }}</span>
      <button v-if="retry" class="link" type="button" :disabled="busy" @click="emit('retry')">
        重新恢复登录
      </button>
      <button :disabled="busy">
        {{ busy ? '登录中…' : client ? '登录客户端' : '登录服务端' }}<ArrowRight :size="17" />
      </button>
    </form>
  </div>
</template>

<script setup lang="ts">
import { SquarePen } from 'lucide-vue-next'
import type { Account } from './api'

defineProps<{ account?: Account; disabled: boolean }>()
defineEmits<{ rename: [account: Account] }>()
</script>

<template>
  <button
    v-if="account"
    class="link account-label"
    title="修改账号名称"
    :aria-label="'修改账号名称，' + account.name"
    :disabled="disabled"
    @click="$emit('rename', account)"
  >
    <b>{{ account.name }}</b><SquarePen />
  </button>
  <b v-else>等待登录识别</b>
</template>

<style scoped>
.account-label {
  display: inline-flex;
  padding: 0;
  gap: 6px;
  text-align: left;
  color: inherit;
  white-space: normal;
  max-width: 100%;
}
.account-label b {
  overflow-wrap: anywhere;
}
.account-label:hover b {
  text-decoration: underline;
}
.account-label svg {
  color: #08796f;
  flex: none;
  width: 15px;
  height: 15px;
}
</style>

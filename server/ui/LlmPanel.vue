<script setup lang="ts">
// 系统管理 → 大模型设置. The saved key never comes back; only its last four characters are shown.
import { computed, onMounted, ref } from 'vue'
import { Bot } from 'lucide-vue-next'
import { api } from '../../shared/ui/api'

type Provider = { id: string; name: string; base_url: string; model: string; keyless: boolean }
const emit = defineEmits<{ notice: [message: string] }>()
const providers = ref<Provider[]>([])
const saved = ref({ provider: '', key: '' })
const form = ref({ provider: 'deepseek', base_url: '', model: '', api_key: '', proxy: '' })
const busy = ref(false),
  error = ref('')
const preset = computed(() => providers.value.find((p) => p.id === form.value.provider))
const keepsKey = computed(() => saved.value.key && saved.value.provider === form.value.provider)

function load(data: any) {
  providers.value = data.providers
  saved.value = { provider: data.provider, key: data.key }
  form.value = { provider: data.provider, base_url: data.base_url, model: data.model, api_key: '', proxy: data.proxy }
}
onMounted(async () => {
  try {
    load(await api('settings/llm'))
  } catch (e: any) {
    error.value = e.message
  }
})
function pick() {
  const p = preset.value
  if (p) Object.assign(form.value, { base_url: p.base_url, model: p.model, api_key: '' })
}
async function run(task: () => Promise<string>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    emit('notice', await task())
  } catch (e: any) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
const save = () =>
  run(async () => {
    load(await api('settings/llm', form.value))
    return '已保存大模型设置'
  })
const test = () =>
  run(async () => {
    load(await api('settings/llm', form.value))
    const result = await api('settings/llm/test', {})
    return '连接正常 · ' + result.model
  })
</script>
<template>
  <section class="info llm">
    <h3><Bot />大模型设置</h3>
    <p>文案生成、评论意向识别、申诉建议和数据洞察使用这里的模型。Key 只保存在服务端数据库，不会下发到设备。</p>
    <form @submit.prevent="save">
      <label
        >服务商
        <select v-model="form.provider" @change="pick">
          <option v-for="p in providers" :value="p.id">{{ p.name }}</option>
        </select>
      </label>
      <label
        >接口地址（OpenAI 兼容）<input
          v-model.trim="form.base_url"
          :required="form.provider === 'custom'"
          :placeholder="preset?.base_url || 'https://example.com/v1'"
      /></label>
      <label
        >模型名称<input v-model.trim="form.model" required :placeholder="preset?.model || '按服务商控制台填写'"
      /></label>
      <label v-if="!preset?.keyless"
        >API Key<input
          type="password"
          autocomplete="off"
          v-model.trim="form.api_key"
          :placeholder="keepsKey ? '已保存 ' + saved.key + '，留空不修改' : '粘贴服务商控制台创建的 Key'"
      /></label>
      <label
        >代理地址（可选）<input v-model.trim="form.proxy" placeholder="如 http://127.0.0.1:7890，访问海外模型时使用"
      /></label>
      <div class="warning" v-if="error">{{ error }}</div>
      <footer>
        <button class="outline" type="button" :disabled="busy" @click="test">保存并测试</button>
        <button :disabled="busy">保存</button>
      </footer>
    </form>
  </section>
</template>
<style scoped>
.llm form {
  width: min(560px, 100%);
}
.llm h3 {
  display: flex;
  align-items: center;
  gap: 8px;
}
.llm footer {
  display: flex;
  gap: 10px;
}
</style>

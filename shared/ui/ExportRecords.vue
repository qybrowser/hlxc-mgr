<script setup lang="ts">
import { ref } from 'vue'
import { Download } from 'lucide-vue-next'
import { apiResponse, client } from './api'

const props = defineProps<{ workflow: string; name: string; disabled: boolean }>()
const saving = ref(false)
const message = ref('')
const failed = ref(false)

async function save() {
  if (saving.value) return
  saving.value = true
  message.value = ''
  failed.value = false
  try {
    const bridge = (window as any).pywebview?.api
    if (client && (bridge || new URLSearchParams(location.search).has('desktop'))) {
      if (!bridge?.export_records) throw new Error('请重启桌面客户端')
      const result = await bridge.export_records(props.workflow)
      if (result.status === 401) window.dispatchEvent(new Event('session-expired'))
      if (result.error) throw new Error(result.error)
      if (result.cancelled) return
      message.value = '已保存 · ' + result.path
    } else {
      const now = new Date()
      const stamp = new Date(now.getTime() - now.getTimezoneOffset() * 60000)
        .toISOString()
        .slice(0, 19)
        .replace(/[-:]/g, '')
        .replace('T', '_')
      const handle = await (window as any).showSaveFilePicker?.({
        suggestedName: props.name + '_' + stamp + '.zip',
        types: [{ description: 'ZIP 压缩包', accept: { 'application/zip': ['.zip'] } }],
        excludeAcceptAllOption: true,
      })
      const response = await apiResponse('records/' + props.workflow + '/export.zip', {})
      if (handle && response.body) {
        const out = await handle.createWritable()
        await response.body.pipeTo(out)
        message.value = '已保存 · ' + handle.name
        return
      }
      const name = response.headers.get('content-disposition')?.split("UTF-8''")[1]
      const link = document.createElement('a')
      link.download = name ? decodeURIComponent(name) : props.workflow + '.zip'
      const url = URL.createObjectURL(await response.blob())
      link.href = url
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 60000)
      message.value = '已发起下载 · ' + link.download
    }
  } catch (e: any) {
    if (e.name === 'AbortError') return
    failed.value = true
    message.value = e.message || '导出失败，请重试'
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <button
    class="outline export"
    title="导出整个模块的原始数据（ZIP）"
    :disabled="disabled || saving"
    @click="save"
  >
    <Download />{{ saving ? '导出中…' : '导出' }}
  </button>
  <small v-if="message" role="status" :class="{ failed }">{{ message }}</small>
</template>
<style scoped>
.export {
  padding: 7px 12px;
}
small {
  order: 1;
  color: var(--teal);
  overflow-wrap: anywhere;
}
.failed {
  color: #b42318;
}
</style>

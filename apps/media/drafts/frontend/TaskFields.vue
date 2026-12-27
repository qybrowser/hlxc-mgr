<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { primary as onlinePlatforms } from './platforms.json'
import { api, type Account, type State, type Module } from '../../../../shared/ui/api'
const emit = defineEmits<{ busy: [value: boolean] }>()
const props = defineProps<{
  state: State
  accounts: Account[]
  form: { params: Record<string, any>; accounts: number[]; mode: string }
  flow: Module
}>()
const p = computed(() => props.form.params)
const mode = computed({
  get: () =>
    !p.value.online ? 'local' : p.value.submit ? 'publish' : p.value.draft ? 'draft' : 'preview',
  set: (value: string) => {
    p.value.online = value !== 'local'
    p.value.submit = value === 'publish'
    p.value.draft = value === 'draft'
    if (value === 'draft' || value === 'local') p.value.schedule = ''
    props.form.accounts = props.form.accounts.filter((id) => available.value.some((a) => a.id === id))
  },
})
// The platforms take "YYYY-MM-DD HH:MM"; <input type=datetime-local> uses "YYYY-MM-DDTHH:MM".
const timed = computed({
  get: () => !!p.value.schedule,
  set: (on: boolean) => (p.value.schedule = on ? local(new Date(Date.now() + 3 * 3600e3)) : ''),
})
const schedule = computed({
  get: () => p.value.schedule.replace(' ', 'T'),
  set: (v: string) => (p.value.schedule = v.replace('T', ' ').slice(0, 16)),
})
function local(d: Date) {
  const two = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`
}
const lead = computed(() => (dy.value ? 2 : 1))
const available = computed(() =>
  props.accounts.filter(
    (a) =>
      !p.value.online ||
      (onlinePlatforms.includes(a.platform) &&
        props.state.browsers.some(
          (b) => b.kernel === 'chrome' && b.account_id === a.id && b.desired !== 'delete'
        ))
  )
)
const platforms = computed(
  () => new Set(available.value.filter((a) => props.form.accounts.includes(a.id)).map((a) => a.platform))
)
const xhs = computed(() => platforms.value.has('xiaohongshu'))
const dy = computed(() => platforms.value.has('douyin'))
const maxTitle = computed(() =>
  p.value.online ? (dy.value && !xhs.value && p.value.kind !== '图文' ? 30 : 20) : 50000
)
const maxFiles = computed(() => (p.value.kind !== '图文' ? 1 : xhs.value ? 18 : 30))
const uploading = ref(''),
  error = ref('')
const names = computed(() => p.value.filenames.split('\n'))
function remove(i: number) {
  const files = [...names.value]
  files.splice(i, 1)
  p.value.filenames = files.join('\n')
  p.value.assets.splice(i, 1)
}
watch(
  () => p.value.kind,
  () => {
    p.value.assets = []
    p.value.filenames = ''
    error.value = ''
  }
)
async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return
  error.value = ''
  const data = p.value
  emit('busy', true)
  try {
    if (data.assets.length + files.length > maxFiles.value)
      throw new Error('当前最多上传 ' + maxFiles.value + ' 个文件')
    for (const [i, file] of files.entries()) {
      const ext = file.name.split('.').pop()?.toLowerCase() || ''
      if (
        !(
          data.kind === '视频'
            ? ['mp4', 'mov']
            : data.kind === '文本'
              ? ['jpg', 'jpeg', 'png']
              : ['jpg', 'jpeg', 'png', 'webp']
        ).includes(ext)
      )
        throw new Error('文件类型不匹配')
      uploading.value = '正在上传 ' + (i + 1) + ' / ' + files.length + ' · ' + file.name
      const result = await api('media/assets/' + ext, file)
      data.assets.push(result.id)
      data.filenames = [data.filenames, file.name.replace(/[\r\n]/g, '')].filter(Boolean).join('\n')
    }
  } catch (e: any) {
    error.value = e.message
  } finally {
    uploading.value = ''
    emit('busy', false)
  }
}
</script>
<template>
  <div class="split">
    <label
      >执行方式<select v-model="mode">
        <option value="local">仅保存到稿件库</option>
        <option value="preview">上传预览 · 不发布</option>
        <option value="draft">存为平台草稿</option>
        <option value="publish">正式发布</option>
      </select></label
    >
    <label
      >媒体类型<select v-model="p.kind" :disabled="!!uploading">
        <option v-for="k in flow.params.kind.choices">{{ k }}</option>
      </select></label
    >
  </div>
  <p v-if="p.online && p.kind === '文本'">
    小红书使用「写长文」，抖音使用「发布文章」。正文保留为文字。抖音文章需单独上传封面。
  </p>
  <p v-if="mode === 'preview'">
    会向已选平台上传素材并填写表单，平台可能自动存草稿。编辑器将保留，方便人工检查。
  </p>
  <p v-else-if="mode === 'draft'">填写完成后点击平台的「暂存离开」，稿件保存在各平台创作后台的草稿箱，不会发布。</p>
  <p v-else-if="mode === 'publish'" class="error">
    执行时将向所有勾选账号正式提交，请核对可见范围。支持手动或定时一次。
  </p>
  <b>{{ p.online ? '发布账号 · Chromium' : '稿件归属' }} · 已选 {{ form.accounts.length }}</b>
  <div class="checks">
    <label class="inline" v-for="a in available" :key="a.id"
      ><input type="checkbox" v-model="form.accounts" :value="a.id" />{{ state.platforms[a.platform] }} ·
      {{ a.name }}<small>{{ state.devices.find((d) => d.id === a.device_id)?.name }}</small></label
    >
    <p v-if="!available.length">请先在账号管理绑定小红书或抖音 Chromium 账号。</p>
  </div>
  <h4>共用内容</h4>
  <label
    >标题 · {{ p.title.length }} / {{ maxTitle }}<input v-model="p.title" required :maxlength="maxTitle"
  /></label>
  <label
    >正文 · {{ p.body.length }} 字<textarea
      required
      v-model="p.body"
      :maxlength="p.online ? (p.kind === '文本' ? 20000 : 1000) : 50000"
      rows="6"
      placeholder="两个平台共用同一份正文"
    ></textarea>
  </label>
  <label>话题<input v-model="p.topics" placeholder="以空格或逗号分隔，按 #话题 追加至正文" /></label>
  <div v-if="p.kind !== '文本' || dy">
    <label
      >{{
        p.kind === '文本'
          ? '抖音文章封面 · 1 张 jpg 或 png，推荐 3:4'
          : p.kind === '视频'
            ? '视频 · MP4 / MOV，最大 1 GB'
            : '图片 · 按列表顺序上传，每张最大 20 MB，最多 ' + maxFiles + ' 张'
      }}
      <input
        type="file"
        :disabled="!!uploading"
        :accept="
          p.kind === '视频' ? '.mp4,.mov' : p.kind === '文本' ? '.jpg,.jpeg,.png' : '.jpg,.jpeg,.png,.webp'
        "
        :multiple="p.kind === '图文'"
        @change="upload"
    /></label>
    <small>{{ uploading }}</small><span class="error" v-if="error">{{ error }}</span>
    <div v-for="(asset, i) in p.assets" :key="asset" class="files">
      {{ Number(i) + 1 }}. {{ names[Number(i)] || asset }}
      <button :disabled="!!uploading" type="button" class="link" @click="remove(Number(i))">移除</button>
    </div>
  </div>
  <template v-if="p.online">
    <div class="box">
      <b>发布设置 · 两个平台共用</b>
      <label
        >可见范围<select v-model="p.scope">
          <option v-for="v in flow.params.scope.choices">{{ v }}</option>
        </select></label
      >
      <template v-if="mode !== 'draft'">
        <label class="inline"><input type="checkbox" v-model="timed" />定时发布（由平台按时发出）</label>
        <label v-if="timed"
          >发布时间 · {{ lead }} 小时后、14 天内<input type="datetime-local" v-model="schedule" required
        /></label>
        <small v-if="timed && mode === 'preview'">预览时只填入定时时间，不会提交。</small>
      </template>
    </div>
    <div class="box" v-if="xhs">
      <b>小红书</b>
      <label class="inline" v-if="p.kind !== '视频'"
        ><input type="checkbox" v-model="p.xhs_copy" />允许正文复制</label
      >
      <template v-if="p.kind === '文本'"
        ><label
          >长文封面样式<select v-model="p.xhs_style">
            <option v-for="s in flow.params.xhs_style.choices">{{ s }}</option>
          </select></label
        ><label
          >长文简介<textarea
            v-model="p.xhs_intro"
            maxlength="1000"
            placeholder="选填，显示在长文分享页"
          ></textarea></label
      ></template>
      <details>
        <summary>需在平台编辑器设置</summary>
        原创和内容类型声明、合集、地点、群聊、引用笔记、投票、直播预告、路线及活动。{{
          p.kind === '文本'
            ? '长文可调整封面样式和配色。'
            : p.kind === '图文'
              ? '图文可选文件和封面。'
              : '视频可选封面、PK 封面和章节。'
        }}
      </details>
    </div>
    <div class="box" v-if="dy">
      <b>抖音</b>
      <label v-if="p.kind === '文本'"
        >文章摘要<input v-model="p.dy_summary" maxlength="30" placeholder="可选，最多 30 字"
      /></label>
      <label v-else class="inline"><input type="checkbox" v-model="p.dy_save" />允许保存作品</label>
      <details>
        <summary>需在平台编辑器设置</summary>
        封面、合集、自主声明、标签、位置、关联热点、官方活动。{{
          p.kind === '文本'
            ? '文章可选头图和配乐。'
            : p.kind === '图文'
              ? '图文可选音乐。'
              : '视频可选横竖封面、章节、付费和同步发布。'
        }}
      </details>
    </div>
    <p>
      「好友可见」在小红书对应「仅互关好友可见」。其他平台独有的选项请用上传预览手动设置，正式发布沿用平台默认值。
    </p>
  </template>
</template>
<style scoped>
.box {
  padding: 15px 18px;
  border: 1px solid #dbe5e8;
  border-radius: 10px;
  margin: 12px 0;
}
.box b,
summary {
  color: #087d74;
}
details {
  font-size: 14px;
  line-height: 1.65;
  color: #556b79;
}
summary {
  cursor: pointer;
}
.files {
  display: flex;
  align-items: center;
  gap: 8px;
  overflow-wrap: anywhere;
  padding: 6px;
}
</style>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Account, State, Module } from '../../../../shared/ui/api'
const props = defineProps<{
  state: State
  accounts: Account[]
  form: { params: Record<string, any>; accounts: number[] }
  flow: Module
}>()
const p = computed(() => props.form.params)
const xhs = computed(() => p.value.platform === '小红书')
const keywords = computed(() => p.value.source_type === '关键词')
const limit = computed(() => (keywords.value ? 10 : 50))
const lines = computed<string[]>(() =>
  p.value.sources
    .split(/\r?\n/)
    .map((s: string) => s.trim())
    .filter(Boolean)
)
const available = computed(() =>
  props.accounts.filter((a) => a.platform === (xhs.value ? 'xiaohongshu' : 'douyin'))
)
function browser(a: Account) {
  const env = props.state.browsers.find((b) => b.account_id === a.id)
  return [
    a.name,
    props.state.devices.find((d) => d.id === a.device_id)?.name,
    env?.kernel,
    env?.connected ? '已连接' : '运行时打开',
  ].join(' · ')
}
const filters = computed(() => ['sort', 'kind', 'published', 'scope', xhs.value ? 'location' : 'duration'])
function choices(k: string) {
  if (k === 'scope')
    return xhs.value ? ['不限', '已看过', '未看过', '已关注'] : ['不限', '关注的人', '最近看过', '还未看过']
  if (k === 'sort' && !xhs.value) return ['综合', '最新', '最多点赞']
  return props.flow.params[k].choices
}
watch(xhs, () => {
  props.form.accounts = []
  for (const k of ['sort', 'kind', 'published', 'scope', 'location', 'duration'])
    p.value[k] = props.flow.params[k].default
})
const show = ref(false)
const suggestions = computed(() => {
  const s = p.value.product.trim() || lines.value[0] || ''
  if (!s || /工商|公司注册|注册公司/.test(s))
    return ['公司注册', '注册公司流程', '营业执照办理', '公司注册费用', '工商代办', '个体户注册']
  return [s, s + '怎么选', s + '多少钱', s + '推荐', s + '避坑', s + '哪家好']
})
function add(s: string) {
  if (!lines.value.includes(s) && lines.value.length < limit.value)
    p.value.sources = [...lines.value, s].join('\n')
}
</script>
<template>
  <div class="split">
    <label
      >采集平台<select v-model="p.platform">
        <option v-for="name in flow.params.platform.choices">{{ name }}</option>
      </select></label
    >
    <label
      >执行浏览器<select
        required
        :value="form.accounts[0] ?? ''"
        @change="form.accounts = [Number(($event.target as HTMLSelectElement).value)]"
      >
        <option disabled value="">请选择已绑定的账号</option>
        <option v-for="a in available" :value="a.id">{{ browser(a) }}</option>
      </select></label
    >
  </div>
  <p v-if="!available.length">请先在账号管理中添加{{ p.platform }}账号并扫码登录。</p>
  <label
    >输入类型<select v-model="p.source_type">
      <option>关键词</option>
      <option>作品链接</option>
    </select></label
  >
  <div class="line">
    {{ keywords ? '搜索关键词' : '作品或搜索页完整链接' }} · 每行一个
    <button v-if="keywords" type="button" class="outline" @click="show = !show">推荐关键词</button>
    <small :class="{ error: lines.length > limit }">{{ lines.length }} / {{ limit }}</small>
  </div>
  <div v-if="show && keywords" class="line">
    <button
      type="button"
      class="outline"
      v-for="s in suggestions"
      @click="add(s)"
      :disabled="lines.includes(s) || lines.length >= limit"
    >
      {{ s }}
    </button>
  </div>
  <textarea
    rows="4"
    v-model="p.sources"
    required
    :placeholder="keywords ? '例如 公司注册' : '请先打开分享短链，复制浏览器地址栏的完整链接'"
  ></textarea>
  <div class="split">
    <label v-for="k in ['post_limit', 'comment_limit']"
      >{{ flow.params[k].label
      }}<input required type="number" min="1" :max="flow.params[k].max" v-model.number="p[k]"
    /></label>
  </div>
  <details>
    <summary>搜索筛选 · 仅适用于搜索页</summary>
    <div class="grid">
      <label v-for="k in filters"
        >{{ flow.params[k].label
        }}<select v-model="p[k]">
          <option v-for="value in choices(k)">{{ value }}</option>
        </select></label
      >
    </div>
  </details>
  <h4>评论与意向筛选</h4>
  <div class="split">
    <label
      >评论时间<select v-model="p.recent">
        <option v-for="v in flow.params.recent.choices">{{ v }}</option>
      </select></label
    ><label>评论属地<input v-model="p.regions" placeholder="不限，多个地区用逗号分隔" /></label>
  </div>
  <div class="split">
    <label
      >意向分析<select v-model="p.analysis">
        <option v-for="v in flow.params.analysis.choices">{{ v }}</option>
      </select></label
    >
    <label
      >产品 / 服务<input
        v-model.trim="p.product"
        placeholder="例如 工商注册"
        :required="p.analysis.startsWith('DeepSeek')"
    /></label>
  </div>
  <template v-if="p.analysis.startsWith('DeepSeek')">
    <p>由服务端将脱敏后的作品和评论文字发送给 AI 模型，可能产生模型费用。分析失败会转为待判断。</p>
    <label>目标客户与筛选要求<textarea rows="2" v-model="p.target"></textarea></label>
    <label>补充分析说明<textarea rows="2" v-model="p.instructions"></textarea></label>
  </template>
  <label v-if="p.analysis === '本地关键词'"
    >意向词 · 任意命中<textarea rows="3" required v-model="p.include"></textarea>
  </label>
  <label v-if="p.analysis !== '人工分析'">排除词 · 优先排除<input v-model="p.exclude" /></label>
</template>
<style scoped>
.line {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin: 8px 0;
}
.line small {
  margin-left: auto;
}
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 12px;
}
summary {
  cursor: pointer;
  color: #087d74;
  padding: 10px 0;
}
textarea {
  width: 100%;
}
</style>

<script setup lang="ts">
import PagedList from './PagedList.vue'
import AccountLabel from './AccountLabel.vue'
import { ref, computed, nextTick } from 'vue'
import {
  Plus,
  X,
  Globe,
  Monitor,
  CircleCheck,
  Cable,
  LogIn,
  Pencil,
  Power,
  Trash2,
  ArrowUpCircle,
} from 'lucide-vue-next'
import { api, type State, type Account, type Env } from './api'
const props = defineProps<{ state: State }>()
const emit = defineEmits<{ reload: []; notice: [string] }>()
const platforms = computed(() =>
  props.state.dictionary.filter((e) => e.category === 'platform' && e.enabled && e.value)
)
const current = ref<Env>()
const bind = ref<Account>()
const renaming = ref<Account>()
const draftName = ref('')
const nameInput = ref<HTMLInputElement>()
const platform = ref('')
const proxy = ref('')
const host = ref(0)
const dialog = ref('')
const busy = ref(false)
const error = ref('')
const kernel = (code: string) => (code === 'firefox' ? 'Firefox' : 'Chromium')
const labels: Record<string, string> = {
  preparing: '准备中',
  identified: '已登录',
  waiting: '未登录',
  unknown: '未检测',
  mismatch: '账号不符',
  busy: '任务使用中',
}
// While a long-running worker (e.g. customer service) holds the browser, it reports the
// account's state itself; idle probes are paused for that browser.
const service = (b: Env) => {
  const run = props.state.runs.find(
    (r) =>
      r.account.id === b.account_id &&
      r.status === 'running' &&
      r.progress &&
      r.progress.online !== null &&
      props.state.time - r.progress.at < 40
  )
  return run ? (run.progress as { online: boolean; message: string }) : null
}
const device = (id: number) => props.state.devices.find((d) => d.id === id)
const orphan = computed(() =>
  props.state.accounts.filter((a) => !props.state.browsers.some((b) => b.account_id === a.id))
)
const account = (b: Env) => props.state.accounts.find((a) => a.id === b.account_id)
const selected = computed(() => platforms.value.find((e) => e.code === platform.value))
const connected = computed(() => props.state.browsers.filter((b) => b.connected).length)
function cancel() {
  dialog.value = ''
  proxy.value = ''
}
function show(title: string) {
  error.value = ''
  dialog.value = title
}
function rename(account: Account) {
  renaming.value = account
  draftName.value = account.name
  show('修改账号名称')
  nextTick(() => nameInput.value?.select())
}
function saveName(name: string | null) {
  if (!renaming.value || name === '') return
  return submit(
    'accounts/' + renaming.value.id + '/rename',
    { name },
    name === null ? '已恢复平台名称' : '已修改账号名称'
  )
}
function edit(b?: Env, a?: Account) {
  renaming.value = undefined
  bind.value = a
  current.value = b
  host.value =
    b?.device_id || a?.device_id || props.state.device || props.state.devices.find((d) => d.enabled)?.id || 0
  platform.value =
    b?.platform ||
    a?.platform ||
    platforms.value.find((e) => e.code === 'boss')?.code ||
    platforms.value[0]?.code ||
    ''
  proxy.value = ''
  show(b ? '修改代理' : a ? '绑定浏览器' : '添加账号')
}
async function submit(path: string, body: unknown, message: string) {
  if (busy.value) return
  busy.value = true
  try {
    await api(path, body)
    dialog.value = ''
    proxy.value = ''
    emit('notice', message)
    emit('reload')
  } catch (e: any) {
    if (dialog.value) error.value = e.message
    else emit('notice', e.message)
  } finally {
    busy.value = false
  }
}
function save() {
  if (current.value)
    return submit('browsers/' + current.value.id + '/update', { proxy: proxy.value }, '已更新代理')
  return submit(
    'browsers',
    { device_id: host.value, platform: platform.value, proxy: proxy.value, account_id: bind.value?.id },
    '正在准备浏览器，打开后请手动登录'
  )
}
function action(b: Env, op: string) {
  if (op === 'delete' && !confirm('确认删除此浏览器、账号和本地登录数据？此操作无法撤销。')) return
  if (op === 'upgrade' && !confirm('确认检查新版内核并在下次打开时下载安装？')) return
  submit(
    'browsers/' + b.id + '/' + op,
    null,
    op === 'upgrade' ? '发现新版，下次打开时自动安装' : '指令已提交'
  )
}
</script>
<template>
  <div class="row panel-head">
    <p>已绑定 {{ state.accounts.length }} 个账号　·　{{ connected }} 个浏览器已连接</p>
    <button :disabled="!state.devices.some((d) => d.enabled) || !platforms.length" @click="edit()">
      <Plus />添加账号
    </button>
  </div>
  <section class="accounts">
    <PagedList :total="state.browsers.length + orphan.length" label="账号管理" v-slot="{ start, end }">
      <table>
        <thead>
          <tr>
            <th>账号 / 平台 ID</th>
            <th>平台与环境</th>
            <th>执行设备</th>
            <th>登录状态</th>
            <th>浏览器连接</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="b in state.browsers.slice(start, end)" :key="b.id">
            <td>
              <AccountLabel
                :account="account(b)"
                :disabled="busy || b.desired === 'delete'"
                @rename="rename"
              /><small>{{ account(b)?.external_id || '尚未绑定' }}</small>
            </td>
            <td>
              {{ state.platforms[b.platform]
              }}<small>{{ kernel(b.kernel) }} {{ b.version }}<br />{{ b.proxy || '直连' }}</small>
            </td>
            <td>
              {{ device(b.device_id)?.name
              }}<small v-if="state.time - (device(b.device_id)?.seen || 0) > 40">设备离线</small>
            </td>
            <td>
              <span
                v-if="service(b)"
                class="flag"
                :class="{ yes: service(b)!.online, warn: !service(b)!.online }"
                :title="service(b)!.message"
                ><CircleCheck v-if="service(b)!.online" />{{ service(b)!.online ? '在线' : '离线，需处理' }}</span
              >
              <span
                v-else
                class="flag"
                :class="{ yes: b.login === 'identified', warn: ['waiting', 'mismatch'].includes(b.login) }"
                ><CircleCheck v-if="b.login === 'identified'" />{{ labels[b.login] }}</span
              >
            </td>
            <td>
              <span class="flag" :class="{ yes: b.connected }"
                ><Cable />{{ b.preparing ? '准备中' : b.connected ? '已连接' : '未连接' }}</span
              ><small v-if="b.message !== '已登录'">{{ b.message }}</small>
            </td>
            <td>
              <div class="controls" v-if="b.desired !== 'delete'">
                <button
                  v-if="b.desired === 'closed'"
                  class="link"
                  :disabled="busy"
                  @click="action(b, 'open')"
                >
                  <LogIn />打开
                </button>
                <button
                  v-else
                  class="link"
                  :disabled="busy || b.desired === 'close'"
                  @click="action(b, 'close')"
                >
                  <Power />关闭
                </button>
                <button
                  class="plain"
                  :disabled="busy || b.desired !== 'closed'"
                  title="关闭后修改代理"
                  @click="edit(b)"
                >
                  <Pencil />
                </button>
                <button
                  class="plain"
                  :disabled="busy || b.desired !== 'closed'"
                  title="检查内核更新，打开时自动安装"
                  @click="action(b, 'upgrade')"
                >
                  <ArrowUpCircle />
                </button>
                <button class="plain" :disabled="busy" title="删除环境和账号" @click="action(b, 'delete')">
                  <Trash2 />
                </button>
              </div>
            </td>
          </tr>
          <tr
            v-for="a in orphan.slice(
              Math.max(0, start - state.browsers.length),
              Math.max(0, end - state.browsers.length)
            )"
            :key="'a' + a.id"
          >
            <td>
              <AccountLabel :account="a" :disabled="busy" @rename="rename" /><small>{{
                a.external_id
              }}</small>
            </td>
            <td>{{ state.platforms[a.platform] }}</td>
            <td>{{ device(a.device_id)?.name }}</td>
            <td>未检测</td>
            <td>未绑定浏览器</td>
            <td>
              <button class="link" @click="edit(undefined, a)"><Monitor />绑定浏览器</button>
            </td>
          </tr>
        </tbody>
      </table>
    </PagedList>
    <div v-if="!state.browsers.length && !orphan.length" class="empty">
      {{
        state.devices.length
          ? '点击添加账号，在启元浏览器中登录后自动保存。'
          : '请先在设备管理中添加执行设备。'
      }}
    </div>
  </section>
  <div class="shade" v-if="dialog">
    <div class="dialog" role="dialog">
      <div class="row">
        <h2>{{ dialog }}</h2>
        <button class="plain" :disabled="busy" @click="cancel">
          <X />
        </button>
      </div>
      <form v-if="renaming" @submit.prevent="saveName(draftName.trim())" @keydown.esc="!busy && cancel()">
        <label
          >账号名称
          <input
            ref="nameInput"
            v-model="draftName"
            maxlength="80"
            required
            autocomplete="off"
            placeholder="例如，北京门店运营号"
          />
        </label>
        <small
          >{{ state.platforms[renaming.platform] }} · {{ renaming.platform_name ?? renaming.name }} · ID
          {{ renaming.external_id }}</small
        >
        <p class="hint">仅修改工作台内的显示名称。重新登录后保留，平台昵称和账号 ID 不变。</p>
        <p v-if="error" class="warning">{{ error }}</p>
        <footer>
          <button
            v-if="renaming.platform_name"
            type="button"
            class="link restore"
            :disabled="busy"
            @click="saveName(null)"
          >
            恢复平台名称
          </button>
          <button class="outline" type="button" :disabled="busy" @click="cancel">取消</button>
          <button :disabled="busy || !draftName.trim() || draftName.trim() === renaming.name">保存</button>
        </footer>
      </form>
      <form v-else @submit.prevent="save">
        <template v-if="!current">
          <label v-if="!state.device && !bind"
            >执行设备<select v-model="host">
              <option v-for="d in state.devices.filter((d) => d.enabled)" :value="d.id">
                {{ d.name }}
              </option>
            </select></label
          >
          <label
            >平台<select v-model="platform" :disabled="!!bind">
              <option v-for="p in platforms" :value="p.code">{{ p.name }}</option>
            </select></label
          >
          <p v-if="selected" class="url target">
            <Globe />{{ kernel(selected.kernel) }} · {{ selected.value }}
          </p>
        </template>
        <p v-else>当前代理为 {{ current.proxy || '直连' }}，留空保存将改为直连。</p>
        <label
          >代理地址（可选）<input
            type="password"
            autocomplete="new-password"
            v-model.trim="proxy"
            placeholder="不填则直接连接"
            maxlength="512"
        /></label>
        <small>支持 HTTP、HTTPS 和 SOCKS5，例如 socks5://用户名:密码@主机:端口</small>
        <small v-if="!current">启动时，启元会通过 ipwho.is 或 ip-api.com 查询出口 IP 归属地。</small>
        <p v-if="!current" class="hint">
          {{
            state.login_platforms.includes(platform)
              ? '请在打开的启元浏览器中手动登录。系统识别账号名称和 ID 后会自动保存。'
              : '该平台暂未接入身份识别，仅能打开浏览器，无法自动保存账号。'
          }}
        </p>
        <p v-if="error" class="warning">{{ error }}</p>
        <footer>
          <button class="outline" type="button" :disabled="busy" @click="cancel">取消</button
          ><button :disabled="busy || (!current && (!host || !selected))">
            {{ current ? '保存' : '打开浏览器登录' }}
          </button>
        </footer>
      </form>
    </div>
  </div>
</template>
<style scoped>
.restore {
  margin-right: auto;
}
.panel-head {
  margin: -4px 0 16px;
}
small {
  display: block;
  color: #657c89;
  font-size: 12px;
  margin-top: 5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
  max-width: 200px;
}
form small {
  max-width: none;
  margin-top: -9px;
}
.fields {
  display: grid;
  grid-template-columns: 1fr 1.4fr;
  gap: 14px;
}
.url {
  overflow-wrap: anywhere;
  max-width: 340px;
}
.target {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
  max-width: 100%;
  margin-top: -8px;
}
.hint {
  font-size: 13px;
  background: #e9f7f5;
  color: #146b63;
  line-height: 1.6;
  padding: 12px 15px;
  border-radius: 8px;
}
.flag,
.controls {
  display: inline-flex;
  align-items: center;
  white-space: nowrap;
  gap: 4px;
}
.flag {
  color: #5d7183;
  background: #eef2f6;
  padding: 4px 8px;
  border-radius: 6px;
  font-size: 12px;
}
.flag.yes {
  color: #077162;
  background: #dff6ee;
}
.flag.warn {
  color: #925614;
  background: #fff1dd;
}
.controls button {
  padding: 5px;
}
svg {
  width: 16px;
  height: 16px;
}
.accounts :is(th, td) {
  padding: 15px 12px;
}
.accounts :is(th, td):first-child {
  padding-left: 20px;
}
.accounts td:first-child {
  overflow-wrap: anywhere;
  max-width: 190px;
}
</style>

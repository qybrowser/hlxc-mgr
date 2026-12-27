<script setup lang="ts">
import { ref } from 'vue'
import { Plus, X, Pencil } from 'lucide-vue-next'
import { api, type Entry, type State } from '../../shared/ui/api'
import { industryMembers } from '../../shared/ui/industries'
const props = defineProps<{ state: State }>()
const selected = ref<string[]>([])
const industryLabel = (e: Entry) =>
  industryMembers(e)
    .map((id) => props.state.modules.find((m) => m.id === id)?.name || id)
    .join('、') || '暂未关联模板'
const editingIndustry = ref(false)
function addIndustry() {
  entry.value = { ...blank(), category: 'industry', code: 'i_' + Date.now().toString(36) }
  editingIndustry.value = true
  selected.value = []
  show('新增行业')
}
const emit = defineEmits<{ reload: []; notice: [string] }>()
const blank = () => ({
  id: 0,
  category: 'platform',
  code: '',
  name: '',
  value: '',
  kernel: 'chrome',
  enabled: true,
})
const entry = ref<Entry>(blank())
const dialog = ref('')
const busy = ref(false)
const error = ref('')
const kernel = (code: string) => (code === 'firefox' ? 'Firefox' : 'Chromium')
function cancel() {
  dialog.value = ''
}
function show(title: string) {
  error.value = ''
  dialog.value = title
}
function editEntry(e?: Entry) {
  entry.value = e ? { ...e } : blank()
  editingIndustry.value = e?.category === 'industry'
  selected.value = e?.category === 'industry' ? industryMembers(e) : []
  show(editingIndustry.value ? '编辑行业' : e ? '编辑字典项' : '新增字典项')
}
async function submit(path: string, body: unknown, message: string) {
  if (busy.value) return
  busy.value = true
  try {
    await api(path, body)
    dialog.value = ''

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
  const { id, ...data } = entry.value
  if (data.category === 'industry') {
    data.value = selected.value.join(',')
    if (data.value.length > 1024) {
      error.value = '关联模板数量超出字典容量，请减少选择'
      return
    }
    if (
      props.state.dictionary.some(
        (e) => e.category === 'industry' && e.id !== id && (e.code === data.code || e.name === data.name)
      )
    ) {
      error.value = '行业名称或编码已存在'
      return
    }
  }
  return submit('dictionary', data, data.category === 'industry' ? '已保存行业' : '已保存字典项')
}
</script>
<template>
  <div class="row panel-head">
    <p>平台网址用于打开登录页，默认内核仅影响新建环境。</p>
    <div class="split">
      <button class="outline" @click="addIndustry"><Plus />新增行业</button>
      <button @click="editEntry()"><Plus />新增字典项</button>
    </div>
  </div>
  <section>
    <table>
      <thead>
        <tr>
          <th>分类 / 编码</th>
          <th>名称</th>
          <th>关联模板 / 字典值</th>
          <th>默认内核</th>
          <th>状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="e in state.dictionary" :key="e.id">
          <td>
            {{ e.category === 'platform' ? '平台' : e.category === 'industry' ? '行业' : e.category
            }}<small>{{ e.code }}</small>
          </td>
          <td>{{ e.name }}</td>
          <td class="url">{{ e.category === 'industry' ? industryLabel(e) : e.value }}</td>
          <td>{{ e.category === 'platform' ? kernel(e.kernel) : '—' }}</td>
          <td>
            <span class="flag" :class="{ yes: e.enabled }">{{ e.enabled ? '启用' : '停用' }}</span>
          </td>
          <td>
            <button class="link" @click="editEntry(e)"><Pencil />编辑</button>
          </td>
        </tr>
      </tbody>
    </table>
  </section>
  <div class="shade" v-if="dialog">
    <div class="dialog" role="dialog">
      <div class="row">
        <h2>{{ dialog }}</h2>
        <button class="plain" :disabled="busy" @click="cancel">
          <X />
        </button>
      </div>
      <form @submit.prevent="save">
        <div v-if="!editingIndustry" class="fields">
          <label
            >分类<input
              required
              pattern="[a-z][a-z0-9_]{0,31}"
              v-model="entry.category"
              :disabled="!!entry.id"
          /></label>
          <label
            >编码<input
              required
              pattern="[a-z][a-z0-9_]{0,31}"
              placeholder="小写字母、数字、下划线"
              v-model="entry.code"
              :disabled="!!entry.id"
          /></label>
        </div>
        <label>名称<input required maxlength="80" v-model.trim="entry.name" /></label>
        <div v-if="entry.category === 'industry'" class="membership">
          <strong>关联流程模板</strong>
          <p>可多选，流程模板和业务数据会同步归类。</p>
          <div class="checks">
            <label class="inline" v-for="m in state.modules" :key="m.id">
              <input type="checkbox" v-model="selected" :value="m.id" />{{ m.name }}
            </label>
            <span v-if="!state.modules.length">暂无已安装模板</span>
          </div>
        </div>
        <label v-else
          >{{ entry.category === 'platform' ? '登录网址' : '字典值'
          }}<input
            required
            maxlength="1024"
            :type="entry.category === 'platform' ? 'url' : 'text'"
            v-model.trim="entry.value"
        /></label>
        <label v-if="entry.category === 'platform'"
          >默认内核<select v-model="entry.kernel">
            <option value="chrome">Chromium</option>
            <option value="firefox">Firefox</option>
          </select></label
        >
        <label class="inline"><input type="checkbox" v-model="entry.enabled" />启用</label>
        <p v-if="error" class="warning">{{ error }}</p>
        <footer>
          <button class="outline" type="button" :disabled="busy" @click="cancel">取消</button
          ><button :disabled="busy">
            {{ '保存' }}
          </button>
        </footer>
      </form>
    </div>
  </div>
</template>
<style scoped>
.membership p {
  margin: 4px 0 10px;
}
.membership .checks {
  max-height: 245px;
}
.membership label.inline {
  white-space: normal;
}
.panel-head {
  flex-wrap: wrap;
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
</style>

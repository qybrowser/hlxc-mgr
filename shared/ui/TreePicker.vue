<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronRight, Search, X } from 'lucide-vue-next'
import type { Param } from './api'

type Groups = Record<string, string[] | Record<string, string[]>>
const props = defineProps<{ param: Param; groups: Groups; catalogOnly?: boolean }>()
const values = defineModel<string[]>({ required: true })
const canAdd = computed(() => props.param.custom && !props.catalogOnly)
const missing = computed(() => props.catalogOnly ? values.value.filter(x => !props.param.choices.includes(x)) : [])
const query = ref('')
const term = computed(() => query.value.trim().toLowerCase())
const tree = computed(() => {
  const known = new Set<string>()
  const entries = Object.entries(props.groups).map(([name, children]) => {
    const sections = Object.entries(Array.isArray(children) ? { '': children } : children)
    sections.forEach(([, leaves]) => leaves.forEach((value) => known.add(value)))
    return { name, sections }
  })
  const extras = props.param.choices.filter((x) => !known.has(x))
  if (extras.length) entries.push({ name: '其他选项', sections: [['', extras]] })
  return entries.flatMap(({ name, sections }) => {
    const count = sections.flatMap(([, xs]) => xs).filter((x) => values.value.includes(x)).length
    const visible = sections
      .map(([label, xs]) => ({
        label,
        leaves: xs.filter((x) => [name, label, x].some((part) => part.toLowerCase().includes(term.value))),
      }))
      .filter((s) => s.leaves.length)
    return visible.length ? [{ name, count, visible }] : []
  })
})
function remove(x: string) {
  values.value = values.value.filter((v) => v !== x)
}
function add() {
  const names = query.value
    .split(/[,，、]/)
    .map((v) => v.trim())
    .filter(Boolean)
  const next = [...new Set([...values.value, ...names])]
  if (!canAdd.value || next.length > 30 || names.some((v) => v.length > 80)) return
  values.value = next
  query.value = ''
}
</script>
<template>
  <details class="picker">
    <summary>
      {{ param.label
      }}<span>{{
        values.length
          ? values.slice(0, 3).join('、') + (values.length > 3 ? ' 等 ' + values.length + ' 项' : '')
          : '不限'
      }}</span>
    </summary>
    <div class="tools">
      <Search :size="16" /><input
        type="search"
        v-model="query"
        :placeholder="'搜索' + param.label + '或分类'"
        @keydown.enter.prevent="add"
      />
      <button
        v-if="canAdd"
        type="button"
        class="link"
        @click="add"
        :disabled="!term || values.length >= 30"
      >
        添加名称
      </button>
    </div>
    <div v-if="values.length" class="picked">
      <button
        type="button"
        v-for="value in values"
        :key="value"
        @click="remove(value)"
        :aria-label="'移除' + value"
      >
        {{ value }}<X :size="12" />
      </button>
      <button type="button" class="link" @click="values = []">清空</button>
    </div>
    <p v-if="missing.length" class="missing" role="status">
      当前目录中找不到以下选项，执行时将跳过对应组合。{{ missing.join('、') }}
    </p>
    <div class="branches" :key="term">
      <details v-for="(group, i) in tree" :key="group.name" :open="!!term || !!group.count || i === 0">
        <summary>
          <ChevronRight />{{ group.name }}<span v-if="group.count">已选 {{ group.count }}</span>
        </summary>
        <div class="branch" v-for="section in group.visible" :key="section.label">
          <strong v-if="section.label">{{ section.label }}</strong>
          <div class="leaves">
            <label v-for="x in section.leaves" :key="x" :class="{ active: values.includes(x) }">
              <input
                type="checkbox"
                v-model="values"
                :value="x"
                :disabled="values.length >= 30 && !values.includes(x)"
              />{{ x }}
            </label>
          </div>
        </div>
      </details>
      <p v-if="!tree.length">未找到匹配项。<span v-if="canAdd">可使用网站上的完整名称添加。</span></p>
    </div>
    <small>已选 {{ values.length }} / 30 项 · 可跨分类多选</small>
  </details>
</template>
<style scoped>
.picker {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 12px;
  min-width: 0;
}
summary {
  cursor: pointer;
  font-weight: 500;
  overflow-wrap: anywhere;
}
summary span {
  color: var(--teal);
  margin-left: 12px;
  font-size: 13px;
}
.tools,
.picked,
.picked button,
.leaves label,
.branches summary {
  display: flex;
  align-items: center;
  gap: 7px;
}
.tools,
.picked {
  margin: 10px 0;
}
.tools input {
  flex: 1;
  min-width: 0;
}
.picked {
  flex-wrap: wrap;
}
.picked button:not(.link) {
  background: #e4f5f1;
  color: #096e66;
  padding: 4px 8px;
  font-size: 12px;
  overflow-wrap: anywhere;
}
.missing {
  color: #a4470b;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.branches {
  max-height: 300px;
  overflow: auto;
  border-block: 1px solid var(--line);
  margin-bottom: 7px;
  overscroll-behavior: contain;
}
.branches summary {
  font-size: 13px;
  padding: 10px 5px;
}
.branches summary:hover,
.branches details[open] > summary {
  background: #f1f8f7;
  color: var(--teal);
}
.branches details[open] > summary svg {
  transform: rotate(90deg);
}
.branches svg {
  width: 15px;
  height: 15px;
}
.branch {
  padding: 6px 0 8px 14px;
  margin-left: 12px;
  border-left: 1px solid #c6ddd9;
}
strong {
  font-size: 12px;
  color: var(--muted);
}
.leaves {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(114px, 1fr));
  gap: 4px;
}
.leaves label {
  flex-direction: row;
  cursor: pointer;
  padding: 5px 0;
  font-weight: 400;
  overflow-wrap: anywhere;
}
.leaves input {
  flex: none;
  margin: 0;
}
.active {
  color: var(--teal);
}
</style>

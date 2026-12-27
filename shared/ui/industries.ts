import { computed, ref, watch, type Ref } from 'vue'
import type { Entry, State } from './api'

export function industryMembers(entry: Entry) {
  return entry.value
    .split(',')
    .map((id) => id.trim())
    .filter(Boolean)
}

export function useIndustries(state: Readonly<Ref<State | undefined | null>>, page: Ref<string>) {
  const selected = ref('')
  const industries = computed(() =>
    (state.value?.dictionary || [])
      .filter((entry) => entry.category === 'industry' && entry.enabled)
      .map((entry) => ({ code: entry.code, name: entry.name, members: industryMembers(entry) }))
  )
  const current = computed(() => industries.value.find((i) => i.code === selected.value))
  watch(current, (value) => {
    if (!value) selected.value = ''
  })
  const visible = computed(() => {
    const modules = state.value?.modules || []
    const group = current.value
    if (!group || !['apps', 'data'].includes(page.value)) return modules
    return modules.filter((m) => group.members.includes(m.id))
  })
  // Templates that can be shown and used for new tasks, in the server's order.
  const usable = computed(() => visible.value.filter((m) => m.enabled))
  return { selected, industries, current, visible, usable }
}

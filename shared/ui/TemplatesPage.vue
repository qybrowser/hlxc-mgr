<script setup lang="ts">
import PagedList from './PagedList.vue'
import { computed } from 'vue'
import { type State, type Module, type Preset } from './api'
import { ArrowRight } from 'lucide-vue-next'
import PlatformIcons from './PlatformIcons.vue'
const groups = import.meta.glob<{ primary: string[]; secondaryLabel: string }>(
  '../../apps/*/*/frontend/platforms.json',
  { eager: true, import: 'default' }
)
const props = defineProps<{
  s: State
  page: string
  industries: { code: string; name: string; members: string[] }[]
}>()
defineEmits<{ start: [Module]; preset: [Preset] }>()
const moduleFor = (id: string) => props.s.modules.find((m) => m.id === id)
const cards = computed(() =>
  props.s.modules.map((m) => {
    const group = groups['../../apps/' + m.id.replace('.', '/') + '/frontend/platforms.json']
    const primary = group ? m.platforms.filter((code) => group.primary.includes(code)) : m.platforms
    return {
      m,
      primary,
      secondary: m.platforms.filter((code) => !primary.includes(code)),
      secondaryLabel: group?.secondaryLabel,
    }
  })
)
const labels = (id: string) =>
  props.industries
    .filter((i) => i.members.includes(id))
    .map((i) => i.name)
    .join(' · ')
const presets = computed(() => props.s.presets.filter((p) => moduleFor(p.workflow)))
function exportPreset({ name, workflow, params, revision }: Preset) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify({ name, workflow, params, revision }, null, 2)], { type: 'application/json' })
  )
  const a = document.createElement('a')
  a.href = url
  a.download = workflow + '.preset.json'
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>
<template>
  <h3 class="sub">{{ page === 'home' ? '常用流程' : '已安装流程' }} · {{ s.modules.length }}</h3>
  <PagedList
    :disabled="page === 'home'"
    label="流程模板"
    :total="cards.length"
    :sizes="[8, 12, 24, 48]"
    v-slot="{ start, end }"
  >
    <div class="cards">
      <button
        v-for="{ m, primary, secondary, secondaryLabel } in cards.slice(start, end)"
        :key="m.id"
        @click="$emit('start', m)"
      >
        <div class="card-top">
          <PlatformIcons :codes="primary" :names="s.platforms" />
          <span v-if="page === 'apps'" class="industry-label">{{ labels(m.id) || '未分类' }}</span>
          <em>v{{ m.version }}</em>
        </div>
        <strong>{{ m.name }}</strong>
        <p>{{ m.description }}</p>
        <div v-if="secondary.length" class="other-platforms">
          <small>{{ secondaryLabel }}</small>
          <PlatformIcons :codes="secondary" :names="s.platforms" />
        </div>
        <div class="row">
          <small>{{ m.id }} · {{ m.revision.slice(0, 8) }}</small
          ><ArrowRight />
        </div>
      </button>
    </div>
  </PagedList>
  <section v-if="page === 'apps' && presets.length">
    <h3>参数预设</h3>
    <PagedList label="参数预设" :total="presets.length" v-slot="{ start, end }">
      <div class="row" v-for="p in presets.slice(start, end)" :key="p.name">
        {{ p.name }} · {{ p.workflow }}
        <div>
          <button class="link" @click="exportPreset(p)">导出</button>
          <button
            class="link"
            :disabled="p.revision !== moduleFor(p.workflow)?.revision"
            @click="$emit('preset', p)"
          >
            使用预设
          </button>
        </div>
      </div>
    </PagedList>
  </section>
</template>

<style scoped>
.cards button {
  container-type: inline-size;
}
@media (min-width: 1151px) and (max-width: 1249px) {
  .cards {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
.card-top,
.other-platforms {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.card-top em {
  margin-left: auto;
}
.cards strong {
  font-size: 15px;
  line-height: 1.45;
}
.cards p {
  margin-top: -6px;
}
.other-platforms {
  --icon-size: 20px;
}
.industry-label {
  font-size: 12px;
  color: var(--teal);
  background: #edf8f6;
  padding: 2px 8px;
  border-radius: 5px;
  overflow-wrap: anywhere;
  max-width: 100%;
}
@container (max-width: 210px) {
  .card-top {
    --icon-size: 28px;
    gap: 6px;
  }
  .card-top em,
  .industry-label {
    padding-inline: 5px;
  }
}
</style>

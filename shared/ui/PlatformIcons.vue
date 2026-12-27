<script setup lang="ts">
import { ref } from 'vue'
const props = defineProps<{ codes: string[]; names: Record<string, string> }>()
const sources = import.meta.glob<string>('./platform-icons/*.{png,ico}', {
  eager: true,
  import: 'default',
  query: '?url',
})
const failed = ref(new Set<string>())
function source(code: string) {
  if (failed.value.has(code)) return ''
  return sources['./platform-icons/' + code + '.png'] || sources['./platform-icons/' + code + '.ico']
}
const name = (code: string) => props.names[code] || code
</script>
<template>
  <span class="platform-icons">
    <span class="platform-icon" v-for="code in codes" :key="code" :title="name(code)">
      <img
        v-if="source(code)"
        :src="source(code)"
        :alt="name(code)"
        draggable="false"
        @error="failed.add(code)"
      />
      <span v-else role="img" :aria-label="name(code)">{{ name(code).slice(0, 1).toUpperCase() }}</span>
    </span>
  </span>
</template>
<style scoped>
.platform-icons {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.platform-icon {
  width: var(--icon-size, 32px);
  aspect-ratio: 1;
  border-radius: 24%;
  overflow: hidden;
  display: inline-grid;
  place-items: center;
  background: #edf4f5;
  color: #23675e;
  font-size: calc(var(--icon-size, 32px) * 0.5);
  font-weight: 700;
}
img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}
</style>

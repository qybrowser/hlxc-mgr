<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Row, RecordFilters } from '../../../../shared/ui/api'
const props = defineProps<{
  records: Row[]
  meta: { cities?: string[]; jobs?: number; companies?: number }
}>()
const emit = defineEmits<{ filter: [RecordFilters] }>()
const query = ref(''),
  city = ref(''),
  minimum = ref<number | ''>(''),
  selection = ref(0),
  companies = ref(false)
watch([query, city, minimum, companies], () => {
  emit('filter', {
    q: query.value.trim(),
    city: city.value,
    minimum: minimum.value,
    view: companies.value ? 'companies' : 'jobs',
  })
})
const groups = computed(() => {
  const map = new Map<number, Row[]>()
  for (const row of props.records) {
    const key = row.data.company_id
    if (!map.has(key)) map.set(key, [])
    map.get(key)!.push(row)
  }
  return map
})
const list = computed(() =>
  companies.value ? [...groups.value.values()].map((rows) => rows[0]) : props.records
)
const current = computed(() => props.records.find((r) => r.id === selection.value) || list.value[0])
const d = computed(() => current.value?.data)
const c = computed(() => d.value?.company)
watch(companies, () => (selection.value = 0))
</script>
<template>
  <div class="jobs">
    <div class="tools">
      <button :class="{ outline: companies }" @click="companies = false">岗位 {{ meta.jobs ?? 0 }}</button
      ><button :class="{ outline: !companies }" @click="companies = true">
        公司 {{ meta.companies ?? 0 }}
      </button>
      <input v-model="query" placeholder="职位、公司、地址或技能" /><select v-model="city">
        <option value="">所有城市</option>
        <option v-for="v in meta.cities">{{ v }}</option>
      </select>
      <input type="number" v-model="minimum" min="0" placeholder="薪资上限至少（元）" />
    </div>
    <div v-if="d" class="body">
      <div class="results" :key="list[0]?.id">
        <button
          v-for="r in list"
          :key="r.id"
          class="outline"
          :class="{ chosen: companies ? r.data.company_id === d.company_id : r.id === current.id }"
          @click="selection = r.id"
        >
          <strong>{{ companies ? r.data.company.name : r.data.title }}</strong>
          <b>{{ companies ? groups.get(r.data.company_id)?.length + ' 个岗位' : r.data.salary }}</b>
          <small>{{
            companies
              ? [r.data.company.industry, r.data.company.stage, r.data.company.scale]
                  .filter(Boolean)
                  .join(' · ')
              : [r.data.company.name, r.data.location || r.data.city].filter(Boolean).join(' · ')
          }}</small>
        </button>
      </div>
      <div class="detail" :key="current.id">
        <h2>
          {{ d.title }}　<b>{{ d.salary }}</b>
        </h2>
        <p>{{ [d.status, d.city, d.experience, d.degree].filter(Boolean).join(' · ') }}</p>
        <p>{{ d.address }}</p>
        <div class="tags">
          <em v-for="v in d.benefits">{{ v }}</em>
        </div>
        <a :href="d.url" target="_blank" rel="noopener noreferrer">查看岗位原文 ↗</a>
        <h4>职位描述</h4>
        <div class="tags">
          <em v-for="v in d.tags">{{ v }}</em>
        </div>
        <div class="copy">{{ d.description }}</div>
        <p>
          {{ [d.recruiter, d.activity, d.recruiter_company, d.recruiter_role].filter(Boolean).join(' · ') }}
        </p>
        <h4>
          {{ c.name }} <a v-if="c.url" :href="c.url" target="_blank" rel="noopener noreferrer">公司主页 ↗</a>
        </h4>
        <p>{{ [c.stage, c.scale, c.industry].filter(Boolean).join(' · ') }}</p>
        <div class="copy">{{ c.introduction || '页面未展示公司介绍' }}</div>
        <p v-for="(val, key) in c.registry">{{ key }}　{{ val }}</p>
        <div class="tags">
          <small v-if="!companies">本页同公司岗位</small>
          <button v-for="job in groups.get(d.company_id)" class="link" @click="selection = job.id">
            {{ job.data.title }}
          </button>
        </div>
        <small
          >运行 #{{ current.run_id }} · {{ new Date(current.created * 1000).toLocaleString() }} ·
          {{ Object.values(d.filters).filter(Boolean).join(' / ') || '默认条件' }}</small
        >
      </div>
    </div>
  </div>
</template>
<style scoped>
.jobs {
  padding: 0 20px;
}
.tools,
.tags {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
  margin-bottom: 14px;
}
.jobs .tools input,
.jobs .tools select {
  width: auto;
  min-width: 118px;
  max-width: 230px;
  flex: 1;
}
.body {
  display: grid;
  grid-template-columns: minmax(230px, 34%) 1fr;
  min-height: 360px;
  gap: 18px;
}
.results,
.detail {
  max-height: 65vh;
  overflow: auto;
}
.results button {
  width: 100%;
  margin: 0 0 8px;
  text-align: left;
  display: grid;
  grid-template-columns: 1fr auto;
  justify-items: start;
  overflow-wrap: anywhere;
}
.results button.chosen {
  border-color: var(--teal);
  background: #eefaf7;
}
.results small {
  grid-column: 1/-1;
}
.detail {
  padding: 0 12px;
  overflow-wrap: anywhere;
}
b {
  color: #db553d;
}
a {
  font-size: 13px;
  color: var(--teal);
  text-decoration: none;
}
h4,
p,
.copy,
.tags {
  margin: 10px 0;
}
.copy {
  white-space: pre-line;
  line-height: 1.9;
  font-size: 14px;
  color: #334955;
}
@media (max-width: 760px) {
  .body {
    display: block;
  }
  .results {
    max-height: 230px;
  }
  .detail {
    padding: 14px 0;
  }
}
</style>

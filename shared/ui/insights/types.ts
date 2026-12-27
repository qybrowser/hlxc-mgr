import type { RecordFilters } from '../api'
export type Source = { workflow: string; filters: RecordFilters; ids: number[] }
export type Scope = { sources: Source[]; start: number; end: number; task: number | null; run: number | null }
export type Shortcut = { name: string; question: string; id?: number }
export type Hub = {
  totals: Record<string, number>
  configured: boolean
  shortcuts: Shortcut[]
  history: { id: number; title: string; updated: number; version: number }[]
}
export type Reference = { workflow: string; ids: number[]; caption: string }
export type Chart = {
  id: string
  kind: 'bar' | 'trend'
  title: string
  omitted: number
  items: { label: string; value: number; refs: number[] }[]
}
export type Output = {
  workflow: string
  name: string
  metrics: Record<string, number | string>
  charts: Chart[]
  terms: string[]
}
export type Turn = {
  number: number
  created: number
  question: string
  report: {
    sources: Output[]
    requested_ai?: boolean
    focus?: string
    ai: boolean
    notice: string
    display: string[]
    next: string[]
    review?: { note: string; original: { title: string; detail: string; action: string; caution: string }[] }
    findings: { title: string; detail: string; caution: string; action: string; refs: Reference[] }[]
  }
}
export type Chat = { id: number; scope: Scope; version: number; turns: Turn[] }
export const emptyScope = (): Scope => ({ sources: [], start: 0, end: 0, task: null, run: null })
export const blankSource = (workflow: string): Source => ({ workflow, filters: {}, ids: [] })
const labels: Record<string, string> = {
  intent: '有意向',
  review: '待判断',
  excluded: '已排除',
  all: '全部',
  xiaohongshu: '小红书',
  douyin: '抖音',
  processing: '处理中',
  ready: '待提交',
  preview: '仅预览',
  skipped: '已跳过',
  failed: '失败',
  pending: '待核验',
  verified: '已受理',
  passed: '申诉通过',
  rejected: '未通过',
}
export function summary(scope: Scope, names: Record<string, string>) {
  const filters = scope.sources.map((s) => {
    const values = Object.entries(s.filters)
      .filter(([k, v]) => v && !['view', 'page', 'page_size'].includes(k))
      .map(([k, v]) =>
        k === 'account'
          ? '账号 #' + v
          : k === 'minimum'
            ? '薪资上限 ≥ ' + v
            : k === 'q'
              ? '搜索「' + v + '」'
              : labels[v] || v
      )
    return [names[s.workflow] || s.workflow, ...values, s.ids.length ? '指定 ' + s.ids.length + ' 条' : '']
      .filter(Boolean)
      .join(' · ')
  })
  if (scope.start) filters.push(new Date(scope.start * 1000).toLocaleDateString() + ' 起')
  if (scope.end) filters.push('截至 ' + new Date(scope.end * 1000 - 1).toLocaleDateString())
  if (scope.task) filters.push('任务 #' + scope.task)
  if (scope.run) filters.push('运行 #' + scope.run)
  return filters.join(' / ')
}

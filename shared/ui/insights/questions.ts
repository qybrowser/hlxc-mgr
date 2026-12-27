import { Sparkles, ScanSearch, ChartNoAxesCombined, ClipboardCheck } from 'lucide-vue-next'

const common = [
  {
    focus: 'opportunity',
    icon: Sparkles,
    title: '发现商机',
    text: '哪些需求值得投入？',
    q: '哪些需求值得我优先验证？结合证据，给出潜在客户、产品切入点和低成本验证方法。',
  },
  {
    focus: 'detail',
    icon: ScanSearch,
    title: '找出容易忽略的细节',
    text: '寻找反例和容易漏掉的信号',
    q: '找出容易被忽略的细节或反常现象，比较不同解释并列出需要进一步核实的地方。',
  },
  {
    focus: 'operations',
    icon: ChartNoAxesCombined,
    title: '改进产品运营',
    text: '优先改哪里，怎样验证？',
    q: '我的产品运营最值得先改哪里？给出可执行的改动、验证指标和判断标准，并说明哪些地方证据还不够。',
  },
  {
    focus: 'action',
    icon: ClipboardCheck,
    title: '制定行动计划',
    text: '下一步先做哪几件事？',
    q: '根据当前证据，按优先级列出下一步可以做的事，包括执行步骤和验收方法。',
  },
]

const specific: Record<string, string[]> = {
  'boss.recruitment': [
    '寻找软件商机',
    '哪些重复工作值得做成工具？',
    '根据招聘岗位的行业、职位与需求，哪些重复工作适合开发成软件？给出验证思路，区分招聘需求和实际付费意愿。',
  ],
  'social.prospects': [
    '发现客户需求',
    '哪些问题值得优先解答？',
    '从客户评论中找出可验证的需求和内容选题，区分意向用户和评论数量。',
  ],
  'pdd.appeals': [
    '排查申诉问题',
    '哪些订单需要先复核？',
    '分析申诉状态和凭证情况，给出有依据的复核优先级。不要把预览和已受理当成通过。',
  ],
  'media.drafts': [
    '检查稿件发布',
    '哪些环节影响交付？',
    '按平台、稿件类型和发布状态检查交付问题，区分预览、已送审和已发布。',
  ],
  'pdd.orders': ['找出重点订单', '哪些记录值得优先核对？', '按订单金额和重点核对标记，提出复核步骤。'],
  'pdd.reviews': ['复盘订单复核', '哪些环节值得改进？', '分析复核结果的分布，给出可以改善的工作步骤。'],
}
export function suggestions(workflow?: string) {
  const entry = workflow && specific[workflow]
  if (!entry) return common
  const [title, text, q] = entry
  return [
    {
      icon: Sparkles,
      title,
      text,
      q,
      focus: workflow?.startsWith('pdd.') || workflow === 'media.drafts' ? 'operations' : 'opportunity',
    },
    ...common.slice(1),
  ]
}

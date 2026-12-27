// Runs together with dom.js, inside a fresh function for each command.
function perform(request) {
  const { target, args, action } = request
  if (location.origin !== PDD_ORIGIN || /\/login(\/|$)/.test(location.pathname))
    return { stop: '请核对商家后台登录状态' }
  if (/拼多多安全验证|请完成安全验证|拖动滑块|访问过于频繁/.test(document.body?.innerText || ''))
    return { stop: '商家后台需要人工验证' }
  if (!document.body) return { found: false }
  try {
    if (checkNotices()) return { found: false, notice: true }
  } catch { return { error: '右上角新消息面板无法收起，操作已停止' } }
  if (target === 'list_filter') {
    const input = locate('list_input', {}).node
    const form = input?.closest('form') || main()
    const range = form.querySelector('input[placeholder*="开始时间"]')
    const status = locate('list_status', {}).node
    const value = status?.querySelector('input')?.value || status?.value || text(status)
    const dates = range?.value?.match(/\d{4}-\d{2}-\d{2}/g) || []
    const expanded = !range || (dates.length === 2 && Date.parse(dates[1])-Date.parse(dates[0]) >= 28*86400000)
    const loading = items(main(),'[aria-busy=true],[role=progressbar],progress').some(rendered)
    return {found: !!input && expanded && !loading &&
      (!range || value === args.status) && (!args.order || input.value === args.order)}
  }
  if (target === 'receipt') {
    const u = new URL(location.href)
    if (u.pathname.replace(/\/$/,'') !== '/orders/appeals/negativeExperience/detail' ||
        !args.ticket || !u.searchParams.get('appealSubId') || u.searchParams.get('ticketSn') !== args.ticket ||
        u.searchParams.get('orderSn') !== args.order) return {found:false}
    const field = label => formItem(label,main())?.querySelector('[class*="Form_itemContentBody"]')
    const status = one(leaf(main(), '待处理'))
    const ok = status && text(field('订单编号')) === args.order &&
      text(field('申诉原因')) === args.reason.replace(/\s+/g,'') &&
      text(field('申诉描述')) === args.summary.replace(/\s+/g,'') &&
      /^\d{4}-\d{2}-\d{2}/.test(text(field('申诉时间'))) &&
      field('申诉凭证')?.querySelectorAll('img').length >= args.count
    return {found:!!ok}
  }
  const read = (name) => query({ target: name, action: 'query', args })
  const inline = inlineAppealReason()
  const dialog = inline ? main() : appealDialog()
  const matches = () => {
    const id = read('appeal_identity')
    if (!id.found || (args.ticket && args.ticket !== id.ticket)) return false
    if (!args.reason) return true
    const checked = inline
      ? id.reason
      : reasonControls(dialog).find(
          (x) =>
            x.control?.checked ||
            x.getAttribute('aria-checked') === 'true' ||
            x.querySelector('input:checked,[aria-checked=true]')
        )
    return (
      (inline ? checked : checked && text(checked)) === args.reason &&
      locate('summary', args).node?.value === args.summary
    )
  }
  const uploadKey = Symbol.for('hlxc.pdd.appeals.upload')
  if (target === 'arm_upload') {
    if (!dialog || !matches() || attachments(dialog) !== args.index)
      return {error:'选择图片前表单状态已改变'}
    window[uploadKey] = {start:performance.now(),count:args.index + 1}
    return {found:true}
  }
  function uploadComplete(count) {
    const transfer = window[uploadKey]
    if (transfer?.count !== count) return false
    if (!transfer.complete) {
      transfer.complete = performance.getEntriesByType('resource').some(r => {
        if (r.startTime < transfer.start || r.responseStatus !== 200 ||
            !['xmlhttprequest','fetch'].includes(r.initiatorType)) return false
        const u = new URL(r.name)
        return u.origin === 'https://file.pinduoduo.com' &&
          u.pathname === '/api/galerie/cos_large_file/upload_complete'
      })
    }
    return transfer.complete
  }
  const ready = (count) => {
    if (!dialog) return false
    const field = evidenceField(dialog)
    const pending =
      items(field, '[aria-busy=true],[role=progressbar],progress').some(rendered) ||
      /上传中|存在未上传完成的凭证|上传失败/.test(field.innerText || '')
    return !pending && attachments(dialog) === count && (!inline || completedInlineImages(dialog) === count || uploadComplete(count))
  }
  if (target === 'checked' && args.count && dialog) {
    const report = evidenceField(dialog).innerText || ''
    const failure = report.match(/大文件上传信息已过期|网络错误|凭证上传失败|图片格式错误|图片过大/)
    if (failure) return {error: '图片上传失败，' + failure[0]}
  }
  if (target === 'checked') return { found: !!dialog && matches() && (!args.count || ready(args.count)) }
  if (target === 'upload' || target === 'upload_file') {
    if (!dialog || !matches() || attachments(dialog) !== args.index)
      return { error: '上传前凭证数量或订单不匹配' }
    const trigger = uploadTarget(dialog)
    const scope = trigger?.closest('[class*="UPD_list"]') || evidenceField(dialog)
    const inputs = items(scope, 'input[type=file]:not(:disabled)')
    const input = one(inputs.filter(n => !n.accept || n.accept.split(',').some(v =>
      ['.jpg','.jpeg','image/jpeg','image/*'].includes(v.trim().toLowerCase()))))
    if (!input) return { error: '未能唯一确认图片上传框' }
    if (target === 'upload_file') return attachImage(input, args)
  }
  function attachImage(input, args) {
    const bytes = Uint8Array.from(atob(args.image), (c) => c.charCodeAt(0))
    const type = bytes[0] === 137 ? 'png' : 'jpeg'
    const transfer = new DataTransfer()
    transfer.items.add(new File([bytes], 'chat-' + args.index + '.' + type, { type: 'image/' + type }))
    input.files = transfer.files
    input.dispatchEvent(new Event('change', { bubbles: true }))
    return { found: true }
  }
  if (target === 'clip') {
    if (document.querySelector('[data-hlxc-press]')) return {found:false}
    const state = read('chat_page_state'),
      layout = chatLayout(args)
    if (!state.found || state.signature !== args.signature || !layout?.table || !layout.search)
      return { error: '聊天记录已变化，无法核对截图' }
    const a = bounds(layout.search),
      b = bounds(layout.table)
    const left = Math.floor(Math.min(a.left, b.left) + scrollX),
      top = Math.floor(Math.min(a.top, b.top) + scrollY)
    const width = Math.ceil(Math.max(a.right, b.right) + scrollX) - left
    const height = Math.ceil(Math.max(a.bottom, b.bottom) + scrollY) - top
    if (left < 0 || top < 0 || width < 42 || height < 42 || width * height > 16000000)
      return { error: '聊天凭证区域无法完整截图' }
    return { found: true, box: { x: left, y: top, width, height } }
  }
  if (action === 'query') {
    const data = query(request)
    if (data) return data
  }
  const found = locate(target, args)
  const node = found.node
  if (!node || !rendered(node)) return { found: false }
  if (action === 'query')
    return { found: true, order: found.order, href: found.href || node.href, value: node.value }
  if (node.matches(':disabled,[aria-disabled=true]')) return { error: '操作控件不可用' }
  if (action === 'fill') {
    const proto =
      node instanceof HTMLInputElement ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(node, args.value)
    for (const name of ['input', 'change']) node.dispatchEvent(new Event(name, { bubbles: true }))
    return { found: node.value === args.value }
  }
  if (target === 'submit' && (!dialog || !matches() || !ready(args.count)))
    return { error: '提交前订单、选项、说明或凭证核对失败' }
  if (target === 'open_appeal' && !matches()) return { error: '申诉订单不一致' }
  if (target === 'first_order' && (!args.order || found.order !== args.order))
    return { error: '列表订单发生变化' }
  if (action !== 'click') return point(node,action)
  node.scrollIntoView({ block: 'center' })
  node.click()
  return { found: true }
}

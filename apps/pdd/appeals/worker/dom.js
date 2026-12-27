// Merchant DOM selectors adapted from pdd_apply_mgr appeal-dom and appeal-evidence.
const PDD_ORIGIN = 'https://mms.pinduoduo.com'
const { afterSalesApplication, evidenceLink, relatedDescription } = (() => {
  const evidenceLabels = { after_sales: '售后协商详情', order_chat: '聊天记录' }
  const normalized = (value) => value.replace(/\s+/g, ' ').trim()
  const visible = (element) => element.getClientRects().length > 0
  const text = (element) => normalized(element.innerText || element.textContent || '')
  function evidenceLink(root, kind) {
    const label = evidenceLabels[kind]
    const links = [
      ...root.querySelectorAll('a,button,[role=link],[role=button],[data-testid="beast-core-box"]'),
    ].filter((node) => visible(node) && text(node) === label)
    const inCompensation = links.filter((node) => {
      for (
        let region = node.parentElement, depth = 0;
        region && region !== root && depth < 6;
        region = region.parentElement, depth++
      ) {
        if (/上述问题基于订单聊天记录|如需核查完整记录|消费者补偿说明/.test(region.textContent ?? ''))
          return true
      }
      return false
    })
    if (inCompensation.length !== 1) return
    const node = inCompensation[0]
    const address = node.getAttribute('href')
    if (!address || /^(#|javascript:)/i.test(address.trim())) return { node }
    const url = new URL(address, location.href)
    if (url.origin === PDD_ORIGIN && url.href !== location.href) return { node, href: url.href }
  }
  function findLabel(root, labels) {
    const isLabel = (node) =>
      labels.includes(
        text(node)
          .replace(/[：:]$/, '')
          .trim()
      )
    const matches = [...root.querySelectorAll('dt,th,td,label,span,div,p')].filter(
      (node) =>
        visible(node) &&
        isLabel(node) &&
        ![...node.children].some((child) => visible(child) && isLabel(child))
    )
    return matches.length === 1 ? matches[0] : undefined
  }
  function fieldValue(root, labels) {
    const label = findLabel(root, labels)
    const labelText = label && text(label)
    for (
      let node = label, depth = 0;
      node && node !== root && depth < 3;
      node = node.parentElement ?? undefined, depth++
    ) {
      // Only traverse wrappers that still contain just the field label.
      if (text(node) !== labelText) return
      const sibling = node.nextElementSibling
      if (!sibling || !visible(sibling)) continue
      return sibling
    }
  }
  function readField(root, labels) {
    const field = fieldValue(root, labels)
    if (!field) return
    const value = text(field)
    if (/^(申请原因|申请说明|售后申请说明|退款原因|退款说明|订单编号|相关订单)(?:[：:]|$)/.test(value)) return
    return /^[-—]+$/.test(value) ? '' : value
  }
  function relatedDescription(root) {
    const field = fieldValue(root, ['相关描述'])
    if (!field) return
    // The detail page puts the review text before the source, timestamp and photos.
    const entries = [...field.querySelectorAll(':scope > [class*="detail_descItem__"]')]
    const values = entries.length
      ? entries.flatMap((entry) => {
          const body = entry.firstElementChild
          if (!body?.matches('div:not([class*="detail_descItemTime"]):not([class*="detail_descItemImages"])'))
            return []
          return text(body.querySelector('[class*="elli_outerWrapper"]') ?? body)
        })
      : [text(field)]
    const description = values.filter((value) => value && !/^(?:[-—]+|暂无相关描述)$/.test(value)).join('\n')
    if (description) return Array.from(description).slice(0, 1200).join('')
  }
  function afterSalesApplication(root, order) {
    if (!order) return
    const displayed = readField(root, ['订单编号', '订单号', '相关订单'])?.match(/\b\d{6}-\d{10,25}\b/)
    if (displayed && displayed[0] !== order) return
    const reason = readField(root, ['申请原因', '退款原因'])
    const description = readField(root, ['申请说明', '售后申请说明', '退款说明'])
    if (!reason || description === undefined) return
    return { reason: reason.slice(0, 500), description: description.slice(0, 1200) }
  }
  return { afterSalesApplication, evidenceLink, relatedDescription }
})()
const ORDER = /^\d{6}-\d{10,25}$/
const CONTROL = 'button,a,label,[role=button],[role=option],[role=radio],span,div,p,h1,h2,h3,h4'
const text = (node) => (node?.textContent || '').replace(/\s+/g, '').trim()
const rendered = (node) => node.getClientRects().length > 0
const items = (root, selector) => [...root.querySelectorAll(selector)]
const exact = (root, selector, value) =>
  items(root, selector).filter((node) => rendered(node) && text(node) === value.replace(/\s+/g, ''))
const one = (elements) => (elements.length === 1 ? elements[0] : undefined)
const button = (root, label) => one(exact(root, 'a,button,[role=button]', label))
const main = () => document.querySelector('main') ?? document.body
const bounds = (node) => node.getBoundingClientRect()
function leaf(root, label) {
  return exact(root, CONTROL, label).filter(
    (node) => ![...node.children].some((child) => text(child) === text(node))
  )
}
function formItem(label, root = document) {
  const node = one(exact(root, 'label,[class*="itemLabelContent"]', label))
  return node?.closest('[class*="Form_item_"]') ?? node?.parentElement?.parentElement
}
function appealDialog() {
  const native = one(
    items(document, '[data-testid="beast-core-modal-innerWrapper"]').filter(
      (node) =>
        rendered(node) &&
        leaf(node, '发起申诉').length === 1 &&
        !!button(node, '提交') &&
        !!node.querySelector('input[type=radio],[role=radio]')
    )
  )
  if (native) return native
  const title = one(leaf(document, '发起申诉'))
  for (let node = title?.parentElement; node && node !== document.body; node = node.parentElement) {
    if (button(node, '提交') && node.querySelector('input[type=radio],[role=radio],textarea')) return node
  }
  return undefined
}
function reasonControls(dialog) {
  const controls = items(dialog, 'label,[role=radio]').filter(
    (node) =>
      rendered(node) &&
      !!text(node) &&
      (node.matches('[role=radio]') || !!node.control?.matches('input[type=radio]')) &&
      !node.closest('[aria-disabled=true]') &&
      !node.control?.matches(':disabled')
  )
  return controls.filter(
    (node) =>
      !controls.some((parent) => parent !== node && parent.contains(node) && text(parent) === text(node))
  )
}
function inlineAppealReason() {
  if (window.location.pathname.replace(/\/$/, '') !== '/orders/appeals/negativeExperience') return undefined
  return one(
    items(main(), 'input[data-testid="beast-core-select-htmlInput"][placeholder="请选择申诉原因"]').filter(
      rendered
    )
  )
}
function inlineAppealReasons(select) {
  if (!select.closest('[data-testid="beast-core-select"][class*="ST_headerFocus"]')) return []
  const menu = one(
    items(
      document,
      '[data-testid="beast-core-portal-main"] ul[role="listbox"][class*="ST_dropdownPanel"]'
    ).filter((node) => rendered(node) && getComputedStyle(node).visibility === 'visible')
  )
  return menu
    ? items(menu, 'li[class*="ST_itemRendererLabel"]').filter(
        (node) =>
          rendered(node) && !!text(node) && !node.matches('[aria-disabled=true],[class*="disabled" i]')
      )
    : []
}
function evidenceField(dialog) {
  return formItem('申诉凭证', dialog) ?? dialog
}
function uploadTarget(dialog) {
  const field = evidenceField(dialog)
  const trigger = one(items(field, '[class*="upload_imgTrigger"]').filter(rendered))
  if (trigger) return trigger
  const tile = one(
    items(field, '[class*="MmsUpload___triggerWrapper"]').filter(
      (node) =>
        rendered(node) &&
        leaf(node, '上传图片').length === 1 &&
        !!node.parentElement?.querySelector('input[type=file][accept*=".jpg" i]')
    )
  )
  if (tile) return tile
  const input = one(items(field, 'input[type=file]'))
  if (!input) return undefined
  for (let node = input.parentElement; node && node !== field; node = node.parentElement) {
    const point = bounds(node)
    if (
      point.width >= 24 &&
      point.height >= 24 &&
      point.width <= 320 &&
      point.height <= 240 &&
      !node.textContent?.includes('示例')
    )
      return node
  }
  return undefined
}
function chatResultTable() {
  return one(items(document, '.search-order-sn-msg-table').filter(rendered))
}
function chatPanel(table) {
  const result = table?.querySelector('.result-panel') ?? table
  if (!result) return
  const heading = one(exact(result, '.result-col-header', '聊天记录'))
  if (heading) return heading.parentElement ?? undefined
  return table?.querySelector('.new-message-list') ? table : undefined
}
function emptyChatMessage(table = chatResultTable()) {
  if (!table) return undefined
  return one(exact(table, '.table-blank-text', '暂无聊天记录')) ?? one(leaf(table, '暂无聊天记录'))
}
function listRows() {
  return items(main(), 'table tbody tr').filter(
    (node) => rendered(node) && items(node, 'td').some((cell) => ORDER.test(text(cell)))
  )
}
function appealListPage() {
  const rows = listRows()
  const pager = one(items(main(), '[data-testid="beast-core-pagination"]').filter(rendered))
  const active =
    pager &&
    one(
      items(pager, 'li').filter(
        (node) => node.matches('[aria-current=page], [class*="pagerItemActive"]') && /^\d+$/.test(text(node))
      )
    )
  if ((pager && !active) || (!rows.length && !main().querySelector('[class*="emptyData"]'))) return
  const arrow = pager?.querySelector('[data-testid="beast-core-pagination-next"]')
  const next =
    arrow && rendered(arrow) && !arrow.matches('[disabled], [aria-disabled=true], [class*="disabled"]')
      ? (arrow.querySelector('button,a,[role=button]') ?? arrow)
      : undefined
  return {
    rows,
    page: active ? Number(text(active)) : 1,
    next,
    fingerprint: signature(
      rows
        .map((row) =>
          items(row, 'td')
            .map(text)
            .find((value) => ORDER.test(value))
        )
        .join('\n')
    ),
  }
}
function firstAppealableOrder(rows, args) {
  const excluded = new Set(args.skip)
  for (const row of rows) {
    const cells = items(row, 'td')
    const order = cells.map(text).find((value) => ORDER.test(value))
    if (
      !order ||
      (args.order && args.order !== order) ||
      excluded.has(order) ||
      !cells.some((cell) => /^可申诉/.test(text(cell)))
    )
      continue
    const node = button(row, '查看详情')
    if (node) return { node, order }
  }
  return {}
}
function chatSignature() {
  return signature(chatResultTable()?.textContent?.trim() ?? '')
}
function signature(content) {
  let hash = 2166136261
  for (const character of content) hash = Math.imul(hash ^ character.charCodeAt(0), 16777619)
  return String(hash >>> 0)
}
function chatLayout(args) {
  const search = document.querySelector('.search-panel')
  const query = search && button(search, '查询')
  const input = document.querySelector('input[placeholder="请输入订单/违规会话编号"]')
  const table = chatResultTable()
  if (input || !args.direct) {
    if (!table || (args.order && input?.value !== args.order)) return
    return { table, search, query, orderNode: input }
  }
  if (!args.order) return
  const params = new URL(location.href).searchParams
  const queryOrder = params.get('orderSn') ?? params.get('ordersn')
  if (queryOrder && queryOrder !== args.order) return
  const history =
    table ??
    one(items(main(), '.chat-history,.chat-records,[data-testid="order-chat-history"]').filter(rendered))
  if (!history) return
  const matches = leaf(main(), args.order).filter((node) => node.closest('.new-message-list') === null)
  const orderNode = one(matches)
  const identity = orderNode?.closest('tr,[data-testid="order-info"]') ?? orderNode?.parentElement
  if (
    !orderNode ||
    !identity ||
    (!queryOrder && !/订单号|订单编号|相关订单/.test(identity.textContent ?? ''))
  )
    return
  return { table: history, search: identity, query: undefined, orderNode }
}
function chatPage(args) {
  const table = chatLayout(args)?.table
  if (!table || (args.previous && chatSignature() === args.previous)) return undefined
  if (
    table.matches('[aria-busy=true]') ||
    items(table, '[aria-busy=true], [role=progressbar]').some(rendered)
  )
    return undefined
  const panel = chatPanel(table)
  if (!panel) return emptyChatMessage(table) ? { empty: true } : undefined
  const list = panel.querySelector('.new-message-list') ?? panel
  const messages = [...list.children].filter(
    (row) =>
      rendered(row) &&
      /\d{2}:\d{2}/.test(row.textContent || '') &&
      !!row.querySelector('img, [class*="avatar" i]')
  )
  const lastMessage = messages.at(-1)
  const empty = messages.length === 0 && !!emptyChatMessage(table)
  if (!lastMessage) return empty ? { empty } : undefined
  const messageSignature = signature(messages.map((row) => text(row)).join('\n'))
  if (messageSignature === args.previousMessages) return undefined
  const pager = panel.querySelector(
    '.table-pagination [data-testid="beast-core-pagination"], .table-pagination ul'
  )
  const entries = pager ? [...pager.children].filter(rendered) : []
  const numbers = entries.flatMap((row) => {
    const label = text(row)
    if (!/^\d+$/.test(label)) return []
    const node = row.querySelector('button,a,[role=button]') ?? row
    const active = [row, node].some(
      (item) =>
        item.matches('[aria-current=page],[aria-current=true],[aria-selected=true],[data-active=true]') ||
        /(?:^|[_\s-])(?:pagerItemActive|active|current|selected)(?:Page|Item)?(?:[_\s-]|$)/i.test(
          String(item.className)
        )
    )
    return [{ page: Number(label), node, row, active }]
  })
  const total = Number(/共有\s*(\d+)\s*条/.exec(pager?.textContent ?? '')?.[1] ?? messages.length)
  const active = one(numbers.filter((item) => item.active).map((item) => item.row))
  const current =
    numbers.find((item) => item.row === active)?.page ?? (numbers.length <= 1 ? (numbers[0]?.page ?? 1) : 0)
  if (!current || (args.page && current !== args.page) || (!numbers.length && total > messages.length))
    return undefined
  const last = numbers.at(-1)
  const previous = pager?.querySelector('[data-testid="beast-core-pagination-prev"]')
  const next = pager?.querySelector('[data-testid="beast-core-pagination-next"]')
  const arrow = (row) => {
    if (!row || !rendered(row)) return undefined
    const node = row.querySelector('button,a,[role=button]') ?? row
    return [row, node].some(
      (item) =>
        item.matches(':disabled,[aria-disabled=true],[disabled]') ||
        /(?:^|[_\s-])disabled(?:[_\s-]|$)/i.test(String(item.className))
    )
      ? undefined
      : node
  }
  const forward = arrow(next)
  const advance = last && last.page > current ? last : forward && { page: current + 1, node: forward }
  const back = numbers.find((item) => item.page === current - 1)?.node ?? arrow(previous)
  return {
    list,
    messages,
    lastMessage,
    current,
    advance: advance || undefined,
    back,
    count: messages.length,
    messageSignature,
  }
}
function compensationReason() {
  const label = one(['补偿原因', '补偿原因：', '补偿原因:'].flatMap((label) => leaf(main(), label)))
  for (let node = label; node && node !== main(); node = node.parentElement ?? undefined) {
    const raw = node.textContent?.trim() ?? ''
    const value = raw.replace(/^补偿原因[\s：:]*/, '').trim()
    if (value && value !== raw)
      return value.length <= 500 && !/相关订单|补偿类型|处理状态/.test(value) ? value : undefined
  }
  return undefined
}
function attachments(dialog) {
  if (!dialog) return 0
  const field = evidenceField(dialog)
  const trigger = uploadTarget(dialog)
  const imageCounter = /^(?:上传图片)?[（(]?([0-3])\/3[）)]?$/
  const candidates = items(field, 'span,div,label,p,small,[class*="upload_showNum"]').filter(rendered)
  if (trigger) candidates.unshift(trigger)
  const counts = new Set(
    candidates.flatMap((node) => {
      const count = imageCounter.exec(text(node))
      return count ? [Number(count[1])] : []
    })
  )
  return counts.size === 1 ? [...counts][0] : 0
}
function completedInlineImages(form) {
  const list = uploadTarget(form)?.closest('[class*="UPD_list"]')
  if (!list) return 0
  const uploaded = items(list, '[class*="UPD_thumbnailItem"]').filter((tile) => {
    if (!rendered(tile)) return false
    const remotePhoto = items(tile, 'img').some((node) => {
      const image = node
      return (
        rendered(image) &&
        image.complete &&
        image.naturalWidth > 0 &&
        /^https?:\/\//i.test(image.currentSrc || image.src)
      )
    })
    return (
      remotePhoto ||
      [tile, ...items(tile, 'div,span')].some(
        (node) => rendered(node) && /^url\(["']?https?:\/\//i.test(getComputedStyle(node).backgroundImage)
      )
    )
  })
  return uploaded.length
}
function locate(name, args) {
  const page = main()
  const wrap = (node) => ({ node: node ?? undefined })
  const link = (path) =>
    one(
      items(document, 'li.nav-item a[href]').filter(
        (node) => rendered(node) && new URL(node.href).pathname === path
      )
    )
  switch (name) {
    case 'order_menu':
      return wrap(link('/orders/appeals'))
    case 'chat_menu':
      return wrap(link('/mms-chat/search'))
    case 'shop_group':
      return wrap(one(leaf(document, '店铺管理')))
    case 'chat_group':
      return wrap(one(leaf(document, '多多客服')) ?? one(leaf(document, '拼多多客服')))
    case 'entry': {
      const card = one(
        items(page, '[class*="clickableCard"]').filter(
          (node) => leaf(node, '消费者负向体验申诉').length === 1
        )
      )
      return wrap(card && button(card, '去申诉'))
    }
    case 'eligible':
      return wrap(button(page, '查看可申诉订单'))
    case 'reset':
      return wrap(button(page.querySelector('form') ?? page, '重置'))
    case 'query':
      return wrap(button(page.querySelector('form') ?? page, '查询'))
    case 'list_input':
      return wrap(page.querySelector('input[placeholder="请输入完整订单编号"]'))
    case 'list_status': {
      const field = formItem('处理状态', page)
      return wrap(
        field?.querySelector(
          '[data-testid="beast-core-select-header"], [role=combobox], [class*="SLC_outerWrapper"], input'
        )
      )
    }
    case 'all_status_option':
      return wrap(one(exact(document, 'ul[role=listbox] li', '全部')))
    case 'first_order':
      return firstAppealableOrder(listRows(), args)
    case 'appeal_list_next': {
      const state = appealListPage()
      return wrap(state?.page === args.page ? state?.next : undefined)
    }
    case 'order_number': {
      const label = one(leaf(page, '相关订单'))
      const row = label?.closest('[class*="detail_basicRightItem"]') ?? label?.parentElement
      const node =
        row &&
        one(
          items(row, 'a,span').filter(
            (element) =>
              ORDER.test(text(element)) &&
              ![...element.children].some((child) => text(child) === text(element))
          )
        )
      return node ? { node, order: text(node) } : {}
    }
    case 'detail_after_sales':
    case 'detail_order_chat': {
      if (!args.order || locate('order_number', {}).order !== args.order) return {}
      const link = evidenceLink(page, name === 'detail_after_sales' ? 'after_sales' : 'order_chat')
      return link ? { ...link, order: args.order } : {}
    }
    case 'chat_mode':
      return wrap(one(exact(page, 'label', '按订单/违规会话编号查询')))
    case 'chat_input':
      return wrap(page.querySelector('input[placeholder="请输入订单/违规会话编号"]'))
    case 'chat_query':
      return wrap(button(page.querySelector('.search-panel') ?? page, '查询'))
    case 'chat_panel':
    case 'chat_tail':
    case 'chat_forward':
    case 'chat_back': {
      const state = chatPage(args)
      if (state?.empty) return { noChat: true }
      if (name === 'chat_forward')
        return wrap(state?.advance?.page === args.destination ? state?.advance?.node : undefined)
      if (name === 'chat_back') return wrap(state?.back)
      return wrap(name === 'chat_tail' ? state?.lastMessage : state?.list)
    }
    case 'open_appeal':
      return wrap(button(page, '我要申诉'))
    case 'open_reasons':
      return wrap(inlineAppealReason()?.closest('[data-testid="beast-core-select"]'))
    case 'confirm': {
      const original = button(document, '确认并提交')
      if (original || !inlineAppealReason()) return wrap(original)
      const confirmation = one(
        items(document, '[data-testid="beast-core-modal-innerWrapper"]').filter(rendered)
      )
      return wrap(confirmation && button(confirmation, '确认提交'))
    }
    case 'dialog':
      return wrap(appealDialog())
    case 'page':
      return wrap(document.body)
  }
  const inline = inlineAppealReason()
  const dialog = inline ? page : appealDialog()
  if (!dialog) return {}
  switch (name) {
    case 'reason': {
      const options = inline ? inlineAppealReasons(inline) : reasonControls(dialog)
      for (const reason of args.reasons ?? []) {
        const node = one(options.filter((option) => text(option) === reason.replace(/\s+/g, '')))
        if (node) return { node, reason }
      }
      return {}
    }
    case 'summary':
      return wrap(one(items(dialog, 'textarea').filter(rendered)))
    case 'upload':
      return wrap(uploadTarget(dialog))
    case 'submit':
      return wrap(button(dialog, inline ? '提交申请' : '提交'))
  }
  return {}
}
function query(request) {
  if (request.target === 'attempt_verified') {
    const input = locate('list_input', {}).node
    const matches =
      !!request.args?.order &&
      input?.value === request.args.order &&
      listRows().some((row) => {
        const cells = items(row, 'td')
        return (
          cells.some((cell) => text(cell) === request.args?.order) &&
          cells.some((cell) =>
            /^(已申诉|申诉中|申诉通过|申诉未通过|申诉成功|申诉失败|已提交|已通过|未通过)/.test(text(cell))
          )
        )
      })
    return { ok: true, found: matches }
  }
  if (request.target === 'appeal_list_page' && request.action === 'query') {
    const state = appealListPage()
    if (!state) return { ok: true, found: false }
    const { order } = firstAppealableOrder(state.rows, request.args ?? {})
    return {
      ok: true,
      found: true,
      order,
      page: state.page,
      has_next: !!state.next,
      fingerprint: state.fingerprint,
    }
  }
  if (request.target === 'appeal_order_state') {
    const input = locate('list_input', {}).node
    const order = request.args?.order
    if (!order || input?.value !== order) return { ok: true, found: false }
    const statuses = new Set(
      listRows().flatMap((row) => {
        const table = row.closest('table')
        if (!table || table.closest('[aria-busy=true]')) return []
        const cells = items(row, 'td')
        if (text(cells[0] ?? row) !== order) return []
        const index = items(table, 'thead th').findIndex((cell) => text(cell) === '处理状态')
        const cell = cells[index]
        return cell ? [text(cell)] : []
      })
    )
    const status = statuses.size === 1 ? [...statuses][0] : ''
    const processing_status = /^(申诉未通过|申诉不通过|申诉失败|未通过)/.test(status)
      ? 'rejected'
      : /^(申诉通过|申诉成功|已通过)/.test(status)
        ? 'passed'
        : undefined
    return { ok: true, found: !!status, status, processing_status }
  }
  if (request.target === 'chat_signature')
    return { ok: true, signature: chatSignature(), empty: !!emptyChatMessage() }
  if (request.target === 'chat_page_state') {
    const state = chatPage(request.args ?? {})
    if (state?.empty) {
      const table = chatLayout(request.args ?? {})?.table
      return { ok: true, found: true, empty: true, signature: signature(table?.textContent?.trim() ?? '') }
    }
    return {
      ok: true,
      found: !!state,
      page: state?.current,
      advance: state?.advance?.page,
      count: state?.count,
      signature: state?.messageSignature,
      messages: state?.messages
        ?.map((row) => (row.innerText || row.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 1200))
        .filter(Boolean),
    }
  }
  if (request.target === 'compensation_reason') {
    const order = request.args?.order
    const reason = order && locate('order_number', {}).order === order ? compensationReason() : undefined
    return {
      ok: true,
      found: !!reason,
      reason,
      buyer_description: reason ? relatedDescription(main()) : undefined,
    }
  }
  if (request.action === 'query' && request.target === 'after_sales_application') {
    const application = afterSalesApplication(main(), request.args?.order)
    return { ok: true, found: !!application, application }
  }
  if (request.target === 'appeal_identity') {
    const url = new URL(window.location.href)
    const order = request.args?.order
    const ticket = url.searchParams.get('ticketSn')
    const inline = url.pathname.replace(/\/$/, '') === '/orders/appeals/negativeExperience'
    if (inline) {
      if (!order || !ticket || ticket !== request.args?.ticket || url.searchParams.get('orderSn') !== order)
        return { error: '新版申诉页与订单详情的单号或申诉编号不一致' }
      const link = one(exact(main(), '[class*="orderInfoHeader"] a', order))
      const select = inlineAppealReason()
      return {
        ok: true,
        found: !!link && !!select,
        ticket,
        reason: select?.value.replace(/\s+/g, ''),
        documentTime: performance.timeOrigin,
      }
    }
    return { ok: true, found: !!order && locate('order_number', {}).order === order, ticket }
  }
  if (request.target === 'appeal_reasons') {
    const inline = inlineAppealReason()
    if (inline) {
      const reasons = inlineAppealReasons(inline).map(text)
      return { ok: true, found: reasons.length > 0, reasons }
    }
    const dialog = appealDialog()
    const reasons = dialog ? reasonControls(dialog).map(text) : []
    const busy =
      dialog?.matches('[aria-busy=true]') ||
      (dialog && items(dialog, '[aria-busy=true],[role=progressbar]').some(rendered))
    return { ok: true, found: !!dialog && !busy, reasons }
  }
}

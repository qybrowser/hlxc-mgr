;({ xhs, id, limit, action, option }) => {
  const all = (s, n = document) => Array.from(n.querySelectorAll(s))
  const one = (s, n = document) => n.querySelector(s)
  const text = (n) => (n?.innerText || n?.textContent || '').trim()
  const visible = (n) => n.getClientRects().length && getComputedStyle(n).visibility !== 'hidden'
  const page = (document.body?.innerText || '').slice(0, 4000)
  if (
    all('#captcha_container,.captcha-verify-container,[id*="captcha-verify"],iframe[src*="/captcha/"]').some(
      visible
    ) ||
    /请完成下方验证|请完成安全验证|访问频繁|安全限制|拖动滑块完成/.test(page)
  )
    return { halt: '平台要求验证' }
  if (
    all('.login-container,.login-modal,[data-e2e="login-modal"]').some(visible) ||
    /扫码登录后|登录后查看评论|请登录后继续/.test(page)
  )
    return { halt: '需要扫码登录' }
  if (action === 'links') {
    const selector = xhs
      ? 'section.note-item a[href],.feeds-container a.cover[href]'
      : 'a[href*="/video/"],a[href*="/note/"]'
    const links = all(selector).filter(
      (n) =>
        n.closest('section.note-item,[data-e2e*="search"],[id*="search-result"],.feeds-container') &&
        visible(n)
    )
    return { links: links.map((n) => n.href), empty: /暂无相关结果|没有找到相关/.test(page) }
  }
  function scroll(node) {
    for (let p = node; p; p = p.parentElement)
      if (
        p.clientHeight &&
        p.scrollHeight > p.clientHeight + 5 &&
        /scroll|auto/.test(getComputedStyle(p).overflowY)
      ) {
        p.scrollBy(0, p.clientHeight * 0.85)
        return {}
      }
    window.scrollBy(0, innerHeight * 0.9)
    return {}
  }
  if (action === 'more')
    return scroll(one(xhs ? 'section.note-item' : '[data-e2e*="search-card"],a[href*="/video/"]'))
  if (action === 'filter') {
    const label = (n) => text(n).replace(/\s+/g, '')
    const toggle = all('span,button,div').find((n) => visible(n) && label(n) === '筛选')
    if (toggle) toggle.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }))
    const choices = all(
      '[class*="filter"] span,[class*="filter"] li,[class*="filter"] button,[class*="filter"] div,[data-e2e*="filter"] span'
    )
    const target = choices.reverse().find((n) => visible(n) && option.includes(label(n)))
    if (!target) return { found: false }
    target.click()
    return { found: true }
  }
  const selector = xhs ? '.comment-item' : '[data-e2e="comment-item"]'
  if (action === 'scroll') return scroll(one(selector) || one('.note-scroller'))
  if (action === 'open') {
    const icon = one('[data-e2e="feed-comment-icon"],[data-e2e="video-comment-icon"]')
    if (!one(selector) && icon && visible(icon)) icon.click()
    return {}
  }
  if (!location.pathname.endsWith('/' + id)) return { invalid: true }
  const note = window.__INITIAL_STATE__?.note?.noteDetailMap?.[id]?.note
  const title = xhs
    ? text(one('#detail-title')) || note?.title
    : text(one('[data-e2e="video-desc"],[data-e2e="detail-video-info"] h1,h1'))
  const body = xhs ? text(one('#detail-desc')) || note?.desc : title

  const author = xhs
    ? text(one('.author-wrapper .username,.author-container .username'))
    : all(
        '[data-e2e="video-author-name"],[data-e2e="user-info"] a[href*="/user/"],[data-e2e="detail-video-info"] a[href*="/user/"]'
      )
        .filter((n) => visible(n) && n.pathname !== '/user/self' && !n.closest('[data-e2e="comment-item"]'))
        .map(text)
        .find(Boolean) || ''
  const post = {
    title: (title || body || '').slice(0, 300),
    body: (body || '').slice(0, 6000),
    author: author.slice(0, 120),
  }
  const items = []
  for (const node of all(selector)) {
    if (items.length >= limit) break
    const a = one(
      xhs ? '.author a[href*="/user/profile/"],a[href*="/user/profile/"]' : 'a[href*="/user/"]',
      node
    )
    const uid = a?.pathname.match(xhs ? /^\/user\/profile\/([\w-]+)\/?$/ : /^\/user\/([\w-]+)\/?$/)?.[1]
    if (!uid || uid === 'self') continue
    const name = text(a) || text(all('a[href]', node).find((n) => n.pathname === a.pathname && text(n)))
    const message = (n) =>
      text(
        one(
          xhs
            ? '.content .note-text,.content'
            : '[data-e2e="comment-content"],[data-e2e="comment-level-1"],[data-e2e="comment-level-2"],.comment-content',
          n
        )
      )
    const content = message(node)
    if (!content) continue
    const meta = text(one(xhs ? '.date' : '[data-e2e="comment-time"],.comment-time', node)).split(/[·•\n\s]+/)
    let cid = (node.dataset.commentId || node.id || '').replace(/^comment-/, '')
    if (!/^[\w-]{5,120}$/.test(cid)) cid = ''
    const parent = node
      .closest('.reply-container,.reply-list')
      ?.closest('.parent-comment')
      ?.querySelector('.comment-item')
    items.push({
      uid,
      cid,
      name: name.slice(0, 120),
      content: content.slice(0, 2500),
      parent: parent ? message(parent).slice(0, 800) : '',
      published: meta[0].slice(0, 60),
      region: (meta[1] || '').slice(0, 60),
    })
  }
  // Xiaohongshu marks a post without comments with .no-comments ("这是一片荒地点击评论"); read the
  // element, not page text, which is cut at 4000 characters. No marker and no comments stays a failure.
  const bare =
    xhs && !one(selector) && all('.comments-el .no-comments,.no-comments,.no-comments-text').some(visible)
  return {
    post,
    items,
    empty: bare || /暂无评论|还没有评论|抢首评|暂无评论，快来|这是一片荒地/.test(page),
    end: /到底了|没有更多评论|暂时没有更多|没有更多了/.test(page),
  }
}

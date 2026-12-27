// Installed only in the workflow's own merchant documents.
function checkNotices() {
  const key = Symbol.for('hlxc.pdd.appeals.notices')
  if (window[key]) return window[key].check()
  const visible = node => {
    const r = node.getBoundingClientRect()
    return r.width > 0 && r.height > 0 && r.left > innerWidth * 0.45 &&
      r.top >= 0 && r.top < innerHeight * 0.55 &&
      node.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))
  }
  const selector = '[class*="ImportantList_msgbox"] [class*="ImportantList_close"]'
  function closeButton() {
    const direct = [...document.querySelectorAll(selector)].filter(visible)
    if (direct.length === 1) return direct[0]
    const panels = document.querySelectorAll('[class*="notice" i],[class*="notification" i],[class*="popover" i],[class*="panel" i],[class*="float" i]')
    for (const panel of panels) {
      const box = panel.getBoundingClientRect()
      if (!box.width || box.width > 650 || box.left < innerWidth * .4 || box.top > innerHeight / 2) continue
      if (![...panel.querySelectorAll('span,div')].some(n => !n.childElementCount &&
            n.getClientRects().length && /^新消息(?:\(\d+\)|（\d+）)?$/.test(n.textContent.replace(/\s+/g,'')))) continue
      const nodes = [...panel.querySelectorAll('[aria-label="收起"],[title="收起"],[aria-label="关闭"],[title="关闭"],[class*="collapse" i],[class*="arrowUp" i]')]
        .filter(n => visible(n) && n.getBoundingClientRect().top < box.top + 55)
      if (nodes.length === 1) return nodes[0]
    }
  }
  let last = 0, count = 0, timer, stopped = false
  function check() {
    if (stopped || document.hidden) return false
    const node = closeButton()
    if (!node || node.closest('[role=dialog],[aria-modal=true],form')) {
      count = 0
      return false
    }
    if (performance.now() - last < 450 && count) return true
    if (count >= 2) throw Error('notice')
    count++
    last = performance.now()
    node.click()
    return true
  }
  function schedule() {
    if (timer || stopped) return
    timer = setTimeout(() => {
      timer = undefined
      try { if (check()) schedule() } catch { /* Stop on the next worker check. */ }
    }, 130)
  }
  const observer = new MutationObserver(schedule)
  observer.observe(document.body, {subtree:true,childList:true,attributes:true,attributeFilter:['class','style','hidden']})
  function stop() {
    stopped = true
    observer.disconnect()
    clearTimeout(timer)
    document.removeEventListener('visibilitychange',schedule)
    delete window[key]
  }
  document.addEventListener('visibilitychange',schedule)
  window.addEventListener('pagehide',stop,{once:true})
  window[key] = {check,stop}
  return check()
}

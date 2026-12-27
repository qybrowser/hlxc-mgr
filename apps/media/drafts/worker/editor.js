;async (action, xhs, p, body) => {
  const all = (s, root = document) => [...root.querySelectorAll(s)]
  const text = (n) => (n?.innerText || '').trim()
  const visible = (n) =>
    n.getClientRects().length &&
    n.getBoundingClientRect().right > 0 &&
    getComputedStyle(n).visibility !== 'hidden'
  const byText = (s, v) => all(s).find((n) => visible(n) && text(n) === v)
  const wait = (ms) => new Promise((ok) => setTimeout(ok, ms))
  const video = p.kind === '视频',
    article = p.kind === '文本'
  const screen = text(document.body)
  const blocked = /请先登录|扫码登录|验证码登录|请完成安全验证|请完成下方验证/.test(screen)
  if (blocked) return { stop: '平台要求登录或安全验证，请手动处理后再运行' }
  if (action === 'receipt') {
    const message = all(
      '[role=alert], [role=status], [class*=toast], [class*=message], [class*=success], h1,h2,h3'
    )
      .filter((n) => visible(n) && !n.closest('[contenteditable]'))
      .map(text)
    if (p.draft) {
      // 暂存离开 shows a short toast ("保存成功" on Xiaohongshu) and then leaves the editor.
      const toast = all('body *').some(
        (n) =>
          visible(n) &&
          n.childElementCount === 0 &&
          /^(保存成功|暂存成功|已保存|草稿保存成功|已存草稿|已保存至草稿箱)[！!。]?$/.test(text(n))
      )
      const left =
        !all('input[placeholder*="标题"]').some(visible) &&
        (xhs ? !!byText('.creator-tab', '上传图文') : /\/content\/upload$/.test(location.pathname))
      return toast || left ? { status: '已存草稿' } : {}
    }
    const hit = message.find(
      (s) =>
        /^(作品|笔记|视频|图文)?(定时|预约)?(发布成功|已发布|提交成功|已提交审核|发布完成|设置成功)([！!，,。\s]|$)/.test(s) &&
        s.length < 150
    )
    if (hit)
      return {
        status: /审核/.test(hit)
          ? '已提交审核'
          : /发布成功|已发布|发布完成/.test(hit)
            ? '发布成功'
            : '已提交',
      }
    return {}
  }
  if (action === 'select') {
    const caption = article
      ? xhs
        ? '写长文'
        : '发布文章'
      : xhs
        ? video
          ? '上传视频'
          : '上传图文'
        : video
          ? '发布视频'
          : '发布图文'
    const tab = byText(xhs ? '.creator-tab' : '[class*="tab-item"]', caption)
    if (!tab) return {}
    if (!video) tab.click()
    return { ok: true }
  }
  if (action === 'file') {
    const inputs = all('input[type=file]')
    const idx = inputs.findIndex((n) => (video ? /mp4/i.test(n.accept) : /jpg|jpeg/i.test(n.accept)))
    return { ok: idx >= 0, index: idx, multiple: inputs[idx]?.multiple }
  }
  const title = all('input[placeholder*="标题"]').find((n) => visible(n) && !n.placeholder.includes('付费'))
  const editor = all(
    xhs || article
      ? '.tiptap.ProseMirror[contenteditable=true]'
      : '.editor-kit-container[contenteditable=true]'
  ).find(visible)
  if (/上传失败|文件格式不支持|视频转码失败|解析失败/.test(screen)) return { stop: '平台提示上传或解析失败' }
  if (!title || !editor) return {}
  if (action === 'ready') {
    // Douyin moved its editors from /post/image|video to /publish-media/image-text|video.
    const page = video ? /\/(post|publish-media)\/video$/ : /\/(post\/image|publish-media\/image-text)$/
    if (!xhs && !page.test(location.pathname)) return {}
    if (/上传中\s*\d+%|文件解析中|取消上传|正在上传视频/.test(screen)) return {}
    if (!video) {
      const m = screen.match(xhs ? /(\d+)\s*\/\s*18/ : /已添加(\d+)张图片/)
      // Newer Douyin pages show one CDN thumbnail per uploaded image beside "继续添加".
      const thumbs = all('[class^="img-"] > img').filter(
        (n) => visible(n) && /^https:/.test(n.src) && n.getBoundingClientRect().width < 140
      ).length
      const count = m ? Number(m[1]) : !xhs && byText('div,span,button', '继续添加') ? thumbs : -1
      if (count !== p.assets.length) return {}
    }
    return { ok: true }
  }
  const center = (n) => {
    n.scrollIntoView({ block: 'center' })
    const r = n.getBoundingClientRect()
    return [r.x + r.width / 2, r.y + r.height / 2]
  }
  const normalize = (v) =>
    v
      .replace(/[\u200b\uFEFF\r]/g, '')
      .replace(/\s+/g, ' ')
      .trim()
  const fieldText = () => normalize(editor.innerText)
  // Douyin's editor (.ace-line rows) drops "\n" from inserted text, so a multi-paragraph body is
  // typed by the caller line by line with real Enter key presses, and checked line by line.
  const rows = !xhs && editor.matches('.editor-kit-container')
  const lines = (v) => v.split('\n').map(normalize).filter(Boolean)
  const squash = (v) => normalize(v).replace(/\s/g, '')
  if (article && xhs) body = p.xhs_intro.trim()
  // "fill" may run again after a real mouse click; text this run already typed is left alone.
  // Rows: the same characters with different line breaks is this run's typing, judged line by line below.
  const filled =
    normalize(title.value) === normalize(p.title) &&
    (fieldText() === normalize(body) || (rows && !!body && squash(editor.innerText) === squash(body)))
  if (action === 'fill' && (!article || xhs) && !filled) {
    if ((title.value.trim() && (!article || title.value.trim() !== p.title.trim())) || fieldText())
      return { stop: '平台编辑器已有内容，已停止以免覆盖原稿' }
    for (const [el, val] of [
      [title, p.title.trim()],
      [editor, body],
    ]) {
      if (!val || (el === title && article && title.value.trim())) continue
      el.focus()
      if (el === editor && rows && val.includes('\n')) {
        const range = document.createRange()
        range.selectNodeContents(editor)
        range.collapse(false)
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        return { type: val.split('\n') }
      }
      document.execCommand('insertText', false, val)
      el.blur()
      await wait(220)
    }
  }
  const same = rows
    ? lines(editor.innerText).join('\n') === lines(body).join('\n')
    : fieldText() === normalize(body)
  if (normalize(title.value) !== normalize(p.title) || !same)
    return {
      stop:
        rows && squash(editor.innerText) === squash(body)
          ? '正文分段回读不一致，换行可能未生效'
          : '标题或正文回读不一致，可能超长或被平台截断',
    }
  const check = async (input, desired) => {
    if (!input || input.disabled) return false
    if (input.checked !== desired && action === 'fill') {
      input.click()
      await wait(350)
    }
    return input.checked === desired
  }
  // Both platforms take "YYYY-MM-DD HH:MM" typed into their date picker; the read-back decides.
  const when = async (selector) => {
    const input = all(selector).find(visible)
    if (!input) return false
    if (input.value !== p.schedule && action === 'fill') {
      input.focus()
      input.select()
      document.execCommand('insertText', false, p.schedule)
      await wait(300)
      for (const type of ['keydown', 'keyup'])
        input.dispatchEvent(new KeyboardEvent(type, { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }))
      await wait(300)
      input.blur()
      document.body.click()
      await wait(500)
    }
    return all(selector).find(visible)?.value === p.schedule
  }
  if (xhs) {
    const setting = (name) =>
      all('.custom-switch-card')
        .find((n) => text(n) === name)
        ?.querySelector('input[type=checkbox]')
    if (!video && !(await check(setting('允许正文复制'), p.xhs_copy)))
      return { stop: '无法确认允许正文复制选项' }
    const scope = () => text(document.querySelector('.permission-card-select .d-select-description'))
    if (scope() !== p.scope && action === 'fill') {
      // The dropdown only opens on a real (trusted) mouse click; the caller performs it and runs fill again.
      const option = byText('.custom-option .name', p.scope)
      if (option) {
        option.click()
        await wait(400)
        if (scope() !== p.scope) return { mouse: center(option.closest('.custom-option') || option) }
      } else {
        const select = document.querySelector('.permission-card-select .d-select')
        if (!select) return { stop: '未找到可见范围' }
        return { mouse: center(select) }
      }
    }
    if (scope() !== p.scope) return { stop: '小红书可见范围与任务不符' }
    const timer = setting('定时发布')
    if ((p.schedule || timer) && !(await check(timer, !!p.schedule)))
      return { stop: '无法确认小红书定时发布开关' }
    if (p.schedule && !(await when('.post-time-wrapper input.d-text')))
      return { stop: '小红书定时发布时间未生效，请确认在 1 小时后、14 天内' }
  } else {
    const radio = (v) => byText('label', v)?.querySelector('input[type=checkbox]')
    for (const name of [p.scope, ...(article ? [] : [p.dy_save ? '允许' : '不允许'])]) {
      if (!(await check(radio(name), true))) return { stop: '抖音设置无法确认 · ' + name }
    }
    if (!(await check(radio(p.schedule ? '定时发布' : '立即发布'), true)))
      return { stop: '抖音发布时间选项无法确认' }
    if (p.schedule && !(await when('.semi-datepicker input')))
      return { stop: '抖音定时发布时间未生效，请确认在 2 小时后、14 天内' }
    if (video && radio('同时发布到')?.checked) return { stop: '检测到同步发布，已停止' }
  }
  return { ok: true }
}

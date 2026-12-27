;async (action, xhs, p, body) => {
  const all = (s) => [...document.querySelectorAll(s)]
  const text = (n) => (n?.innerText || '').trim()
  const visible = (n) => n.getClientRects().length > 0 && n.getBoundingClientRect().right > 0
  const find = (s, t) => all(s).find((n) => visible(n) && text(n) === t)
  const pause = (ms) => new Promise((ok) => setTimeout(ok, ms))
  const normal = (v) =>
    v
      .replace(/[\u200b\uFEFF\r]/g, '')
      .replace(/\s+/g, ' ')
      .trim()
  const click = (n) => {
    if (!n || n.disabled) return {}
    n.click()
    return { ok: true }
  }
  if (action === 'article-open') return click(find('button,a,div,span', xhs ? '开始写作' : '我要发文'))
  if (action === 'article-next') return click(document.querySelector('button.article-next-button'))
  if (action === 'article-style')
    return click(find('.cover-candidate.is-ready .cover-candidate-name', p.xhs_style))
  if (action === 'article-cover') return click(find('button', '添加封面'))
  if (action === 'article-final')
    return {
      ok:
        !!document.querySelector('xhs-publish-btn') &&
        !!document.querySelector('input[placeholder*="填写标题"]'),
    }
  if (action === 'article-crop') return click(find('button[class*="completeButton"]', '完成'))
  if (action === 'article-cropped')
    return { ok: !find('button[class*="completeButton"]', '完成') && !!find('span', '编辑封面') }
  const title = all(xhs ? 'textarea.title-input' : 'input[placeholder*="请输入文章标题"]').find(visible)
  const editor = all('.tiptap.ProseMirror[contenteditable=true]').find(visible)
  if (!title || !editor) return {}
  const summary = all('input[placeholder*="添加内容摘要"]').find(visible)
  if (action === 'article-write') {
    if (title.value.trim() || normal(text(editor)) || summary?.value?.trim())
      return { stop: '原生文章已有内容，未覆盖已有草稿' }
    const fields = [
      [title, p.title.trim()],
      [editor, body],
    ]
    if (!xhs && p.dy_summary) {
      if (!summary) return { stop: '未识别文章摘要输入框' }
      fields.push([summary, p.dy_summary])
    }
    for (const [n, value] of fields) {
      n.focus()
      document.execCommand('insertText', false, value)
      n.blur()
      await pause(200)
    }
  }
  if (
    normal(title.value) !== normal(p.title) ||
    normal(text(editor)) !== normal(body) ||
    (!xhs && normal(summary?.value || '') !== normal(p.dy_summary))
  )
    return { stop: '原生文章回读不一致，请核对文章长度、标题和摘要' }
  return { ok: true }
}

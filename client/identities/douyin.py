ORIGIN = "https://www.douyin.com"
PROBE = r"""(() => {
  if(location.origin !== 'https://www.douyin.com' || location.pathname !== '/user/self') return null
  if(![...document.querySelectorAll('[data-e2e="live-avatar"],header a[href="/user/self"] img')].some(n=>n.getClientRects().length)) return null
  try {
    const raw = document.getElementById('RENDER_DATA')?.textContent || ''
    const info = JSON.parse(decodeURIComponent(raw))?.app?.user?.info
    const id = String(info?.secUid || info?.sec_uid || '')
    if (!/^[\w-]{6,120}$/.test(id)) return null
    return {external_id:id,name:String(info.nickname || info.nickName || '抖音用户 '+id.slice(-6)).trim().slice(0,80)}
  } catch {return null}
})()"""

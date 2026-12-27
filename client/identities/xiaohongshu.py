ORIGIN = "https://www.xiaohongshu.com"
PROBE = r"""(() => {
  if(location.origin !== 'https://www.xiaohongshu.com') return null
  const unwrap = x => x?.__v_isRef ? x.value : x
  const user = window.__INITIAL_STATE__?.user
  const info = unwrap(user?.userInfo)
  const id = String(info?.userId || '')
  if (unwrap(user?.loggedIn) !== true || info?.guest || !/^[\w-]{6,120}$/.test(id)) return null
  return {external_id:id, name:String(info.nickname || info.nickName || '小红书用户 '+id.slice(-6)).trim().slice(0,80)}
})()"""

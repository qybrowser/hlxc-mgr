ORIGIN = "https://www.goofish.com"
# Cookies such as unb survive an expired session, so confirm through the signed-in mtop APIs.
PROBE = r"""(async () => {
  if (location.origin !== 'https://www.goofish.com' || !window.lib?.mtop?.request) return null;
  const call = api => window.lib.mtop.request({api, v:'1.0', data:{}, type:'POST', dataType:'json'})
    .then(r => r?.data, () => null);
  const user = await call('mtop.taobao.idlemessage.pc.loginuser.get');
  const id = String(user?.userId || '');
  if (!/^[1-9][0-9]{0,19}$/.test(id)) return null;
  const nav = await call('mtop.idle.web.user.page.nav');
  const name = String(nav?.module?.base?.displayName || '闲鱼用户 ' + id.slice(-6)).trim().slice(0, 80);
  return {external_id:id, name};
})()"""

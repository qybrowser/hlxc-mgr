ORIGIN = "https://www.zhipin.com"
PROBE = """(() => {
  if (location.origin !== 'https://www.zhipin.com') return null;
  if (['/login','/passport','/security','/verify','/safe/'].some(key => location.pathname.toLowerCase().includes(key))) return null;
  if (/(请完成验证|安全验证|访问异常|访问过于频繁|拖动滑块|请先登录|扫码登录后)/.test(document.body?.innerText.slice(0,500) || '')) return null;
  const page = window._PAGE || {};
  const uid = String(page.uid || '');
  const nav = document.querySelector('.nav-figure .label-text, .nav-figure .name, .user-nav .user-name');
  const shown = nav?.innerText?.trim();
  const label = String(page.name || '').trim();
  const header = document.querySelector('#header, header, .user-nav')?.innerText || '';
  const name = shown || ((page.isLogin === true || (label && header.includes(label))) ? label : '');
  if (!name || !/^[1-9]\\d*$/.test(uid) || /登录|注册/.test(name)) return null;
  return {external_id:uid, name};
})()"""

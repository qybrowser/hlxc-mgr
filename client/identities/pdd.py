ORIGIN = "https://mms.pinduoduo.com"
PROBE = """(async () => {
  if (location.origin !== 'https://mms.pinduoduo.com') return null;
  const label = document.querySelector('.mms-header__user-info .user-name-name')?.innerText?.trim();
  if (!label || location.pathname.includes('/login')) return null;
  const response = await fetch('/earth/api/mallInfo/commonMallInfo', {
    redirect:'error', cache:'no-store', signal:AbortSignal.timeout(5000)
  });
  if (!response.ok) return null;
  const mall = (await response.json())?.result;
  if (!mall?.mall_id || !mall.mall_name || mall.mall_name.trim() !== label) return null;
  return {external_id:String(mall.mall_id), name:label};
})()"""

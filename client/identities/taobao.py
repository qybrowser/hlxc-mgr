ORIGIN = "https://myseller.taobao.com"
# The seller workbench identity is the shop. A buyer-only Taobao login returns no shopId.
PROBE = r"""(async () => {
  if (location.origin !== 'https://myseller.taobao.com' || !window.lib?.mtop?.request) return null;
  const shop = await window.lib.mtop.request({
    api:'mtop.taobao.jdy.resource.shop.info.get', v:'1.0', data:{}, type:'GET', dataType:'json'
  }).then(r => r?.data?.result, () => null);
  const id = String(shop?.shopId || '');
  if (!/^[1-9][0-9]{0,19}$/.test(id) || !shop.shopName) return null;
  return {external_id:id, name:String(shop.shopName).trim().slice(0, 80)};
})()"""

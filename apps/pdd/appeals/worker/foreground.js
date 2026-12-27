// Two screen anchors let the Windows helper check the actual tab, zoom and DPI.
function anchors(token) {
  const points = {}
  const nodes = []
  for (const i of [0,1]) {
    const host = document.createElement('div')
    host.dataset.hlxcAnchor = token
    host.style.cssText = 'all:initial!important;position:fixed!important;z-index:2147483647!important;display:block!important;pointer-events:none!important;' +
      (i ? 'right:8%!important;bottom:8%!important' : 'left:8%!important;top:8%!important')
    const strip = document.createElement('div')
    strip.style.cssText = 'display:flex;width:16px;height:8px;pointer-events:none'
    for (const k of [i*12,i*12+6]) {
      const square = document.createElement('span')
      square.style.cssText = 'width:8px;height:8px;background:#' + token.slice(k,k+6)
      strip.append(square)
    }
    host.attachShadow({mode:'closed'}).append(strip)
    document.documentElement.append(host)
    nodes.push(host)
    const r = strip.getBoundingClientRect()
    const prefix = i ? 'anchorB' : 'anchorA'
    points[prefix+'X'] = r.left + 4
    points[prefix+'Y'] = r.top + 4
  }
  // Show feedback only for an actual primary pointer press while this tab is calibrated.
  const press = e => {
    if (!e.isTrusted || e.button !== 0 || !nodes.every(n => n.isConnected)) return
    const ring = document.createElement('div')
    ring.dataset.hlxcPress = ''
    ring.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;width:26px;height:26px;' +
      'box-sizing:border-box;border-radius:50%;border:3px solid #008879;background:#0abfa833;' +
      'left:' + (e.clientX-13) + 'px;top:' + (e.clientY-13) + 'px'
    document.documentElement.append(ring)
    ring.animate([{transform:'scale(.65)'},{transform:'scale(1.45)',opacity:0}],{duration:430})
    setTimeout(()=>ring.remove(),440)
  }
  document.addEventListener('pointerdown',press,{capture:true,once:true})
  setTimeout(()=>document.removeEventListener('pointerdown',press,true),8000)
  setTimeout(()=>nodes.forEach(n=>n.remove()),60000)
  return points
}

function point(node, action) {
  if (!document.hasFocus() || document.hidden) return {found:false}
  if (action === 'focus_check') return {found:document.activeElement === node}
  const r = bounds(node)
  const x = (Math.max(0,r.left)+Math.min(innerWidth,r.right))/2
  const y = (Math.max(0,r.top)+Math.min(innerHeight,r.bottom))/2
  if (x < 3 || y < 3 || x >= innerWidth-3 || y >= innerHeight-3 ||
      ![[0,0],[-2,0],[2,0],[0,2],[0,-2]].every(([dx,dy]) =>
        node.contains(document.elementFromPoint(x+dx,y+dy)))) {
    if (action === 'position') node.scrollIntoView({block:'center',behavior:'instant'})
    return {found:false}
  }
  return {found:true,x:Math.round(x),y:Math.round(y)}
}

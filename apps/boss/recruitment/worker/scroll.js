((native)=>{
  const first=document.querySelector('.job-list-container .job-card-box,.rec-job-list .job-card-box,.job-list-box .job-card-wrapper')
  if(!first) return null
  let root=first.parentElement
  while(root&&root!==document.body&&!(root.scrollHeight>root.clientHeight&&/(auto|scroll)/.test(getComputedStyle(root).overflowY)))root=root.parentElement
  if(!root||root===document.body)root=document.scrollingElement
  if(!native){
    root.scrollBy({top:Math.max(250,Math.round(root.clientHeight*.78)),behavior:'instant'})
    return true
  }
  if(!document.hasFocus()||document.hidden)return null
  const list=first.closest('.job-list-container,.rec-job-list,.job-list-box')
  const rect=list.getBoundingClientRect()
  const x=(Math.max(rect.left,0)+Math.min(rect.right,innerWidth))/2
  const y=(Math.max(rect.top,0)+Math.min(rect.bottom,innerHeight))/2
  if(!list.contains(document.elementFromPoint(x,y)))return null
  const scale=devicePixelRatio,border=(outerWidth-innerWidth)/2
  return {x:Math.round((screenX+border+x)*scale),y:Math.round((screenY+outerHeight-innerHeight-border+y)*scale),scale}
})

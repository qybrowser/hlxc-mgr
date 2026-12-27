(() => {
  const node = (s, root=document) => root?.querySelector(s)
  const text = e => (e?.innerText || '').trim()
  const read = (s, root) => text(node(s,root))
  const list = s => [...document.querySelectorAll(s)].map(text).filter(Boolean)
  const job = node('.job-banner .info-primary')
  const section = node('.job-detail .job-detail-section:not(.job-detail-company)')
  if (!job || !read('h1',job) || !read('.job-sec-text',section)) return null
  const company = node('.sider-company')
  const info = node('.company-info a[href*="/gongsi/"]',company)
  const lines = [...document.querySelectorAll('.business-info-box li')]
  const registry = Object.fromEntries(lines.map(li => {
    const key=read('span',li)
    return [key,text(li).slice(key.length).trim()]
  }).filter(([k])=>k))
  const who = node('.job-boss-info')
  const name = node('.name', who)
  const attr = read('.boss-info-attr',who).split('·').map(x=>x.trim())
  const benefits = list('.job-banner .job-tags span, .job-banner .job-tags li')
  const paragraph=read('.job-sec-text',section)
  return {
    url:location.origin+location.pathname, title:read('h1',job), salary:read('.salary',job),
    city:read('.text-city',job), experience:read('.text-experiece,.text-experience',job),
    degree:read('.text-degree',job), status:read('.job-status',job),
    benefits:[...new Set(benefits)], tags:list('.job-detail .job-keyword-list li'),
    description:paragraph, address:read('.company-address .location-address, .job-location .location-address'),
    recruiter:[...(name?.childNodes||[])].filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim(),
    activity:read('.boss-active-time',who), recruiter_role:attr.slice(1).join('·'),
    recruiter_company:attr[0]||'', recruiter_avatar:node('img',who)?.src || '',
    company:{
      url:info?.href?.split(/[?#]/)[0] || '',
      name:info?.getAttribute('title')||read('.company-info',company)||attr[0]||'',
      logo:node('.company-info img',company)?.src || '',
      stage:text(node('.icon-stage',company)?.parentElement),
      scale:text(node('.icon-scale',company)?.parentElement),
      industry:text(node('.icon-industry',company)?.parentElement),
      introduction:read('.company-info-box .job-sec-text'),
      registry
    }
  }
})()

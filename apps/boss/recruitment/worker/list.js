(() => {
  const cards=[...document.querySelectorAll('.job-list-container .job-card-box,.rec-job-list .job-card-box,.job-list-box .job-card-wrapper')]
  const jobs=cards.map(card=>{
    const a=card.querySelector('a.job-name[href*="/job_detail/"],a[href*="/job_detail/"]')
    if(!a || a.origin!=='https://www.zhipin.com')return null
    return {url:a.href,location:card.querySelector('.company-location,.job-area')?.innerText?.trim()||'',
      company:card.querySelector('.boss-name,.company-name')?.innerText?.trim()||'',
      company_url:card.querySelector('a[href*="/gongsi/"]')?.href?.split(/[?#]/)[0]||''}
  }).filter(Boolean)
  if(!jobs.length && !/(暂无相关职位|没有找到相关职位|未找到相关职位|暂时没有符合)/.test(document.body.innerText))return null
  let scroll=cards[0]?.parentElement
  while(scroll&&scroll!==document.body&&!(scroll.scrollHeight>scroll.clientHeight&&/(auto|scroll)/.test(getComputedStyle(scroll).overflowY)))scroll=scroll.parentElement
  if(!scroll || scroll===document.body)scroll=document.scrollingElement
  return {jobs,top:scroll.scrollTop,height:scroll.scrollHeight,bottom:scroll.scrollTop+scroll.clientHeight>=scroll.scrollHeight-3}
})()

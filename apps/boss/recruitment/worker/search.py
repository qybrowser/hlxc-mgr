"""One search per product of selected labels. Missing options are never silently ignored."""
from itertools import product
import json
import time
from pathlib import Path
from urllib.parse import urlencode

from .browser import BrowserStop

CITIES = dict(zip("全国 北京 上海 广州 深圳 杭州 天津 西安 苏州 武汉 厦门 长沙 成都 郑州 重庆 佛山 合肥 济南 青岛 南京 东莞 昆明 南昌 石家庄 宁波 福州".split(),
    "100010000 101010100 101020100 101280100 101280600 101210100 101030100 101110100 101190400 101200100 101230200 101250100 101270100 101180100 101040100 101280800 101220100 101120100 101120200 101190100 101281600 101290100 101240100 101090100 101210400 101230100".split()))
POSITIONS = json.loads(Path(__file__).with_name("positions.json").read_text("utf8"))
LABELS = {"job_type":"求职类型", "salary":"薪资待遇", "experience":"工作经验", "degree":"学历要求",
          "scale":"公司规模", "stage":"融资阶段"}
FILTERS = ["city","area","position","job_type","salary","experience","degree","industry","scale","stage"]


class FilterUnavailable(BrowserStop):
    """Only an unavailable filter may skip a group. Browser failures must propagate."""


def position_code(filters):
    name = filters.get("position")
    if name and name not in POSITIONS:
        raise FilterUnavailable(f"职位目录缺少「{name}」")
    return POSITIONS.get(name)


def combinations(params):
    for values in product(*(params.get(k) or [None] for k in FILTERS)):
        yield {k:v for k,v in zip(FILTERS,values) if v}


def search_url(keyword, filters):
    args = {"query": keyword.strip()}
    city = filters.get("city")
    if city in CITIES:
        args["city"] = CITIES[city]
    if code := position_code(filters):
        args["position"] = code
    return "https://www.zhipin.com/web/geek/jobs?" + urlencode(args)


def choose(page, root, selector, value):
    # Operate on the rendered options. The site assigns different codes per city.
    def call(action):
        result = page.evaluate("""(() => {
          const root=""" + root + """
          if (!root) return {missingFilter:true};
          const value=""" + json.dumps(value) + """
          const options=[...root.querySelectorAll(""" + json.dumps(selector) + """)]
          const target=options.find(x=>x.textContent.trim()===value)
          """ + action + """
        })()""")
        if isinstance(result, dict) and result.get("missingFilter"):
            raise FilterUnavailable(f"页面缺少「{value}」对应的筛选栏")
        return result

    call("root.querySelector('.current-select,.cur-area-label')?.click()")
    if not call("if(!target)return false; target.click(); return true"):
        raise FilterUnavailable(f"页面没有可选项「{value}」")
    time.sleep(.45)
    if "city-area-label" in root:
        call("""const all=[...root.querySelectorAll('.dropdown-area-list')];
             if(all.length>1) [...all.at(-1).querySelectorAll('li')].find(n=>n.innerText.trim()==='不限')?.click()""")
    call("""const apply=[...root.querySelectorAll('button,a,span')].find(x=>x.offsetWidth && ['确定','确认'].includes(x.textContent.trim()));
          if(apply)apply.click(); else document.body.click()""")
    time.sleep(.8)
    if not call("""return root.classList.contains('is-select')||!!root.querySelector('.select-num')||
           root.querySelector('.current-select,.cur-area-label')?.innerText.includes(value)||
           (target && /active|checked|selected/.test(target.className))"""):
        raise FilterUnavailable(f"未能确认「{value}」生效")


def apply_filters(page, filters):
    code = position_code(filters)
    page.wait("document.querySelector('.condition-filter-select li') && document.querySelector('.cur-city-label')?.innerText.trim()", "未加载职位筛选栏")
    city = filters.get("city")
    if city and city not in CITIES:
        page.wait("!!document.querySelector('.city-label')", f"未找到城市选择器「{city}」", 5, timeout_error=FilterUnavailable)
        page.evaluate("document.querySelector('.city-label')?.click()")
        page.wait("""(() => {
          const city=""" + json.dumps(city) + """
          const el=[...document.querySelectorAll('[class*=city] a,[class*=city] li,[class*=city] span')].find(n=>n.textContent.trim()===city&&n.offsetWidth)
          if(!el)return false
          el.click();return true
        })()""", f"未找到城市「{city}」", 5, timeout_error=FilterUnavailable)
    if city:
        page.wait("document.querySelector('.cur-city-label')?.innerText.trim()==="+json.dumps(city),
                  f"未确认城市「{city}」", 10, timeout_error=FilterUnavailable)
    if code:
        position = filters["position"]
        page.wait("new URLSearchParams(location.search).get('position') === " + json.dumps(code)
                  + " && !!document.querySelector('.condition-position-select.is-select')",
                  f"未确认职位类型「{position}」生效", 8, timeout_error=FilterUnavailable)
    for key, value in filters.items():
        if key in LABELS:
            choose(page, "[...document.querySelectorAll('.condition-filter-select')].find(n=>n.querySelector('.placeholder-text')?.textContent.trim()==="+json.dumps(LABELS[key])+")", "li", value)
        elif key == "industry":
            choose(page,"document.querySelector('.condition-industry-select')",".select-list a",value)
        elif key == "area":
            choose(page,"document.querySelector('.city-area-label')",".dropdown-area-list li",value)
    page.wait("!document.querySelector('.job-rec-loading,.job-loading-detail')", "职位列表仍在加载", 25)

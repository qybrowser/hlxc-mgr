from pathlib import Path
import re
import secrets
import time

import httpx

from .browser import Browser, BrowserStop, DetailTimeout
from .search import FilterUnavailable, combinations, search_url, apply_filters

# Space out detail navigations even when the previous page rendered instantly.
DETAIL_INTERVAL = 4.0

HERE = Path(__file__).parent
LIST, DETAIL, SCROLL = [(HERE / (name+".js")).read_text("utf8").strip()
                        for name in ("list","detail","scroll")]


def wheel(page, driver):
    if not driver:
        if not page.evaluate(SCROLL+"(false)"):
            raise BrowserStop("找不到职位列表")
        return
    page.call("Page.bringToFront")
    token=secrets.token_hex(16)
    original=page.evaluate("document.title")
    marker="[HLXC-"+token+"]"
    try:
        page.evaluate("document.title='"+marker+" '+document.title")
        point=page.evaluate(SCROLL+"(true)")
        if not point:
            raise BrowserStop("职位列表没有前台焦点，已停止滚动")
        with httpx.Client(base_url=driver["url"],trust_env=False,timeout=15,
                          headers={"X-Agent-Token":driver["token"]}) as client:
            result=client.post("/managed/browser/scroll",json={**point,"token":token,"notches":-4})
            if not result.is_success or not result.json().get("ok"):
                raise BrowserStop("HumanInput 无法确认前台窗口与缩放比例，已停止")
    finally:
        import json
        page.evaluate("if(document.title.startsWith('"+marker+"')) document.title="+json.dumps(original))


def scroll_list(page, state, driver):
    returned = getattr(page, "returned", False)
    wheel(page, driver)
    deadline=time.monotonic()+4
    while time.monotonic()<deadline:
        time.sleep(.65)
        current=page.wait(LIST, "滚动后无职位列表", 8)
        if not returned and getattr(page, "returned", False):
            # The new document may start at the top with the same cards. Keep URL deduplication.
            return current
        if current["jobs"]!=state["jobs"] or current["height"]!=state["height"]:
            return current
        if current["top"]!=state["top"] and not current["bottom"]:
            return current
    if not current["bottom"] and current["top"]==state["top"]:
        raise BrowserStop("左侧列表未滚动，请检查窗口遮挡或切换滚动方式")
    return None


def collect(job, browser, post):
    params=job["params"]
    groups=list(combinations(params))
    previous = {
        tuple(sorted(item["filters"].items())): item["saved"]
        for item in (job.get("inputs") or {}).get("resume_counts", [])
    }
    visited=set()
    next_detail=0.0
    consecutive_timeouts=0
    stats=dict(groups=0, skipped=0, saved=0)

    def skip_group(prefix, reason):
        stats["skipped_groups"] = stats.get("skipped_groups", 0) + 1
        reasons = stats.setdefault("skip_reasons", [])
        if str(reason) not in reasons:
            reasons.append(str(reason))
        post("progress", message=f"{prefix} · 跳过本组 · {reason}")

    for index,filters in enumerate(groups,1):
        criteria = {"keyword": params["keyword"], **filters}
        added = previous.get(tuple(sorted(criteria.items())), 0)
        if added and added >= params["limit"]:
            stats["resumed_groups"] = stats.get("resumed_groups", 0) + 1
            continue
        prefix=f"第 {index}/{len(groups)} 组 " + " · ".join(filters.values())
        try:
            url = search_url(params["keyword"], filters)
        except FilterUnavailable as exc:
            skip_group(prefix, exc)
            continue
        post("progress",message=prefix+" · 正在搜索")
        with browser.tab(url) as page:
            try:
                apply_filters(page, filters)
            except FilterUnavailable as exc:
                skip_group(prefix, exc)
                continue
            page.search_filters = filters
            state=page.wait(LIST,"未找到岗位或明确的空列表")
            for step in range(params["scrolls"]+1):
                if not state or not state["jobs"]:
                    break
                for card in state["jobs"]:
                    # Preserve the original site link only in memory for navigation.
                    link=card["url"]
                    url=link.split("?")[0].split("#")[0]
                    if not re.fullmatch(r"https://www\.zhipin\.com/job_detail/[A-Za-z0-9_~-]+\.html",url):
                        continue
                    if url in visited:
                        continue
                    visited.add(url)
                    if not post("reserve",url=url)["open"]:
                        stats["skipped"]+=1
                        continue
                    delay=next_detail-time.monotonic()
                    if delay>0:
                        time.sleep(delay)
                    # Drain pending top-frame events on the search tab before opening another detail.
                    page.wait("true", "搜索页状态异常", 3)
                    next_detail=time.monotonic()+DETAIL_INTERVAL
                    try:
                        with browser.tab(link) as detail:
                            data=detail.wait(DETAIL,"未读取到职位名称或描述", timeout_error=DetailTimeout)
                            if getattr(detail, "returned", False):
                                stats["returns"] = stats.get("returns", 0) + 1
                    except DetailTimeout as exc:
                        consecutive_timeouts += 1
                        stats["detail_timeouts"] = stats.get("detail_timeouts", 0) + 1
                        post("release", url=url)
                        if consecutive_timeouts >= 3:
                            raise BrowserStop(f"{prefix} · 连续 3 个职位详情超时，请检查网络与浏览器") from exc
                        post("progress", message=f"{prefix} · 详情超时，跳过该岗位，累计 {stats['detail_timeouts']} 条")
                        continue
                    except BrowserStop as exc:
                        raise BrowserStop(f"第 {index} 组第 {added+1} 个新职位详情 · {exc}") from exc
                    consecutive_timeouts = 0
                    if data["url"]!=url:
                        raise BrowserStop("详情页地址与列表不一致，停止写入")
                    data["company"]["url"]=data["company"]["url"] or card["company_url"]
                    data["company"]["name"]=data["company"]["name"] or card["company"]
                    data.update(filters=criteria,location=card["location"])
                    post("save",url=url,data=data)
                    stats["saved"]+=1
                    added+=1
                    post("progress",message=f"{prefix} · 本组累计保存 {added} 条，累计跳过 {stats['skipped']} 条")
                    if added>=params["limit"]:
                        break
                if added>=params["limit"] or step>=params["scrolls"]:
                    break
                try:
                    state=scroll_list(page,state,job.get("humaninput"))
                except BrowserStop as exc:
                    raise BrowserStop(f"{prefix} · 第 {step+1} 次滚动 · {exc}") from exc
            if getattr(page, "returned", False):
                stats["search_returns"] = stats.get("search_returns", 0) + 1
        stats["groups"]+=1
    return [stats]


def execute(job):
    channel=job["channel"]
    with httpx.Client(trust_env=False,timeout=15,headers={"X-Run-Key":channel["key"]}) as client:
        def post(action, **payload):
            response=client.post(channel["base"]+"/"+action,json=payload)
            if not response.is_success:
                raise RuntimeError(f"采集服务 {action} 失败 {response.status_code} {response.text[:180]}")
            return response.json()
        browser = Browser(channel["port"], channel.get("protocol", "cdp"), job["account"]["external_id"])
        return collect(job, browser, post)

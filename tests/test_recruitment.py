import json
import os
import subprocess
import tempfile
import time
import unittest
import urllib.request
from urllib.parse import urlsplit, parse_qs
from contextlib import contextmanager
from unittest.mock import Mock, patch
from hashlib import sha256
from pathlib import Path

import websocket
from sqlalchemy import select

from apps.boss.recruitment.worker import main, search
from apps.boss.recruitment.worker.browser import BrowserStop, Page
from server.db import browsers, runs
from server.workflows.boss.recruitment import reservations
from server.workflows.boss.recruitment import KEY, canonical, companies, jobs, pay
from tests.auth_support import admin_client, application, new_device

A = "https://www.zhipin.com/job_detail/Ab_9.html"
B = "https://www.zhipin.com/job_detail/Bc-4.html"
COMPANY = "https://www.zhipin.com/gongsi/a1b~.html"


class RecruitmentTest(unittest.TestCase):
    def setUp(self):
        self.app = application("sqlite:///:memory:")
        self.db = self.app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.http=admin_client(self.app)
        self.headers={}
        self.rev = self.app.state.catalog.capabilities[KEY]
        self.params = {"city":["北京","上海"],"position":["Java"],"degree":["本科","博士"],
                       "scrolls":1,"limit":2}
        self.device_key, self.job = self.claim("A")

    def claim(self, name):
        ident,header=new_device(self.http,name)
        d={"id":ident}
        a = self.http.post("/api/accounts",json={"name":name,"platform":"boss",
            "device_id":d["id"],"external_id":str(d["id"])}).raise_for_status().json()
        with self.db.begin() as conn:
            conn.execute(browsers.insert().values(account_id=a["id"],platform="boss",device_id=d["id"],
                code=name,kernel="chrome",version="1.0",desired="closed"))
        task = self.http.post("/api/tasks", json={"name":"test","workflow":KEY,"revision":self.rev,
            "accounts":[a["id"]],"params":self.params}).raise_for_status().json()
        self.http.post(f"/api/tasks/{task['id']}/run").raise_for_status()
        job=self.http.post("/api/agent/claim",headers=header,
            json={"capabilities":{KEY:self.rev}}).raise_for_status().json()
        self.headers[job["id"]]=header
        return header,job

    def send(self, action, job=None, **payload):
        job=job or self.job
        key=sha256(("recruitment:"+job["lease"]).encode()).hexdigest()
        return self.http.post(f"/api/recruitment/{job['id']}/{action}",
            headers={**self.headers[job["id"]],"X-Run-Key":key},json=payload).raise_for_status().json()

    def test_combinations_and_navigation_guard(self):
        combos=list(search.combinations(self.params))
        self.assertEqual(len(combos),4)
        self.assertEqual(list(search.combinations({})),[{}])
        self.assertTrue(all(not isinstance(v,list) for c in combos for v in c.values()))
        self.assertEqual(search.search_url("",{}),"https://www.zhipin.com/web/geek/jobs?query=")
        self.assertEqual(canonical(A+"?ka=test#x"),A)
        self.assertEqual(pay("35-50K·14薪"),dict(salary_min=35000,salary_max=50000,months=14))
        self.assertIsNone(pay("面议")["months"])
        page=Page(None)
        page.navigation({"loaderId":"one","url":A})
        with self.assertRaises(BrowserStop):
            page.navigation({"loaderId":"two","url":A})

    def test_position_codes_and_task_2_combinations(self):
        manifest = json.loads((main.HERE.parent / "app.json").read_text("utf8"))
        self.assertEqual(set(search.POSITIONS), set(manifest["params"]["position"]["choices"]))
        filters = json.loads((main.HERE.parent / "frontend/filters.json").read_text("utf8"))
        leaves = {name for group in filters["position"].values() for section in group.values() for name in section}
        self.assertEqual(leaves, set(search.POSITIONS))
        self.assertEqual(search.POSITIONS["数据分析师"], "100511")
        self.assertIn("position", filters["_options"]["catalogOnly"])
        self.assertEqual(len(search.POSITIONS), len(set(search.POSITIONS.values())))
        expected = {"Python":"100109", "C/C++":"100102", "PHP":"100103", "C#":"100106", ".NET":"100107"}
        groups = list(search.combinations({"city":["北京", "上海"], "position":list(expected)}))
        self.assertEqual(len(groups), 10)
        for group in groups:
            params = parse_qs(urlsplit(search.search_url("C# & .NET", group)).query)
            self.assertEqual(params, {"query":["C# & .NET"], "city":[search.CITIES[group["city"]]],
                                      "position":[expected[group["position"]]]})

    def test_missing_positions_skip_only_affected_groups_and_report(self):
        urls = []
        class SearchPage:
            @contextmanager
            def tab(self, url):
                urls.append(url)
                yield self

            def wait(self, script, reason, *args, **kwargs):
                if "position" in script and "100511" in urls[-1]:
                    raise kwargs["timeout_error"](reason)
                return {"jobs": []} if script == main.LIST else True

        params = dict(keyword="", city=["北京","上海"], position=["电商客服","数据分析师","Python"], scrolls=0)
        records = main.collect(dict(self.job, params=params), SearchPage(), self.send)
        self.assertEqual(len(urls), 4)
        self.assertTrue(all("position=" in url for url in urls))
        stats = records[0]
        self.assertEqual((stats["groups"], stats["skipped_groups"], stats["skipped"]), (2, 4, 0))
        self.assertEqual(len(stats["skip_reasons"]), 2)
        self.http.post(f"/api/agent/finish/{self.job['id']}", headers=self.device_key,
                       json={"lease":self.job["lease"],"records":records}).raise_for_status()
        with self.db.begin() as conn:
            status, msg = conn.execute(select(runs.c.status, runs.c.message)
                                       .where(runs.c.id == self.job["id"])).one()
        self.assertEqual(status, "completed")
        for label in ("电商客服", "数据分析师", "跳过 4 组", "搜索 2 组"):
            self.assertIn(label, msg)

    def test_all_unavailable_no_navigation_and_login_is_not_skipped(self):
        params = dict(keyword="", position=["过期职位"], scrolls=0)
        result = main.collect(dict(params=params), None, lambda *a, **kw: None)[0]
        self.assertEqual((result["groups"], result["skipped_groups"]), (0, 1))

        class Login:
            @contextmanager
            def tab(self, url):
                yield self

            def wait(self, *args, **kw):
                if kw.get("timeout_error"):
                    raise BrowserStop("页面跳转到登录页")
                return True

        params["position"] = ["数据分析师", "Python"]
        with self.assertRaisesRegex(BrowserStop, "登录页"):
            main.collect(dict(params=params), Login(), lambda *a, **kw: None)

    def test_detail_navigation_timeout_release_and_continue(self):
        sock = Mock()
        sock.gettimeout.return_value = 15
        sock.recv.side_effect = websocket.WebSocketTimeoutException("timeout")
        links = [A, B]
        class Fixture:
            @contextmanager
            def tab(self, url):
                if url in links and url != B:
                    Page(sock, url).call("Page.navigate", url=url)
                yield self

            def wait(self, script, *args, **kwargs):
                if script == main.LIST:
                    return {"jobs":[dict(url=u, location="北京") for u in links]}
                if script == main.DETAIL:
                    return dict(url=B, title="测试工程师", description="测试", company=dict(name="测试公司", url=COMPANY))
                return True

        job = dict(self.job, params=dict(limit=1, keyword="", scrolls=0))
        with patch.object(main, "DETAIL_INTERVAL", 0):
            stats = main.collect(job, Fixture(), self.send)[0]
            self.assertEqual((stats["saved"],stats["detail_timeouts"]), (1,1))
            self.assertEqual(sock.send.call_count, 1)
            self.assertEqual([call.args for call in sock.settimeout.call_args_list], [(40,), (15,)])
            with self.db.begin() as conn:
                self.assertIsNone(conn.scalar(select(reservations.c.run_id)))
                self.assertEqual(conn.scalar(select(jobs.c.url)), B)
            links[:] = [A.replace("Ab_9", f"timeout{i}") for i in range(4)]
            with self.assertRaisesRegex(BrowserStop, "连续 3 个职位详情超时"):
                main.collect(job, Fixture(), self.send)
            self.assertEqual(sock.send.call_count,4)

    def test_retry_counts_previous_runs_and_skips_full_groups(self):
        criteria = dict(keyword="",city="北京",degree="本科",position="Java")
        def save_and_retry(job, url, upgrade=False):
            self.assertTrue(self.send("reserve",job,url=url)["open"])
            self.send("save",job,url=url,data=dict(url=url,title="Java",description="开发",
                    filters=criteria,company=dict(name="测试企业",url=COMPANY)))
            self.http.post(f"/api/agent/finish/{job['id']}",headers=self.device_key,
                json={"lease":job["lease"],"error":"测试中断"}).raise_for_status()
            if upgrade:
                with self.db.begin() as conn:
                    conn.execute(runs.update().where(runs.c.id==job["id"]).values(revision="older",version="1.0.0"))
                self.assertEqual(self.http.post(f"/api/runs/{job['id']}/retry").status_code,409)
                with self.db.begin() as conn:
                    conn.execute(runs.update().where(runs.c.id==job["id"]).values(version="1.1.6"))
            self.http.post(f"/api/runs/{job['id']}/retry").raise_for_status()
            new=self.http.post("/api/agent/claim",headers=self.device_key,
                json={"capabilities":{KEY:self.rev}}).raise_for_status().json()
            self.headers[new["id"]]=self.device_key
            return new
        first = save_and_retry(self.job,A,True)
        self.assertEqual(first["inputs"]["resume_counts"],[dict(filters=criteria,saved=1)])
        second = save_and_retry(first,B)
        self.assertEqual(second["inputs"]["resume_counts"],[dict(filters=criteria,saved=2)])
        class Empty:
            @contextmanager
            def tab(self, url):
                yield self

            def wait(self, script, *args, **kwargs):
                return dict(jobs=[]) if script==main.LIST else True
        with patch.object(main,"apply_filters"):
            result=main.collect(second,Empty(),lambda *a, **kw:None)[0]
        self.assertEqual((result["groups"],result["resumed_groups"]),(3,1))

    def test_missing_detail_content_skips_and_partial_group_only_fills_gap(self):
        opened=[]
        class Incomplete:
            @contextmanager
            def tab(self,url):
                if "/job_detail/" in url:
                    opened.append(url)
                yield self

            def wait(self,script,*args,**kwargs):
                if script == main.LIST:
                    return {"jobs":[dict(url=u,location="北京") for u in [A,B,A+"3"]]}
                if script == main.DETAIL:
                    if opened[-1]==A:
                        raise kwargs["timeout_error"]("未读取到职位名称或描述")
                    return dict(url=B,title="开发",description="要求",company=dict(name="测试",url=COMPANY))
                return True
        job=dict(params=dict(keyword="",limit=2,scrolls=0),inputs={"resume_counts":[dict(filters={"keyword":""},saved=1)]})
        with patch.object(main,"DETAIL_INTERVAL",0):
            stats=main.collect(job,Incomplete(),self.send)[0]
        self.assertEqual((stats["detail_timeouts"],stats["saved"],opened),(1,1,[A,B]))

    def test_five_saved_then_login_stops_and_rerun_skips_saved(self):
        links = [A.replace("Ab_9", "id" + str(i)) for i in range(10)]
        opened = []
        cards = [dict(url=url + "?source=search", location="北京") for url in links]
        cards.insert(1, dict(url=links[0]+"?source=duplicate", location="北京"))
        cards.insert(2, dict(url="https://example.invalid/job_detail/id.html", location="北京"))

        class Fixture:
            @contextmanager
            def tab(self, url):
                if "/job_detail/" not in url:
                    yield self
                    return
                opened.append(url)
                if len(opened) == 6:
                    Page(None).navigation(dict(url="https://www.zhipin.com/login?private=1", loaderId="2"))
                yield self

            def wait(self, script, *args, **kwargs):
                if script == main.LIST:
                    return {"jobs": cards}
                if script == main.DETAIL:
                    return dict(url=canonical(opened[-1]), title="Java", description="开发",
                                company=dict(name="示例", url=COMPANY))
                return True

        job = dict(self.job, params=dict(limit=10, keyword="Java", scrolls=0))
        with patch.object(main, "DETAIL_INTERVAL", 0):
            with self.assertRaisesRegex(BrowserStop, "第 6 个新职位详情.*登录页") as error:
                main.collect(job, Fixture(), self.send)
            self.assertEqual(opened, [url+"?source=search" for url in links[:6]])
            self.http.post(f"/api/agent/finish/{job['id']}", headers=self.device_key,
                json={"lease":job["lease"],"error":str(error.exception)}).raise_for_status()
            with self.db.begin() as conn:
                self.assertIsNone(conn.scalar(select(reservations.c.run_id)))
                message = conn.scalar(select(runs.c.message).where(runs.c.id == job["id"]))
                self.assertIn("已保存 5 条",message)
                self.assertNotIn("private",message)
                self.assertEqual(set(conn.scalars(select(jobs.c.url))), set(links[:5]))
            _, self.job = self.claim("rerun")
            result = main.collect(dict(self.job, params=job["params"]), Fixture(), self.send)[0]
            self.assertEqual(result, dict(groups=1, skipped=5, saved=5))
            self.assertEqual(opened[6:], [url+"?source=search" for url in links[5:]])
            with self.db.begin() as conn:
                self.assertEqual(set(conn.scalars(select(jobs.c.url))), set(links))

    def test_reservation_and_fk(self):
        header, other = self.claim("B")
        for url in (A,B):
            self.assertTrue(self.send("reserve",url=url+"?ka=1")["open"])
            self.assertFalse(self.send("reserve",other,url=url)["open"])
            self.send("save",url=url,data=dict(url=url,title="Java",salary="25-40K",
                description="岗位职责",company={"url":COMPANY,"name":"测试企业","stage":"已上市"}))
            self.assertFalse(self.send("reserve",other,url=url)["open"])
        with self.db.begin() as conn:
            company=conn.execute(select(companies)).mappings().one()
            self.assertEqual(list(conn.scalars(select(jobs.c.company_id))),[company["id"]]*2)
        self.assertEqual(self.http.get("/api/records/"+KEY,headers=header).json(),[])
        self.http.post("/api/agent/finish/"+str(self.job["id"]),headers=self.device_key,
                       json={"lease":self.job["lease"],"records":[{"groups":4}]}).raise_for_status()
        self.assertEqual(len(self.http.get("/api/records/"+KEY).json()),2)
        with self.assertRaises(Exception) as exc:
            self.send("reserve",url=B)
        self.assertEqual(exc.exception.response.status_code,403)

    @unittest.skipUnless(os.getenv("HLXC_TEST_CHROME"),"Set HLXC_TEST_CHROME for the isolated browser test")
    def test_chrome_local_fixture(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            proc=subprocess.Popen([os.environ["HLXC_TEST_CHROME"],"--headless=new","--no-first-run",
                "--no-default-browser-check","--disable-background-networking","--remote-debugging-port=0",
                "--user-data-dir="+folder,"about:blank"],stderr=subprocess.DEVNULL,stdout=subprocess.DEVNULL)
            try:
                address=Path(folder)/"DevToolsActivePort"
                for _ in range(100):
                    if address.exists():break
                    time.sleep(.1)
                browser=LocalBrowser(address.read_text().splitlines()[0])
                for group in search.combinations({"city":["北京","上海"],"position":["数据分析师","Python","C/C++","PHP","C#",".NET"]}):
                    with browser.tab(search.search_url("", group)) as page:
                        search.apply_filters(page, group)
                with browser.tab(search.search_url("", {})) as page:
                    search.apply_filters(page, {})
                    with self.assertRaisesRegex(BrowserStop, "缺少.*自定义职位"):
                        search.apply_filters(page, {"position":"自定义职位"})
                    with self.assertRaisesRegex(BrowserStop, "缺少.*已上市"):
                        search.apply_filters(page, {"stage":"已上市"})
                browser.urls.clear()
                result=main.collect(self.job,browser,self.send)[0]
                self.assertEqual(result["saved"],2)
                self.assertEqual(browser.details,[A+"?ka=demo",B])
                self.assertEqual(len(browser.urls),4)
                with self.db.begin() as conn:
                    rows=conn.execute(select(jobs)).mappings().all()
                    self.assertEqual(len(rows),2)
                    self.assertEqual(rows[0]["url"],A)
                    self.assertNotIn("ka=demo",json.dumps(rows[0]["data"]))
                    self.assertEqual(rows[0]["salary_min"],25000)
                    self.assertEqual(rows[0]["benefits"],["年假"])
                    self.assertEqual(rows[0]["tags"],["Java"])
                    self.assertEqual(rows[0]["recruiter"],"测试女士")
                    self.assertEqual(rows[0]["address"],"测试地址")
                    self.assertEqual(rows[0]["data"]["company"]["registry"]["公司名称"],"示例公司")
                result=main.collect(self.job,browser,self.send)[0]
                self.assertEqual(result["saved"],0)
                self.assertEqual(browser.details,[A+"?ka=demo",B])
            finally:
                proc.terminate()
                proc.wait(timeout=8)


class LocalBrowser:
    """All pages stay at about:blank on a new local Chrome profile. No external navigation."""
    def __init__(self,port):
        self.urls=[]
        self.details=[]
        self.base="http://127.0.0.1:"+port+"/json/"

    @contextmanager
    def tab(self,url):
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        target=json.load(op.open(urllib.request.Request(self.base+"new?about:blank",method="PUT")))
        sock=websocket.create_connection(target["webSocketDebuggerUrl"],suppress_origin=True,timeout=5)
        try:
            class LocalPage(Page):
                def evaluate(self,expression):
                    return super().evaluate(expression.replace("location.search",json.dumps(urlsplit(url).query))
                                            .replace("location.origin+location.pathname",json.dumps(url.split("?")[0])))
            page=LocalPage(sock)
            if "/job_detail/" in url:
                self.details.append(url)
                html=DETAIL_HTML
            else:
                self.urls.append(url)
                html=LIST_HTML.replace("CITY","上海" if "101020100" in url else "北京")
                if "position=" not in url:
                    html=html.replace('<div class="condition-position-select is-select"></div>', '')
            frame=page.call("Page.getFrameTree")["frameTree"]["frame"]["id"]
            page.call("Page.setDocumentContent",frameId=frame,html=html)
            yield page
        finally:
            sock.close()
            op.open(self.base+"close/"+target["id"]).close()


LIST_HTML=f"""<!doctype html><meta charset=utf-8><span class=cur-city-label>CITY</span>
<div class="condition-position-select is-select"></div>
<div class=condition-filter-select><div class=current-select><span class=placeholder-text>学历要求</span></div>
<ul onclick="this.parentElement.classList.add('is-select')"><li>本科</li><li>博士</li></ul></div>
<div class=job-list-container style="height:140px;overflow-y:auto" onscroll="document.getElementById('more').className='job-card-box'">
<div class=job-card-box style="height:290px"><a class=job-name href="{A}?ka=demo">Java</a></div>
<div id=more><a class=job-name href="{B}">开发</a></div></div>"""
DETAIL_HTML=f"""<!doctype html><meta charset=utf-8><div class=job-banner><div class=info-primary>
<h1>技术经理</h1><span class=salary>25-40K</span><a class=text-city>北京</a>
<span class=text-experiece>10年以上</span><span class=text-degree>本科</span>
<div class=job-tags><span>年假</span></div></div></div>
<div class=job-detail><div class=job-detail-section><ul class=job-keyword-list><li>Java</li></ul>
<div class=job-sec-text>测试岗位职责</div></div></div>
<div class=job-boss-info><h2 class=name>测试女士 <span class=boss-active-time>今天</span></h2>
<div class=boss-info-attr>示例 · 招聘主管</div></div>
<div class=sider-company><div class=company-info><a title=示例 href="{COMPANY}">示例</a></div>
<p><i class=icon-stage></i>已上市</p><p><i class=icon-scale></i>100人</p><p><i class=icon-industry></i>软件</p></div>
<div class=company-info-box><div class=job-sec-text>公司简介</div></div>
<div class=business-info-box><li><span>公司名称</span>示例公司</li></div>
<div class=company-address><div class=location-address>测试地址</div></div>"""

import logging
import threading
import time
from contextlib import ExitStack

import httpx

from client.qiyuan.browsers import Desktop
from core.results import summary

from .callbacks import worker_channel
from .outbox import Outbox
from .runner import Control, run

# How long a shutting-down client waits for long-running workers to stop gracefully.
SERVICE_SHUTDOWN = 75
# Seconds between looks at the installed templates (see sync).
RESCAN = 60


def refreshed(catalog, rescan):
    try:
        fresh = rescan()
    except Exception as exc:  # a template being edited mid-scan must not stop the device
        logging.warning("Template rescan failed (%s)", type(exc).__name__)
        return catalog
    if fresh.capabilities == catalog.capabilities:
        return catalog
    changed = sorted(k for k in set(fresh.capabilities) | set(catalog.capabilities)
                     if fresh.capabilities.get(k) != catalog.capabilities.get(k))
    logging.info("模板已更新：%s", ", ".join(f"{k} {fresh.capabilities.get(k, '-')[:12]}" for k in changed))
    return fresh


def report(catalog):
    return {"capabilities": catalog.capabilities, "issues": catalog.issues}


def execute(catalog, job, control=None):
    # The lease stays in the transport process.
    try:
        records = run(
            catalog.modules[job["workflow"]],
            {k: v for k, v in job.items() if k != "lease"},
            control,
        )
        return {"lease": job["lease"], "records": records}
    except Exception as exc:
        logging.getLogger(__name__).exception("任务 #%s %s 执行中止", job.get("id"), job["workflow"])
        return {"lease": job["lease"], "error": summary(exc) or "执行异常，请查看客户端日志"}


def with_heartbeat(http, catalog, job, desktop, shutdown=None):
    done = threading.Event()
    prepared = threading.Event()
    control = Control()
    spec = catalog.modules[job["workflow"]].spec
    reserved = None

    def beat():
        while not done.wait(12):
            if shutdown is not None and shutdown.is_set():
                control.stop.set()
            try:
                body = {"run": job["id"], "lease": job["lease"]}
                if progress := control.progress():
                    body["progress"] = progress
                response = http.post("/api/agent/heartbeat", json=body)
                response.raise_for_status()
                if (response.json() or {}).get("stop"):
                    control.stop.set()
                # A long-running worker owns its account for hours; probing that browser stays with
                # the main loop's poll, which skips accounts in use.
                if prepared.is_set() and not spec.long_running:
                    desktop.poll(job["account"]["id"] if spec.needs_login(job["params"]) else None)
            except Exception as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
                    desktop.stop.set()
                    control.stop.set()
                logging.warning("Heartbeat failed: %s", exc)

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        channel = {}
        if spec.needs_login(job["params"]):
            channel.update(desktop.prepare(job["account"], job["id"], job["lease"]))
            if spec.long_running:
                desktop.reserve(job["account"]["id"])
                reserved = job["account"]["id"]
        prepared.set()
        with ExitStack() as stack:
            if spec.callback:
                channel.update(stack.enter_context(worker_channel(http, spec.callback, job)))
            if channel:
                job = dict(job, channel=channel)
            if spec.humaninput_switch and job["params"][spec.humaninput_switch]:
                from .humaninput import managed

                job = dict(job, humaninput=stack.enter_context(managed()))
            return execute(catalog, job, control)
    except Exception as exc:
        logging.getLogger(__name__).exception("任务 #%s 启动失败", job["id"])
        return {"lease": job["lease"], "error": summary(exc) or "流程启动失败"}
    finally:
        if reserved is not None:
            desktop.release(reserved)
        done.set()
        thread.join()


def serve(http, catalog, outbox: Outbox, stop: threading.Event, rescan=None):
    """One normal execution slot per device, plus a lane for long-running runs.

    Persist each result before attempting delivery.
    """
    desktop = Desktop(http, stop)
    services: dict[int, threading.Thread] = {}
    try:
        sync(http, catalog, outbox, stop, desktop, services, rescan)
    finally:
        for thread in list(services.values()):
            thread.join(SERVICE_SHUTDOWN)
        desktop.shutdown()


def start_service(http, catalog, outbox, stop, desktop, services, job):
    def work():
        try:
            outbox.put(job["id"], with_heartbeat(http, catalog, job, desktop, stop))
        finally:
            services.pop(job["id"], None)

    thread = threading.Thread(target=work, name=f"run-{job['id']}", daemon=True)
    services[job["id"]] = thread
    thread.start()


def sync(http, catalog, outbox, stop, desktop, services=None, rescan=None):
    services = {} if services is None else services
    scanned = time.monotonic()
    while not stop.is_set():
        if rescan is not None and time.monotonic() - scanned > RESCAN:
            # A template upgraded on disk is picked up without restarting the client, which would
            # relaunch the browsers (and can cost a platform login). Running jobs keep their module.
            scanned = time.monotonic()
            catalog = refreshed(catalog, rescan)
        try:
            if pending := outbox.pending():
                run_id, result = pending
                response = http.post(f"/api/agent/finish/{run_id}", json=result)
                if response.status_code in (404, 409, 422):
                    logging.error("Result needs review: %s", response.status_code)
                    outbox.finish(run_id, rejected=response.status_code)
                else:
                    response.raise_for_status()
                    logging.info("任务 #%s 已回传，状态 %s", run_id, response.json().get("status"))
                    outbox.finish(run_id)
                continue
            try:
                desktop.poll()
            except Exception as exc:
                logging.warning("Browser sync failed (%s)", type(exc).__name__)
            if stop.is_set():
                break
            response = http.post("/api/agent/claim", json=report(catalog))
            response.raise_for_status()
            job = response.json()
            if job is None:
                stop.wait(3)
                continue
            if stop.is_set():
                outbox.put(job["id"], {"lease": job["lease"], "error": "客户端已退出，任务未启动"})
                break
            logging.info(
                "开始任务 #%s %s v%s revision=%s",
                job["id"], job["workflow"], job.get("version", "?"), job["revision"][:12],
            )
            if job.get("long_running") and catalog.modules[job["workflow"]].spec.long_running:
                start_service(http, catalog, outbox, stop, desktop, services, job)
                continue
            # A normal run is not interrupted by client exit; the loop waits for it as before.
            outbox.put(job["id"], with_heartbeat(http, catalog, job, desktop))
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
                stop.set()
                break
            logging.warning("Device sync failed: %s", exc)
            stop.wait(5)

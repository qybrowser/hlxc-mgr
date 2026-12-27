"""MIME-mouse 轨迹引擎：把项目的 generate() 打成可执行文件，供 HumanInputClient 调用。

四种模式：

    mime_engine.exe --serve [--port 9021]     常驻 HTTP 服务（客户端启动时自动拉起，推荐）
    mime_engine.exe --stdin                   管道模式：每行一个 JSON 请求，每行一个 JSON 响应
    mime_engine.exe --once 200 600 900 300    一次性输出一条轨迹（冷启动慢，仅供调试/脚本）
    mime_engine.exe --health                  打印模型是否就绪

模型权重放在 exe 同级的 models/ 目录（也可用 --models 或 MIME_MODELS 指定）：
    event_ar_hm_mlp.pt  firsthead_q2.pt  duration_pool.npy

HTTP / 管道契约与 generate.py 一致：
    请求 {"startX":200,"startY":600,"endX":900,"endY":300}
    响应 {"ok":true,"source":"mime","points":[{"x":200.0,"y":600.0,"delay":0.0}, ...]}
    delay 是移动到该点前等待的毫秒数。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL_FILES = ("event_ar_hm_mlp.pt", "firsthead_q2.pt", "duration_pool.npy")

_load_lock = threading.Lock()
_call_lock = threading.Lock()
_ready = threading.Event()
_generate = None
_error: str | None = None
_models = Path(".")


def _base_dir() -> Path:
    """exe 所在目录（PyInstaller onedir）或脚本目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resolve_models(explicit: str | None = None) -> Path:
    """按优先级找权重目录：参数 > MIME_MODELS > exe 同级 models/ > ../MIME-mouse/training。"""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("MIME_MODELS"):
        candidates.append(Path(os.environ["MIME_MODELS"]))
    candidates.append(_base_dir() / "models")
    candidates.append(_base_dir().parent / "models")
    candidates.append(_base_dir().parent.parent / "MIME-mouse" / "training")
    if getattr(sys, "_MEIPASS", None):
        candidates.append(Path(sys._MEIPASS) / "models")
    for candidate in candidates:
        path = candidate.resolve()
        if all((path / name).is_file() for name in MODEL_FILES):
            return path
    raise FileNotFoundError(
        "找不到模型权重（需要 %s），请放到 %s 或用 --models 指定。"
        % ("、".join(MODEL_FILES), _base_dir() / "models"))


def load(models: Path | None = None) -> None:
    """导入 MIME-mouse 并加载两个 checkpoint，只做一次。"""
    global _generate, _error, _models
    if _ready.is_set():
        return
    with _load_lock:
        if _ready.is_set():
            return
        try:
            _models = (models or resolve_models()).resolve()
            # generate.py 用 TRAIN_DIR 找权重（默认 ./training），这里固定成绝对路径，
            # 否则服务的启动目录一变就会报模型缺失。
            os.environ["TRAIN_DIR"] = str(_models)
            os.environ.setdefault("MIME_PROJECT", str(_models.parent))
            if not getattr(sys, "frozen", False):
                # 源码模式：把 MIME-mouse 目录加进 sys.path；打包模式代码已在包里。
                project = Path(os.environ["MIME_PROJECT"])
                if str(project) not in sys.path:
                    sys.path.insert(0, str(project))
            import importlib

            module = importlib.import_module("generate")
            module.load_serve()
            _generate = module.generate
            _error = None
            _ready.set()
        except Exception as exc:  # noqa: BLE001 - 通过 /health 与 --health 暴露
            _error = f"{type(exc).__name__}: {exc}"
            traceback.print_exc(file=sys.stderr)


def warm() -> None:
    try:
        load()
    except Exception:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)


def trajectory(start_x: float, start_y: float, end_x: float, end_y: float) -> list[dict]:
    """一次模型抽样，转成逐点毫秒延迟。"""
    if not _ready.is_set():
        load()
    if not _ready.is_set():
        raise RuntimeError(_error or "MIME 模型尚未就绪。")
    with _call_lock:
        path = _generate(start_x, start_y, end_x, end_y)  # (m, 3): x, y, t_seconds

    points: list[dict] = []
    previous_ms = None
    for row in path:
        x, y, seconds = float(row[0]), float(row[1]), float(row[2])
        current_ms = seconds * 1000.0
        delay = 0.0 if previous_ms is None else max(0.0, current_ms - previous_ms)
        previous_ms = current_ms
        points.append({"x": round(x, 2), "y": round(y, 2), "delay": round(delay, 2)})
    return points


def handle_request(request: dict) -> dict:
    start_x = float(request["startX"])
    start_y = float(request["startY"])
    end_x = float(request["endX"])
    end_y = float(request["endY"])
    if abs(start_x - end_x) + abs(start_y - end_y) < 1:
        return {"ok": False, "error": "start and end are the same pixel"}
    return {"ok": True, "source": "mime", "points": trajectory(start_x, start_y, end_x, end_y)}


class Handler(BaseHTTPRequestHandler):
    server_version = "MimeEngine/1.0"
    protocol_version = "HTTP/1.1"
    verbose = False

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - stdlib hook name
        if self.verbose:
            sys.stderr.write("[mime] " + (fmt % args) + "\n")

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:  # noqa: N802 - stdlib hook name
        if self.path.split("?")[0] != "/health":
            self._send(404, {"ok": False, "error": "unknown endpoint"})
            return
        self._send(200, {"ok": True, "service": "mime-mouse", "ready": _ready.is_set(),
                         "error": _error, "models": str(_models), "exe": sys.executable})

    def do_POST(self) -> None:  # noqa: N802 - stdlib hook name
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64 * 1024:
            self._send(400, {"ok": False, "error": "body too large"})
            return
        raw = self.rfile.read(length) if length else b""
        raw = raw.lstrip(b"\xef\xbb\xbf")   # PowerShell/StreamWriter 可能在体首写 BOM

        if path == "/warmup":
            threading.Thread(target=warm, daemon=True).start()
            self._send(200, {"ok": True, "warming": not _ready.is_set()})
            return
        if path != "/trajectory":
            self._send(404, {"ok": False, "error": "unknown endpoint"})
            return
        try:
            request = json.loads(raw or b"{}")
            result = handle_request(request)
        except (ValueError, KeyError, TypeError) as exc:
            self._send(400, {"ok": False, "error": f"bad request: {exc}"})
            return
        except Exception as exc:  # noqa: BLE001 - 交给调用方
            traceback.print_exc(file=sys.stderr)
            self._send(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return
        self._send(200 if result["ok"] else 400, result)


def serve(host: str, port: int) -> int:
    if not os.environ.get("MIME_NO_WARMUP"):
        threading.Thread(target=warm, daemon=True).start()
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    sys.stderr.write(f"[mime] listening on http://{host}:{port}\n")
    sys.stderr.flush()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def stream() -> int:
    """管道模式：每行一个 JSON 请求，每行一个 JSON 响应；首行主动上报就绪状态。"""
    warm()
    sys.stdout.write(json.dumps({"ok": True, "ready": _ready.is_set(), "error": _error}) + "\n")
    sys.stdout.flush()
    for line in sys.stdin:
        # PowerShell 的 StreamWriter 会在流首写 UTF-8 BOM，直接 json.loads 会失败。
        line = line.lstrip("\ufeff").strip()
        if not line:
            continue
        if line in ("quit", "exit"):
            break
        try:
            result = handle_request(json.loads(line))
        except Exception as exc:  # noqa: BLE001 - 单条失败不影响后续
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        sys.stdout.write(json.dumps(result, separators=(",", ":")) + "\n")
        sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MIME-mouse trajectory engine")
    parser.add_argument("--serve", action="store_true", help="常驻 HTTP 服务")
    parser.add_argument("--stdin", action="store_true", help="管道模式（逐行 JSON）")
    parser.add_argument("--once", nargs=4, type=float, metavar=("SX", "SY", "EX", "EY"))
    parser.add_argument("--health", action="store_true")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9021)
    parser.add_argument("--models", default=None)
    parser.add_argument("--pretty", action="store_true", help="--once 输出带缩进")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    Handler.verbose = args.verbose
    if args.models:
        os.environ["MIME_MODELS"] = args.models

    if args.health:
        warm()
        print(json.dumps({"ok": _ready.is_set(), "ready": _ready.is_set(), "error": _error,
                          "models": str(_models)}, ensure_ascii=False))
        return 0 if _ready.is_set() else 1

    if args.serve:
        return serve(args.host, args.port)
    if args.stdin:
        return stream()
    if args.once:
        warm()
        try:
            result = handle_request(dict(zip(("startX", "startY", "endX", "endY"), args.once)))
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
            return 1
        print(json.dumps(result, indent=2 if args.pretty else None))
        return 0 if result.get("ok") else 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())

"""Subprocess protocol for trusted local workflows. The parent never imports application code."""
import contextlib
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    sys.path.append(str(Path(__file__).resolve().parents[1]))
    payload = json.loads(sys.stdin.buffer.read())
    with contextlib.redirect_stdout(sys.stderr):
        from worker.main import execute
        result = execute(payload)
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8"))

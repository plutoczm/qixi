"""离线浏览器端到端验收：托管 frontend/dist 静态产物，用 Playwright 运行 e2e。

全程不启动后端、不发起任何真实供应商请求：所有 /api/* 由 Playwright 的
page.route 在浏览器侧伪造。通过环境变量 XUNQI_TEST_BASE_URL 把 Playwright
的 baseURL 指向本脚本临时起的 127.0.0.1 静态服务器（而非个人服务 8000）。

用法：
  python scripts/run_browser_e2e.py               # 运行全部 e2e
  python scripts/run_browser_e2e.py offline-full-path.spec.ts   # 只跑指定 spec
"""
from __future__ import annotations

import functools
import http.server
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
DIST = FRONTEND / "dist"
NPM = "npm.cmd" if os.name == "nt" else "npm"


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401 - silence access logs
        pass


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main(argv: list[str]) -> int:
    showcase = argv == ["showcase.spec.ts"]
    dist = FRONTEND / "showcase" / "dist" if showcase else DIST
    if not (dist / "index.html").exists():
        print(f"[browser-e2e] 缺少已构建产物：{dist / 'index.html'}", file=sys.stderr)
        return 2

    port = _free_port()
    handler = functools.partial(_Quiet, directory=str(dist))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"

    env = dict(os.environ)
    env["XUNQI_SHOWCASE_TEST"] = "1" if showcase else "0"
    env["XUNQI_TEST_BASE_URL"] = base_url
    # 明确不把个人运行目录/个人服务带进浏览器测试。
    env.pop("XUNQI_OPEN_MODE", None)
    env.pop("XUNQI_DEV_UNLOCK", None)

    playwright_args = ["run", "test:e2e", "--"] + argv
    print(f"[browser-e2e] static server {base_url} -> {dist}")
    print(f"[browser-e2e] {' '.join([NPM] + playwright_args)}")
    try:
        completed = subprocess.run(
            [NPM] + playwright_args,
            cwd=str(FRONTEND),
            env=env,
            check=False,
        )
        return int(completed.returncode)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

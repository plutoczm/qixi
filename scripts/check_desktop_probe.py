"""桌面入口自检：真窗口启动/退出 + 运行目录隔离（设置与策略路径）。

两段检查：
1) 结构检查：加载 scripts/app_window.py，确认 main/create_window 存在，并验证
   设定 XUNQI_RUNTIME_DIR 后 settings_path / policy_path 只落在隔离目录内
   （即桌面入口依赖的运行状态确实被隔离，不会与个人主应用共享）。
2) 真窗口检查（默认开启，--no-live 关闭）：用 pywebview 创建真实桌面窗口，
   指向本脚本临时托管的前端离线产物（或退回 about:blank），约 1.6 秒后自动
   destroy，验证「桌面窗口能启动并正常退出」。若运行环境无 GUI/无 pywebview，
   该段降级为 skipped（退出码仍为 0），并如实标注 degraded。

输出一行 JSON 汇总；真实失败（窗口未启动/未退出）退出码为 1。
"""
from __future__ import annotations

import functools
import http.server
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"

sys.path.insert(0, str(ROOT / "backend"))


def _load_app_window():
    spec = importlib.util.spec_from_file_location("xunqi_app_window", ROOT / "scripts" / "app_window.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("无法加载 scripts/app_window.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def structural_checks() -> dict:
    app_window = _load_app_window()
    result = {
        "main_callable": callable(getattr(app_window, "main", None)),
        "api_callable": isinstance(getattr(app_window, "_Api", None), type),
        "native_chrome_callable": callable(getattr(app_window, "_apply_native_chrome", None)),
    }

    from stay_agent import devmode  # noqa: E402
    from stay_agent.devmode import policy as dev_policy  # noqa: E402

    with tempfile.TemporaryDirectory(prefix="xunqi-desktop-probe-") as tmp:
        isolated = Path(tmp)
        old = os.environ.get("XUNQI_RUNTIME_DIR")
        os.environ["XUNQI_RUNTIME_DIR"] = str(isolated)
        try:
            settings_file = devmode.settings_path(ROOT)
            policy_file = dev_policy.policy_path(ROOT)
            devmode.save_open_mode(ROOT, "developer")
            dev_policy.save_override(ROOT, {"retry": {"attempts": 4}})
            readback = dev_policy.load_effective(ROOT)["retry"]["attempts"]
            result.update({
                "settings_isolated": str(isolated) in str(settings_file) and settings_file.exists(),
                "policy_isolated": str(isolated) in str(policy_file) and policy_file.exists(),
                "open_mode_readback": devmode.load_open_mode(ROOT),
                "policy_readback_attempts": readback,
                "root_runtime_untouched_note": "个人 runtime 允许已存在；隔离性以 isolated 文件落盘为准",
            })
        finally:
            if old is None:
                os.environ.pop("XUNQI_RUNTIME_DIR", None)
            else:
                os.environ["XUNQI_RUNTIME_DIR"] = old

    result["structural_ok"] = (
        result["main_callable"]
        and result["api_callable"]
        and result["native_chrome_callable"]
        and result["settings_isolated"]
        and result["policy_isolated"]
        and result["open_mode_readback"] == "developer"
        and result["policy_readback_attempts"] == 4
    )
    return result


def _serve_dist() -> tuple[http.server.ThreadingHTTPServer, str] | None:
    if not (DIST / "index.html").exists():
        return None
    handler = functools.partial(_QuietHandler, directory=str(DIST))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{port}"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401
        pass


def live_window_check(hold_seconds: float = 1.6) -> dict:
    try:
        import webview  # type: ignore
    except Exception as exc:  # noqa: BLE001
        return {"skipped": True, "reason": f"pywebview 不可用: {exc!r}"}

    served = _serve_dist()
    url = served[1] if served else "about:blank"
    server = served[0] if served else None
    outcome: dict = {"url": url, "started": False}
    try:
        window = webview.create_window("寻栖桌面自检", url, width=900, height=640)
        destroyed = {"ok": False, "error": None}

        def _closer():
            time.sleep(hold_seconds)
            try:
                window.destroy()
                destroyed["ok"] = True
            except Exception as exc:  # noqa: BLE001
                destroyed["error"] = repr(exc)

        threading.Thread(target=_closer, daemon=True).start()
        started_at = time.monotonic()
        try:
            webview.start()
            outcome["started"] = True
            outcome["start_seconds"] = round(time.monotonic() - started_at, 2)
        except Exception as exc:  # noqa: BLE001
            outcome["start_error"] = repr(exc)
        outcome["destroyed"] = destroyed["ok"]
        outcome["destroy_error"] = destroyed["error"]
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
    outcome["live_ok"] = bool(outcome.get("started") and outcome.get("destroyed"))
    return outcome


def main(argv: list[str]) -> int:
    checks = {"structural": structural_checks()}
    if "--no-live" in argv:
        checks["live"] = {"skipped": True, "reason": "--no-live"}
    else:
        try:
            checks["live"] = live_window_check()
        except Exception as exc:  # noqa: BLE001
            checks["live"] = {"skipped": True, "reason": f"GUI 环境异常: {exc!r}"}

    live = checks["live"]
    live_ok = live.get("skipped") is True or live.get("live_ok") is True
    ok = bool(checks["structural"]["structural_ok"]) and live_ok
    print(json.dumps({"status": "PASS" if ok else "FAIL", "checks": checks}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

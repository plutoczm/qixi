# 寻栖 · 可复现版本说明

本文件只讲**如何从干净源码副本安装、启动离线演示、运行验证**，以及本轮收尾改动涉及的文件范围。规划、历史与已实现能力分别见 `docs/plan_runtime.md`、`docs/progress.md` 与 `README.md`。

## 1. 前置环境

- 操作系统：Windows 10/11 x64（桌面窗口依赖 Edge WebView2）。
- Python 3.12（`pyproject.toml` 限定 `>=3.12,<3.13`）。推荐项目自带 Conda 环境 `xunqi`，对应 `environment.yml` / `environment-win-64.lock.txt`。
- Node.js `>=24.15 <25`（`frontend/package.json` engines），npm 随附。
- 桌面自检另需 `pywebview`（已在环境中），以及已安装 Microsoft Edge（Playwright 以 `channel: msedge` 驱动，无需额外下载浏览器）。

## 2. 依赖安装

```bat
D:\Anaconda3\envs\xunqi\python.exe -m pip install -r requirements.txt
D:\Anaconda3\envs\xunqi\python.exe -m pip install -r requirements-dev.txt
cd frontend && npm ci
```

`requirements.txt` 运行时依赖：`fastapi==0.143.1`、`uvicorn==0.54.0`、`pydantic==2.14.1`、`tzdata==2026.5`，以及桌面窗口/探测所需的 `pywebview==6.2.1`（含 bottle、proxy_tools、pythonnet 等传递依赖，已一并锁进 `requirements.lock.txt`）。`requirements.lock.txt` / `requirements-dev.txt` 供锁定与开发用。

## 3. 构建前端产物

```bat
cd frontend && npm run build
```

产物落到 `frontend/dist/`（已被 `.gitignore` 忽略，需在副本内重新构建）。

## 4. 启动离线演示（零真实调用）

```bat
D:\Anaconda3\envs\xunqi\python.exe -X utf8 scripts\dev.py --demo
```

- `--demo` 等价于 `XUNQI_DATA_MODE=offline`，使用合成来源，不需要任何真实供应商凭证。
- 默认监听 `http://127.0.0.1:8000/`；可加 `--port PORT`、`--runtime-dir runtime\demo`。
- 所有运行状态（SQLite 库、开发者设置、策略、额度账本）落在 `XUNQI_RUNTIME_DIR` 指定的目录，默认 `runtime/`；设隔离目录即完全独立，不与个人主应用共享。

## 5. 启动桌面窗口（可选）

```bat
D:\Anaconda3\envs\xunqi\python.exe -X utf8 scripts\app_window.py --url http://127.0.0.1:8000/
```

或使用 `launcher/` 编译出的托盘程序（`StartupWindow.cs` / `XunqiTray.cs`）。

## 6. 运行验证（离线回归）

```bat
D:\Anaconda3\envs\xunqi\python.exe -X utf8 scripts\run_offline_regression.py
```

9 道门，任一非 0 退出即整体 FAIL，全程零真实网络/供应商/模型调用：

| 门 | 内容 |
| --- | --- |
| backend-tests | `pytest -q -m "not live"`（根 `conftest.py` 拦截外部 DNS/TCP 与供应商 CLI） |
| frontend-tests | `vitest run` |
| frontend-build | `tsc --noEmit && vite build` |
| browser-e2e | Playwright 对构建产物跑 7 个维护中离线 spec（offline-full-path / travel / card-walk-ranking / nearby-ui / r107-destination / r114-manual-identity / eval-console，共 18 用例），所有 `/api/*` 由浏览器侧伪造，临时静态服务托管；其余旧 spec 因控件改名/移除未纳入 |
| eval-assets | `scripts/evaluation/check_eval_assets.py`：严格加载 150 需求（dev100/test50）+ 50 工作流 + 可选 30 回放，校验清单/版本/split 隔离 |
| desktop-probe | `scripts/check_desktop_probe.py`：真窗口启动/退出 + 设置/策略隔离 |
| exe-acceptance (opt-in) | `python -X utf8 scripts/check_exe_launch.py`：打包 `dist/windows/寻栖.exe` 启动/退出（需交互桌面、8000 空闲、隔离 XUNQI_RUNTIME_DIR） |
| doc-check | `scripts/check_docs.py` |
| architecture | `scripts/check_architecture.py` |
| web-contract | `scripts/export_web_contract.py --check` |

### 验证四类与覆盖边界（互不替代）

- ① **浏览器离线端到端**：Playwright 对 `frontend/dist` 构建产物运行，`/api/*` 全部由浏览器侧 `page.route` 伪造、临时静态服务托管，只证明前端交互与渲染，不触及真实后端。
- ② **后端接口/集成测试**：真实 FastAPI 装配 + 进程内 TestClient + 合成适配器 + 临时库/运行目录，验证接口、幂等、额度与迁移；无真实上游 HTTP。
- ③ **原生窗口探测**：`scripts/check_desktop_probe.py` 以 `scripts/app_window.py` 起真实 pywebview 窗口并销毁，验证启动/退出及设置、策略隔离；属源码运行窗口，非打包 EXE。
- ④ **正式 EXE 启动/退出验收**：`scripts/check_exe_launch.py` 启动打包产物 `dist/windows/寻栖.exe`，隔离 `XUNQI_RUNTIME_DIR` 后轮询 `/api/health` 至就绪，再由 `寻栖.exe --quit` 触发优雅退出并确认端口释放；2026-12-04 本轮执行 **PASS**（health 1.84s、检出 pythonw 窗口、exe 正常退出、端口释放、无强杀）。与 ①–③ 互不替代。

## 7. 数据与额度隔离、可公开内容

- `XUNQI_RUNTIME_DIR` 统一决定所有运行状态目录（`backend/stay_agent/runtime_paths.py`）：数据库、开发者设置（`settings.json`）、策略（`dev_policy.json`）、HTTP 额度账本（`http_quota.sqlite3`）都在其下。
- 统一额度账本：所有道旅（RollingGo）轮换客户端默认经 `quota_transport("rollinggo")`，网页/探针/采集共用同一持久账本；`XUNQI_DISABLE_HTTP_QUOTA=1` 仅供测试整体禁用。
- 公开安全：`.gitignore` 已排除 `.env`、`.env.*`（保留 `.env.example`）、`private/`、`runtime/`、证书/密钥、SQLite 数据库与构建产物。提交前用 `git status` 核对无敏感文件进入暂存。

## 8. 从干净源码副本复现（步骤）

1. 复制源码，排除 `.git`、`node_modules`、`dist`、`runtime`、`private`、`__pycache__`、`*.db*`、`.env`。
2. 依第 2、3 节安装依赖并 `npm run build`。
3. `python -X utf8 scripts\dev.py --demo --port <空闲端口> --runtime-dir runtime\_repro`，确认 `GET /api/health` 返回正常后停止。
4. `python -X utf8 scripts\run_offline_regression.py`，期望 9 门全 PASS。
5. 提交、推送等另需授权后执行（本文件不触发）。

## 9. 本轮收尾改动文件范围

- 额度入口统一：`rollinggo_client.py` 默认 transport 走 `quota_transport("rollinggo")`；飞猪 CLI/MCP 与模型桥在 spawn 边界按 `flyai`/`model` 预占同一账本（`flyai_client.py`、`llm/adapters.py`、`request_quota.py` 增加 `flyai`/`model` 策略）。
- 运行目录隔离：`backend/stay_agent/runtime_paths.py`（新增）、`backend/stay_agent/devmode/__init__.py`、`backend/stay_agent/devmode/policy.py`、`backend/stay_agent/app_context.py`。
- 开发者演练同键并发：`backend/stay_agent/devmode/reliability.py`（同键同参去重、同键不同参 `RunConflict`、终态缓存）。
- 验收脚本：`scripts/run_browser_e2e.py`、`scripts/evaluation/check_eval_assets.py`（数据/评测资产门）、`scripts/check_desktop_probe.py`、`scripts/check_exe_launch.py`（正式 EXE 启动/退出，opt-in）、`scripts/run_offline_regression.py`（browser-e2e 跑 7 spec + eval-assets + desktop-probe 共九门）。
- 评测专项（EV1–EV4）：数据集 `datasets/evaluation/`（需求理解 dev100/test50、合成工作流 50、manifest）；离线执行器/指标/报告 `backend/stay_agent/devmode/eval_{datasets,execution,metrics,report,reports}.py`；CLI `scripts/evaluation/run_offline_eval.py`（`--kind requirement|replay|workflow`）与 `check_eval_assets.py`；开发者工作台“评测报告”tab 经 `frontend/src/DeveloperConsole.tsx` 与 `/api/dev/evaluations` 系列只读接口（用户模式 404、固定报告根、脱敏 JSON/CSV 导出）。报告写入 `runtime/evaluation/reports/`（Git 忽略）；标注均 provisional、真实 LLM 未运行、真实留存仅 30 行且无可评分报价。
- 测试：`tests/backend/test_quota_wiring_be5.py`、`tests/backend/test_subprocess_quota_be5.py`、`tests/backend/test_idempotency_and_bounds_be4.py`、`tests/backend/test_runtime_isolation_be3.py`、`tests/backend/test_devmode_policy_s6.py`、`tests/backend/test_observability_be6.py`、`frontend/e2e/offline-full-path.spec.ts` 等 6 个维护中离线 e2e spec。

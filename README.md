<div align="center">
  <h1>寻栖</h1>
  <p><strong>按目的地找住处，从参考房价看到返程交通。</strong></p>
  <p>Windows 本机应用 · 中国大陆酒店参考查询</p>
</div>

![寻栖首页，左侧是住宿搜索入口，右侧是暖色山水插画](assets/readme/home.png)

[界面预览](#界面预览) · [快速开始](#快速开始) · [接入实际服务](#接入实际服务) · [后端工程](#后端工程) · [按阶段继续开发](#按阶段继续开发) · [开发与验证](#开发与验证)

## 项目定位

寻栖是本人使用的 Windows 本地住宿参考查询应用，不是公共酒店平台。当前继续使用 FastAPI + SQLite 的模块化单体；模型负责辅助整理条件，酒店、报价与交通由各自来源提供，规则和人工确认约束最终展示。

**2026-12-03 新增方向：把后端做扎实，不扩展高并发或多用户场景。** 每日 MCP/模型额度有限，本轮工程验证默认使用合成数据与临时数据库，新增真实请求为 0。后端轮次的执行位置见 [当前进度](docs/progress.md)；已完成能力以实际代码、测试及证据为准。

## 界面预览

### 按条件找到值得先看的酒店

输入城市、地标或具体门店，设置日期、人数和预算。道旅、途牛和飞猪结果按来源独立展示，推荐列出优先核对的理由。支持的来源可展开房型，核对入住人数、费用和取消规则。

![三家住宿来源的演示候选及各自的推荐理由](assets/readme/recommendations.png)

### 在酒店卡片上查返程交通

点击「查交通」，核对出发点和酒店后查询。符合当次地点和时效条件时，卡片并列显示步行时间、驾车时间和滴滴当前估价。驾车时间不含候车。

![演示酒店卡片显示步行约 8 分钟、驾车约 6 分钟、快车估价 12 至 18 元](assets/readme/transport.png)

> 截图来自当前应用界面，酒店、地址、价格和交通数据均为演示。实际查询提供参考信息，最终房态、价格与费用以预订来源为准。

## 快速开始

以下步骤适用于 Windows 上从源码运行。先用离线演示确认安装成功，再按需配置实际服务。

### 1. 下载和准备

1. [下载寻栖源码 ZIP](https://github.com/plutoczm/qixi/archive/refs/heads/main.zip) 并解压，找到包含 `README.md` 和 `environment.yml` 的项目目录。已有 Git 也可以运行 `git clone https://github.com/plutoczm/qixi.git`。
2. 安装 Conda 和 Node.js 24.15 或更新的 24.x 版本，然后打开 Anaconda Prompt。[Miniconda 下载](https://www.anaconda.com/download) · [Node.js 24 Windows 安装包](https://nodejs.org/download/release/latest-v24.x/)
3. 用 `cd /d "你的项目目录"` 进入解压目录。在这个窗口按顺序执行下面的命令。已有 `xunqi` 环境时，从激活命令开始。环境所需的 Python 3.12 由 Conda 安装。

```bat
conda env create -f environment.yml
conda activate xunqi
python -m pip install -r requirements.lock.txt
npm.cmd ci --prefix frontend
```

### 2. 启动离线演示

```bat
python -X utf8 scripts/dev.py --build --demo
```

在浏览器打开 [本地演示](http://127.0.0.1:8000/)，以「广州」为目的地试查模拟酒店。演示无需 API Key 或飞猪 CLI。终端中按 `Ctrl+C` 停止服务。若端口 8000 已占用，在启动命令末尾加 `--port 8001`，并改用浏览器地址 `http://127.0.0.1:8001/`。

## 接入实际服务

退出离线演示后，在项目目录运行 `copy .env.example .env`。已有 `.env` 时直接编辑。用文本编辑器打开 `.env`，只填自己已获授权且打算使用的服务，其他项留空。模板见 [`.env.example`](.env.example)。

| 想用的功能 | `.env` 字段 |
| --- | --- |
| 道旅酒店与房型参考 | `ROLLINGGO_API_KEY`。可从 [道旅接入文档](https://global.rollinggo.store/docs/mcp-docs/quick-start/) 找到申请入口。 |
| 途牛酒店与房型参考 | `TUNIU_API_KEY`，默认使用模板中的 `XUNQI_TUNIU_AUTH_MODE=api_key`。 |
| 飞猪酒店搜索线索 | `FLYAI_API_KEY`，并在本项目单独安装可选 CLI。 |
| 高德或腾讯的路线 | 分别填写 `AMAP_API_KEY` 或 `TENCENT_MAP_KEY`。腾讯签名启用时填 `TENCENT_MAP_SECRET`。 |
| 滴滴当前车费估价 | `DIDI_MCP_KEY`。 |
| DeepSeek 辅助整理条件 | `DEEPSEEK_API_KEY`。 |

已完成离线演示构建时，运行以下命令切换到实际服务。首次构建可加 `--build`。

```bat
conda activate xunqi
python -X utf8 scripts/dev.py
```

浏览器仍访问 [本地应用](http://127.0.0.1:8000/)。查价和查交通在网页中按需触发。只有道旅 Key 也可以开始查酒店，地图、车费、模型和其他住宿来源按需配置。`.env` 和产生的运行数据保存在本机。

### 可选 · 飞猪 CLI

只有使用飞猪酒店线索才需要此步骤。在项目根目录运行以下命令，将项目已验证的 CLI 版本装到应用读取的位置。Key 仍通过项目根目录的 `.env` 配置。

```bat
if not exist runtime\vendor\flyai-cli mkdir runtime\vendor\flyai-cli
npm.cmd install --prefix runtime/vendor/flyai-cli --no-save --no-package-lock @fly-ai/flyai-cli@1.0.16
```

[飞猪 AI 开放平台](https://flyai.open.fliggy.com/docs/quickstart) · [CLI 软件包](https://www.npmjs.com/package/@fly-ai/flyai-cli/v/1.0.16)

## 后端工程

现有代码已经包含后端接口、SQLite 会话、版本保护、多源并行查询与来源级资源限制。下面列的是代码职责，不代表本轮后端加固已经完成，也不是高并发性能声明。

| 层次/能力 | 当前入口 | 边界 |
| --- | --- | --- |
| API、装配与配置 | `backend/stay_agent/main.py`（装配）、`app_context.py`（类型化配置、上下文与生命周期）、`api/`（搜索、会话、交通、开发者工具分组路由）、`contracts.py` | FastAPI 请求/响应校验；配置在启动前校验，路由按域分组并通过注入取得依赖，错误统一映射 |
| 业务与确定性规则 | `service.py`、`decision.py`、`pricing.py` 等 | 处理来源报价、资格、金额与推荐证据，不把未知信息当已核实 |
| 持久化与一致性 | `storage.py`、`conversation_store.py`、`generation.py` | SQLite WAL、事务和版本条件；默认存储解析在 runtime 根下（可用 `XUNQI_RUNTIME_DIR` 隔离，测试重定向到临时目录）；BE3 已补 schema 版本迁移（v0/v1 旧库幂等升级、v1 先自动备份）、绝对过期查询索引、写操作事务原子与瞬态锁有界重试、配置写入原子保留旧值，并在临时副本验证备份/恢复不复活过期证据 |
| 多源与外部适配 | `parallel_search.py`、`multi_source.py`、`providers/` | 并行查询、截止时间、来源隔离；不等于已验证高并发或横向扩展 |
| 额度保护 | `providers/data/tuniu_budget.py`、`providers/data/request_quota.py` 等 | BE5 已统一：途牛持久额度账本 + 通用每来源持久 HTTP 账本（`rollinggo` 各入口默认经 `quota_transport`，网页/探针/采集共用同一持久账本；地图经 `SecureHTTP`）在打开连接前预占并记账，初始化/分页/重试/失败尝试都计数，重启或客户端轮换不重置日额度，账本异常拒绝外呼；模型与飞猪 CLI 子进程调用在 spawn 边界按来源 `model`/`flyai` 计入同一持久账本（耗尽或账本异常时拒绝启动子进程），其内部报文与上游实际 HTTP 仍不可逐字节观测 |
| 开发者工作台 | `backend/stay_agent/devmode/` | BE6 后：会话/搜索 trace 以 request/operation/conversation id 关联并按执行上下文隔离（不跨线程串线），原话/凭证/敏感响应一律脱敏；用户模式停止新增诊断 trace（仅设置入口保留）；工作流图明确标注为声明式展示、非生产执行引擎，可靠性/演练策略标注“仅演练”，评估标注为合成离线样本；`/api/dev/health` 给出工具面 `developer-only` 与设置面 `always` 的门控口径 |

本轮不迁库、不增加 Redis/消息队列/微服务/多用户鉴权。重点是分层、接口契约、事务、任务幂等与取消、原始调用额度、可观测性和可复现测试。开发者策略编辑不自动代表策略已经驱动正式业务，补偿台账也不等于实际回滚。

## 按阶段继续开发

在 dsh 中把包含 `AGENTS.md` 的项目根目录打开为工作区（本机为 `D:/Projects/寻栖`）。每个新会话使用下面同一句指令；无需复制历史聊天或手工指定下一编号：

```text
先读取 AGENTS.md 和其中指定的项目文档，按 docs/progress.md 的 current_backend_phase/current_step 继续。
本会话只完成当前一个后端阶段，按顺序实施、离线验收并更新实际能力说明。
不调用真实 MCP/地图/模型，不启动或修改既有采集任务，不做高并发改造。
如阶段未完成，保留当前阶段记录和准确指针；完成后清空本阶段过程与验收记录，将下一阶段置为 ready 并停止。
```

| 后端阶段 | 重点 | 串行步骤 |
| --- | --- | --- |
| BE1 | 离线基线与测试隔离 | S12.31–S12.33 |
| BE2 | 后端分层与配置生命周期 | S12.34–S12.36 |
| BE3 | SQLite 事务与数据生命周期 | S12.37–S12.39 |
| BE4 | 任务幂等、取消与重启恢复 | S12.40–S12.42 |
| BE5 | 供应商额度与调用可靠性 | S12.43–S12.45 |
| BE6 | 可观测性、回归与交付证据 | S12.46–S12.48 |

执行位置以 [当前阶段进度](docs/progress.md) 为准。阶段目标、动作和验收见 [运行计划](docs/plan_runtime.md) 与 [规格](docs/spec.md)。旧编号留在计划中；progress 不保存已结束阶段的过程和验收行，凭 last_accepted_step 继续，不重跑历史步骤。

“一会话一个阶段”是执行边界，不是允许虚报完成：中断时下个会话接着做，不能跳步。未执行的测试、已知失败、外部依赖和本阶段新增真实请求数写入当前阶段记录；阶段切换时只保留影响下一阶段的未解决事项和必要证据路径。最终完成时清空记录，仅保留结项指针。

## 开发与验证

| 路径 | 内容 |
| --- | --- |
| [frontend/src](frontend/src/) | React、TypeScript 网页，酒店卡片、推荐与交通界面 |
| [backend/stay_agent](backend/stay_agent/) | FastAPI、SQLite 会话、规则和供应商适配器 |
| [launcher](launcher/) · [scripts](scripts/README.md) | Windows 启动器、托盘和本机维护 |
| [tests](tests/) · [frontend/e2e](frontend/e2e/) | 后端回归与浏览器测试 |
| [docker](docker/) · [tools](tools/) | 可选离线容器入口、辅助工具与运行桥接 |

已存在的文档和架构静态检查可先执行：

```powershell
python -X utf8 scripts/check_docs.py
python -X utf8 scripts/check_architecture.py
```

BE1–BE6 已完成离线回归入口、后端分层、SQLite 数据生命周期、供应商额度、可观测性与交付证据（S12.31–S12.48）：BE2 把配置与上下文装配移入 `app_context.py`（`AppConfig` 启动前校验、默认存储解析在 runtime 根下、`AppContext.lifespan` 管理资源启停），`main.py` 仅作装配，路由按搜索/会话/交通/开发者工具拆分到 `api/`，并统一错误映射（422/404/409/429/过期/不存在）与不访问上游、不泄密的健康检查。BE3 为绝对过期查询建索引、使 v0/v1 旧库幂等升级（v1 先自动备份）、会话写操作事务原子且仅对可恢复锁错误有界重试、配置写入原子地保留旧值，并在临时副本验证备份/恢复不复活过期证据。BE4 完成任务幂等与执行保护：正式会话以 operation key+fingerprint 幂等（同键同参复用、不同参数 `OPERATION_CONFLICT`），执行槽位有界并在成功/取消/超时/失败各分支释放，迟到/替代结果不提交、重启把未完成操作置 `SERVER_RESTARTED`；`scripts/dev.py` 与 `scripts/tray_server.py` 通过 `single_instance.py` 在导入应用与 lifespan 恢复之前取得运行时单实例锁，第二实例被拒绝，托盘层复用已有窗口。BE5 统一各来源原始 HTTP 额度：新增 `providers/data/request_quota.py` 持久每来源账本，`rollinggo` 各入口默认经 `quota_transport`、地图经 `SecureHTTP` 在打开连接前预占并记账（初始化/分页/重试/失败均计数、重启与客户端轮换不重置、账本异常 fail-closed），途牛沿用 `DurableRequestGate`；模型与飞猪 CLI 子进程调用在 spawn 边界按 `model`/`flyai` 计入同一账本（内部报文仍不可观测）。BE6 完善可观测性与交付证据：trace 记录 request/operation/conversation 关联并按执行上下文隔离（contextvar 无跨任务兜底），原话/凭证/敏感响应脱敏，用户模式停止新增诊断 trace（仅设置入口例外），展示图/演练策略/评估分别标注作用范围；新增 `scripts/validate_low_scale.py` 低规模合成验证（分别报告受理与完成耗时、complete/partial/unavailable 与调用数，仅本机、非并发压测）；统一门禁扩展为后端测试 + 前端测试 + 前端构建 + 浏览器离线端到端 + 原生窗口探测 + 三项静态校验共八道。根目录 `conftest.py` 为所有后端测试加载离线隔离：阻断非回环 DNS/TCP、阻断供应商与模型 CLI 子进程、导入 `stay_agent.main` 时不再构建 live 应用、并把默认存储根重定向到临时目录，因此测试不读写个人 runtime。统一入口：

```powershell
python -X utf8 scripts/run_offline_regression.py
```

它依次运行后端测试、前端测试与构建、浏览器离线端到端（6 个维护中离线 spec）、原生窗口探测、三项静态校验（共八道 gate），任一失败即整体失败；等价拆分命令如下（`not live` 仅排除标记用例，断网/断 CLI 由 conftest 保证，不由标记筛选保证）：

```powershell
python -X utf8 -m pytest -q -m "not live"
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
python -X utf8 scripts/run_browser_e2e.py
python -X utf8 scripts/check_desktop_probe.py
python -X utf8 scripts/check_docs.py
python -X utf8 scripts/check_architecture.py
python -X utf8 scripts/export_web_contract.py --check
```

前后端联调与浏览器验证使用临时运行目录和合成响应，不直接连接正在使用的个人服务。低规模任务竞争和本机耗时仅证明对应条件下的正确性与响应情况，不用于宣称真实供应商吞吐量。真实供应商探针/数据采集另行取得原始 HTTP 预算授权，不纳入默认测试命令。

验证分四类且互不替代，不得混淆覆盖范围：① **浏览器离线端到端**（Playwright 对构建产物，所有 `/api/*` 由浏览器侧伪造，只验证前端交互）；② **后端接口/集成测试**（真实 FastAPI 装配、进程内 TestClient、合成适配器与临时库，无真实上游 HTTP）；③ **原生窗口探测**（`scripts/app_window.py` 用 pywebview 起真实窗口并销毁，验证启动/退出与设置隔离）；④ **正式 EXE 启动/退出验收**——已可执行并可复现：`scripts/check_exe_launch.py` 启动打包产物 `dist/windows/寻栖.exe`（隔离 `XUNQI_RUNTIME_DIR`），轮询 `/api/health` 至就绪，再由 `寻栖.exe --quit` 触发优雅退出并确认端口释放；2026-12-04 本轮执行 **PASS**（health 1.84s、检出 pythonw 窗口、exe 正常退出、端口释放、无强杀）。小结：`frontend/e2e` 内 12 个旧 spec（branch-walk / candidate-compare / map-first / named-hotel / natural-query / price-web / r68 / r70 / r73 / recall / recall-continuation / tuniu-default）针对已移除或改名的控件编写，属 spec 重写债务，未纳入门禁，也不以①②③④声称覆盖。

[项目规格](docs/spec.md) · [计划基线](docs/plan_baseline.md) · [运行计划](docs/plan_runtime.md) · [当前进度](docs/progress.md)

`$grill-me` 是项目级显式调用技能，基于 [Matt Pocock 的独立版](https://github.com/mattpocock/skills/blob/62f43a18177be6ec82da242e59ffbc490a4c22ea/skills/productivity/grill-me/SKILL.md)，随附 MIT 许可证。

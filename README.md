# 寻栖 · 多源住宿决策系统

**[在线体验 ↗](https://plutoczm.github.io/qixi/)**　·　[后端实现](#后端工程)　·　[模型评测](#模型评测)　·　[本机运行](#快速开始)　·　[验证](#开发与验证)

输入目的地、入住日期与预算，比较多家来源的酒店、房型和返程路线。寻栖用 **FastAPI + SQLite** 管理查询和会话，**DeepSeek** 辅助提取条件，**React + TypeScript** 展示每条推荐的依据。支持 Windows 本机使用，价格和交通费用供参考，最终预订由用户在原平台完成。

### 30 秒体验

1. [打开桌面端同款页面](https://plutoczm.github.io/qixi/)，在目的地填入「广州」，点击「查询房价」。也可以展开「让 AI 帮我填」，按示例逐项补充条件。
2. 在道旅或途牛结果中点击「查看房型」「加入对比」。展开「查交通」，输入「广州塔」并确认具体地点后查看示例路线。
3. 打开右上角「合成演示 · 设置」，勾选「模拟途牛超时」并重新查询，查看其他两家保留的结果。可在此切换到[模型评测](https://plutoczm.github.io/qixi/#eval)。

GitHub Pages 和 Windows 桌面端使用[同一套 React 页面](frontend/src/App.tsx)、样式、动画与推荐规则。在线版通过[浏览器内的模拟接口](frontend/showcase/simulator.ts)演示住宿、地点和路线，助手按本地规则整理示例输入。酒店与价格均为合成数据，不可预订。在线版不提供本机窗口控制、开发者设置、多门店专项查询或实时汇率，不调用模型、供应商和地图服务。

### 后端实现速览

| 运行场景 | 实现与源码 |
| --- | --- |
| 单个上游长时间无响应 | [线程池并行调度](backend/stay_agent/multi_source.py)设置统一截止时间，按来源区分超时、无结果和成功 |
| 重复提交或新条件先返回 | [请求指纹与操作 ID](backend/stay_agent/conversation.py)识别重复提交，[SQLite 条件更新](backend/stay_agent/conversation_store.py)核对任务代次和会话版本 |
| 第三方接口有每日限额 | [持久化额度账本](backend/stay_agent/providers/data/request_quota.py)在请求前通过事务预占额度，重启后保留计数 |
| 模型误改已确认条件 | [Pydantic 校验与原文核对](backend/stay_agent/model_output.py)限制可变更字段及其依据 |

### 模型评测

[150 条合成需求](datasets/evaluation)按语义场景分为开发集 100 条、冻结测试集 50 条。下表来自 2026-12-04 的 DeepSeek 单轮真实推理测试，50 次调用中 49 次返回有效结果。另有 50 条合成工作流案例，独立评测故障处理。

| 冻结测试集指标 | 结果 | 统计口径 |
| --- | ---: | --- |
| 入住及退房日期匹配率 | **98.00%** | 49 / 50，两字段均匹配，含应留空的退房日期，调用失败计为未匹配 |
| 字段抽取精确率 | **89.84%** | 有效输出中正确字段 230 / 预测字段 256 |
| 字段抽取召回率 | **86.14%** | 有效输出中正确字段 230 / 参考字段 267 |
| 字段抽取 Micro-F1 | **87.95%** | 汇总有效输出的字段级 TP、FP、FN 后计算 |
| 全条件匹配率 | **26.53%** | 13 / 49，每个条件均匹配且无多余字段 |

日期指标按留存报告与已复核标注重新比对。字段得分与整条需求完全正确的比例分别统计，结果仅描述这批测试样本。[评分代码](backend/stay_agent/devmode/eval_metrics.py) · [在线查看](https://plutoczm.github.io/qixi/#eval)

![寻栖本机版首页](assets/readme/home.png)

## 界面预览

### 按条件找到值得先看的酒店

输入城市、地标或具体门店，设置日期、人数和预算。道旅、途牛和飞猪结果按来源独立展示，推荐列出优先核对的理由。支持的来源可展开房型，核对入住人数、费用和取消规则。

![三家住宿来源的演示候选及各自的推荐理由](assets/readme/recommendations.png)

途牛手动翻页沿用首次参考价。若同一编号对应多个名址，或同一名址对应多个编号，本次查询会持续排除冲突酒店。已选酒店被来源撤回时，对比栏会释放名额并提示；仅在本地筛选中隐藏的酒店仍保留选择。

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

现有代码已经包含后端接口、SQLite 会话、版本保护、多源并行查询与来源级资源限制。下面列的是后端加固及收尾后的代码职责，不是高并发性能声明；离线评测与真实推理结果分开记录。

| 层次/能力 | 当前入口 | 边界 |
| --- | --- | --- |
| API、装配与配置 | `backend/stay_agent/main.py`（装配）、`app_context.py`（类型化配置、上下文与生命周期）、`api/`（搜索、会话、交通、开发者工具分组路由）、`contracts.py` | FastAPI 请求/响应校验；配置在启动前校验，路由按域分组并通过注入取得依赖，错误统一映射 |
| 业务与确定性规则 | `service.py`、`decision.py`、`pricing.py` 等 | 处理来源报价、资格、金额与推荐证据，不把未知信息当已核实 |
| 持久化与一致性 | `storage.py`、`conversation_store.py`、`generation.py` | SQLite WAL、事务和版本条件；默认存储解析在 runtime 根下（可用 `XUNQI_RUNTIME_DIR` 隔离，测试重定向到临时目录）；BE3 已补 schema 版本迁移（v0/v1 旧库幂等升级、v1 先自动备份）、绝对过期查询索引、写操作事务原子与瞬态锁有界重试、配置写入原子保留旧值，并在临时副本验证备份/恢复不复活过期证据 |
| 多源与外部适配 | `parallel_search.py`、`multi_source.py`、`providers/` | 并行查询、截止时间、来源隔离；不等于已验证高并发或横向扩展 |
| 额度保护 | `providers/data/tuniu_budget.py`、`providers/data/request_quota.py` 等 | BE5 已统一：途牛持久额度账本 + 通用每来源持久 HTTP 账本（`rollinggo` 各入口默认经 `quota_transport`，网页/探针/采集共用同一持久账本；地图经 `SecureHTTP`）在打开连接前预占并记账，初始化/分页/重试/失败尝试都计数，重启或客户端轮换不重置日额度，账本异常拒绝外呼；模型与飞猪 CLI 子进程调用在 spawn 边界按来源 `model`/`flyai` 计入同一持久账本（耗尽或账本异常时拒绝启动子进程），其内部报文与上游实际 HTTP 仍不可逐字节观测 |
| 开发者工作台 | `backend/stay_agent/devmode/` | BE6 后：会话/搜索 trace 以 request/operation/conversation id 关联并按执行上下文隔离（不跨线程串线），原话/凭证/敏感响应一律脱敏；用户模式停止新增诊断 trace（仅设置入口保留）；工作流图明确标注为声明式展示、非生产执行引擎，可靠性/演练策略标注“仅演练”，评估标注为合成离线样本；`/api/dev/health` 给出工具面 `developer-only` 与设置面 `always` 的门控口径 |

本轮不迁库、不增加 Redis/消息队列/微服务/多用户鉴权。重点是分层、接口契约、事务、任务幂等与取消、原始调用额度、可观测性和可复现测试。开发者策略编辑不自动代表策略已经驱动正式业务，补偿台账也不等于实际回滚。

<details>
<summary>后端与评测专项的历史验收记录</summary>

以下是各阶段验收时的快照。EV1–EV4 完成后的真实模型评测见页首，当前执行状态见[项目进度](docs/progress.md)。

| 已验收后端阶段 | 重点 | 串行步骤 |
| --- | --- | --- |
| BE1 | 离线基线与测试隔离 | S12.31–S12.33 |
| BE2 | 后端分层与配置生命周期 | S12.34–S12.36 |
| BE3 | SQLite 事务与数据生命周期 | S12.37–S12.39 |
| BE4 | 任务幂等、取消与重启恢复 | S12.40–S12.42 |
| BE5 | 供应商额度与调用可靠性 | S12.43–S12.45 |
| BE6 | 可观测性、回归与交付证据 | S12.46–S12.48 |

| 评测专项（EV1–EV4 已验收） | 重点 | 串行步骤 |
| --- | --- | --- |
| EV1（已验收） | 数据审计、规范和隔离基线（见下） | S12.49–S12.51 |
| EV2（已验收） | 三类评测数据集建设（见下） | S12.52–S12.54 |
| EV3（已验收） | 离线执行器、指标与版本对比（见下） | S12.55–S12.57 |
| EV4（已验收） | 开发者评测工作台、回归与报告（见下） | S12.58–S12.60 |

### EV1（数据审计、规范和隔离基线）已验收

- **审计（S12.49）**：只读审计 `runtime/live-eval/` 并复制脱敏副本到 `runtime/evaluation/ev1_audit/`（原件只读、未改）。结论：现行数据集 30 行 / 30 唯一 case_id / 0 重复；报价 `score`/`reviews` 全缺（417/417），无 `distance_m`，无逐来源 `source_status`；真实有效规模即 30 行（不是 192）。旧报告为规则解析在合成/历史夹具上的分数，非实测准确率。同时登记 `evaluation.py` 的空报价默认填充、默认距离 800、默认可用/合格等合成默认值风险（待 EV3 修正）。
- **规范与隔离（S12.50）**：新增 `backend/stay_agent/devmode/eval_datasets.py`，定义三类（`requirement`/`replay`/`workflow`）版本化 schema（`xunqi.eval.datasets.v1`）与单一严格加载入口 `load_dataset`/`write_dataset`。校验路径边界（不得越出 `allowed_root`）并拒绝缺字段、重复 `case_id`、错误 origin/source、schema 版本不符、非法枚举、dev/test 泄漏、非法 JSON。公开合成样例放 `datasets/evaluation/`（`README.md` 说明字段与边界），真实回放/报告固定在 Git 忽略的 `runtime/evaluation/`。
- **基线（S12.51）**：离线跑评测相关测试 56 项（含新增 `tests/backend/test_eval_datasets_ev1.py` 20 项负例）通过；全量后端 `pytest -m "not live"` 1336 passed / 1 skipped；`check_architecture` 与 `check_docs` 通过。本阶段新增真实供应商/地图/模型请求 **0**，八道回归门保留。

### EV2（三类评测数据集建设）已验收

- **需求理解（S12.52）**：`datasets/evaluation/requirement.{dev,test}.jsonl`，共 **150 条（dev 100 / test 50）**，按 spec 八类配额（普通 25 / 复杂 25 / 多轮 25 / 歧义 20 / 目的地·途经 15 / 反悔 15 / 边界 15 / 注入 10）分层；语义族不跨 split、case_id 全局唯一、覆盖 ≥12 城市；`review_status=provisional`（模板自动生成，非人工金标，禁止以待测输出反写预期）。每条 `expected` 含 `allowed_fields`/`forbidden_fields`/`followup_required`/`tool_constraints`。
- **历史观察清洗（S12.53）**：由 EV1 只读审计副本生成 `runtime/evaluation/replay/cleaned-replay.jsonl`（30 行、0 重复、417 报价、`score`/`reviews` 全缺→排序可评分 0 行、逐来源状态 0 行、距离 0 行）；逐条标 `field_provenance` / `observation_status=unknown` / `scoring_eligibility`，**不补不推断**；质量报告 `runtime/evaluation/replay/REPLAY_QUALITY.md`；192 为另批授权采集目标（本轮 0 外呼）。
- **工作流场景（S12.54）**：`datasets/evaluation/workflow.jsonl` **50 条 / 10 族×5**，含故障注入、预期终态、调用数、不变量与对应现有测试入口（`existing_test`）。
- **数据验证门**：`tests/backend/test_eval_datasets_ev2.py` 11 项（配额/去重/跨 split 泄漏/覆盖/工作流结构/映射存在/清单一致/回放清洗）；构建脚本 `scripts/evaluation/build_local_eval_sets.py`；清单 `datasets/evaluation/manifest.json`。本阶段新增真实请求 **0**。

### EV3（离线执行器、指标与版本对比）已验收

- **执行器隔离（S12.55）**：新增 `backend/stay_agent/devmode/eval_execution.py`，`requirement`/`replay`/`workflow` 三类各自独立路径，均在 `load_dataset` 严格校验后才执行；`empty`/`failed`/`not_called`/`missing`/`not_run` 分别计数、绝不合并为通过；无默认报价/距离/来源补值、无静默回退；真实模型未授权时用 `NotRunInterpreter` 报 `not_run`；`RuleInterpreter` 包装真实离线规则解析器（仅覆盖广州子集，其余诚实报错/缺字段），另提供确定性的 `HeuristicInterpreter` 作为“假模型基线”，两者都标注为离线基线、非真实 LLM 准确率；`workflow` 复用真实 `NodeRunner` 注入 `timeout`/`quota`/`source`/`empty`/`injection` 故障，`real_calls` 恒为 0。
- **指标与逐条错误分析（S12.56）**：新增 `eval_metrics.py`（`SCORING_VERSION=xunqi.eval.metrics.v1`），报告字段级 exact、micro/macro P/R/F1、全条件匹配率、JSON 解析率、schema 合规率、无依据字段率、多轮保留率、追问处理、工具约束、硬约束；replay 无 `score`/`reviews` 故 P@5/NDCG@5 与身份匹配为 N/A，Token/成本/延迟 N/A；`error_analysis` 逐条给出 expected/actual 与原因。
- **运行配置/版本比较/可重跑报告（S12.57）**：新增 `eval_report.py`（`REPORT_VERSION=xunqi.eval.report.v1`）固定数据集版本/split/参考时钟/样本顺序/解释器/策略摘要/评分口径；`compare_reports` 仅同条件可比、样本配对差异可查，不可比抛 `IncomparableError`（CLI 退出码 2）。CLI `scripts/evaluation/run_offline_eval.py` 可执行、真实模式不默认。
- **离线结果（本机，真实调用 0）**：requirement(rule) dev micro_f1 0.5909 / field_exact 0.4194、test micro_f1 0.5967；requirement(fake 基线) dev micro_f1 0.9441、test 0.9320（非真实 LLM）；replay 30 行 recall_coverage 1.0、排序可评分 0 行；workflow 50 条 terminal_match_rate 1.0 / invariant_pass_rate 1.0 / fake_calls 10 / real_calls 0。报告写入 `runtime/evaluation/reports/`（Git 忽略），证据 `runtime/evaluation/ev3_audit/EV3_ACCEPTANCE.md`。
- **验证**：`tests/backend/test_eval_execution_ev3.py` 10 项（手算指标、状态区分、三模式隔离零上游、workflow 终态/不变量、replay N/A、报告可复现、同条件可比/不可比拒绝、CLI smoke 与退出码 2、规则离线不触上游）。本阶段新增真实请求 **0**。

### EV4（开发者评测工作台、回归与报告）已验收

- **评测工作台（S12.58）**：`frontend/src/DeveloperConsole.tsx` 新增“评测报告”tab——读取 `runtime/evaluation/reports/` 下的校验通过报告，展示数据集类型/版本/split/模式/样本数/失败数与 `real_calls`/`fake_calls`/主要指标，可展开逐条失败样本（expected/actual/reason），并支持两个报告的可比版本对照（不可比时显示原因），以及脱敏 JSON/CSV 导出。后端新增只读访问层 `backend/stay_agent/devmode/eval_reports.py`（固定报告根、`report_id` 正则、路径穿越拒绝、结构与版本校验）与 `/api/dev/evaluations` 系列接口：列表、详情、`/compare`、`/{id}/export?format=json|csv`；全部经开发者模式门控，**用户模式返回 404**；不读任意路径、不执行外部内容、无自动外呼、不内置虚构百分比，未运行/空/失败均可显示。
- **测试与回归（S12.59）**：新增 `tests/backend/test_eval_reports_ev4.py` 8 项（列表/详情/JSON+CSV 导出/非法格式 422/用户模式 404/损坏报告/非法 id 与路径穿越拒绝/可比与不可比 422）；`frontend/src/test/DeveloperConsole.test.tsx` 3 项组件测试；`frontend/e2e/eval-console.spec.ts` 3 项离线浏览器用例（全部 `/api/*` 由浏览器侧伪造）。新增数据/评测资产门 `scripts/evaluation/check_eval_assets.py`（严格加载 150 需求 + 50 工作流 + 可选 30 回放，校验清单/版本/split 隔离）已接入 `scripts/run_offline_regression.py`，八道门扩展为**九道门**（后端测试 / 前端测试 / 前端构建 / 浏览器离线端到端(7 spec) / 数据评测资产 / 原生窗口探测 / 文档 / 架构 / 接口契约），原门禁未移除；原 33 条旧 E2E 债务仍如实标注、不冒充通过。
- **数据规模与口径（S12.60）**：需求理解 150（dev 100 / test 50，八类配额）、合成工作流 50、历史回放清洗 30 行；指标按数据集/版本/split/模式分别统计、分母 0 记 N/A；标注均 `provisional`（人工复核未完成）、真实 LLM 未授权显示 `not_run`、真实供应商留存样本仅 30 行且不含可评分报价。真实数据与报告留在本机 `runtime/evaluation/`（Git 忽略），公开仓库仅含合成基准与规范。证据见 `runtime/evaluation/ev4_audit/EV4_ACCEPTANCE.md`。本阶段新增真实请求 **0**。

### EV5 真实评测扩展（2026-12-04 历史记录）

- `scripts/evaluation/review_eval_sets.py` 管理标注审核，开发集与测试集均登记为 `human_reviewed`。当时的测试报告限制说明仍有旧的 provisional 提示，本次逐条核对了 50 条测试记录中的参考字段，均与审核后的规范化标注一致。
- `backend/stay_agent/devmode/eval_real_model.py` 通过显式授权和调用上限控制真实推理。开发集审核后重跑的 Micro-F1 为 0.9250，冻结测试集为 0.8795，测试集有效输出的 JSON 解析和结构校验均为 49 / 49。原始结果仅保存在本机。
- 供应商观察单独统计，2026-12-04 留存 48 条。采集脚本 `scripts/live_eval_collect.py` 使用独立的本地配置与上限，网页演示不触发采集。

</details>

## 开发与验证

### GitHub Pages 交互演示

本机完成前端依赖安装后，在仓库根目录运行以下命令。静态产物位于 `frontend/showcase/dist/`，独立于桌面版构建。公开站点仅发布该目录的内容，由 `gh-pages` 分支根目录提供。

```bat
npm.cmd run build:showcase --prefix frontend
python -X utf8 scripts/run_browser_e2e.py showcase.spec.ts
python -m http.server 4177 --bind 127.0.0.1 --directory frontend/showcase/dist
```

### 本机应用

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

它依次运行后端测试、前端测试与构建、浏览器离线端到端（8 个维护中离线 spec）、数据/评测资产校验、原生窗口探测、三项静态校验（共九道 gate），任一失败即整体失败；等价拆分命令如下（`not live` 仅排除标记用例，断网/断 CLI 由 conftest 保证，不由标记筛选保证）：

```powershell
python -X utf8 -m pytest -q -m "not live"
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
python -X utf8 scripts/run_browser_e2e.py offline-full-path.spec.ts travel.spec.ts card-walk-ranking.spec.ts nearby-ui.spec.ts r107-destination.spec.ts r114-manual-identity.spec.ts eval-console.spec.ts tuniu-default.spec.ts
python -X utf8 scripts/evaluation/check_eval_assets.py
python -X utf8 scripts/check_desktop_probe.py
python -X utf8 scripts/check_docs.py
python -X utf8 scripts/check_architecture.py
python -X utf8 scripts/export_web_contract.py --check
```

前后端联调与浏览器验证使用临时运行目录和合成响应，不直接连接正在使用的个人服务。低规模任务竞争和本机耗时仅证明对应条件下的正确性与响应情况，不用于宣称真实供应商吞吐量。真实供应商探针/数据采集另行取得原始 HTTP 预算授权，不纳入默认测试命令。

验证分四类且互不替代，不得混淆覆盖范围：① **浏览器离线端到端**（Playwright 对构建产物，所有 `/api/*` 由浏览器侧伪造，只验证前端交互）；② **后端接口/集成测试**（真实 FastAPI 装配、进程内 TestClient、合成适配器与临时库，无真实上游 HTTP）；③ **原生窗口探测**（`scripts/app_window.py` 用 pywebview 起真实窗口并销毁，验证启动/退出与设置隔离）；④ **正式 EXE 启动/退出验收**——已可执行并可复现：`scripts/check_exe_launch.py` 启动打包产物 `dist/windows/寻栖.exe`（隔离 `XUNQI_RUNTIME_DIR`），轮询 `/api/health` 至就绪，再由 `寻栖.exe --quit` 触发优雅退出并确认端口释放；2026-12-04 本轮执行 **PASS**（health 1.84s、检出 pythonw 窗口、exe 正常退出、端口释放、无强杀）。本次修复 `tuniu-default.spec.ts` 的 3 项原有验证，新增翻页撤回候选后对比名额恢复的浏览器验证，已纳入离线门禁。小结：`frontend/e2e` 内 11 个旧 spec（branch-walk / candidate-compare / map-first / named-hotel / natural-query / price-web / r68 / r70 / r73 / recall / recall-continuation）针对已移除或改名的控件编写，属 spec 重写债务，未纳入门禁，也不以①②③④声称覆盖。开发者评测工作台另由 `frontend/e2e/eval-console.spec.ts` 3 项离线用例、`tests/backend/test_eval_reports_ev4.py` 8 项接口测试与 `frontend/src/test/DeveloperConsole.test.tsx` 3 项组件测试覆盖。

[项目规格](docs/spec.md) · [计划基线](docs/plan_baseline.md) · [运行计划](docs/plan_runtime.md) · [当前进度](docs/progress.md)

`$grill-me` 是项目级显式调用技能，基于 [Matt Pocock 的独立版](https://github.com/mattpocock/skills/blob/62f43a18177be6ec82da242e59ffbc490a4c22ea/skills/productivity/grill-me/SKILL.md)，随附 MIT 许可证。

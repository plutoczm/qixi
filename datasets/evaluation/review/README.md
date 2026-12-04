# 评测数据集人工审核（Human Review）工作流

本目录把机器生成的 **provisional** 评测数据变成可追溯的人工 **gold**。所有裁决都由
人工复核人给出，工具只做加载、校验、应用与汇总，绝不替人做决定。

## 三步流程

1. **生成审核队列**（只读数据集，不修改原文件）
   ```
   python -X utf8 scripts/evaluation/review_eval_sets.py build-queue \
       --kind requirement --split dev \
       --out datasets/evaluation/review/queue.dev.jsonl
   ```
   每行是一条待裁决项：`case_id / messages / expected_snapshot / checks / decision=pending`。

2. **复核人填写裁决**（复制模板后编辑；每条一个 JSON 对象）
   ```
   copy decisions.dev.template.jsonl decisions.dev.jsonl
   ```
   裁决字段：
   | 字段 | 取值 | 说明 |
   |---|---|---|
   | `case_id` | 队列中的 id | 必须存在，未知 id 整批失败 |
   | `decision` | `accept` / `modify` / `reject` | 见下 |
   | `reviewer` | 复核人标识（非空） | 记入 `reviewed_by` |
   | `reviewed_at` | ISO8601 时间 | 记入 `reviewed_at` |
   | `reason` | 文本 | 记入 `review_reason` |
   | `expected_patch` | 对象 | 仅 `modify` 必填，合并进 `expected` |

   语义：
   - `accept` → `review_status=human_reviewed`（进入 gold）
   - `modify` → 打补丁后 `review_status=human_reviewed`（进入 gold）
   - `reject` → `review_status=rejected`（保留但排除出 gold）
   - 未给裁决的行保持 `provisional`（不算 gold）

3. **应用裁决，产出审后数据集**（原数据集不被覆盖）
   ```
   python -X utf8 scripts/evaluation/review_eval_sets.py apply \
       --kind requirement \
       --dataset datasets/evaluation/requirement.dev.jsonl \
       --decisions decisions.dev.jsonl \
       --out datasets/evaluation/reviewed/requirement.dev.reviewed.jsonl
   ```
   逐条校验：`INVALID_DECISION / UNKNOWN_CASE_ID / MISSING_FIELD / DUPLICATE_DECISION`
   任一命中即整批失败，避免写出半审数据。`apply` 打印
   `{total,pending,accepted,modified,rejected,gold}`。

4. **查看状态**
   ```
   python -X utf8 scripts/evaluation/review_eval_sets.py status \
       --dataset datasets/evaluation/reviewed/requirement.dev.reviewed.jsonl
   ```

## 复核重点（含真实评测发现）

真实 LLM 评测（see `runtime/evaluation/ev5_report.md`）发现：合成需求的
`expected.rooms/adults` 常写入模板默认值（如 rooms=1、adults=2），而**原文并未陈述**
这些默认值，导致真实模型正确解析目的地/日期/预算/晚数后仍被判 rooms/adults 不一致
（8/8 命中该差异）。复核人应据此逐条判断：

- 房间数/成人数/儿童：原文是否明确？未明确的默认值是否应保留在 `expected`？
  若不应保留，用 `modify` 删除，或 `reject` 该条；
- 目的地：`name`（城市）/`place_type`/`landmark` 是否与原文一致；
- 日期：`checkin/checkout/nights` 是否与“入住 N 晚/明天/周末”等表述一致；
- 预算：金额单位与 `per_night/total` 基准是否正确。

## 边界

- 本目录决策模板与队列为**可公开合成数据**；审后真实派生数据集若含真实观察，放
  `runtime/evaluation/reviewed/`（Git 忽略）。
- 人工复核状态、真实标注复核必须真实发生，不得以工具默认 `accept` 冒充。

# 评测数据集（公开合成部分）

本目录只放**合法、合成、脱敏、可公开**的评测样本及标注。真实供应商观察回放、真实历史报告与本地证据**不得**放在这里，它们保存在 Git 忽略的 `runtime/evaluation/`。

## 三类数据严格分离

| kind | 含义 | 磁盘根（默认） | origin / data_mode |
| --- | --- | --- | --- |
| `requirement` | 需求理解参考标注（合成 / 模板 / 人工撰写，不是真实模型运行） | `datasets/evaluation/`（公开） | `origin ∈ {synthetic,template,human}` |
| `replay` | 历史供应商观察回放（真实数据） | `runtime/evaluation/`（Git 忽略） | `origin="historical"`，`data_mode ∈ {real,unknown}` |
| `workflow` | 合成工作流故障/可靠性场景 | `datasets/evaluation/`（公开） | `origin="synthetic"`，`data_mode="synthetic"` |

三类成绩与口径互不混称：规则解析、假模型、历史回放与真实推理分数不得混用。

## 文件格式

每行一个 JSON 对象的 JSONL。全部记录必须带 `schema_version = "xunqi.eval.datasets.v1"`。逐字段要求与校验逻辑见 `backend/stay_agent/devmode/eval_datasets.py`（`REQUIRED` / `validate_record`）。

- `requirement` 必填：`schema_version, dataset_version, case_id, scenario_family, primary_category, tags, origin, data_mode, split, messages, reference_date, timezone, expected, annotation_basis, review_status`
- `replay` 必填：`schema_version, dataset_version, case_id, origin, data_mode, source_refs, captured_at, source_status, quotes, scoring_eligibility, field_provenance, review_status`
- `workflow` 必填：`schema_version, dataset_version, case_id, scenario_family, origin, data_mode, fault_injection, expected_terminal, expected_tool_calls, invariants, review_status`

枚举：`review_status ∈ {human_reviewed, auto_assisted, provisional, unknown}`；`split ∈ {dev,test}`。同一 `scenario_family` 不得同时出现在 dev 与 test。

## 严格加载

```python
from stay_agent.devmode.eval_datasets import load_dataset, summarize
rows = load_dataset("requirement", "datasets/evaluation/requirement.dev.jsonl",
                    allowed_root="datasets/evaluation")
print(summarize("requirement", rows))
```

`load_dataset` 在读取前校验路径边界（不得越出 `allowed_root`），并拒绝：缺字段、重复 `case_id`、错误 origin/source、schema 版本不符、非法枚举、dev/test 泄漏、非法 JSON。

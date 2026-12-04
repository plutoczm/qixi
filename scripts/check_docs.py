"""Validate the local project documents and their serial stage states."""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
FILES = {"spec.md", "plan_baseline.md", "plan_runtime.md", "progress.md"}
STAGES = [f"S{i}" for i in range(1, 13)]
ROW = re.compile(r"^\| (S\d+) \|", re.M)
STEP_ROW = re.compile(r"^\| (S\d+\.\d+) \|")
BACKEND_AC = re.compile(r"^\| (BE\d{2}) \|", re.M)
BACKEND_NAV_ROW = re.compile(r"^\| (BE\d+) \|", re.M)
BACKEND_NAV_RANGE = re.compile(r"S12\.(\d+)\s*[–-]\s*S12\.(\d+)")
BACKEND_AC_LABELS = [f"BE{i:02}" for i in range(1, 11)]
BACKEND_PHASES = [(f"BE{i + 1}", 31 + 3 * i, 33 + 3 * i) for i in range(6)]
EVAL_PHASES = [(f"EV{i + 1}", 49 + 3 * i, 51 + 3 * i) for i in range(4)]
EVAL_AC_LABELS = [f"EV{i:02}" for i in range(1, 11)]
EVAL_AC_MAP = {
    "EV1": ("EV01", "EV02"),
    "EV2": ("EV03", "EV04", "EV05"),
    "EV3": ("EV06", "EV07", "EV08"),
    "EV4": ("EV09", "EV10"),
}
EVAL_AC = re.compile(r"^\| (EV\d{2}) \|", re.M)
EVAL_NAV_ROW = re.compile(r"^\| (EV[1-9]\d*) \|", re.M)


def check_plan(content: str, name: str, errors: list[str]) -> None:
    rows = [line.strip("|").split("|") for line in content.splitlines() if ROW.match(line)]
    if [row[0].strip() for row in rows] != STAGES:
        errors.append(f"{name}: expected S1–S12 in sequence")
        return
    for index, row in enumerate(rows):
        if len(row) != 5 or not all(cell.strip() for cell in row):
            errors.append(f"{name}: incomplete step for {STAGES[index]}")
            continue
        dependency_text = row[3].strip()
        dependencies = [] if dependency_text == "—" else re.split(r"[,，、\s]+", dependency_text)
        if len(dependencies) != len(set(dependencies)) or any(dep not in STAGES[:index] for dep in dependencies):
            errors.append(f"{name}: invalid dependency for {STAGES[index]}")


def check_runtime(content: str, criteria: set[str], errors: list[str]) -> list[str]:
    headings = re.compile(r"^## (S\d+) \S")
    current_stage = ""
    stages: list[str] = []
    steps: list[str] = []
    step_index = 0
    covered: set[str] = set()
    for line in content.splitlines():
        heading = headings.match(line)
        if heading:
            current_stage = heading[1]
            stages.append(current_stage)
            step_index = 0
        if not STEP_ROW.match(line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        step = cells[0]
        step_index += 1
        predecessor = steps[-1] if steps else "—"
        steps.append(step)
        if len(cells) != 5 or not all(cells):
            errors.append(f"plan_runtime.md: incomplete step {step}")
            continue
        if step != f"{current_stage}.{step_index}" or cells[1] != predecessor:
            errors.append(f"plan_runtime.md: unexpected step or predecessor for {step}")
        references = cells[4].split()
        if not set(references).issubset(criteria):
            errors.append(f"plan_runtime.md: unknown criterion for {step}")
        covered.update(references)
    if stages != STAGES or {step.split(".")[0] for step in steps} != set(STAGES):
        errors.append("plan_runtime.md: each stage S1–S12 must have steps in order")
    if not {criterion for criterion in criteria if criterion.startswith("REF")}.issubset(covered):
        errors.append("plan_runtime.md: current acceptance criteria must all be covered")
    return steps


def check_progress(content: str, steps: list[str], errors: list[str]) -> None:
    """Validate only the active EV phase, with a single accepted checkpoint."""
    fields: dict[str, str] = {}
    for field in (
        "current_stage", "current_step", "current_status",
        "current_backend_phase", "last_accepted_step",
    ):
        values = re.findall(rf"^{field}: (\S+)$", content, re.M)
        if len(values) != 1:
            errors.append(f"progress.md: expected one {field}")
            return
        fields[field] = values[0]

    headings = re.findall(r"^#{1,6} .+$", content, re.M)
    if headings != [
        "# 寻栖执行状态", "## 执行位置", "## 当前阶段记录", "## 本阶段逐步验收",
    ]:
        errors.append("progress.md: retain only position, current phase and current phase evidence")
    if re.search(r"^historical_through:", content, re.M) or ROW.search(content):
        errors.append("progress.md: historical checkpoints and stage tables must be cleared")
    if re.search(r"^\| (?:BE|EV)\d+ \|", content, re.M):
        errors.append("progress.md: phase status tables must not accumulate")

    checkpoints = ["null", *steps]
    accepted = fields["last_accepted_step"]
    if accepted not in checkpoints or "S12.30" not in checkpoints or "S12.48" not in checkpoints:
        errors.append("progress.md: step checkpoint is absent from the runtime plan")
        return
    accepted_count = checkpoints.index(accepted)
    if accepted_count < checkpoints.index("S12.48"):
        errors.append("progress.md: completed historical steps must not be reopened")
        return

    phase_steps = {
        name: [f"S12.{i}" for i in range(start, end + 1)]
        for name, start, end in EVAL_PHASES
    }
    specialty_steps = [
        f"S12.{i}" for _, start, end in BACKEND_PHASES + EVAL_PHASES
        for i in range(start, end + 1)
    ]
    if steps[checkpoints.index("S12.30"):] != specialty_steps:
        errors.append("plan_runtime.md: unexpected BE1–BE6 / EV1–EV4 serial step ranges")
        return

    expected = steps[accepted_count] if accepted_count < len(steps) else "null"
    stage = expected.split(".")[0]
    phase = next((key for key, group in phase_steps.items() if expected in group), "null")
    status = fields["current_status"]
    allowed = {"done"} if expected == "null" else {"ready", "doing", "blocked"}
    if (
        fields["current_step"] != expected
        or fields["current_stage"] != stage
        or fields["current_backend_phase"] != phase
        or status not in allowed
    ):
        errors.append("progress.md: current position and EV phase must follow last accepted step")

    records = []
    evidence_section = False
    for line in content.splitlines():
        if line == "## 本阶段逐步验收":
            evidence_section = True
        if not STEP_ROW.match(line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if not evidence_section or len(cells) != 2 or not cells[1]:
            errors.append("progress.md: accepted step needs current-phase verification evidence")
        records.append(cells[0])
    expected_records = (
        steps[steps.index(phase_steps[phase][0]):accepted_count]
        if phase != "null" else []
    )
    if records != expected_records:
        errors.append("progress.md: only consecutive accepted steps within the current EV phase are allowed")

    if phase == "null":
        current = content.partition("## 当前阶段记录")[2].partition("## 本阶段逐步验收")[0]
        if current.strip() not in ("", "- 无。"):
            errors.append("progress.md: final completion must clear current phase notes")

def check_backend(spec: str, runtime: str, steps: list[str], errors: list[str]) -> None:
    """Validate BE01–BE10 acceptance rows and the BE1–BE6 navigation map.

    The serial S1–S12 checks stay authoritative; this only adds the backend
    acceptance index (spec.md) and requires the runtime navigation table to
    resolve to the same S12.31–S12.48 ranges that govern ``current_backend_phase``.
    """
    ac_rows = [line.strip("|").split("|") for line in spec.splitlines() if BACKEND_AC.match(line)]
    ac_labels = [row[0].strip() for row in ac_rows]
    if ac_labels != BACKEND_AC_LABELS:
        errors.append("spec.md: expected BE01–BE10 backend acceptance rows in sequence")
    else:
        for row in ac_rows:
            if len(row) != 2 or not all(cell.strip() for cell in row):
                errors.append(f"spec.md: incomplete backend acceptance row for {row[0].strip()}")

    nav = [line.strip("|").split("|") for line in runtime.splitlines() if BACKEND_NAV_ROW.match(line)]
    nav_labels = [row[0].strip() for row in nav]
    expected_labels = [name for name, _, _ in BACKEND_PHASES]
    if nav_labels != expected_labels:
        errors.append("plan_runtime.md: backend navigation must map BE1–BE6 in sequence")
        return
    step_set = set(steps)
    for row, (name, start, end) in zip(nav, BACKEND_PHASES):
        cells = [cell.strip() for cell in row]
        if len(cells) != 4 or not all(cells):
            errors.append(f"plan_runtime.md: incomplete backend navigation row for {name}")
            continue
        match = BACKEND_NAV_RANGE.search(cells[2])
        if not match or int(match[1]) != start or int(match[2]) != end:
            errors.append(f"plan_runtime.md: backend {name} must cover S12.{start}–S12.{end}")
            continue
        wanted = {f"S12.{start}", f"S12.{start + 1}", f"S12.{start + 2}"}
        if not wanted.issubset(step_set):
            errors.append(f"plan_runtime.md: backend {name} steps are missing from the plan")
        criteria = set(cells[3].split())
        if not criteria or not criteria.issubset(set(BACKEND_AC_LABELS)):
            errors.append(f"plan_runtime.md: backend {name} must reference BE01–BE10 acceptance items")


def check_evaluation(spec: str, baseline: str, runtime: str, errors: list[str]) -> None:
    """Check the EV contract, frozen and runtime maps and each step's EV criteria."""
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in spec.splitlines() if EVAL_AC.match(line)
    ]
    if [row[0] for row in rows] != EVAL_AC_LABELS:
        errors.append("spec.md: expected EV01–EV10 acceptance rows in sequence")
    elif any(len(row) != 2 or not all(row) for row in rows):
        errors.append("spec.md: incomplete EV acceptance row")
    expected_phases = [name for name, _, _ in EVAL_PHASES]
    for label, content, width, ac_col in (
        ("plan_runtime.md", runtime, 4, 3),
        ("plan_baseline.md", baseline, 6, 4),
    ):
        nav = [
            [cell.strip() for cell in line.strip("|").split("|")]
            for line in content.splitlines() if EVAL_NAV_ROW.match(line)
        ]
        if [row[0] for row in nav] != expected_phases:
            errors.append(f"{label}: expected EV1–EV4 navigation in sequence")
            continue
        for index, (row, (name, start, end)) in enumerate(zip(nav, EVAL_PHASES)):
            if len(row) != width or not all(row):
                errors.append(f"{label}: incomplete {name} navigation row")
                continue
            if not BACKEND_NAV_RANGE.fullmatch(row[2]) or row[2] not in (
                f"S12.{start}–S12.{end}", f"S12.{start}-S12.{end}",
            ):
                errors.append(f"{label}: wrong step range for {name}")
            if tuple(row[ac_col].split()) != EVAL_AC_MAP[name]:
                errors.append(f"{label}: wrong acceptance mapping for {name}")
            if label == "plan_baseline.md":
                predecessor = "S12.48" if index == 0 else expected_phases[index - 1]
                if row[3] != predecessor:
                    errors.append(f"{label}: wrong prerequisite for {name}")
    headings = re.findall(r"^### (EV\d+) ", runtime, re.M)
    if headings != expected_phases:
        errors.append("plan_runtime.md: expected EV1–EV4 phase headings")
    current_phase = None
    phase_seen: dict[str, list[str]] = {name: [] for name in expected_phases}
    phase_criteria: dict[str, set[str]] = {name: set() for name in expected_phases}
    for line in runtime.splitlines():
        heading = re.match(r"^### (EV\d+) ", line)
        if heading:
            current_phase = heading[1]
        elif line.startswith("### ") or line.startswith("## "):
            current_phase = None
        if current_phase not in phase_seen or not STEP_ROW.match(line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 5:
            continue
        phase_seen[current_phase].append(cells[0])
        refs = {ref for ref in cells[4].split() if ref.startswith("EV")}
        if not refs or not refs.issubset(EVAL_AC_MAP[current_phase]):
            errors.append(f"plan_runtime.md: invalid EV criterion for {cells[0]}")
        phase_criteria[current_phase].update(refs)
    for name, start, end in EVAL_PHASES:
        wanted = [f"S12.{i}" for i in range(start, end + 1)]
        if phase_seen[name] != wanted or phase_criteria[name] != set(EVAL_AC_MAP[name]):
            errors.append(f"plan_runtime.md: incomplete steps or EV criteria coverage for {name}")


def check() -> tuple[list[str], dict[str, int]]:
    errors: list[str] = []
    counts = {"documents": 0, "links": 0, "phases": 0, "steps": 0, "acceptance_cases": 0}
    if not DOCS.is_dir() or {path.name for path in DOCS.iterdir()} != FILES:
        errors.append(f"docs must contain exactly: {', '.join(sorted(FILES))}")
    docs = {}
    for path in [ROOT / "AGENTS.md", ROOT / "README.md", *(DOCS / name for name in sorted(FILES))]:
        if not path.is_file():
            errors.append(f"Missing document: {path.relative_to(ROOT)}")
            continue
        content = path.read_text(encoding="utf-8")
        docs[path.name] = content
        for number, line in enumerate(content.splitlines(), 1):
            if line != line.rstrip():
                errors.append(f"Trailing whitespace: {path.relative_to(ROOT)}:{number}")
        for target in re.findall(r"\[[^\]\n]+\]\(([^)\n]+)\)", re.sub(r"\x60{3}.*?\x60{3}", "", content, flags=re.S)):
            parsed = urlsplit(target.strip("<>"))
            if parsed.scheme or parsed.netloc:
                continue
            linked = (path.parent / unquote(parsed.path)).resolve()
            if not linked.is_relative_to(ROOT) or not linked.exists():
                errors.append(f"Invalid local link: {path.relative_to(ROOT)} -> {target}")
            counts["links"] += 1

    counts["documents"] = len(FILES.intersection(docs))
    check_plan(docs.get("plan_baseline.md", ""), "plan_baseline.md", errors)
    spec = docs.get("spec.md", "")
    cases = re.findall(r"^\| (AC\d{2}) \|", spec, re.M)
    refs = re.findall(r"^\| (REF\d{2}) \|", spec, re.M)
    if cases != [f"AC{i:02}" for i in range(1, 35)] or refs != [f"REF{i:02}" for i in range(1, 7)]:
        errors.append("spec.md: expected AC01–AC34 and REF01–REF06 in sequence")
    counts["acceptance_cases"] = len(cases) + len(refs)
    runtime = docs.get("plan_runtime.md", "")
    steps = check_runtime(runtime, set(cases + refs + BACKEND_AC_LABELS + EVAL_AC_LABELS), errors)
    counts["phases"] = len(re.findall(r"^## S\d+ ", runtime, re.M))
    counts["steps"] = len(steps)
    check_progress(docs.get("progress.md", ""), steps, errors)
    check_backend(spec, runtime, steps, errors)
    check_evaluation(spec, docs.get("plan_baseline.md", ""), runtime, errors)
    counts["backend_phases"] = len(BACKEND_PHASES)
    counts["backend_acceptance_cases"] = len(BACKEND_AC_LABELS)
    counts["evaluation_phases"] = len(EVAL_PHASES)
    counts["evaluation_acceptance_cases"] = len(EVAL_AC.findall(spec))
    return errors, counts


def main() -> int:
    errors, counts = check()
    print(json.dumps({"status": "FAIL" if errors else "PASS", "counts": counts, "errors": errors},
                     ensure_ascii=False, indent=2))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())

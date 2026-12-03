"""Declarative workflow graph for developer mode (S12.27).

The real execution path is untouched. This module only *describes* the approved
search pipeline as an explicit node/edge graph and, when ``langgraph`` is
installed, builds a same-shaped LangGraph ``StateGraph`` to prove the
representation compiles and to render a mermaid diagram. Nodes are pass-through
stubs: importing or building the graph never runs suppliers, models or the
database.
"""
from __future__ import annotations

from functools import lru_cache

WORKFLOW_VERSION = "xunqi.workflow.v1"
ENTRY = "interpret"
TERMINAL = "guard"

NODES = (
    {"id": "interpret", "label": "条件抽取", "kind": "llm",
     "description": "把自然语言转换为结构化住宿条件提议，evidence 必须落在输入文本内。"},
    {"id": "route", "label": "地点类型路由", "kind": "router",
     "description": "按地点类型（城市/景区/商圈/门店）决定召回来源。"},
    {"id": "parallel_recall", "label": "多源并行召回", "kind": "parallel",
     "description": "道旅/途牛/飞猪三源并行召回，单源失败降级为 partial。"},
    {"id": "quotes", "label": "多源报价预算", "kind": "parallel",
     "description": "按预算约束量化报价，单预算上限 5 条。"},
    {"id": "travel", "label": "路线评估", "kind": "tool",
     "description": "高德/滴滴路线距离与耗时评估。"},
    {"id": "decide", "label": "确定性决策", "kind": "pure",
     "description": "以“分”为单位确定性比价，不跨响应拼接、不读已存价格。"},
    {"id": "guard", "label": "回环安全护栏", "kind": "guard",
     "description": "回环校验、敏感输入拦截、超时与 fencing。"},
)

EDGES = (
    {"source": "interpret", "target": "route", "label": "valid", "kind": "normal"},
    {"source": "interpret", "target": "interpret", "label": "repair", "kind": "repair"},
    {"source": "route", "target": "parallel_recall", "label": "", "kind": "normal"},
    {"source": "parallel_recall", "target": "quotes", "label": "complete|partial", "kind": "normal"},
    {"source": "quotes", "target": "travel", "label": "", "kind": "normal"},
    {"source": "travel", "target": "decide", "label": "", "kind": "normal"},
    {"source": "decide", "target": "guard", "label": "", "kind": "normal"},
)

_NODE_IDS = frozenset(node["id"] for node in NODES)


def graph_spec() -> dict:
    """Return the declarative node/edge specification (provider neutral)."""
    return {
        "version": WORKFLOW_VERSION,
        "entry": ENTRY,
        "terminal": TERMINAL,
        "nodes": [dict(node) for node in NODES],
        "edges": [dict(edge) for edge in EDGES],
    }


def validate_spec(spec: dict | None = None) -> list[str]:
    """Return a list of structural problems; empty list means a valid graph."""
    spec = graph_spec() if spec is None else spec
    problems: list[str] = []
    ids = [node["id"] for node in spec["nodes"]]
    if len(ids) != len(set(ids)):
        problems.append("duplicate_node_id")
    known = set(ids)
    if spec["entry"] not in known:
        problems.append("entry_not_found")
    if spec["terminal"] not in known:
        problems.append("terminal_not_found")
    for edge in spec["edges"]:
        if edge["source"] not in known or edge["target"] not in known:
            problems.append(f"dangling_edge:{edge['source']}->{edge['target']}")
    reachable = {spec["entry"]}
    changed = True
    while changed:
        changed = False
        for edge in spec["edges"]:
            if edge["source"] in reachable and edge["target"] not in reachable:
                reachable.add(edge["target"])
                changed = True
    for node_id in ids:
        if node_id not in reachable:
            problems.append(f"unreachable_node:{node_id}")
    return problems


def _build_langgraph():
    """Compile a LangGraph StateGraph mirroring NODES/EDGES (pass-through stubs)."""
    from langgraph.graph import END, START, StateGraph

    class _State(dict):
        pass

    def _passthrough(state):
        return state

    builder = StateGraph(_State)
    for node in NODES:
        builder.add_node(node["id"], _passthrough)
    builder.add_edge(START, ENTRY)
    builder.add_conditional_edges(
        "interpret", lambda _state: "route",
        {"route": "route", "repair": "interpret"},
    )
    builder.add_edge("route", "parallel_recall")
    builder.add_edge("parallel_recall", "quotes")
    builder.add_edge("quotes", "travel")
    builder.add_edge("travel", "decide")
    builder.add_edge("decide", "guard")
    builder.add_edge("guard", END)
    return builder.compile()


@lru_cache(maxsize=1)
def engine_info() -> dict:
    """Describe the concrete graph engine; degrades cleanly without langgraph."""
    try:
        from importlib.metadata import version

        graph = _build_langgraph()
        drawable = graph.get_graph()
        return {
            "name": "langgraph",
            "version": version("langgraph"),
            "compiled": True,
            "node_count": len(drawable.nodes),
            "edge_count": len(drawable.edges),
            "mermaid": drawable.draw_mermaid(),
        }
    except Exception as error:  # noqa: BLE001 - representation still served
        return {"name": "unavailable", "compiled": False,
                "error": type(error).__name__}


def workflow_payload() -> dict:
    spec = graph_spec()
    spec["problems"] = validate_spec(spec)
    spec["engine"] = engine_info()
    # The graph is a declarative description; the pass-through nodes are not the
    # production execution engine. Label it so the UI never implies otherwise.
    spec["nature"] = "declarative graph description; pass-through nodes are not the production execution engine"
    spec["engine_role"] = "representation only (mermaid/LangGraph shape), no business orchestration"
    return spec

# -*- coding: utf-8 -*-
"""Agent 5：人才数据决策（自然语言问数 → 析数 → 出图 → 解读 → 预警 → 建议）。

节点流水线（对应需求 §六（五））
--------------------------------
``understand`` 语义解析 → ``query`` 数据查询（ORM）→ ``chart`` 智能出图 →
``insight`` 数据解读 → ``risk`` 风险预警（分支）→ ``advise`` 决策建议

全部由 :mod:`app.ai.nl2sql` 提供底座，本 Agent 负责把「问数」升级为
「可汇报的分析结论」：异常检测 + 结构失衡识别 + 行动建议。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.ai.agents.graph import StateGraph, new_state, note
from app.ai.agents.runner import AgentSpec


def _detect_anomalies(data: List[Dict[str, Any]], value_key: str) -> List[str]:
    """基于相邻值变化率与离散度识别异常（本地规则，无需外部模型）。"""
    if len(data) < 3:
        return []
    values = [float(d.get(value_key) or 0) for d in data]
    anomalies: List[str] = []
    for i in range(1, len(values) - 1):
        prev, cur, nxt = values[i - 1], values[i], values[i + 1]
        if prev > 0 and abs(cur - prev) / prev > 0.5 and abs(nxt - cur) / max(cur, 1e-6) > 0.3:
            label = data[i].get("name") or data[i].get("period") or f"第 {i + 1} 项"
            anomalies.append(f"{label} 出现突变（{prev:.1f} → {cur:.1f}），建议排查原因")
    return anomalies[:3]


def _structural_issues(data: List[Dict[str, Any]], value_key: str) -> List[str]:
    """结构失衡：头部占比过高或尾部接近零。"""
    if len(data) < 3:
        return []
    values = [float(d.get(value_key) or 0) for d in data]
    total = sum(values)
    if total <= 0:
        return []
    issues: List[str] = []
    top_share = max(values) / total
    if top_share > 0.45:
        idx = values.index(max(values))
        issues.append(f"{data[idx].get('name') or '头部项'} 占比 {top_share:.0%}，结构集中度过高")
    zero_cnt = sum(1 for v in values if v == 0)
    if zero_cnt >= max(2, len(values) // 4):
        issues.append(f"有 {zero_cnt} 个分组为零，存在覆盖盲区")
    return issues


def build_graph():
    g = StateGraph("decision", max_iterations=10)

    async def node_understand(state: Dict[str, Any], _ctx: Any) -> None:
        from app.ai.nl2sql import parse_intent

        q = state["payload"].get("question") or ""
        intent = parse_intent(q)
        state["intent"] = intent
        note(state, "understand", f"识别意图：指标「{intent.get('metric')}」"
                                  f"维度「{'、'.join(intent.get('dimensions') or []) or '无'}」")

    async def node_query(state: Dict[str, Any], ctx: Any) -> None:
        from app.ai.nl2sql import query

        session = getattr(ctx, "session", None)
        if session is None:
            raise RuntimeError("缺少数据库会话")
        result = await query(session, state["payload"].get("question") or "", state.get("user_obj"))
        state["query_result"] = result
        note(state, "query", f"查询返回 {len(result.get('data') or [])} 行，耗时 {result.get('latency_ms', 0)}ms")

    async def node_chart(state: Dict[str, Any], _ctx: Any) -> None:
        chart = (state.get("query_result") or {}).get("chart") or {}
        state["chart"] = chart
        note(state, "chart", f"已选择「{chart.get('type', 'bar')}」图表：{chart.get('title', '')}")

    async def node_insight(state: Dict[str, Any], _ctx: Any) -> None:
        result = state.get("query_result") or {}
        data = result.get("data") or []
        value_key = "value"
        for col in result.get("columns") or []:
            if col.get("type") == "number":
                value_key = col.get("key")
                break
        anomalies = _detect_anomalies(data, value_key)
        structural = _structural_issues(data, value_key)
        state["anomalies"] = anomalies
        state["structural"] = structural
        note(state, "insight", f"数据解读完成：异常 {len(anomalies)} 项、结构问题 {len(structural)} 项")

    async def node_risk(state: Dict[str, Any], _ctx: Any) -> None:
        risks: List[Dict[str, str]] = []
        for a in state.get("anomalies") or []:
            risks.append({"level": "high", "title": "数据异常波动", "detail": a})
        for s in state.get("structural") or []:
            risks.append({"level": "medium", "title": "结构失衡", "detail": s})
        state["risks"] = risks
        note(state, "risk", f"识别风险 {len(risks)} 项")

    async def node_advise(state: Dict[str, Any], _ctx: Any) -> None:
        result = state.get("query_result") or {}
        advice = list(result.get("suggestions") or [])
        if state.get("anomalies"):
            advice.append("建议对异常波动作专项复盘，明确是业务变化还是数据统计口径问题。")
        if state.get("structural"):
            advice.append("建议针对集中度过高的分组制定均衡化的人才配置与培养策略。")
        state["output"] = {
            "question": state["payload"].get("question"),
            "data": result.get("data") or [],
            "columns": result.get("columns") or [],
            "chart": state.get("chart") or {},
            "insight": result.get("insight") or "",
            "anomalies": state.get("anomalies") or [],
            "structural_issues": state.get("structural") or [],
            "risks": state.get("risks") or [],
            "suggestions": advice,
            "sql_preview": result.get("sql_preview") or "",
            "latency_ms": result.get("latency_ms") or 0,
            "permission_scope": result.get("permission_scope") or "all",
        }
        note(state, "advise", f"已生成 {len(advice)} 条决策建议")

    g.add_node("understand", node_understand, "llm", description="自然语言语义解析")
    g.add_node("query", node_query, "tool", description="数据查询（ORM）")
    g.add_node("chart", node_chart, "tool", description="智能可视化出图")
    g.add_node("insight", node_insight, "llm", description="数据解读与异常检测")
    g.add_node("risk", node_risk, "branch", description="风险预警")
    g.add_node("advise", node_advise, "llm", description="决策建议输出")
    g.add_edge("understand", "query")
    g.add_edge("query", "chart")
    g.add_edge("chart", "insight")
    g.add_edge("insight", "risk")
    g.add_edge("risk", "advise")
    g.set_entry("understand")
    g.set_finish()
    return g


SPEC = AgentSpec(
    key="decision",
    name="人才数据决策 Agent",
    description="自然语言问数、自动析数出图、数据解读、风险预警与决策建议输出。",
    nodes=[
        {"key": "understand", "name": "语义解析", "type": "llm"},
        {"key": "query", "name": "数据查询", "type": "tool"},
        {"key": "chart", "name": "智能出图", "type": "tool"},
        {"key": "insight", "name": "数据解读", "type": "llm"},
        {"key": "risk", "name": "风险预警", "type": "branch"},
        {"key": "advise", "name": "决策建议", "type": "llm"},
    ],
    build=build_graph,
    default_payload={"question": ""},
)


async def run(payload: Dict[str, Any], user: Any = None, session: Any = None) -> Dict[str, Any]:
    state = new_state(payload=payload, user_id=getattr(user, "id", None),
                      operator=getattr(user, "real_name", "") or "",
                      user_obj=user)
    await build_graph().compile().ainvoke(state)
    state["output"] = state.get("output") or {}
    return state


__all__ = ["SPEC", "run", "build_graph"]

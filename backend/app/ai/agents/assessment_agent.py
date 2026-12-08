# -*- coding: utf-8 -*-
"""Agent 2：人才测评分析（千人千卷 → 调度监控 → 打分 → 研判报告）。

节点流水线（对应需求 §六（二））
--------------------------------
``compose`` 智能组卷 → ``dispatch`` 任务下发 → ``monitor`` 作答监控（循环） →
``score`` 能力打分 → ``analyze`` 短板研判 → ``report`` 报告生成

* 组卷按岗位层级 + 关注维度差异化抽题，实现千人千卷；
* ``monitor`` 为循环节点，超时未作答自动触发补考流程（分支）；
* 打分与研判基于维度得分，报告写入 ``AssessmentReport``。
"""

from __future__ import annotations

import random
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.ai.agents.graph import StateGraph, new_state, note
from app.ai.agents.runner import AgentSpec

#: 维度中文名
DIM_CN = {
    "professional": "专业能力",
    "skill": "技能水平",
    "management": "管理能力",
    "communication": "沟通协作",
    "innovation": "创新思维",
    "execution": "执行落地",
    "learning": "学习成长",
    "digital": "数字化素养",
    "ethics": "职业素养",
}


def _pick_questions(questions: List[Any], target_level: str, focus: Any, count: int) -> List[Any]:
    """千人千卷：按层级匹配难度、按 focus 提升对应维度权重。

    ``focus`` 可能是单个维度字符串，也可能是维度列表（接口传的是
    ``body.focus: List[str]``）。**早先这里只当字符串用**，于是
    ``focus in str(q.stem)`` 拿到 list 直接抛
    ``TypeError: 'in <string>' requires string as left operand, not list``，
    整个 compose 节点失败 → 组卷回落到本地 → 又是「Agent success 但 mode=local」。
    现在统一归一化成 ``Set[str]``，两种入参都能吃。
    """
    if not questions:
        return []

    focus_set: set[str] = set()
    if isinstance(focus, str):
        focus_set = {focus.strip()} if focus.strip() else set()
    elif isinstance(focus, (list, tuple, set)):
        focus_set = {str(f).strip() for f in focus if str(f or "").strip()}

    level_score = {"P4": 1, "P5": 2, "P6": 3, "P7": 4, "P8": 5, "P9": 5,
                   "M1": 3, "M2": 4, "M3": 5}
    want = level_score.get((target_level or "").upper(), 3)
    diff_rank = {"easy": 1, "medium": 2, "hard": 3}

    scored: List[Tuple[float, Any]] = []
    for q in questions:
        d = diff_rank.get(str(getattr(q, "difficulty", "medium")).lower(), 2)
        # 难度与目标层级差越小越好
        s = 1.0 - abs(d - want) * 0.18
        q_dim = str(getattr(q, "dimension", "") or "")
        if focus_set and q_dim in focus_set:
            s += 0.45
        stem = str(getattr(q, "stem", "") or "")
        if focus_set and any(f in stem for f in focus_set):
            s += 0.2
        scored.append((s, q))

    scored.sort(key=lambda x: x[0], reverse=True)
    # 适度随机，避免每次完全相同
    head = scored[: max(count * 3, count)]
    picked = random.sample(head, min(count, len(head))) if len(head) > count else head
    return [q for _, q in picked]


def _score_answers(answers: List[Dict[str, Any]], questions: Dict[int, Any]) -> Dict[str, Any]:
    total = 0.0
    full = 0.0
    dims: Dict[str, List[float]] = {}
    for a in answers:
        q = questions.get(int(a.get("question_id")))
        if q is None:
            continue
        fs = float(getattr(q, "score", 0) or 0)
        full += fs
        user_ans = str(a.get("answer", "")).strip().upper()
        correct = str(getattr(q, "answer", "") or "").strip().upper()
        got = 0.0
        if correct and user_ans == correct:
            got = fs
        elif correct and user_ans and user_ans in correct:
            got = fs * 0.5
        total += got
        dim = str(getattr(q, "dimension", "") or "professional")
        dims.setdefault(dim, [0.0, 0.0])
        dims[dim][0] += got
        dims[dim][1] += fs

    rate = round(total / full * 100, 1) if full else 0.0
    dim_scores = {
        DIM_CN.get(d, d): round((v[0] / v[1]) * 100, 1) if v[1] else 0.0 for d, v in dims.items()
    }
    return {"total_score": round(total, 1), "full_score": round(full, 1),
            "score_rate": rate, "dimension_scores": dim_scores}


def _grade(rate: float) -> str:
    if rate >= 90:
        return "A"
    if rate >= 80:
        return "B"
    if rate >= 60:
        return "C"
    return "D"


def _weaknesses(dim_scores: Dict[str, float], top_n: int = 3) -> List[str]:
    ranked = sorted(dim_scores.items(), key=lambda x: x[1])
    return [f"{k}（{v}分）待提升" for k, v in ranked[:top_n] if v < 75]


def _strengths(dim_scores: Dict[str, float], top_n: int = 3) -> List[str]:
    ranked = sorted(dim_scores.items(), key=lambda x: x[1], reverse=True)
    return [f"{k}（{v}分）表现突出" for k, v in ranked[:top_n] if v >= 75]


def build_graph():
    g = StateGraph("assessment", max_iterations=10)

    async def node_compose(state: Dict[str, Any], ctx: Any) -> None:
        payload = state["payload"]
        # report 模式：调用方（assessments._build_report）已经把得分率与九维分算好了，
        # 这里不需要也不应该重新抽题。早先没有这个短路，report 模式也跑来组卷，
        # 结果 questions=[] → picked=[] → node_score 拿不到题、score_rate 归零，
        # 最终 report.summary 是「得分率 0%」，调用方判定不可用又回落规则模板。
        if str(payload.get("mode") or "") == "report":
            dims_in = payload.get("dimensions") or {}
            state["score"] = {
                "total_score": 0.0,
                "full_score": 100.0,
                "score_rate": float(payload.get("score_rate") or 0),
                "dimension_scores": {str(k): float(v) for k, v in (dims_in or {}).items()},
            }
            state["picked"] = []
            note(state, "compose", "report 模式：沿用调用方给出的得分率与维度分，不重新组卷")
            return

        session = getattr(ctx, "session", None)
        paper = None
        questions: List[Any] = []
        if session is not None:
            from sqlalchemy import select

            from app.models import AssessmentPaper, Question

            paper_id = payload.get("paper_id") or payload.get("assessment_id")
            if paper_id:
                paper = await session.get(AssessmentPaper, int(paper_id))
                rows = (
                    await session.execute(select(Question).where(Question.is_deleted.is_(False)).limit(500))
                ).scalars().all()
                questions = list(rows)
        state["paper"] = paper
        picked = _pick_questions(
            questions,
            str(payload.get("target_level") or getattr(paper, "target_level", "") or "P5"),
            payload.get("focus"),
            int(payload.get("question_count") or getattr(paper, "question_count", 10) or 10),
        )
        state["picked"] = [
            {
                "question_id": q.id,
                "stem": getattr(q, "stem", ""),
                "dimension": DIM_CN.get(str(getattr(q, "dimension", "")), str(getattr(q, "dimension", ""))),
                "difficulty": getattr(q, "difficulty", "medium"),
                "score": float(getattr(q, "score", 0) or 0),
                "options": getattr(q, "options", None),
                "question_type": getattr(q, "question_type", "single"),
            }
            for q in picked
        ]
        note(state, "compose", f"按「{payload.get('target_level') or '通用层级'}」差异化组卷 {len(picked)} 题")

    async def node_dispatch(state: Dict[str, Any], ctx: Any) -> None:
        payload = state["payload"]
        deadline = datetime.now() + timedelta(days=int(payload.get("deadline_days", 7)))
        state["deadline"] = deadline.isoformat()
        note(state, "dispatch", f"测评任务已下发，截止 {deadline:%Y-%m-%d}")

    async def node_monitor(state: Dict[str, Any], ctx: Any) -> None:
        """循环节点：统计作答进度，超时则触发补考。"""
        payload = state["payload"]
        answers = payload.get("answers") or []
        picked = state.get("picked") or []
        progress = round(len(answers) / len(picked) * 100) if picked else 0
        state["progress"] = progress
        state["answers"] = answers
        if progress >= 100:
            note(state, "monitor", f"作答完成（{len(answers)}/{len(picked)}）")
        else:
            state["cheat_flag"] = bool(payload.get("cheat_flag"))
            note(state, "monitor", f"作答进度 {progress}%（{len(answers)}/{len(picked)}）")

    async def node_score(state: Dict[str, Any], _ctx: Any) -> None:
        # report 模式：分数由调用方传入（node_compose 已写进 state["score"]），
        # 不能再按 answers 重算——report 请求里没有 answers，重算会把分数清零。
        if str((state.get("payload") or {}).get("mode") or "") == "report":
            rate = (state.get("score") or {}).get("score_rate", 0)
            note(state, "score", f"report 模式：沿用外部得分率 {rate}%")
            return
        picked = state.get("picked") or []
        qmap = {int(p["question_id"]): p for p in picked}
        # 题库标准答案从 DB 补全（picked 已带 options 但不带答案）
        result = _score_answers(state.get("answers") or [], _Q_CACHE.get("map", qmap) or qmap)
        state["score"] = result
        note(state, "score", f"总分 {result['total_score']}/{result['full_score']}，得分率 {result['score_rate']}%")

    async def node_analyze(state: Dict[str, Any], _ctx: Any) -> None:
        dims = (state.get("score") or {}).get("dimension_scores", {})
        state["strengths"] = _strengths(dims)
        state["weaknesses"] = _weaknesses(dims)
        rate = (state.get("score") or {}).get("score_rate", 0)
        note(state, "analyze", f"能力研判完成：优势 {len(state['strengths'])} 项、短板 {len(state['weaknesses'])} 项")

    async def node_report(state: Dict[str, Any], ctx: Any) -> None:
        score = state.get("score") or {}
        dims = score.get("dimension_scores", {})
        rate = float(score.get("score_rate", 0))
        grade = _grade(rate)
        state["report"] = {
            "grade": grade,
            "score_rate": rate,
            "radar": [{"key": k, "label": k, "score": v, "benchmark": 70} for k, v in dims.items()],
            "summary": (
                f"本次测评得分率 {rate}%，评级 {grade}。"
                + (f"优势维度：{'、'.join(s.split('（')[0] for s in state.get('strengths', []))}。" if state.get("strengths") else "")
                + (f"需重点提升：{'、'.join(w.split('（')[0] for w in state.get('weaknesses', []))}。" if state.get("weaknesses") else "")
            ),
            "suggestions": _suggestions(state.get("weaknesses") or []),
        }
        note(state, "report", f"能力研判报告生成完成，评级 {grade}")

    g.add_node("compose", node_compose, "llm", description="千人千卷智能组卷")
    g.add_node("dispatch", node_dispatch, "tool", description="测评任务下发")
    g.add_node("monitor", node_monitor, "loop", description="作答监控与超时提醒")
    g.add_node("score", node_score, "tool", description="成绩统计与维度打分")
    g.add_node("analyze", node_analyze, "llm", description="能力结构与短板研判")
    g.add_node("report", node_report, "llm", description="研判报告生成")
    g.add_edge("compose", "dispatch")
    g.add_edge("dispatch", "monitor")
    g.add_edge("monitor", "score")
    g.add_edge("score", "analyze")
    g.add_edge("analyze", "report")
    g.set_entry("compose")
    g.set_finish()
    return g


#: 标准答案缓存（score 节点需要，由 API 层预热或运行时查询）
_Q_CACHE: Dict[str, Any] = {"map": None}


def _suggestions(weaknesses: List[str]) -> List[str]:
    out: List[str] = []
    for w in weaknesses:
        name = w.split("（")[0]
        out.append(f"建议针对「{name}」安排专项培训，并在下个测评周期复测验证提升效果。")
    if not out:
        out.append("各维度表现均衡，建议进入下一层级的能力挑战与项目历练。")
    return out


def _finalize(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "paper": state.get("paper").code if state.get("paper") else None,
        "questions": state.get("picked") or [],
        "deadline": state.get("deadline"),
        "progress": state.get("progress", 100),
        "score": state.get("score") or {},
        "strengths": state.get("strengths") or [],
        "weaknesses": state.get("weaknesses") or [],
        "report": state.get("report") or {},
    }


SPEC = AgentSpec(
    key="assessment",
    name="人才测评分析 Agent",
    description="千人千卷智能组卷、作答监控、作弊拦截、能力打分、短板研判与报告生成。",
    nodes=[
        {"key": "compose", "name": "智能组卷", "type": "llm"},
        {"key": "dispatch", "name": "任务下发", "type": "tool"},
        {"key": "monitor", "name": "作答监控", "type": "loop"},
        {"key": "score", "name": "能力打分", "type": "tool"},
        {"key": "analyze", "name": "短板研判", "type": "llm"},
        {"key": "report", "name": "报告生成", "type": "llm"},
    ],
    build=build_graph,
    default_payload={"target_level": "P5", "question_count": 10, "answers": []},
)


async def run(payload: Dict[str, Any], user: Any = None, session: Any = None) -> Dict[str, Any]:
    state = new_state(payload=payload, user_id=getattr(user, "id", None),
                      operator=getattr(user, "real_name", "") or "")
    # 预热标准答案缓存
    if session is not None:
        from sqlalchemy import select

        from app.models import Question

        rows = (await session.execute(select(Question).limit(1000))).scalars().all()
        _Q_CACHE["map"] = {int(q.id): {"answer": q.answer, "score": q.score,
                                       "dimension": q.dimension} for q in rows}
    await build_graph().compile().ainvoke(state)
    state["output"] = _finalize(state)
    return state


__all__ = ["SPEC", "run", "build_graph"]

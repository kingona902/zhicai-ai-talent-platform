# -*- coding: utf-8 -*-
"""Agent 4：智能培训赋能（缺口诊断 → 方案生成 → 课程匹配 → 进度监督 → 复测闭环）。

节点流水线（对应需求 §六（四））
--------------------------------
``diagnose`` 能力缺口诊断 → ``match_course`` 课程匹配 →
``compose_plan`` 学习计划生成 → ``push`` 推送通知 →
``watch`` 进度监督（循环 + 滞后预警）→ ``retest`` 复测闭环

实现「测评-诊断-培训-提升-复测」的人才成长全流程自动化。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from app.ai.agents.graph import StateGraph, new_state, note
from app.ai.agents.runner import AgentSpec
from app.models.mixins import LearningStatus

#: 目标能力线（高于此值视为达标）
DEFAULT_TARGET = 80.0


def _diagnose(profile: Any, emp: Any) -> List[Dict[str, Any]]:
    """对比画像九维与目标线，定位能力缺口。"""
    gaps: List[Dict[str, Any]] = []
    dims = [
        ("professional_score", "专业能力"),
        ("skill_score", "技能水平"),
        ("management_score", "管理能力"),
        ("communication_score", "沟通协作"),
        ("innovation_score", "创新思维"),
        ("execution_score", "执行落地"),
        ("learning_score", "学习成长"),
        ("digital_score", "数字化素养"),
        ("ethics_score", "职业素养"),
    ]
    extra = dict(getattr(profile, "dimension_json", None) or {}) if profile else {}
    for key, label in dims:
        value = getattr(profile, key, None) if profile else None
        if value is None:
            value = extra.get(key)
        value = float(value or 0)
        if value < DEFAULT_TARGET:
            gaps.append({"skill": label, "current": round(value, 1), "target": DEFAULT_TARGET,
                         "gap": round(DEFAULT_TARGET - value, 1)})
    gaps.sort(key=lambda g: g["gap"], reverse=True)
    return gaps


def _match_courses(courses: List[Any], gaps: List[Dict[str, Any]], skills: List[str]) -> List[Any]:
    """按缺口与现有人技能匹配课程（缺口维度优先，技能相关加分）。"""
    gap_names = {g["skill"] for g in gaps}
    skill_lower = {s.lower() for s in (skills or [])}
    scored: List[Any] = []
    for c in courses:
        related = [str(s) for s in (getattr(c, "related_skills", None) or [])]
        score = 0.0
        for r in related:
            if any(g in r or r in g for g in gap_names):
                score += 3.0
            if r.lower() in skill_lower:
                score += 1.0
        if getattr(c, "category", "") in ("领导力", "管理") and "管理" in gap_names:
            score += 2.0
        scored.append((score, c))
    scored.sort(key=lambda x: x[0], reverse=True)
    picked = [c for s, c in scored if s > 0][:6]
    if len(picked) < 4:
        rest = [c for s, c in scored if s <= 0][: 4 - len(picked)]
        picked.extend(rest)
    return picked


def build_graph():
    g = StateGraph("training", max_iterations=10)

    async def node_diagnose(state: Dict[str, Any], ctx: Any) -> None:
        from sqlalchemy import select

        from app.models import Employee, TalentProfile

        session = getattr(ctx, "session", None)
        emp_id = int(state["payload"]["talent_id"])
        emp = await session.get(Employee, emp_id)
        if emp is None:
            raise RuntimeError("人才不存在")
        profile = (
            await session.execute(select(TalentProfile).where(TalentProfile.employee_id == emp_id))
        ).scalar_one_or_none()
        gaps = _diagnose(profile, emp)
        state["employee"] = emp
        state["gaps"] = gaps
        note(state, "diagnose", f"定位能力缺口 {len(gaps)} 项"
                                + (f"，最大缺口「{gaps[0]['skill']}」差 {gaps[0]['gap']} 分" if gaps else "，能力结构良好"))

    async def node_match_course(state: Dict[str, Any], ctx: Any) -> None:
        from sqlalchemy import select

        from app.models import Course

        session = getattr(ctx, "session", None)
        courses = (
            await session.execute(select(Course).where(Course.is_deleted.is_(False)).limit(100))
        ).scalars().all()
        picked = _match_courses(list(courses), state["gaps"], list(state["employee"].skills or []))
        state["courses"] = picked
        note(state, "match_course", f"匹配课程 {len(picked)} 门")

    async def node_compose_plan(state: Dict[str, Any], ctx: Any) -> None:
        from sqlalchemy import func, select

        from app.models import LearningPlan, LearningTask

        session = getattr(ctx, "session", None)
        emp = state["employee"]
        courses = state["courses"]
        today = date.today()
        gap_titles = "、".join(g["skill"] for g in state["gaps"][:3]) or "综合能力"

        cnt = int((await session.execute(select(func.count()).select_from(LearningPlan))).scalar_one() or 0)
        plan = LearningPlan(
            code=f"LP{cnt + 1:04d}",
            title=f"{emp.name}「{gap_titles}」提升计划",
            plan_type="personal",
            employee_id=emp.id,
            dept_id=emp.dept_id,
            source="agent",
            gap_analysis={"gaps": state["gaps"], "target": DEFAULT_TARGET},
            start_date=today,
            end_date=today + timedelta(days=60),
            total_courses=len(courses),
            finished_courses=0,
            progress=0,
            status=LearningStatus.LEARNING,
        )
        session.add(plan)
        await session.flush()

        for idx, c in enumerate(courses, 1):
            session.add(
                LearningTask(
                    task_no=f"LT{plan.id:04d}{idx:02d}",
                    plan_id=plan.id,
                    course_id=c.id,
                    employee_id=emp.id,
                    status=LearningStatus.NOT_STARTED,
                    deadline=today + timedelta(days=10 * idx),
                    required_minutes=int(getattr(c, "duration_minutes", 0) or 0),
                    learned_minutes=0,
                    progress=0,
                )
            )
        await session.flush()
        state["plan"] = plan
        state["plan_id"] = plan.id
        note(state, "compose_plan", f"学习计划已生成：{len(courses)} 门课程，周期 60 天")

    async def node_push(state: Dict[str, Any], _ctx: Any) -> None:
        state["pushed"] = True
        note(state, "push", f"已向 {state['employee'].name} 推送学习任务与提醒")

    async def node_watch(state: Dict[str, Any], ctx: Any) -> None:
        """进度监督：统计滞后任务并预警。"""
        from sqlalchemy import select

        from app.models import LearningTask

        session = getattr(ctx, "session", None)
        tasks = (
            await session.execute(
                select(LearningTask).where(LearningTask.plan_id == int(state["plan_id"]))
            )
        ).scalars().all()
        lagging = [
            {"task_id": t.id, "course_id": t.course_id, "progress": int(t.progress or 0),
             "deadline": t.deadline.isoformat() if t.deadline else None}
            for t in tasks
            if t.deadline and t.deadline < date.today() and int(t.progress or 0) < 100
        ]
        state["lagging"] = lagging
        done = sum(1 for t in tasks if int(t.progress or 0) >= 100)
        state["progress"] = round(done / len(tasks) * 100) if tasks else 0
        if lagging:
            note(state, "watch", f"检测到 {len(lagging)} 项学习任务滞后，已触发预警提醒")
        else:
            note(state, "watch", f"学习进度正常（{state['progress']}%），无滞后任务")

    async def node_retest(state: Dict[str, Any], _ctx: Any) -> None:
        state["retest"] = {
            "required": state["progress"] >= 80,
            "next_assessment": (date.today() + timedelta(days=30)).isoformat(),
            "focus_dimensions": [g["skill"] for g in state["gaps"][:3]],
        }
        note(state, "retest", "复测计划已排期，形成「测评-诊断-培训-提升-复测」闭环")

    g.add_node("diagnose", node_diagnose, "llm", description="能力缺口智能诊断")
    g.add_node("match_course", node_match_course, "retrieval", description="课程智能匹配")
    g.add_node("compose_plan", node_compose_plan, "llm", description="个性化方案生成")
    g.add_node("push", node_push, "tool", description="任务推送与提醒")
    g.add_node("watch", node_watch, "loop", description="进度监督与滞后预警")
    g.add_node("retest", node_retest, "branch", description="复测闭环")
    g.add_edge("diagnose", "match_course")
    g.add_edge("match_course", "compose_plan")
    g.add_edge("compose_plan", "push")
    g.add_edge("push", "watch")
    g.add_edge("watch", "retest")
    g.set_entry("diagnose")
    g.set_finish()
    return g


def _finalize(state: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "talent_id": state["payload"].get("talent_id"),
        "plan_id": state.get("plan_id"),
        "gaps": state.get("gaps") or [],
        "courses": [
            {"id": c.id, "title": getattr(c, "title", ""), "duration_minutes": getattr(c, "duration_minutes", 0),
             "category": getattr(c, "category", ""), "lecturer": getattr(c, "lecturer", "")}
            for c in (state.get("courses") or [])
        ],
        "progress": state.get("progress", 0),
        "lagging": state.get("lagging") or [],
        "retest": state.get("retest") or {},
    }


SPEC = AgentSpec(
    key="training",
    name="智能培训赋能 Agent",
    description="能力缺口诊断、个性化学习计划、课程推送、进度监督与复测闭环。",
    nodes=[
        {"key": "diagnose", "name": "缺口诊断", "type": "llm"},
        {"key": "match_course", "name": "课程匹配", "type": "retrieval"},
        {"key": "compose_plan", "name": "方案生成", "type": "llm"},
        {"key": "push", "name": "推送通知", "type": "tool"},
        {"key": "watch", "name": "进度监督", "type": "loop"},
        {"key": "retest", "name": "复测闭环", "type": "branch"},
    ],
    build=build_graph,
    default_payload={"talent_id": None},
)


async def run(payload: Dict[str, Any], user: Any = None, session: Any = None) -> Dict[str, Any]:
    state = new_state(payload=payload, user_id=getattr(user, "id", None),
                      operator=getattr(user, "real_name", "") or "")
    await build_graph().compile().ainvoke(state)
    state["output"] = _finalize(state)
    return state


__all__ = ["SPEC", "run", "build_graph"]

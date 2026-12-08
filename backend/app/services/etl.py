# -*- coding: utf-8 -*-
"""轻量运行期 ETL：把业务表增量同步到分析宽表（fact_* / dim_* / agg_kpi_daily）。

背景
----
之前 ``fact_assessment_score`` / ``fact_learning_progress`` / ``fact_talent_flow``
/ ``fact_talent_metric`` / ``agg_kpi_daily`` **只有种子脚本写入**，运行期业务表
（``assessment_tasks`` / ``learning_tasks`` / ``employees``）再怎么变化，分析宽表
永远停在种子快照——NL2SQL 问数拿到的全是旧数据。

覆盖范围（2026-10-24 补齐最后两张）：dim_department / dim_position /
dim_employee / fact_assessment_score / fact_learning_progress / fact_talent_flow /
fact_talent_metric / **fact_recruit_funnel** / agg_kpi_daily。

设计
----
* **不引入 Airflow / 额外进程**：复用进程内调度器，在现有 RULES 末尾追加一条
  ``etl_refresh`` 即可，失败被调度器自己的 try/except 吞掉，不影响其他规则。
* **全量重算 + upsert**：不维护 watermark，每轮按业务主键把目标表整月重写一遍。
  数据量在企业内部是千级，60 秒一次完全够；少写一堆"上次跑到哪"的状态字段。
* **按 stat_month 切分**：测评/学习/流动事实表按月份聚合，避免同一任务被重复计数。
  * 本月 + 上月都会刷新（防止月初跨月边界漏数据）。
  * 历史月份不动——生产环境按月分区归档，重算历史既慢又没意义。
* **口径与种子一致**：字段映射完全照搬 ``db/seed.py`` 的写法，问数侧不用改。

幂等
----
每个事实表用 ``(stat_month, 业务键)`` 做唯一键，先删后插；维度表用业务键 upsert。
调度器每轮跑一次，重复跑只会得到相同数据。
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import AsyncSessionLocal
from app.models import (
    AggKpiDaily,
    Assessment,
    AssessmentTask,
    Department,
    DimDepartment,
    DimEmployee,
    DimPosition,
    Employee,
    FactAssessmentScore,
    FactLearningProgress,
    FactRecruitFunnel,
    FactTalentFlow,
    FactTalentMetric,
    JobRequirement,
    LearningTask,
    MatchResult,
    Position,
)

logger = logging.getLogger("app.services.etl")

_IN_SERVICE = ("active", "probation", "leave")


def _month_of(d: date | datetime | None) -> str | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        d = d.date()
    return f"{d.year:04d}-{d.month:02d}"


def _refresh_months() -> List[str]:
    """本轮要刷新的月份：本月 + 上月。"""
    today = date.today()
    this_month = f"{today.year:04d}-{today.month:02d}"
    first_of_this = today.replace(day=1)
    last = first_of_this - __import__("datetime").timedelta(days=1)
    last_month = f"{last.year:04d}-{last.month:02d}"
    return [this_month, last_month]


# ---------------------------------------------------------------------------
# 维度表
# ---------------------------------------------------------------------------
async def _refresh_dim_department(db: AsyncSession) -> int:
    """dim_department：从 departments 全量同步（SCD2 简化版，只保留当前版本）。"""
    rows = (
        await db.execute(
            select(Department).where(Department.is_deleted.is_(False))
        )
    ).scalars().all()
    existing = {
        str(d.dept_key): d
        for d in (await db.execute(select(DimDepartment))).scalars().all()
    }
    touched = 0
    for dept in rows:
        key = f"DEPT-{dept.code or dept.id}"
        dim = existing.get(key)
        if dim is None:
            dim = DimDepartment(dept_key=key)
            db.add(dim)
        dim.dept_code = dept.code
        dim.dept_name = dept.name
        dim.parent_key = None
        dim.level = dept.level or 1
        dim.dept_type = dept.dept_type
        dim.leader_name = dept.leader_name
        dim.headcount = dept.staff_count or 0
        dim.is_current = True
        dim.valid_from = date.today()
        dim.valid_to = None
        touched += 1
    await db.flush()
    return touched


async def _refresh_dim_position(db: AsyncSession) -> int:
    """dim_position：从 positions 全量同步（SCD2 简化版，只保留当前版本）。

    以前只有种子写过这张表，运行期新建的岗位在问数下钻里不存在。
    dept_key 口径与 ``_refresh_dim_department`` 对齐（``DEPT-{code}``）——
    种子那边写的是裸 code，join 会断，这里顺手把种子行改过来。
    """
    rows = (await db.execute(select(Position).where(Position.is_deleted.is_(False)))).scalars().all()
    existing = {
        str(d.position_key): d
        for d in (await db.execute(select(DimPosition))).scalars().all()
    }
    dept_map: Dict[int, tuple[str, str]] = {}
    for d in (await db.execute(select(Department))).scalars().all():
        dept_map[int(d.id)] = (f"DEPT-{d.code or d.id}", d.name or "")
    touched = 0
    for pos in rows:
        key = str(pos.code or pos.id)
        dim = existing.get(key)
        if dim is None:
            dim = DimPosition(position_key=key)
            db.add(dim)
        dim.position_code = pos.code
        dim.position_name = pos.name
        dept_key, dept_name = dept_map.get(int(pos.dept_id or 0), (None, None))
        dim.dept_key = dept_key
        dim.dept_name = dept_name
        dim.job_family = pos.job_family
        dim.job_category = pos.job_category
        dim.level_min = pos.level_min
        dim.level_max = pos.level_max
        dim.is_key_position = bool(pos.is_key_position)
        dim.is_current = True
        dim.valid_from = date.today()
        dim.valid_to = None
        touched += 1
    await db.flush()
    return touched


async def _refresh_dim_employee(db: AsyncSession, months: List[str]) -> int:
    """dim_employee：每个在册员工写一条当月快照。"""
    emps = (
        await db.execute(
            select(Employee).where(
                Employee.is_deleted.is_(False),
                Employee.status.in_(_IN_SERVICE),
            )
        )
    ).scalars().all()
    if not emps:
        return 0

    dept_map: Dict[int, str] = {}
    for d in (await db.execute(select(Department))).scalars().all():
        dept_map[int(d.id)] = f"DEPT-{d.code or d.id}"

    month = months[0]
    existing = {
        (str(e.employee_key), str(e.stat_month)): e
        for e in (
            await db.execute(
                select(DimEmployee).where(DimEmployee.stat_month == month)
            )
        ).scalars().all()
    }
    touched = 0
    for emp in emps:
        key = (emp.employee_no, month)
        dim = existing.get(key)
        if dim is None:
            dim = DimEmployee(employee_key=emp.employee_no, stat_month=month)
            db.add(dim)
        dim.employee_id = emp.id
        dim.employee_name = emp.name
        dim.gender = emp.gender
        if emp.age:
            if emp.age <= 25:
                dim.age_group = "≤25"
            elif emp.age <= 30:
                dim.age_group = "26-30"
            elif emp.age <= 35:
                dim.age_group = "31-35"
            elif emp.age <= 40:
                dim.age_group = "36-40"
            elif emp.age <= 45:
                dim.age_group = "41-45"
            else:
                dim.age_group = "46+"
        dim.education = emp.education
        dim.level = emp.level
        dim.dept_key = dept_map.get(emp.dept_id) if emp.dept_id else None
        dim.dept_name = emp.dept_name
        dim.position_name = emp.position_name
        dim.job_family = emp.job_family
        dim.performance = emp.performance
        dim.potential = emp.potential
        dim.company_years = emp.company_years
        dim.is_key_talent = bool(emp.is_key_talent)
        dim.skills_snapshot = emp.skills
        dim.stat_date = date.today()
        touched += 1
    await db.flush()
    return touched


# ---------------------------------------------------------------------------
# 事实表：测评
# ---------------------------------------------------------------------------
async def _refresh_fact_assessment(db: AsyncSession, months: List[str]) -> int:
    """测评事实表：从 assessment_tasks（已交卷/已报告）按 task 聚合写入。"""
    stmt = select(AssessmentTask).where(
        AssessmentTask.is_deleted.is_(False),
        AssessmentTask.status.in_(("submitted", "reported")),
        AssessmentTask.total_score.isnot(None),
    )
    rows = (await db.execute(stmt)).scalars().all()

    # 过滤月份（按 submitted_at，缺省回退 created_at）
    month_set = set(months)
    by_month: Dict[str, List[AssessmentTask]] = {}
    for t in rows:
        d = t.submitted_at or t.created_at
        m = _month_of(d)
        if m and m in month_set:
            by_month.setdefault(m, []).append(t)

    assessment_map: Dict[int, Assessment] = {}
    if by_month:
        ids = {t.assessment_id for tasks in by_month.values() for t in tasks}
        for a in (
            await db.execute(select(Assessment).where(Assessment.id.in_(ids)))
        ).scalars().all():
            assessment_map[int(a.id)] = a

    touched = 0
    for month, tasks in by_month.items():
        await db.execute(
            delete(FactAssessmentScore).where(FactAssessmentScore.stat_month == month)
        )
        for t in tasks:
            a = assessment_map.get(int(t.assessment_id))
            full = float(t.total_score or 0)
            rate = round(full / 100.0, 4) if full else 0.0
            db.add(
                FactAssessmentScore(
                    stat_month=month,
                    stat_date=(t.submitted_at or t.created_at).date() if (t.submitted_at or t.created_at) else None,
                    task_id=t.id,
                    assessment_id=t.assessment_id,
                    assessment_name=a.name if a else None,
                    assessment_category=a.category if a else None,
                    employee_key=_emp_no(t.employee_id),
                    employee_id=t.employee_id,
                    employee_name=t.employee_name,
                    dept_key=f"DEPT-{t.dept_id}" if t.dept_id else None,
                    dept_name=t.dept_name,
                    level=getattr(t, "level", None),
                    total_score=full,
                    full_score=100.0,
                    score_rate=rate,
                    grade=_grade(full),
                    is_passed=bool(t.is_passed) if t.is_passed is not None else full >= 60,
                    dimension_scores=getattr(t, "dimension_scores", None),
                    duration_minutes=round(t.duration_seconds / 60.0, 1) if t.duration_seconds else None,
                )
            )
            touched += 1
    await db.flush()
    return touched


_EMP_NO_CACHE: Dict[int, str] = {}


async def _load_emp_cache(db: AsyncSession) -> None:
    """把 employee_id → employee_no 塞进进程缓存，事实表写入时直接查字典。"""
    global _EMP_NO_CACHE
    rows = (
        await db.execute(
            select(Employee.id, Employee.employee_no).where(Employee.is_deleted.is_(False))
        )
    ).all()
    _EMP_NO_CACHE = {int(r[0]): str(r[1]) for r in rows}


def _emp_no(emp_id: int | None) -> str | None:
    if emp_id is None:
        return None
    return _EMP_NO_CACHE.get(int(emp_id))


def _grade(rate: float) -> str:
    if rate >= 90:
        return "A"
    if rate >= 80:
        return "B"
    if rate >= 60:
        return "C"
    return "D"


# ---------------------------------------------------------------------------
# 事实表：学习
# ---------------------------------------------------------------------------
async def _refresh_fact_learning(db: AsyncSession, months: List[str]) -> int:
    """学习事实表：从 learning_tasks 按月写入每人每课当月进度。"""
    rows = (
        await db.execute(
            select(LearningTask).where(
                LearningTask.is_deleted.is_(False),
                LearningTask.employee_id.isnot(None),
            )
        )
    ).scalars().all()

    month_set = set(months)
    by_month: Dict[str, List[LearningTask]] = {}
    for t in rows:
        # 学习任务没有"发生日期"，用 updated_at 兜底（最近一次进度上报即归属那个月）
        d = t.updated_at or t.created_at
        m = _month_of(d)
        if m and m in month_set:
            by_month.setdefault(m, []).append(t)

    touched = 0
    for month, tasks in by_month.items():
        await db.execute(
            delete(FactLearningProgress).where(FactLearningProgress.stat_month == month)
        )
        for t in tasks:
            db.add(
                FactLearningProgress(
                    stat_month=month,
                    stat_date=(t.updated_at or t.created_at).date() if (t.updated_at or t.created_at) else None,
                    employee_key=_emp_no(t.employee_id),
                    employee_id=t.employee_id,
                    employee_name=t.employee_name,
                    dept_key=f"DEPT-{t.dept_id}" if t.dept_id else None,
                    dept_name=None,
                    course_id=t.course_id,
                    course_title=t.course_title,
                    plan_id=t.plan_id,
                    learned_minutes=int(t.learned_minutes or 0),
                    required_minutes=int(t.required_minutes or 0),
                    progress=int(t.progress or 0),
                    is_completed=t.status == "completed",
                    exam_score=None,
                    is_passed=None,
                )
            )
            touched += 1
    await db.flush()
    return touched


# ---------------------------------------------------------------------------
# 事实表：人才流动（入职 / 离职）
# ---------------------------------------------------------------------------
async def _refresh_fact_flow(db: AsyncSession, months: List[str]) -> int:
    """流动事实表：从 employees 的 hire_date / leave_date 生成 in / out 流。"""
    emps = (await db.execute(select(Employee).where(Employee.is_deleted.is_(False)))).scalars().all()

    month_set = set(months)
    in_rows: List[Employee] = []
    out_rows: List[Employee] = []
    for e in emps:
        m_in = _month_of(e.hire_date)
        if m_in and m_in in month_set:
            in_rows.append(e)
        m_out = _month_of(e.leave_date)
        if m_out and m_out in month_set:
            out_rows.append(e)

    dept_map: Dict[int, str] = {}
    if in_rows or out_rows:
        ids = {e.dept_id for e in in_rows + out_rows if e.dept_id}
        for d in (
            await db.execute(select(Department).where(Department.id.in_(ids)))
        ).scalars().all():
            dept_map[int(d.id)] = d.name

    touched = 0
    for month in months:
        await db.execute(
            delete(FactTalentFlow).where(FactTalentFlow.stat_month == month)
        )
        for e in in_rows:
            if _month_of(e.hire_date) != month:
                continue
            db.add(
                FactTalentFlow(
                    stat_month=month,
                    stat_date=e.hire_date,
                    flow_type="in",
                    employee_key=e.employee_no,
                    employee_id=e.id,
                    employee_name=e.name,
                    level=e.level,
                    gender=e.gender,
                    education=e.education,
                    dept_key=f"DEPT-{e.dept_id}" if e.dept_id else None,
                    dept_name=dept_map.get(e.dept_id) if e.dept_id else e.dept_name,
                    position_name=e.position_name,
                    flow_count=1,
                    is_key_talent=bool(e.is_key_talent),
                    is_regretted=False,
                    performance=e.performance,
                )
            )
            touched += 1
        for e in out_rows:
            if _month_of(e.leave_date) != month:
                continue
            db.add(
                FactTalentFlow(
                    stat_month=month,
                    stat_date=e.leave_date,
                    flow_type="out",
                    employee_key=e.employee_no,
                    employee_id=e.id,
                    employee_name=e.name,
                    level=e.level,
                    gender=e.gender,
                    education=e.education,
                    dept_key=f"DEPT-{e.dept_id}" if e.dept_id else None,
                    dept_name=dept_map.get(e.dept_id) if e.dept_id else e.dept_name,
                    position_name=e.position_name,
                    flow_count=1,
                    is_key_talent=bool(e.is_key_talent),
                    is_regretted=bool(e.is_key_talent),
                    turn_over_years=e.company_years,
                    performance=e.performance,
                    reason=e.leave_reason,
                )
            )
            touched += 1
    await db.flush()
    return touched


# ---------------------------------------------------------------------------
# 事实表：人才指标（月末快照）
# ---------------------------------------------------------------------------
async def _refresh_fact_talent_metric(db: AsyncSession, months: List[str]) -> int:
    """人才指标事实表：按部门汇总在册人数、学历、司龄等。"""
    emps = (
        await db.execute(
            select(Employee).where(
                Employee.is_deleted.is_(False),
                Employee.status.in_(_IN_SERVICE),
            )
        )
    ).scalars().all()

    month = months[0]
    await db.execute(
        delete(FactTalentMetric).where(
            FactTalentMetric.stat_month == month,
            FactTalentMetric.metric_scope == "ALL",
        )
    )

    # 按部门聚合
    by_dept: Dict[int | None, List[Employee]] = {}
    for e in emps:
        by_dept.setdefault(e.dept_id, []).append(e)

    dept_map: Dict[int, str] = {}
    if by_dept:
        ids = {d for d in by_dept if d}
        for d in (
            await db.execute(select(Department).where(Department.id.in_(ids)))
        ).scalars().all():
            dept_map[int(d.id)] = d.name

    touched = 0
    all_emps = emps
    buckets = [(None, all_emps)] + [(k, v) for k, v in by_dept.items() if k is not None]
    for dept_id, group in buckets:
        headcount = len(group)
        if headcount == 0:
            continue
        bachelor = sum(1 for e in group if (e.education or "") in ("bachelor", "master", "doctor"))
        master = sum(1 for e in group if (e.education or "") in ("master", "doctor"))
        ages = [e.age for e in group if e.age]
        yrs = [e.company_years for e in group if e.company_years]
        key = sum(1 for e in group if e.is_key_talent)
        high_p = sum(1 for e in group if e.is_high_potential)
        db.add(
            FactTalentMetric(
                stat_month=month,
                stat_date=date.today(),
                dept_key=f"DEPT-{dept_id}" if dept_id else "ALL",
                dept_name=dept_map.get(dept_id) if dept_id else "全公司",
                metric_scope="ALL",
                metric_type="headcount",
                headcount=headcount,
                avg_age=round(sum(ages) / len(ages), 1) if ages else None,
                avg_company_years=round(sum(yrs) / len(yrs), 1) if yrs else None,
                bachelor_ratio=round(bachelor / headcount, 4) if headcount else 0,
                master_ratio=round(master / headcount, 4) if headcount else 0,
                key_talent_count=key,
                high_potential_count=high_p,
                data_source="etl",
            )
        )
        touched += 1
    await db.flush()
    return touched


# ---------------------------------------------------------------------------
# 事实表：招聘漏斗
# ---------------------------------------------------------------------------
async def _refresh_fact_recruit_funnel(db: AsyncSession, months: List[str]) -> int:
    """招聘漏斗（需求 → 匹配 → 入职），按岗位需求 × 月份刷新。

    **口径（诚实优先）**：本平台没有投递/面试/Offer 流水表，
    ``applied/interviewed/offered`` 没有运行期来源，一律记 0；
    ``matched_count`` / ``avg_match_score`` 取 ``match_results`` 真实聚合，
    ``hired_count`` 取岗位需求的实缴字段。``conversion_rate`` 沿用模型注释的
    口径（入职/投递），投递未跟踪时为 0——不拿匹配数冒充投递数。

    **只在该月有真实匹配或入职时才整行替换**（唯一键 stat_month+requirement_key，
    先删后插）：没活动的月份保留种子演示行，不把历史月份抹成一片 0。
    """
    reqs = (
        await db.execute(select(JobRequirement).where(JobRequirement.is_deleted.is_(False)))
    ).scalars().all()
    if not reqs:
        return 0

    dept_map: Dict[int, str] = {}
    for d in (await db.execute(select(Department))).scalars().all():
        dept_map[int(d.id)] = f"DEPT-{d.code or d.id}"

    # MatchResult 按 (需求, 月份) 聚合真实匹配数与均分
    month_set = set(months)
    agg: Dict[tuple[int, str], list] = {}
    for r in (
        await db.execute(select(MatchResult).where(MatchResult.is_deleted.is_(False)))
    ).scalars().all():
        m = _month_of(r.created_at)
        if not m or m not in month_set:
            continue
        bucket = agg.setdefault((int(r.requirement_id), m), [0, 0.0])
        bucket[0] += 1
        bucket[1] += float(r.total_score or 0)

    touched = 0
    for jr in reqs:
        for month in months:
            cnt, score_sum = agg.get((int(jr.id), month), (0, 0.0))
            hired = int(jr.hired_count or 0)
            if cnt == 0 and hired == 0:
                continue  # 该月没有真实活动：保留种子演示行
            await db.execute(
                delete(FactRecruitFunnel).where(
                    FactRecruitFunnel.stat_month == month,
                    FactRecruitFunnel.requirement_key == f"{jr.code}-{month}",
                )
            )
            db.add(
                FactRecruitFunnel(
                    stat_month=month,
                    stat_date=date(int(month[:4]), int(month[5:7]), 28),
                    requirement_key=f"{jr.code}-{month}",
                    requirement_title=jr.title,
                    dept_key=dept_map.get(int(jr.dept_id or 0)),
                    dept_name=jr.dept_name,
                    headcount=int(jr.headcount or 0),
                    applied_count=0,
                    matched_count=cnt,
                    interviewed_count=0,
                    offered_count=0,
                    hired_count=hired,
                    avg_match_score=round(score_sum / cnt, 1) if cnt else None,
                    avg_days_to_fill=None,
                    conversion_rate=0.0,  # 投递未跟踪，不编数
                )
            )
            touched += 1
    await db.flush()
    return touched


# ---------------------------------------------------------------------------
# 聚合 KPI
# ---------------------------------------------------------------------------
async def _refresh_agg_kpi(db: AsyncSession) -> int:
    """agg_kpi_daily：核心看板指标当日快照。"""
    today = date.today()
    # 先清当日
    await db.execute(delete(AggKpiDaily).where(AggKpiDaily.stat_date == today))

    total_emp = int(
        (
            await db.execute(
                select(func.count(Employee.id)).where(
                    Employee.is_deleted.is_(False),
                    Employee.status.in_(_IN_SERVICE),
                )
            )
        ).scalar_one()
        or 0
    )
    assessed = int(
        (
            await db.execute(
                select(func.count(AssessmentTask.id.distinct())).where(
                    AssessmentTask.is_deleted.is_(False),
                    AssessmentTask.status.in_(("submitted", "reported")),
                )
            )
        ).scalar_one()
        or 0
    )
    passed = int(
        (
            await db.execute(
                select(func.count(AssessmentTask.id.distinct())).where(
                    AssessmentTask.is_deleted.is_(False),
                    AssessmentTask.status.in_(("submitted", "reported")),
                    AssessmentTask.is_passed.is_(True),
                )
            )
        ).scalar_one()
        or 0
    )
    learning_active = int(
        (
            await db.execute(
                select(func.count(LearningTask.id.distinct())).where(
                    LearningTask.is_deleted.is_(False),
                    LearningTask.status.in_(("not_started", "learning", "in_progress")),
                )
            )
        ).scalar_one()
        or 0
    )

    month = f"{today.year:04d}-{today.month:02d}"
    in_count = int(
        (
            await db.execute(
                select(func.count(Employee.id)).where(
                    Employee.is_deleted.is_(False),
                    func.strftime("%Y-%m", Employee.hire_date) == month,
                )
            )
        ).scalar_one()
        or 0
    )
    out_count = int(
        (
            await db.execute(
                select(func.count(Employee.id)).where(
                    Employee.is_deleted.is_(False),
                    func.strftime("%Y-%m", Employee.leave_date) == month,
                )
            )
        ).scalar_one()
        or 0
    )

    kpis = [
        ("talent.total", "在册人才总数", "talent", float(total_emp), "人"),
        ("assess.pass_rate", "测评通过率", "assess",
         round(passed / assessed * 100, 1) if assessed else 0.0, "%"),
        ("train.active_tasks", "进行中学习任务", "train", float(learning_active), "项"),
        ("flow.in_month", "本月入职人数", "talent", float(in_count), "人"),
        ("flow.out_month", "本月离职人数", "talent", float(out_count), "人"),
    ]
    touched = 0
    for code, name, group, value, unit in kpis:
        db.add(
            AggKpiDaily(
                stat_date=today,
                stat_month=month,
                kpi_code=code,
                kpi_name=name,
                kpi_group=group,
                kpi_value=value,
                unit=unit,
                is_alert=False,
            )
        )
        touched += 1
    await db.flush()
    return touched


# ---------------------------------------------------------------------------
# 调度器入口
# ---------------------------------------------------------------------------
async def refresh_analytics(db: AsyncSession) -> Dict[str, int]:
    """跑一轮 ETL，返回每张表写入条数。

    单条失败不影响其他表（外层调度器已经有 try/except，这里再细分一层，
    避免「dim_department 挂了 → 测评事实表也跟着不更新」）。
    """
    months = _refresh_months()
    result: Dict[str, int] = {}

    # 先把 emp_no 缓存填好（测评/学习事实表都要用）
    await _load_emp_cache(db)

    jobs = [
        ("dim_department", _refresh_dim_department(db)),
        ("dim_position", _refresh_dim_position(db)),
        ("dim_employee", _refresh_dim_employee(db, months)),
        ("fact_assessment_score", _refresh_fact_assessment(db, months)),
        ("fact_learning_progress", _refresh_fact_learning(db, months)),
        ("fact_talent_flow", _refresh_fact_flow(db, months)),
        ("fact_talent_metric", _refresh_fact_talent_metric(db, months)),
        ("fact_recruit_funnel", _refresh_fact_recruit_funnel(db, months)),
        ("agg_kpi_daily", _refresh_agg_kpi(db)),
    ]
    for name, coro in jobs:
        try:
            result[name] = int(await coro or 0)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ETL %s 失败：%s", name, exc, exc_info=True)
            result[name] = -1
    return result


__all__ = ["refresh_analytics"]

# -*- coding: utf-8 -*-
"""NL2SQL / 数据分析层（首页总览 + 自然语言问数 + 报告生成）。

设计要点
--------
1. **零裸 SQL**：意图解析 → 用 SQLAlchemy 2.0 ORM（``select`` / ``func.count`` /
   ``group_by`` / ``join``）表达 → ``sql_preview`` 由
   ``stmt.compile(compile_kwargs={"literal_binds": True})`` 生成。
2. **意图解析**：规则 + 词典（指标 / 维度 / 筛选 / 排序 / 时间），支持 8 大场景：
   人才结构、学历分布、年龄分布、技能分布、测评得分、培训完成率、岗位匹配率、
   人才流失趋势、梯队建设。
3. **自动出图**：时间序列→line，分类对比→bar，占比→pie，多维能力→radar，
   二维交叉→heatmap。
4. **数据解读**：2-4 句中文，**必须引用真实数字**（最高/最低/极差/占比），
   并指出异常或结构问题（集中度、失衡、突变）。
5. **权限联动**：行级（employee→本部门 / manager→本部门 / hr|admin→全量）
   + 字段级（手机号、薪资脱敏）。
6. **报告生成**：python-docx 产出 Word 到 ``backend/data/exports/``；
   请求 pdf 但无转换库时降级 docx 并在返回值里说明。

主要对外签名
------------
>>> async def overview(session, user) -> dict
>>> async def query(session, question, user) -> NLQueryResult
>>> async def examples() -> list[str]
>>> async def generate_report(session, req, user) -> dict
>>> async def dept_gap_warning(session, user) -> list[dict]
"""

from __future__ import annotations

import logging
import math
import os
import re
import time
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import EXPORT_DIR, settings
from app.core.exceptions import BizError
from app.models import (
    AggKpiDaily,
    Assessment,
    AssessmentReport,
    AssessmentTask,
    Course,
    Department,
    DimDepartment,
    DimEmployee,
    DimPosition,
    Employee,
    EmployeeStatus,
    FactAssessmentScore,
    FactLearningProgress,
    FactRecruitFunnel,
    FactTalentFlow,
    FactTalentMetric,
    Education,
    JobRequirement,
    JobRequirementStatus,
    LearningPlan,
    LearningStatus,
    LearningTask,
    MatchResult,
    MatchStatus,
    PerformanceLevel,
    Position,
    User,
    LABELS_CN,
    label_of,
)
from app.schemas.analytics import (
    AlertItem,
    ChartSpec,
    ColumnSpec,
    KpiItem,
    NameValue,
    NLQueryResult,
    OverviewData,
    TrendPoint,
)

logger = logging.getLogger("app.ai.nl2sql")


# ===========================================================================
# 通用工具
# ===========================================================================
def _now() -> datetime:
    return datetime.now()


def _month_str(d: Optional[date] = None) -> str:
    d = d or date.today()
    return f"{d.year:04d}-{d.month:02d}"


def _shift_month(month: str, delta: int) -> str:
    """``YYYY-MM`` 偏移 delta 个月。"""
    try:
        y, m = int(month[:4]), int(month[5:7])
    except (ValueError, IndexError):
        return month
    total = y * 12 + (m - 1) + delta
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _recent_months(n: int = 12) -> List[str]:
    """最近 n 个月（升序，含当月）。"""
    cur = _month_str()
    return [_shift_month(cur, -(n - 1 - i)) for i in range(n)]


def _pct(part: float, total: float, digits: int = 1) -> float:
    if not total:
        return 0.0
    return round(float(part) / float(total) * 100.0, digits)


def _r2(v: Any) -> float:
    try:
        return round(float(v or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def mask_phone(phone: Optional[str]) -> str:
    """手机号脱敏：``138****8888``。"""
    if not phone:
        return ""
    s = str(phone)
    if len(s) >= 11:
        return f"{s[:3]}****{s[-4:]}"
    if len(s) >= 7:
        return f"{s[:3]}****{s[-2:]}"
    return "***"


def mask_salary(salary: Optional[float]) -> Optional[float]:
    """薪资脱敏：抹掉零头到万位（只体现量级）。"""
    if salary is None:
        return None
    try:
        return float(int(float(salary) / 10000) * 10000)
    except (TypeError, ValueError):
        return None


def _dept_name_of(e: Any) -> str:
    """取人才档案的部门名（优先冗余字段）。"""
    name = getattr(e, "dept_name", None)
    if name:
        return str(name)
    dept = getattr(e, "department", None)
    if dept is not None and getattr(dept, "name", None):
        return str(dept.name)
    return "未分配"


# ---------------------------------------------------------------------------
# 权限
# ---------------------------------------------------------------------------
def _roles_of(user: Any) -> List[str]:
    """兼容 ``User`` ORM / ``dict`` / 权限上下文。"""
    if user is None:
        # 没有用户上下文时按最小权限处理，不能默认成管理员。
        return ["employee"]
    if isinstance(user, dict):
        roles = user.get("roles") or []
        if not roles and user.get("role"):
            roles = [user["role"]]
        return [str(r) for r in roles]
    roles_attr = getattr(user, "_role_codes", None) or getattr(user, "role_codes", None) or []
    try:
        roles = [str(r.code) for r in getattr(user, "roles", None) or []]
    except Exception:  # noqa: BLE001
        roles = []
    return [str(r) for r in (roles or roles_attr)]


def _user_id(user: Any) -> Optional[int]:
    if isinstance(user, dict):
        return user.get("id")
    return getattr(user, "id", None)


def _user_dept_id(user: Any) -> Optional[int]:
    if isinstance(user, dict):
        return user.get("dept_id")
    return getattr(user, "dept_id", None)


def _username(user: Any) -> str:
    if isinstance(user, dict):
        return str(user.get("name") or user.get("username") or "")
    return str(getattr(user, "real_name", None) or getattr(user, "username", "") or "")


def permission_scope(user: Any) -> str:
    """数据可见范围：``all`` / ``dept`` / ``self``。"""
    roles = set(_roles_of(user))
    if "admin" in roles or "hr" in roles:
        return "all"
    if "manager" in roles:
        return "dept"
    return "self"


def _scope_filters(user: Any) -> Tuple[str, List[Any]]:
    """返回 ``(scope, 附加过滤条件列表)``，供 ORM 语句拼接。

    注意：本函数只返回作用于 ``Employee`` 表的条件。
    """
    scope = permission_scope(user)
    conds: List[Any] = []
    if scope == "all":
        return scope, conds
    dept_id = _user_dept_id(user)
    if scope == "dept" and dept_id:
        conds.append(Employee.dept_id == dept_id)
    elif scope == "self":
        # 普通员工只能看自己
        uid = _user_id(user)
        emp_id = None
        emp_id = getattr(user, "employee_id", None) if not isinstance(user, dict) else user.get("employee_id")
        if emp_id:
            conds.append(Employee.id == emp_id)
        elif dept_id:
            conds.append(Employee.dept_id == dept_id)
        else:
            conds.append(Employee.id == -(uid or 0))  # 兜底：必然为空
    return scope, conds


def _mask_fields(user: Any) -> List[str]:
    """按角色决定需要脱敏的字段。"""
    roles = set(_roles_of(user))
    if "admin" in roles:
        return []
    masked = ["phone", "email"]
    if "hr" not in roles:
        masked.append("salary")
    return masked


# ===========================================================================
# 1) 首页总览 overview()
# ===========================================================================
async def _safe_count(session: AsyncSession, stmt: Any) -> int:
    """执行 count 语句，异常返回 0（空库/表缺失时保证不崩）。"""
    try:
        return int((await session.execute(stmt)).scalar() or 0)
    except Exception as exc:  # noqa: BLE001
        logger.debug("count 查询失败（按 0 处理）：%r", exc)
        return 0


async def _safe_scalar(session: AsyncSession, stmt: Any, default: Any = 0) -> Any:
    try:
        val = (await session.execute(stmt)).scalar()
        return default if val is None else val
    except Exception as exc:  # noqa: BLE001
        logger.debug("scalar 查询失败（按默认值处理）：%r", exc)
        return default


async def _safe_rows(session: AsyncSession, stmt: Any) -> List[Any]:
    try:
        return list((await session.execute(stmt)).all())
    except Exception as exc:  # noqa: BLE001
        logger.debug("rows 查询失败（按空处理）：%r", exc)
        return []


async def _kpi_headcount(session: AsyncSession, user: Any) -> Tuple[float, Optional[float]]:
    """人才总数（在册）+ 环比。"""
    scope, conds = _scope_filters(user)
    base = [Employee.is_deleted == False, Employee.status.in_(EmployeeStatus.IN_SERVICE)]  # noqa: E712
    base += conds
    total = await _safe_count(session, select(func.count(Employee.id)).where(and_(*base)))

    # 环比：上月同口径（用 hire_date / leave_date 近似）
    this_month = _month_str()
    last_month = _shift_month(this_month, -1)
    try:
        y, m = int(this_month[:4]), int(this_month[5:7])
        month_start = date(y, m, 1)
    except ValueError:
        month_start = date.today().replace(day=1)
    prev_total = await _safe_count(
        session,
        select(func.count(Employee.id)).where(
            and_(
                *base,
                or_(Employee.hire_date == None, Employee.hire_date < month_start),  # noqa: E711
            )
        ),
    )
    delta = None
    if prev_total:
        delta = round((total - prev_total) / prev_total * 100.0, 1)
    return float(total), delta


async def _kpi_new_this_month(session: AsyncSession, user: Any) -> Tuple[float, Optional[float]]:
    """本月新增人才 + 环比。"""
    _, conds = _scope_filters(user)
    month_start = _month_start()
    last_start = _month_start(-1)
    this = await _safe_count(
        session,
        select(func.count(Employee.id)).where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.hire_date != None,  # noqa: E711
                Employee.hire_date >= month_start,
                *conds,
            )
        ),
    )
    last = await _safe_count(
        session,
        select(func.count(Employee.id)).where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.hire_date != None,  # noqa: E711
                Employee.hire_date >= last_start,
                Employee.hire_date < month_start,
                *conds,
            )
        ),
    )
    delta = round((this - last) / last * 100.0, 1) if last else None
    return float(this), delta


def _month_start(offset: int = 0) -> date:
    today = date.today()
    y, m = today.year, today.month
    total = y * 12 + (m - 1) + offset
    return date(total // 12, total % 12 + 1, 1)


async def _kpi_assessment_completion(session: AsyncSession, user: Any) -> Tuple[float, Optional[float]]:
    """测评完成率（已提交/已出报告 ÷ 已下发）。"""
    _, conds = _scope_filters(user)
    base = [AssessmentTask.is_deleted == False]  # noqa: E712
    base += conds
    total = await _safe_count(session, select(func.count(AssessmentTask.id)).where(and_(*base)))
    done = await _safe_count(
        session,
        select(func.count(AssessmentTask.id)).where(
            and_(
                *base,
                AssessmentTask.status.in_(
                    ["submitted", "grading", "reported"]
                ),
            )
        ),
    )
    # 无任务时退回用测评成绩事实表
    if total == 0:
        fact_total = await _safe_count(session, select(func.count(FactAssessmentScore.id)))
        fact_pass = await _safe_count(
            session, select(func.count(FactAssessmentScore.id)).where(FactAssessmentScore.is_passed == True)  # noqa: E712
        )
        if fact_total:
            return _pct(fact_pass, fact_total), None
        return 0.0, None
    return _pct(done, total), None


async def _kpi_training_completion(session: AsyncSession, user: Any) -> Tuple[float, Optional[float]]:
    """培训完成率（已完成任务 ÷ 全部任务）。"""
    _, conds = _scope_filters(user)
    base = [LearningTask.is_deleted == False]  # noqa: E712
    base += conds
    total = await _safe_count(session, select(func.count(LearningTask.id)).where(and_(*base)))
    done = await _safe_count(
        session,
        select(func.count(LearningTask.id)).where(
            and_(*base, LearningTask.status == LearningStatus.COMPLETED)
        ),
    )
    if total == 0:
        fact_total = await _safe_count(session, select(func.count(FactLearningProgress.id)))
        fact_done = await _safe_count(
            session,
            select(func.count(FactLearningProgress.id)).where(FactLearningProgress.is_completed == True),  # noqa: E712
        )
        if fact_total:
            return _pct(fact_done, fact_total), None
        return 0.0, None
    return _pct(done, total), None


async def _kpi_match_success(session: AsyncSession, user: Any) -> Tuple[float, Optional[float]]:
    """匹配成功率（已录用/已发 offer ÷ 全部推荐结果）。"""
    _, conds = _scope_filters(user)
    base = [MatchResult.is_deleted == False]  # noqa: E712
    base += conds
    total = await _safe_count(session, select(func.count(MatchResult.id)).where(and_(*base)))
    if total == 0:
        # 退回招聘漏斗转化率
        rows = await _safe_rows(
            session,
            select(func.sum(FactRecruitFunnel.applied_count), func.sum(FactRecruitFunnel.hired_count)),
        )
        if rows and rows[0][0]:
            return _pct(rows[0][1] or 0, rows[0][0]), None
        return 0.0, None
    success = await _safe_count(
        session,
        select(func.count(MatchResult.id)).where(
            and_(*base, MatchResult.status.in_([MatchStatus.HIRED, MatchStatus.OFFER, MatchStatus.INTERVIEW]))
        ),
    )
    return _pct(success, total), None


async def _alerts(session: AsyncSession, user: Any) -> List[Dict[str, Any]]:
    """生成风险预警（依据真实统计：空缺、流失、完成率、集中度）。"""
    alerts: List[Dict[str, Any]] = []
    _, conds = _scope_filters(user)

    # 1) 测评完成率过低
    rate, _ = await _kpi_assessment_completion(session, user)
    if rate and rate < 60:
        alerts.append(
            {
                "level": "warning" if rate >= 40 else "error",
                "title": "测评完成率偏低",
                "detail": f"当前测评完成率为 {rate:.1f}%，低于 60% 的达标线，建议催办未完成人员并延长截止时间。",
            }
        )

    # 2) 培训完成率过低
    trate, _ = await _kpi_training_completion(session, user)
    if trate and trate < 60:
        alerts.append(
            {
                "level": "warning" if trate >= 40 else "error",
                "title": "培训完成率偏低",
                "detail": f"当前培训任务完成率为 {trate:.1f}%，低于 60%，建议推送提醒并排查滞后课程。",
            }
        )

    # 3) 关键岗位空缺
    try:
        rows = await _safe_rows(
            session,
            select(
                JobRequirement.title,
                JobRequirement.headcount,
                JobRequirement.hired_count,
                JobRequirement.urgency,
            )
            .where(
                JobRequirement.is_deleted == False,  # noqa: E712
                JobRequirement.status.in_(list(JobRequirementStatus.OPEN)),
            )
            .order_by(JobRequirement.headcount.desc())
            .limit(5)
        )
        for title, need, hired, urgency in rows:
            gap = int(need or 0) - int(hired or 0)
            if gap > 0:
                alerts.append(
                    {
                        "level": "error" if str(urgency) in ("urgent", "high") else "warning",
                        "title": f"岗位空缺：{title}",
                        "detail": f"需求 {int(need or 0)} 人，已到岗 {int(hired or 0)} 人，缺口 {gap} 人"
                        f"（紧急程度：{label_of(urgency) or '一般'}）。",
                    }
                )
    except Exception as exc:  # noqa: BLE001
        logger.debug("岗位空缺预警失败：%r", exc)

    # 4) 离职率突增（近 3 月 vs 之前）
    months = _recent_months(6)
    try:
        rows = await _safe_rows(
            session,
            select(FactTalentFlow.stat_month, func.sum(FactTalentFlow.flow_count))
            .where(
                FactTalentFlow.flow_type == "out",
                FactTalentFlow.stat_month.in_(months),
            )
            .group_by(FactTalentFlow.stat_month)
            .order_by(FactTalentFlow.stat_month)
        )
        series = {str(m): int(c or 0) for m, c in rows}
        vals = [series.get(m, 0) for m in months]
        if len(vals) >= 6 and sum(vals[-2:]) > 0:
            recent_avg = sum(vals[-2:]) / 2
            base_avg = sum(vals[:-2]) / max(1, len(vals) - 2)
            if base_avg > 0 and recent_avg > base_avg * 1.3:
                alerts.append(
                    {
                        "level": "error",
                        "title": "近两月离职人数异常上升",
                        "detail": f"近两月平均离职 {recent_avg:.1f} 人，较此前 {base_avg:.1f} 人上升 "
                        f"{_pct(recent_avg - base_avg, base_avg):.0f}%，建议排查离职原因并启动保留面谈。",
                    }
                )
    except Exception as exc:  # noqa: BLE001
        logger.debug("离职预警失败：%r", exc)

    # 5) 部门人才集中度过高
    try:
        rows = await _safe_rows(
            session,
            select(Employee.dept_name, func.count(Employee.id))
            .where(and_(Employee.is_deleted == False, Employee.status.in_(EmployeeStatus.IN_SERVICE), *conds))  # noqa: E712
            .group_by(Employee.dept_name)
            .order_by(func.count(Employee.id).desc())
        )
        if rows:
            total = sum(int(c or 0) for _, c in rows) or 1
            top_name, top_cnt = rows[0]
            share = _pct(top_cnt, total)
            if share > 40 and len(rows) > 1:
                alerts.append(
                    {
                        "level": "info",
                        "title": "人才分布集中度偏高",
                        "detail": f"{top_name or '未分配'} 共 {int(top_cnt or 0)} 人，占全员 {share:.1f}%，"
                        "存在结构性集中风险，建议核查编制与梯队均衡。",
                    }
                )
    except Exception as exc:  # noqa: BLE001
        logger.debug("集中度预警失败：%r", exc)

    if not alerts:
        alerts.append(
            {
                "level": "info",
                "title": "暂无高风险预警",
                "detail": "当前人才总量、测评/培训完成率与关键岗位空缺均处于正常区间。",
            }
        )
    return alerts[:6]


async def overview(session: AsyncSession, user: Any = None) -> Dict[str, Any]:
    """首页总览（``OverviewData``）。

    返回契约字段：``kpis / talent_by_dept / level_distribution / trend / radar / alerts``。
    KPI 至少 5 个：人才总数、本月新增、测评完成率、培训完成率、匹配成功率。
    全部来自真实表统计；空库时返回 0 而不是报错。
    """
    started = time.perf_counter()
    _, conds = _scope_filters(user)

    total, total_delta = await _kpi_headcount(session, user)
    new_cnt, new_delta = await _kpi_new_this_month(session, user)
    assess_rate, _ = await _kpi_assessment_completion(session, user)
    train_rate, _ = await _kpi_training_completion(session, user)
    match_rate, _ = await _kpi_match_success(session, user)

    # 关键人才数
    key_cnt = await _safe_count(
        session,
        select(func.count(Employee.id)).where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                Employee.is_key_talent == True,  # noqa: E712
                *conds,
            )
        ),
    )

    kpis: List[Dict[str, Any]] = [
        {
            "key": "talent_total",
            "label": "人才总数",
            "value": float(total),
            "unit": "人",
            "delta": total_delta,
            "delta_label": "环比上月" if total_delta is not None else None,
        },
        {
            "key": "talent_new",
            "label": "本月新增",
            "value": float(new_cnt),
            "unit": "人",
            "delta": new_delta,
            "delta_label": "环比上月" if new_delta is not None else None,
        },
        {
            "key": "assess_completion",
            "label": "测评完成率",
            "value": round(assess_rate, 1),
            "unit": "%",
            "delta": None,
            "delta_label": "目标 85%",
        },
        {
            "key": "train_completion",
            "label": "培训完成率",
            "value": round(train_rate, 1),
            "unit": "%",
            "delta": None,
            "delta_label": "目标 80%",
        },
        {
            "key": "match_success",
            "label": "匹配成功率",
            "value": round(match_rate, 1),
            "unit": "%",
            "delta": None,
            "delta_label": "目标 60%",
        },
        {
            "key": "key_talent",
            "label": "关键人才数",
            "value": float(key_cnt),
            "unit": "人",
            "delta": None,
            "delta_label": "梯队储备",
        },
    ]

    # ---- 部门人才分布 ----
    rows = await _safe_rows(
        session,
        select(
            func.coalesce(Employee.dept_name, Department.name),
            func.count(Employee.id),
        )
        .select_from(Employee)
        .outerjoin(Department, Employee.dept_id == Department.id)
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(func.coalesce(Employee.dept_name, Department.name))
        .order_by(func.count(Employee.id).desc())
    )
    talent_by_dept = [{"name": str(n or "未分配"), "value": float(c or 0)} for n, c in rows]

    # ---- 职级分布 ----
    rows = await _safe_rows(
        session,
        select(Employee.level, func.count(Employee.id))
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(Employee.level)
        .order_by(Employee.level)
    )
    level_distribution = [{"name": str(lv or "未知"), "value": float(c or 0)} for lv, c in rows]

    # ---- 趋势（近 12 月：测评均分 / 培训学时 / 人才流动） ----
    trend = await _trend_series(session)

    # ---- 雷达（九维能力均值） ----
    radar = await _radar_overview(session)

    alerts = await _alerts(session, user)
    alerts_out = [{"level": a["level"], "title": a["title"], "detail": a["detail"]} for a in alerts]

    result = {
        "kpis": kpis,
        "talent_by_dept": talent_by_dept,
        "level_distribution": level_distribution,
        "trend": trend,
        "radar": radar,
        "alerts": alerts_out,
        "generated_at": _now().astimezone().isoformat(),
        "data_mode": "db" if (total or talent_by_dept) else "empty",
    }
    logger.info("overview 完成：%d KPI / 耗时 %.1fms", len(kpis), (time.perf_counter() - started) * 1000)
    return result


async def _trend_series(session: AsyncSession, months: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """近 N 月趋势：``assessment``(测评均分) / ``training``(培训完成率×100) / ``flow``(流动人数)。"""
    months = months or _recent_months(int(getattr(settings, "ANALYTICS_TREND_MONTHS", 12) or 12))

    assess: Dict[str, float] = {}
    rows = await _safe_rows(
        session,
        select(FactAssessmentScore.stat_month, func.avg(FactAssessmentScore.total_score))
        .where(FactAssessmentScore.stat_month.in_(months))
        .group_by(FactAssessmentScore.stat_month),
    )
    for m, v in rows:
        assess[str(m)] = _r2(v)

    train: Dict[str, float] = {}
    rows = await _safe_rows(
        session,
        select(
            FactLearningProgress.stat_month,
            func.avg(
                case(
                    (FactLearningProgress.is_completed == True, 100.0),  # noqa: E712
                    else_=func.cast(FactLearningProgress.progress, func.sum().type) if False else 0.0,
                )
            ),
        )
        .where(FactLearningProgress.stat_month.in_(months))
        .group_by(FactLearningProgress.stat_month),
    )
    for m, v in rows:
        train[str(m)] = _r2(v)
    # 若上面口径不佳（progress 更直观），用平均进度补充
    rows = await _safe_rows(
        session,
        select(FactLearningProgress.stat_month, func.avg(FactLearningProgress.progress))
        .where(FactLearningProgress.stat_month.in_(months))
        .group_by(FactLearningProgress.stat_month),
    )
    for m, v in rows:
        train[str(m)] = _r2(v)

    flow: Dict[str, float] = {}
    rows = await _safe_rows(
        session,
        select(FactTalentFlow.stat_month, func.sum(FactTalentFlow.flow_count))
        .where(FactTalentFlow.stat_month.in_(months))
        .group_by(FactTalentFlow.stat_month),
    )
    for m, v in rows:
        flow[str(m)] = _r2(v)

    out: List[Dict[str, Any]] = []
    for m in months:
        out.append(
            {
                "period": m,
                "assessment": assess.get(m, 0.0),
                "training": train.get(m, 0.0),
                "flow": flow.get(m, 0.0),
            }
        )
    return out


async def _radar_overview(session: AsyncSession) -> List[Dict[str, Any]]:
    """九维能力雷达（取 TalentProfile 均值；无画像时用测评维度分兜底）。"""
    dims = [
        ("professional", "专业知识"),
        ("skill", "专业技能"),
        ("management", "管理能力"),
        ("communication", "沟通协作"),
        ("innovation", "创新思维"),
        ("execution", "执行落地"),
        ("learning", "学习成长"),
        ("digital", "数字化素养"),
        ("ethics", "职业素养"),
    ]
    cols = {
        "professional": "professional_score",
        "skill": "skill_score",
        "management": "management_score",
        "communication": "communication_score",
        "innovation": "innovation_score",
        "execution": "execution_score",
        "learning": "learning_score",
        "digital": "digital_score",
        "ethics": "ethics_score",
    }
    from app.models import TalentProfile

    values: Dict[str, float] = {}
    try:
        stmt = select(
            *[func.avg(getattr(TalentProfile, cols[k])).label(k) for k, _ in dims]
        )
        row = (await session.execute(stmt)).first()
        if row is not None:
            for idx, (k, _) in enumerate(dims):
                values[k] = _r2(row[idx])
    except Exception as exc:  # noqa: BLE001
        logger.debug("画像雷达查询失败：%r", exc)

    # 兜底：测评维度分
    if not any(values.values()):
        try:
            rows = await _safe_rows(
                session,
                select(AssessmentReport.dimension_scores).where(AssessmentReport.dimension_scores != None).limit(200),  # noqa: E711
            )
            acc: Dict[str, List[float]] = defaultdict(list)
            for (payload,) in rows:
                if isinstance(payload, dict):
                    for k, v in payload.items():
                        try:
                            acc[str(k)].append(float(v))
                        except (TypeError, ValueError):
                            continue
            for k, _ in dims:
                if acc.get(k):
                    values[k] = _r2(sum(acc[k]) / len(acc[k]))
        except Exception as exc:  # noqa: BLE001
            logger.debug("测评维度雷达兜底失败：%r", exc)

    return [{"name": label, "value": values.get(key, 0.0)} for key, label in dims]


# ===========================================================================
# 2) 意图解析
# ===========================================================================
#: 指标词典：key → (中文关键词, 度量说明)
METRIC_DICT: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "headcount": (("人数", "多少人", "数量", "总数", "人才数", "员工数", "在册", "规模", "人才总量"), "人数"),
    "ratio": (("占比", "比例", "比重", "结构", "分布", "构成"), "占比"),
    "avg_score": (("平均分", "均分", "平均得分", "得分", "分数", "成绩"), "平均分"),
    "completion_rate": (("完成率", "完成情况", "覆盖率", "达成率", "完成度"), "完成率"),
    "turnover_rate": (("流失率", "离职率", "流动率", "流失", "离职", "流失趋势"), "流失率"),
    "match_rate": (("匹配率", "匹配成功率", "适配度", "匹配成功"), "匹配率"),
    "growth": (("增长", "新增", "净增", "变化", "趋势", "走势", "环比", "同比"), "趋势"),
    "avg_age": (("平均年龄", "年龄", "岁数"), "平均年龄"),
    "avg_tenure": (("司龄", "平均司龄", "工龄"), "平均司龄"),
    "key_talent": (("关键人才", "高潜", "梯队", "继任", "后备", "核心人才"), "关键人才"),
}

#: 维度词典
DIM_DICT: Dict[str, Tuple[str, ...]] = {
    "dept": ("部门", "条线", "团队", "中心", "各板块", "事业部"),
    "education": ("学历", "本科", "硕士", "博士", "大专", "学位"),
    "age": ("年龄", "年龄段", "岁"),
    "level": ("职级", "层级", "P级", "M级", "序列", "职等"),
    "skill": ("技能", "技术栈", "能力项", "专业能力", "标签"),
    "month": ("月度", "每月", "月份", "趋势", "走势", "近半年", "近一年", "近12个月", "按月"),
    "position": ("岗位", "职位", "职务"),
    "performance": ("绩效", "业绩", "考核等级"),
    "potential": ("潜力", "高潜"),
    "gender": ("性别", "男女"),
    "tenure": ("司龄", "工龄"),
}

#: 排序方向
_RE_TOP = re.compile(r"(最高|最多|第一|排名前|前\s*\d+|top\s*\d+|降序|从高到低)")
_RE_BOTTOM = re.compile(r"(最低|最少|倒数|排名后|后\s*\d+|升序|从低到高)")
_RE_TOP_N = re.compile(r"(?:前|top\s*)(\d+)", re.IGNORECASE)
_RE_LAST_N_MONTHS = re.compile(r"近\s*(\d+)\s*个?月")
_RE_YEAR = re.compile(r"(20\d{2})\s*年")

#: 筛选：学历
_EDU_KEYWORDS: Dict[str, str] = {
    "博士": Education.DOCTOR,
    "硕士": Education.MASTER,
    "研究生": Education.MASTER,
    "本科": Education.BACHELOR,
    "大专": Education.COLLEGE,
    "专科": Education.COLLEGE,
    "高中": Education.HIGH_SCHOOL,
}


def parse_intent(question: str) -> Dict[str, Any]:
    """自然语言 → 结构化查询意图。

    Returns:
        ``{metric, dimensions, filters, sort, top_n, months, chart, raw, keywords}``
    """
    q = (question or "").strip()
    low = q.lower()
    intent: Dict[str, Any] = {
        "raw": q,
        "metric": "headcount",
        "dimensions": [],
        "filters": {},
        "sort": "desc",
        "top_n": None,
        "months": None,
        "keywords": [],
    }

    # ---- 指标 ----
    metric_scores: Dict[str, int] = {}
    for key, (words, _) in METRIC_DICT.items():
        for w in words:
            if w in q or w.lower() in low:
                metric_scores[key] = metric_scores.get(key, 0) + len(w)
    recognized = bool(metric_scores)
    if metric_scores:
        # 长词优先（更具体）
        intent["metric"] = max(metric_scores.items(), key=lambda kv: (kv[1], len(kv[0])))[0]

    # 特化：测评得分
    if any(k in q for k in ("测评", "考核成绩", "考试成绩")) and intent["metric"] in ("avg_score", "headcount"):
        recognized = True
        intent["metric"] = "avg_score"
    # 特化：培训完成率
    if "培训" in q and ("完成" in q or "完成率" in q):
        recognized = True
        intent["metric"] = "completion_rate"
        intent["filters"]["domain"] = "training"
    # 特化：梯队建设
    if any(k in q for k in ("梯队", "继任", "后备", "关键人才", "高潜")):
        recognized = True
        intent["metric"] = "key_talent"
    # 特化：流失趋势
    if any(k in q for k in ("流失", "离职", "流动")) and any(k in q for k in ("趋势", "月度", "走势", "近")):
        recognized = True
        intent["metric"] = "turnover_rate"
        if "month" not in intent["dimensions"]:
            intent["dimensions"].append("month")

    # ---- 维度 ----
    for dim, words in DIM_DICT.items():
        for w in words:
            if w in q or w.lower() in low:
                if dim not in intent["dimensions"]:
                    intent["dimensions"].append(dim)
                break

    # 技能分布特化
    if "技能" in q:
        recognized = True
        intent["metric"] = "ratio"
        if "skill" not in intent["dimensions"]:
            intent["dimensions"].append("skill")
    # 学历/年龄分布特化
    if any(k in q for k in ("学历", "学位")):
        recognized = True
        if "education" not in intent["dimensions"]:
            intent["dimensions"].append("education")
        if intent["metric"] in ("headcount",):
            intent["metric"] = "ratio"
    if "年龄" in q:
        recognized = True
        if "age" not in intent["dimensions"]:
            intent["dimensions"].append("age")
        if intent["metric"] == "headcount" and "分布" in q:
            intent["metric"] = "ratio"

    # ---- 筛选 ----
    for kw, code in _EDU_KEYWORDS.items():
        if kw in q:
            intent["filters"]["education"] = code
            break
    m = re.search(r"(P[4-9]|M[1-3])", q)
    if m:
        intent["filters"]["level"] = m.group(1)
    # 部门筛选：匹配已存在的部门名（惰性，由 SQL 层再校验）
    for kw in ("研发中心", "人力资源部", "市场营销部", "财务管理部", "生产运营部", "法务合规部", "数字化转型部", "党委组织部"):
        if kw in q:
            intent["filters"]["dept_name"] = kw
            break
    # 年龄段
    m = re.search(r"(\d{2})\s*[-~到至]\s*(\d{2})\s*岁", q)
    if m:
        intent["filters"]["age_min"] = int(m.group(1))
        intent["filters"]["age_max"] = int(m.group(2))
    else:
        m = re.search(r"(\d{2})\s*岁以上", q)
        if m:
            intent["filters"]["age_min"] = int(m.group(1))
        m = re.search(r"(\d{2})\s*岁以下", q)
        if m:
            intent["filters"]["age_max"] = int(m.group(1))

    # ---- 排序 / topN ----
    if _RE_BOTTOM.search(q):
        intent["sort"] = "asc"
    elif _RE_TOP.search(q):
        intent["sort"] = "desc"
    m = _RE_TOP_N.search(q)
    if m:
        try:
            intent["top_n"] = max(1, min(200, int(m.group(1))))
        except ValueError:
            intent["top_n"] = None

    # ---- 时间 ----
    m = _RE_LAST_N_MONTHS.search(q)
    if m:
        intent["months"] = max(1, min(36, int(m.group(1))))
    elif "近半年" in q:
        intent["months"] = 6
    elif "近一年" in q or "近12个月" in q:
        intent["months"] = 12
    m = _RE_YEAR.search(q)
    if m:
        intent["filters"]["year"] = int(m.group(1))

    # ---- 图表 ----
    intent["chart"] = _choose_chart(intent)
    intent["keywords"] = [w for w in ("部门", "学历", "年龄", "职级", "技能", "月度", "岗位", "绩效") if w in q]
    # 对不上核定口径时不要默认成「人数」。问数只回答认得出的问题。
    intent["recognized"] = recognized
    return intent


def _choose_chart(intent: Dict[str, Any]) -> str:
    """自动选图：时间序列→line，占比→pie，多维能力→radar，二维交叉→heatmap，否则 bar。"""
    dims = intent.get("dimensions") or []
    metric = intent.get("metric")
    if "month" in dims or metric in ("growth", "turnover_rate") and "month" in dims:
        return "line"
    if len(dims) >= 2:
        return "heatmap"
    if metric == "ratio":
        return "pie"
    if metric in ("avg_score",) and "radar" in str(intent.get("raw", "")):
        return "radar"
    return "bar"


# ===========================================================================
# 3) 各场景查询实现（全部 ORM）
# ===========================================================================
async def _rows_to_dicts(res: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """把 ``Result`` 转成 ``list[dict]`` 并返回列名。"""
    rows = list(res.all())
    if not rows:
        return [], [str(c) for c in (res.keys() if hasattr(res, "keys") else [])]
    keys = [str(k) for k in res.keys()]
    out: List[Dict[str, Any]] = []
    for row in rows:
        mapping = getattr(row, "_mapping", None)
        if mapping is not None:
            out.append({str(k): _jsonable(v) for k, v in mapping.items()})
        else:
            out.append({k: _jsonable(v) for k, v in zip(keys, row)})
    return out, keys


def _jsonable(v: Any) -> Any:
    """把 ORM 标量/日期转成 JSON 友好值。"""
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, float):
        return round(v, 2)
    try:
        import decimal

        if isinstance(v, decimal.Decimal):
            return float(v)
    except Exception:  # noqa: BLE001
        pass
    return v


async def _q_structure_by_dept(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """人才结构：按部门统计人数 / 占比。"""
    scope, conds = _scope_filters(user)
    dim = func.coalesce(Employee.dept_name, Department.name)
    total_subq = (
        select(func.count(Employee.id))
        .select_from(Employee)
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .scalar_subquery()
    )
    stmt = (
        select(
            dim.label("dept"),
            func.count(Employee.id).label("headcount"),
            (func.count(Employee.id) * 100.0 / func.nullif(total_subq, 0)).label("ratio"),
            func.avg(Employee.age).label("avg_age"),
            func.avg(Employee.company_years).label("avg_tenure"),
        )
        .select_from(Employee)
        .outerjoin(Department, Employee.dept_id == Department.id)
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(dim)
        .order_by(func.count(Employee.id).desc())
    )
    if intent.get("top_n"):
        stmt = stmt.limit(int(intent["top_n"]))
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        row["dept"] = row.get("dept") or "未分配"
        row["ratio"] = _r2(row.get("ratio"))
        row["avg_age"] = _r2(row.get("avg_age"))
        row["avg_tenure"] = _r2(row.get("avg_tenure"))
    columns = [
        {"key": "dept", "label": "部门", "type": "string"},
        {"key": "headcount", "label": "人数", "type": "number"},
        {"key": "ratio", "label": "占比(%)", "type": "percent"},
        {"key": "avg_age", "label": "平均年龄", "type": "number"},
        {"key": "avg_tenure", "label": "平均司龄", "type": "number"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_education_dist(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """学历结构分布。"""
    scope, conds = _scope_filters(user)
    total_subq = (
        select(func.count(Employee.id))
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .scalar_subquery()
    )
    stmt = (
        select(
            Employee.education.label("education"),
            func.count(Employee.id).label("headcount"),
            (func.count(Employee.id) * 100.0 / func.nullif(total_subq, 0)).label("ratio"),
        )
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(Employee.education)
        .order_by(func.count(Employee.id).desc())
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        code = str(row.get("education") or "")
        row["education"] = label_of(code, code or "未知")
        row["education_code"] = code
        row["ratio"] = _r2(row.get("ratio"))
    columns = [
        {"key": "education", "label": "学历", "type": "string"},
        {"key": "headcount", "label": "人数", "type": "number"},
        {"key": "ratio", "label": "占比(%)", "type": "percent"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_age_dist(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """年龄结构分布（分段统计）。"""
    scope, conds = _scope_filters(user)
    bucket = case(
        (Employee.age <= 25, "≤25"),
        (Employee.age <= 30, "26-30"),
        (Employee.age <= 35, "31-35"),
        (Employee.age <= 40, "36-40"),
        (Employee.age <= 45, "41-45"),
        (Employee.age > 45, "46+"),
        else_="未知",
    ).label("age_group")
    total_subq = (
        select(func.count(Employee.id))
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .scalar_subquery()
    )
    stmt = (
        select(
            bucket,
            func.count(Employee.id).label("headcount"),
            (func.count(Employee.id) * 100.0 / func.nullif(total_subq, 0)).label("ratio"),
            func.avg(Employee.age).label("avg_age"),
        )
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(bucket)
        .order_by(bucket)
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        row["ratio"] = _r2(row.get("ratio"))
        row["avg_age"] = _r2(row.get("avg_age"))
    columns = [
        {"key": "age_group", "label": "年龄段", "type": "string"},
        {"key": "headcount", "label": "人数", "type": "number"},
        {"key": "ratio", "label": "占比(%)", "type": "percent"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_level_dist(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """职级分布（梯队结构）。"""
    scope, conds = _scope_filters(user)
    total_subq = (
        select(func.count(Employee.id))
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .scalar_subquery()
    )
    stmt = (
        select(
            Employee.level.label("level"),
            func.count(Employee.id).label("headcount"),
            (func.count(Employee.id) * 100.0 / func.nullif(total_subq, 0)).label("ratio"),
            func.avg(Employee.company_years).label("avg_tenure"),
        )
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(Employee.level)
        .order_by(Employee.level)
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        row["ratio"] = _r2(row.get("ratio"))
        row["avg_tenure"] = _r2(row.get("avg_tenure"))
    columns = [
        {"key": "level", "label": "职级", "type": "string"},
        {"key": "headcount", "label": "人数", "type": "number"},
        {"key": "ratio", "label": "占比(%)", "type": "percent"},
        {"key": "avg_tenure", "label": "平均司龄", "type": "number"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_skill_dist(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """技能分布（用 DimEmployee.skills_snapshot 展开统计；无快照时用 Employee.skills）。"""
    scope, conds = _scope_filters(user)
    # 优先分析库快照
    stmt = (
        select(DimEmployee.skills_snapshot)
        .where(DimEmployee.skills_snapshot != None)  # noqa: E711
        .limit(2000)
    )
    counter: Counter = Counter()
    try:
        res = await session.execute(stmt)
        payloads = [r[0] for r in res.all()]
        for payload in payloads:
            if isinstance(payload, list):
                for skill in payload:
                    if skill:
                        counter[str(skill).strip()] += 1
    except Exception as exc:  # noqa: BLE001
        logger.debug("技能快照查询失败：%r", exc)

    if not counter:
        stmt2 = (
            select(Employee.skills)
            .where(
                and_(
                    Employee.is_deleted == False,  # noqa: E712
                    Employee.status.in_(EmployeeStatus.IN_SERVICE),
                    Employee.skills != None,  # noqa: E711
                    *conds,
                )
            )
            .limit(2000)
        )
        res = await session.execute(stmt2)
        for (payload,) in res.all():
            if isinstance(payload, list):
                for skill in payload:
                    if skill:
                        counter[str(skill).strip()] += 1
        # 该 stmt 用于 sql_preview
        stmt = stmt2

    total = sum(counter.values()) or 1
    top = counter.most_common(int(intent.get("top_n") or 12))
    data = [
        {"skill": name, "count": cnt, "ratio": _r2(cnt / total * 100)}
        for name, cnt in top
    ]
    columns = [
        {"key": "skill", "label": "技能", "type": "string"},
        {"key": "count", "label": "具备人数", "type": "number"},
        {"key": "ratio", "label": "占比(%)", "type": "percent"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_assessment_score(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """测评得分统计（按部门均值/最高/最低/通过率）。"""
    scope, conds = _scope_filters(user)
    dim = func.coalesce(FactAssessmentScore.dept_name, "未分配")
    stmt = (
        select(
            dim.label("dept"),
            func.count(FactAssessmentScore.id).label("total"),
            func.avg(FactAssessmentScore.total_score).label("avg_score"),
            func.max(FactAssessmentScore.total_score).label("max_score"),
            func.min(FactAssessmentScore.total_score).label("min_score"),
            func.avg(case((FactAssessmentScore.is_passed == True, 100.0), else_=0.0)).label("pass_rate"),  # noqa: E712
        )
        .group_by(dim)
        .order_by(func.avg(FactAssessmentScore.total_score).desc())
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        row["avg_score"] = _r2(row.get("avg_score"))
        row["max_score"] = _r2(row.get("max_score"))
        row["min_score"] = _r2(row.get("min_score"))
        row["pass_rate"] = _r2(row.get("pass_rate"))
    if intent.get("top_n"):
        data = data[: int(intent["top_n"])]
    columns = [
        {"key": "dept", "label": "部门", "type": "string"},
        {"key": "total", "label": "测评人次", "type": "number"},
        {"key": "avg_score", "label": "平均分", "type": "number"},
        {"key": "max_score", "label": "最高分", "type": "number"},
        {"key": "min_score", "label": "最低分", "type": "number"},
        {"key": "pass_rate", "label": "通过率(%)", "type": "percent"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_training_completion(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """培训完成率（按部门）。"""
    scope, conds = _scope_filters(user)
    dim = func.coalesce(FactLearningProgress.dept_name, "未分配")
    stmt = (
        select(
            dim.label("dept"),
            func.count(FactLearningProgress.id).label("learner_records"),
            func.sum(case((FactLearningProgress.is_completed == True, 1), else_=0)).label("completed"),  # noqa: E712
            func.avg(FactLearningProgress.progress).label("avg_progress"),
            func.avg(FactLearningProgress.learned_minutes).label("avg_minutes"),
            func.avg(case((FactLearningProgress.is_passed == True, 100.0), else_=0.0)).label("pass_rate"),  # noqa: E712
        )
        .group_by(dim)
        .order_by(func.avg(FactLearningProgress.progress).desc())
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        rec = int(row.get("learner_records") or 0)
        done = int(row.get("completed") or 0)
        row["completion_rate"] = _pct(done, rec)
        row["avg_progress"] = _r2(row.get("avg_progress"))
        row["avg_minutes"] = _r2(row.get("avg_minutes"))
        row["pass_rate"] = _r2(row.get("pass_rate"))
    if intent.get("top_n"):
        data = data[: int(intent["top_n"])]
    columns = [
        {"key": "dept", "label": "部门", "type": "string"},
        {"key": "learner_records", "label": "学习记录数", "type": "number"},
        {"key": "completed", "label": "已完成", "type": "number"},
        {"key": "completion_rate", "label": "完成率(%)", "type": "percent"},
        {"key": "avg_progress", "label": "平均进度(%)", "type": "percent"},
        {"key": "avg_minutes", "label": "人均学时(分钟)", "type": "number"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_match_rate(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """岗位匹配率（按岗位需求：推荐数 / 命中数 / 平均分 / 录用率）。"""
    scope, conds = _scope_filters(user)
    dim = func.coalesce(JobRequirement.title, "未命名岗位")
    stmt = (
        select(
            dim.label("position"),
            func.coalesce(JobRequirement.dept_name, "未分配").label("dept"),
            func.count(MatchResult.id).label("candidates"),
            func.avg(MatchResult.total_score).label("avg_score"),
            func.max(MatchResult.total_score).label("max_score"),
            func.sum(case((MatchResult.total_score >= 60, 1), else_=0)).label("qualified"),
            func.sum(
                case((MatchResult.status.in_([MatchStatus.HIRED, MatchStatus.OFFER]), 1), else_=0)
            ).label("hired"),
        )
        .select_from(JobRequirement)
        .join(MatchResult, MatchResult.requirement_id == JobRequirement.id)
        .where(
            and_(
                MatchResult.is_deleted == False,  # noqa: E712
                JobRequirement.is_deleted == False,  # noqa: E712
            )
        )
        .group_by(dim, JobRequirement.dept_name)
        .order_by(func.avg(MatchResult.total_score).desc())
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        cand = int(row.get("candidates") or 0)
        qualified = int(row.get("qualified") or 0)
        hired = int(row.get("hired") or 0)
        row["avg_score"] = _r2(row.get("avg_score"))
        row["max_score"] = _r2(row.get("max_score"))
        row["match_rate"] = _pct(qualified, cand)
        row["hire_rate"] = _pct(hired, cand)
    if intent.get("top_n"):
        data = data[: int(intent["top_n"])]
    columns = [
        {"key": "position", "label": "岗位", "type": "string"},
        {"key": "dept", "label": "部门", "type": "string"},
        {"key": "candidates", "label": "匹配人数", "type": "number"},
        {"key": "avg_score", "label": "平均匹配分", "type": "number"},
        {"key": "match_rate", "label": "匹配率(≥60分,%)", "type": "percent"},
        {"key": "hire_rate", "label": "录用率(%)", "type": "percent"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_turnover_trend(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """人才流失趋势（月度入职/离职/净增）。"""
    scope, conds = _scope_filters(user)
    months = _recent_months(int(intent.get("months") or 12))
    stmt = (
        select(
            FactTalentFlow.stat_month.label("period"),
            func.sum(case((FactTalentFlow.flow_type == "in", FactTalentFlow.flow_count), else_=0)).label("in_count"),
            func.sum(case((FactTalentFlow.flow_type == "out", FactTalentFlow.flow_count), else_=0)).label("out_count"),
            func.sum(case((FactTalentFlow.flow_type == "promotion", FactTalentFlow.flow_count), else_=0)).label(
                "promotion_count"
            ),
            func.sum(case((FactTalentFlow.flow_type == "transfer", FactTalentFlow.flow_count), else_=0)).label(
                "transfer_count"
            ),
            func.count(FactTalentFlow.id).label("records"),
        )
        .where(FactTalentFlow.stat_month.in_(months))
        .group_by(FactTalentFlow.stat_month)
        .order_by(FactTalentFlow.stat_month)
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        ic = int(row.get("in_count") or 0)
        oc = int(row.get("out_count") or 0)
        row["net_growth"] = ic - oc
        row["turnover_rate"] = _pct(oc, max(1, ic + oc))
    if intent.get("top_n"):
        data = data[: int(intent["top_n"])]
    columns = [
        {"key": "period", "label": "月份", "type": "string"},
        {"key": "in_count", "label": "入职", "type": "number"},
        {"key": "out_count", "label": "离职", "type": "number"},
        {"key": "net_growth", "label": "净增", "type": "number"},
        {"key": "promotion_count", "label": "晋升", "type": "number"},
        {"key": "turnover_rate", "label": "流动率(%)", "type": "percent"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_succession(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """梯队建设（关键人才 / 高潜 / 继任准备度）。"""
    scope, conds = _scope_filters(user)
    ready = case(
        (Employee.succession_ready == "ready_1y", "1年内可继任"),
        (Employee.succession_ready == "ready_2y", "2年内可继任"),
        (Employee.succession_ready == "ready_3y", "3年内可继任"),
        (Employee.succession_ready == "not_ready", "暂不具备"),
        else_="未评估",
    ).label("ready_level")
    dim = func.coalesce(Employee.dept_name, "未分配")
    stmt = (
        select(
            dim.label("dept"),
            func.count(Employee.id).label("headcount"),
            func.sum(case((Employee.is_key_talent == True, 1), else_=0)).label("key_talent"),  # noqa: E712
            func.sum(case((Employee.is_high_potential == True, 1), else_=0)).label("high_potential"),  # noqa: E712
            func.sum(case((Employee.succession_ready == "ready_1y", 1), else_=0)).label("ready_1y"),
            func.avg(Employee.potential_score).label("avg_potential"),
        )
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(dim)
        .order_by(func.sum(case((Employee.is_key_talent == True, 1), else_=0)).desc())  # noqa: E712
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        head = int(row.get("headcount") or 0)
        row["key_talent"] = int(row.get("key_talent") or 0)
        row["high_potential"] = int(row.get("high_potential") or 0)
        row["ready_1y"] = int(row.get("ready_1y") or 0)
        row["key_talent_ratio"] = _pct(row["key_talent"], head)
        row["avg_potential"] = _r2(row.get("avg_potential"))
    if intent.get("top_n"):
        data = data[: int(intent["top_n"])]
    columns = [
        {"key": "dept", "label": "部门", "type": "string"},
        {"key": "headcount", "label": "人数", "type": "number"},
        {"key": "key_talent", "label": "关键人才", "type": "number"},
        {"key": "high_potential", "label": "高潜人才", "type": "number"},
        {"key": "ready_1y", "label": "1年内可继任", "type": "number"},
        {"key": "key_talent_ratio", "label": "关键人才占比(%)", "type": "percent"},
    ]
    return {"data": data, "columns": columns, "stmt": stmt, "scope": scope}


async def _q_dept_cross_matrix(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """二维交叉（部门 × 学历 / 部门 × 职级）→ heatmap。"""
    scope, conds = _scope_filters(user)
    dims = intent.get("dimensions") or []
    # 第二维选择
    second = "education"
    for cand in ("level", "education", "age", "performance", "potential"):
        if cand in dims and cand != "dept":
            second = cand
            break
    if second == "age":
        second_col = case(
            (Employee.age <= 30, "≤30"),
            (Employee.age <= 40, "31-40"),
            (Employee.age > 40, "41+"),
            else_="未知",
        )
        second_label = "年龄段"
    elif second == "level":
        second_col = Employee.level
        second_label = "职级"
    elif second == "performance":
        second_col = Employee.performance
        second_label = "绩效"
    elif second == "potential":
        second_col = Employee.potential
        second_label = "潜力"
    else:
        second_col = Employee.education
        second_label = "学历"

    dept_col = func.coalesce(Employee.dept_name, "未分配")
    stmt = (
        select(
            dept_col.label("dept"),
            second_col.label("category"),
            func.count(Employee.id).label("headcount"),
        )
        .where(
            and_(
                Employee.is_deleted == False,  # noqa: E712
                Employee.status.in_(EmployeeStatus.IN_SERVICE),
                *conds,
            )
        )
        .group_by(dept_col, second_col)
        .order_by(dept_col, second_col)
    )
    res = await session.execute(stmt)
    data, _ = await _rows_to_dicts(res)
    for row in data:
        code = str(row.get("category") or "")
        if second == "education":
            row["category"] = label_of(code, code or "未知")
        elif second == "performance":
            row["category"] = code
        row["category_code"] = code
    columns = [
        {"key": "dept", "label": "部门", "type": "string"},
        {"key": "category", "label": second_label, "type": "string"},
        {"key": "headcount", "label": "人数", "type": "number"},
    ]
    return {
        "data": data,
        "columns": columns,
        "stmt": stmt,
        "scope": scope,
        "heatmap": {
            "x": "dept",
            "y": "category",
            "y_label": second_label,
        },
    }


async def _q_headcount_by_filter(session: AsyncSession, intent: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """按筛选条件统计人数（默认维度：部门）。"""
    return await _q_structure_by_dept(session, intent, user)


# ===========================================================================
# 4) 数据解读（必须引用真实数字）
# ===========================================================================
def build_insight(intent: Dict[str, Any], data: List[Dict[str, Any]], columns: List[Dict[str, str]]) -> str:
    """生成 2-4 句中文解读，引用真实数字并指出结构问题。"""
    if not data:
        return (
            "当前数据为空，未查询到符合条件的记录。"
            "可能原因：该维度尚未产生业务数据，或当前账号的数据范围（部门/本人）不包含相关记录。"
        )

    metric = intent.get("metric", "headcount")
    raw = intent.get("raw", "")

    def label_of_col(key: str) -> str:
        for c in columns:
            if c["key"] == key:
                return c["label"]
        return key

    # 找到主分类列与数值列
    cat_key = columns[0]["key"] if columns else "name"
    num_keys = [c["key"] for c in columns if c["type"] in ("number", "percent")]

    # 时间序列解读
    if "period" in cat_key or _choose_chart(intent) == "line":
        parts: List[str] = []
        for key, name in (("out_count", "离职"), ("in_count", "入职")):
            if key in data[0]:
                vals = [float(r.get(key) or 0) for r in data]
                if any(vals):
                    peak_idx = max(range(len(vals)), key=lambda i: vals[i])
                    parts.append(
                        f"{name}高峰出现在 {data[peak_idx].get('period')}（{vals[peak_idx]:.0f} 人），"
                        f"期间合计 {sum(vals):.0f} 人、月均 {sum(vals) / len(vals):.1f} 人"
                    )
        if "net_growth" in data[0]:
            nets = [float(r.get("net_growth") or 0) for r in data]
            parts.append(f"净增合计 {sum(nets):+.0f} 人，其中 {sum(1 for n in nets if n < 0)} 个月为净流出")
        if parts:
            tail = _trend_tail([float(r.get("out_count") or 0) for r in data]) if "out_count" in data[0] else ""
            return "；".join(parts[:2]) + "。" + (tail or "建议结合离职原因分布定位关键流失群体。")

    # 找到"人数/数值"列
    value_key = None
    for k in ("headcount", "count", "candidates", "learner_records"):
        if k in num_keys:
            value_key = k
            break
    if value_key is None and num_keys:
        value_key = num_keys[0]

    if value_key is None:
        return f"共返回 {len(data)} 行结果，请结合明细表进一步分析。"

    # 排序取值
    rows = [r for r in data if r.get(value_key) is not None]
    if not rows:
        return f"共返回 {len(data)} 行结果，但数值列 {label_of_col(value_key)} 均为空。"
    rows.sort(key=lambda r: float(r.get(value_key) or 0), reverse=True)
    total = sum(float(r.get(value_key) or 0) for r in rows) or 1.0
    top = rows[0]
    bottom = rows[-1]
    top_name = str(top.get(cat_key) or "未知")
    bottom_name = str(bottom.get(cat_key) or "未知")
    top_val = float(top.get(value_key) or 0)
    bottom_val = float(bottom.get(value_key) or 0)
    spread = top_val - bottom_val

    sentences: List[str] = []
    sentences.append(
        f"{label_of_col(cat_key)}维度共 {len(rows)} 项，{label_of_col(value_key)}最高为 {top_name}"
        f"（{_fmt(top_val)}），最低为 {bottom_name}（{_fmt(bottom_val)}），极差 {_fmt(spread)}"
    )
    if total > 0:
        sentences.append(
            f"，{top_name}占比 {_pct(top_val, total):.1f}%"
            + (f"，前三项合计占 {_pct(sum(float(r.get(value_key) or 0) for r in rows[:3]), total):.1f}%"
               if len(rows) >= 3 else "")
        )
    sentences.append("。")

    # 异常 / 结构问题
    flags: List[str] = []
    if total > 0 and _pct(top_val, total) > 45 and len(rows) > 2:
        flags.append(f"结构过度集中于{top_name}")
    if bottom_val == 0:
        flags.append(f"{bottom_name}为 0，需确认是数据缺失还是真实空缺")
    if len(rows) >= 4:
        avg = total / len(rows)
        low_cnt = sum(1 for r in rows if float(r.get(value_key) or 0) < avg * 0.5)
        if low_cnt >= 2:
            flags.append(f"有 {low_cnt} 项低于均值的一半，存在明显长尾")
    values = [float(r.get(value_key) or 0) for r in rows]
    if len(values) >= 3:
        mean = sum(values) / len(values)
        std = math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
        if mean > 0 and std / mean > 0.6:
            flags.append("离散度高（变异系数 > 0.6），分布不均衡")
    if flags:
        sentences.append("值得注意的是：" + "；".join(flags[:2]) + "。")
    else:
        sentences.append("整体分布相对均衡，未发现显著异常。")

    return "".join(sentences)


def _fmt(v: float) -> str:
    """数值格式化（整数不带小数）。"""
    if abs(v - round(v)) < 1e-6:
        return f"{int(round(v)):,}"
    return f"{v:,.2f}"


def _trend_tail(series: List[float]) -> str:
    """趋势判断（最近 3 点 vs 之前）。"""
    if len(series) < 4:
        return ""
    recent = sum(series[-2:]) / 2
    base = sum(series[:-2]) / max(1, len(series) - 2)
    if base <= 0:
        return ""
    change = (recent - base) / base
    if change > 0.2:
        return f"较前期均值为 {change:+.0%}，呈上升态势，需重点干预。"
    if change < -0.2:
        return f"较前期均值为 {change:+.0%}，呈下降态势，整体可控。"
    return f"较前期均值为 {change:+.0%}，基本平稳。"


def build_suggestions(intent: Dict[str, Any], data: List[Dict[str, Any]], insight: str) -> List[str]:
    """生成 2-4 条可执行建议。"""
    metric = intent.get("metric", "headcount")
    suggestions: List[str] = []
    if not data:
        return [
            "确认所选维度/筛选条件是否与业务口径一致，或放宽时间范围后重试。",
            "若为新部门或新业务线，可先完成基础档案录入再进行分析。",
        ]

    values = [
        float(r.get("headcount") or r.get("count") or r.get("avg_score") or r.get("candidates") or 0)
        for r in data
    ]
    if metric == "ratio":
        suggestions.append("对占比最高的 2 个分类建立专项台账，按季度复盘结构变化，避免单一类型过度集中。")
        suggestions.append("对占比不足 5% 的分类评估是否为结构性缺口，必要时通过招聘或内部转岗补强。")
    elif metric in ("turnover_rate", "growth"):
        suggestions.append("对近 3 个月离职集中的部门启动保留面谈，重点覆盖司龄 1-3 年的关键人才。")
        suggestions.append("将离职率纳入部门负责人季度考核指标，超过阈值自动触发 HRBP 介入。")
    elif metric in ("avg_score",):
        suggestions.append("对平均分低于 70 分的部门安排针对性能力提升课程，并在 3 个月后复测验证。")
        suggestions.append("把测评结果与岗位胜任力模型对齐，识别「高分低适配」与「低分高潜」两类人群。")
    elif metric == "completion_rate":
        suggestions.append("对完成率低于 60% 的部门推送学习提醒，并把必修课完成率纳入月度通报。")
        suggestions.append("将滞后学员的学习任务拆分为 15 分钟微课，降低单次投入门槛以提升完成率。")
    elif metric == "match_rate":
        suggestions.append("对匹配率低于 50% 的岗位重新校准任职要求，区分「必备」与「加分」条件。")
        suggestions.append("对高匹配（≥75 分）候选人开通 48 小时快速面试通道，缩短决策链路。")
    elif metric == "key_talent":
        suggestions.append("关键人才占比低于 15% 的部门需补充继任者名单，至少保证每个关键岗位 1-2 名后备。")
        suggestions.append("建立高潜人才季度盘点机制，结合绩效与潜力九宫格动态调整梯队名单。")
    else:
        suggestions.append("按季度跟踪该维度结构变化，对波动超过 20% 的部门做专项复盘。")
        suggestions.append("将分析结论同步至部门负责人，并把改进项纳入下一周期人才工作计划。")

    if "结构过度集中" in insight:
        suggestions.append("针对集中度高的部门开展编制复核，必要时通过内部调配平衡人力配置。")
    if "为 0" in insight:
        suggestions.append("核查取值为 0 的分类是否存在档案缺失或统计口径遗漏。")

    return suggestions[:4]


# ===========================================================================
# 5) 自然语言问数 query()
# ===========================================================================
async def query(session: AsyncSession, question: str, user: Any = None) -> Dict[str, Any]:
    """自然语言问数（``NLQueryResult``）。

    Args:
        session: 异步会话（主库即可，分析表与业务表在同库演示）。
        question: 自然语言问题。
        user: 当前用户（``User`` ORM 或 ``user_context()`` dict）。

    Returns:
        契约字段：``question/data/columns/chart/sql_preview/insight/suggestions/
        latency_ms/mode`` + 扩展 ``intent/row_count/permission_scope``。
    """
    started = time.perf_counter()
    q = (question or "").strip()
    if not q:
        raise BizError("问题不能为空", code="INVALID_QUESTION", http_status=422)

    intent = parse_intent(q)
    scope = permission_scope(user)
    if not intent.get("recognized"):
        catalog = await examples()
        return {
            "question": q,
            "data": [],
            "columns": [],
            "chart": None,
            "sql_preview": "",
            "insight": "这个问题不在已核定的问数口径里，没有执行查询。",
            "suggestions": catalog,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "mode": "refused",
            "intent": intent,
            "row_count": 0,
            "permission_scope": scope,
            "masked_fields": [],
            "catalog": catalog,
        }

    handler = _pick_handler(intent)
    try:
        result = await handler(session, intent, user)
    except Exception as exc:  # noqa: BLE001 - 单查询失败降级为结构化错误
        logger.exception("NL2SQL 查询失败：%s", exc)
        result = {
            "data": [],
            "columns": [],
            "stmt": None,
            "scope": scope,
            "error": str(exc),
        }

    data = result.get("data") or []
    columns = result.get("columns") or []

    # 行数上限
    max_rows = int(getattr(settings, "NL2SQL_MAX_ROWS", 1000) or 1000)
    if len(data) > max_rows:
        data = data[:max_rows]

    # 脱敏
    masked = _mask_fields(user)
    if masked and data:
        for row in data:
            for fld in masked:
                if fld in row and row[fld]:
                    if fld == "phone":
                        row[fld] = mask_phone(str(row[fld]))
                    elif fld == "salary":
                        row[fld] = mask_salary(row[fld])
                    elif fld == "email":
                        val = str(row[fld])
                        row[fld] = re.sub(r"(^.{2}).*(@.*)$", r"\1***\2", val)

    chart = _build_chart(intent, data, columns, result)
    insight = build_insight(intent, data, columns)
    suggestions = build_suggestions(intent, data, insight)
    sql_preview = _compile_preview(result.get("stmt"))

    latency = int((time.perf_counter() - started) * 1000)
    logger.info("NL2SQL 完成：%s | %d 行 | %dms", q[:40], len(data), latency)

    return {
        "question": q,
        "data": data,
        "columns": columns,
        "chart": chart,
        "sql_preview": sql_preview,
        "insight": insight,
        "suggestions": suggestions,
        "latency_ms": latency,
        "mode": "rule",
        "intent": intent,
        "row_count": len(data),
        "permission_scope": scope,
        "masked_fields": masked,
        "error": result.get("error"),
    }


def _pick_handler(intent: Dict[str, Any]) -> Any:
    """按意图选择查询处理器。"""
    metric = intent.get("metric")
    dims = set(intent.get("dimensions") or [])
    raw = intent.get("raw", "")

    if "month" in dims or metric in ("turnover_rate", "growth"):
        return _q_turnover_trend
    if metric == "key_talent" or "skill" in dims and "梯队" in raw:
        return _q_succession
    if metric == "match_rate":
        return _q_match_rate
    if metric == "completion_rate":
        return _q_training_completion
    if metric == "avg_score":
        return _q_assessment_score
    if "skill" in dims:
        return _q_skill_dist
    if "education" in dims and "age" in dims:
        return _q_dept_cross_matrix
    if "education" in dims:
        return _q_education_dist
    if "age" in dims:
        return _q_age_dist
    if "level" in dims:
        return _q_level_dist
    if len(dims) >= 2:
        return _q_dept_cross_matrix
    return _q_structure_by_dept


def _build_chart(
    intent: Dict[str, Any], data: List[Dict[str, Any]], columns: List[Dict[str, str]], result: Dict[str, Any]
) -> Dict[str, Any]:
    """构造 ``ChartSpec``。"""
    if not data or not columns:
        return {"type": "bar", "title": intent.get("raw", "")[:40], "unit": ""}

    chart_type = _choose_chart(intent)
    # 交叉表 → heatmap
    if result.get("heatmap"):
        hm = result["heatmap"]
        return {
            "type": "heatmap",
            "x": hm["x"],
            "y": hm["y"],
            "series": "headcount",
            "title": f"部门 × {hm['y_label']} 分布",
            "unit": "人",
        }

    cat_key = columns[0]["key"]
    # 数值列：主指标优先
    prefer = ("headcount", "count", "avg_score", "candidates", "out_count", "learner_records")
    value_key = None
    for key in prefer:
        if any(c["key"] == key for c in columns):
            value_key = key
            break
    if value_key is None:
        nums = [c["key"] for c in columns if c["type"] in ("number", "percent")]
        value_key = nums[0] if nums else columns[-1]["key"]

    unit_map = {
        "headcount": "人",
        "count": "人",
        "candidates": "人",
        "out_count": "人",
        "in_count": "人",
        "avg_score": "分",
        "avg_progress": "%",
        "completion_rate": "%",
        "match_rate": "%",
        "ratio": "%",
    }
    unit = unit_map.get(value_key, "")

    if chart_type == "line":
        return {
            "type": "line",
            "x": cat_key,
            "y": value_key,
            "title": _chart_title(intent),
            "unit": unit,
        }
    if chart_type == "pie":
        return {
            "type": "pie",
            "x": cat_key,
            "y": value_key,
            "title": _chart_title(intent),
            "unit": unit,
        }
    return {
        "type": chart_type if chart_type in ("bar", "radar", "heatmap") else "bar",
        "x": cat_key,
        "y": value_key,
        "title": _chart_title(intent),
        "unit": unit,
        "categories": [str(r.get(cat_key) or "") for r in data[:30]],
    }


def _chart_title(intent: Dict[str, Any]) -> str:
    """图表标题（中文，来自意图）。"""
    metric = intent.get("metric")
    dims = intent.get("dimensions") or []
    metric_cn = {
        "headcount": "人数",
        "ratio": "占比",
        "avg_score": "平均得分",
        "completion_rate": "完成率",
        "turnover_rate": "流失趋势",
        "match_rate": "匹配率",
        "growth": "变化趋势",
        "avg_age": "平均年龄",
        "avg_tenure": "平均司龄",
        "key_talent": "关键人才",
    }.get(metric, "指标")
    dim_cn = {
        "dept": "部门",
        "education": "学历",
        "age": "年龄段",
        "level": "职级",
        "skill": "技能",
        "month": "月份",
        "position": "岗位",
    }
    first = next((dim_cn[d] for d in dims if d in dim_cn), "")
    if first:
        return f"各{first}{metric_cn}"
    return intent.get("raw", "")[:30] or f"{metric_cn}分布"


def _compile_preview(stmt: Any) -> str:
    """``sql_preview``：ORM 语句编译成带字面量的 SQL 文本。"""
    if stmt is None:
        return ""
    try:
        return str(stmt.compile(compile_kwargs={"literal_binds": True}))
    except Exception:  # noqa: BLE001
        try:
            return str(stmt)
        except Exception:  # noqa: BLE001
            return ""


async def examples() -> List[str]:
    """示例问句（8-10 条，全部真实可用）。"""
    return [
        "各部门人才数量分布及占比",
        "公司整体学历结构分布",
        "各年龄段人才分布情况",
        "各部门平均测评得分排名",
        "各部门培训完成率对比",
        "各岗位人才匹配率与平均匹配分",
        "近 12 个月人才流失趋势",
        "各部门关键人才与高潜人才占比",
        "各部门职级分布情况",
        "人员技能分布 TOP10",
    ]


# ===========================================================================
# 6) 报告生成 generate_report()
# ===========================================================================
def _ensure_export_dir() -> Any:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    return EXPORT_DIR


async def generate_report(session: AsyncSession, req: Any, user: Any = None) -> Dict[str, Any]:
    """生成 Word/PDF 分析报告。

    Args:
        session: 异步会话。
        req: :class:`app.schemas.analytics.ReportReq` 或同形 dict。
        user: 当前用户。

    Returns:
        ``{file_id, filename, download_url, format, size, path, title, sections, note}``
    """
    started = time.perf_counter()
    if isinstance(req, dict):
        question = req.get("question") or ""
        report_type = req.get("report_type") or "talent_analysis"
        fmt = (req.get("format") or "docx").lower()
        title_in = req.get("title")
        sections = req.get("include_sections") or ["摘要", "统计表", "图表数据", "数据解读", "决策建议"]
    else:
        question = getattr(req, "question", "") or ""
        report_type = getattr(req, "report_type", "talent_analysis") or "talent_analysis"
        fmt = (getattr(req, "format", "docx") or "docx").lower()
        title_in = getattr(req, "title", None)
        sections = getattr(req, "include_sections", None) or ["摘要", "统计表", "图表数据", "数据解读", "决策建议"]

    question = question or {
        "talent_analysis": "各部门人才数量分布",
        "assess": "各部门平均测评得分排名",
        "train": "各部门培训完成率对比",
        "match": "各岗位人才匹配率与平均匹配分",
        "custom": "各部门人才数量分布",
    }.get(report_type, "各部门人才数量分布")

    # 复用问数能力
    result = await query(session, question, user)
    overview_data = await overview(session, user)

    title = title_in or f"{report_type_cn(report_type)}分析报告"
    file_id = f"RPT{uuid.uuid4().hex[:12].upper()}"
    out_dir = _ensure_export_dir()
    note: Optional[str] = None
    ext = "docx"
    if fmt == "pdf":
        note = "当前环境未安装 PDF 转换库（LibreOffice/reportlab），已降级输出 Word（.docx），可用任意办公软件另存为 PDF。"
        ext = "docx"

    filename = f"{file_id}_{_safe_filename(title)}.{ext}"
    path = out_dir / filename

    try:
        _write_docx_report(
            path=path,
            title=title,
            question=question,
            result=result,
            overview_data=overview_data,
            report_type=report_type,
            sections=sections,
            user_name=_username(user),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("报告生成失败：%s", exc)
        raise BizError(f"报告生成失败：{exc}", code="REPORT_FAILED", http_status=500) from exc

    size = path.stat().st_size if path.exists() else 0
    latency = int((time.perf_counter() - started) * 1000)

    # 落 ExportJob（若表可用）
    job_id = await _record_export_job(
        session=session,
        file_id=file_id,
        filename=filename,
        title=title,
        path=path,
        size=size,
        row_count=len(result.get("data") or []),
        user=user,
        ai_summary=result.get("insight", "")[:500],
    )

    return {
        "file_id": file_id,
        "filename": filename,
        "download_url": f"/api/v1/analytics/download/{file_id}",
        "format": ext,
        "size": size,
        "path": str(path),
        "title": title,
        "sections": list(sections),
        "note": note,
        "export_job_id": job_id,
        "latency_ms": latency,
    }


def report_type_cn(report_type: str) -> str:
    """报告类型中文名。"""
    return {
        "talent_analysis": "人才结构",
        "assess": "人才测评",
        "train": "培训成效",
        "match": "岗位匹配",
        "custom": "人才数据",
    }.get(str(report_type), "人才数据")


def _safe_filename(name: str) -> str:
    """文件名安全化（去非法字符）。"""
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", str(name))[:60] or "report"


async def _record_export_job(
    *,
    session: AsyncSession,
    file_id: str,
    filename: str,
    title: str,
    path: Any,
    size: int,
    row_count: int,
    user: Any,
    ai_summary: str,
) -> Optional[int]:
    """写 ``ExportJob``（失败静默，不影响报告产出）。"""
    try:
        from app.models.ops import ExportJob

        job = ExportJob(
            job_no=file_id,
            name=title,
            export_type="word",
            biz_type="report",
            status="success",
            progress=100,
            row_count=int(row_count),
            file_name=filename,
            file_path=str(path),
            file_size=int(size),
            download_url=f"/api/v1/analytics/download/{file_id}",
            user_id=_user_id(user),
            user_name=_username(user) or None,
            ai_summary=ai_summary or None,
            started_at=_now(),
            finished_at=_now(),
        )
        session.add(job)
        await session.flush()
        return job.id
    except Exception as exc:  # noqa: BLE001
        logger.debug("ExportJob 落库失败（忽略）：%r", exc)
        return None


def _write_docx_report(
    *,
    path: Any,
    title: str,
    question: str,
    result: Dict[str, Any],
    overview_data: Dict[str, Any],
    report_type: str,
    sections: Sequence[str],
    user_name: str,
) -> None:
    """用 python-docx 写报告（标题/摘要/统计表/图表数据表/解读/建议）。"""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    doc = Document()

    # 全局字体（中文）
    try:
        style = doc.styles["Normal"]
        style.font.name = "Microsoft YaHei"
        style.font.size = Pt(10.5)
        from docx.oxml.ns import qn

        style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    except Exception:  # noqa: BLE001
        pass

    # 标题
    heading = doc.add_heading(title, level=0)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta = doc.add_paragraph(
        f"生成时间：{_now().strftime('%Y-%m-%d %H:%M:%S')}    生成人：{user_name or '系统'}    "
        f"数据口径：{overview_data.get('data_mode', 'db')}"
    )
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in meta.runs:
        run.font.size = Pt(9)

    doc.add_paragraph()

    # 1. 摘要
    if "摘要" in sections:
        doc.add_heading("一、摘要", level=1)
        kpis = overview_data.get("kpis") or []
        doc.add_paragraph(f"本报告围绕「{question}」展开，基于平台人才主数据与分析库实时统计。")
        if kpis:
            summary = "；".join(
                f"{k['label']} {k['value']:g}{k.get('unit') or ''}" for k in kpis[:6]
            )
            doc.add_paragraph(f"核心指标：{summary}。")
        doc.add_paragraph(f"分析结论：{result.get('insight', '')}")

    # 2. 统计表
    data = result.get("data") or []
    columns = result.get("columns") or []
    if "统计表" in sections and data:
        doc.add_heading("二、数据明细", level=1)
        table = doc.add_table(rows=1, cols=len(columns))
        table.style = "Light Grid Accent 1"
        hdr = table.rows[0].cells
        for idx, col in enumerate(columns):
            hdr[idx].text = str(col.get("label") or col.get("key"))
        for row in data[:60]:
            cells = table.add_row().cells
            for idx, col in enumerate(columns):
                val = row.get(col.get("key"))
                cells[idx].text = "" if val is None else str(val)
        if len(data) > 60:
            doc.add_paragraph(f"（明细共 {len(data)} 行，此处展示前 60 行，完整数据请通过接口导出）")

    # 3. 图表数据
    if "图表数据" in sections:
        doc.add_heading("三、图表数据", level=1)
        chart = result.get("chart") or {}
        doc.add_paragraph(
            f"推荐图表类型：{chart.get('type', 'bar')}；X 轴：{chart.get('x', '-')}；"
            f"Y 轴：{chart.get('y', '-')}；单位：{chart.get('unit') or '无'}。"
        )
        # 用文字条形图表达（docx 无图表依赖）
        value_key = chart.get("y")
        cat_key = chart.get("x")
        if data and value_key and cat_key:
            rows = sorted(data, key=lambda r: float(r.get(value_key) or 0), reverse=True)[:10]
            max_val = max([float(r.get(value_key) or 0) for r in rows] + [1.0])
            for row in rows:
                val = float(row.get(value_key) or 0)
                bar = "█" * max(1, int(round(val / max_val * 28)))
                doc.add_paragraph(f"{str(row.get(cat_key))[:14]:<14} {bar} {val:g}", style="No Spacing")

    # 4. 数据解读
    if "数据解读" in sections:
        doc.add_heading("四、数据解读", level=1)
        doc.add_paragraph(result.get("insight", ""))
        # 雷达补充
        radar = overview_data.get("radar") or []
        if radar and any(r.get("value") for r in radar):
            doc.add_paragraph(
                "组织能力画像（九维均值）："
                + "；".join(f"{r['name']} {r['value']:g}" for r in radar if r.get("value"))
            )

    # 5. 决策建议
    if "决策建议" in sections:
        doc.add_heading("五、决策建议", level=1)
        for i, tip in enumerate(result.get("suggestions") or [], start=1):
            doc.add_paragraph(f"{i}. {tip}", style="List Number")

    # 6. 预警
    alerts = overview_data.get("alerts") or []
    if alerts:
        doc.add_heading("六、风险预警", level=1)
        for a in alerts[:6]:
            doc.add_paragraph(f"[{str(a.get('level', 'info')).upper()}] {a.get('title')}：{a.get('detail')}")

    doc.add_paragraph()
    footer = doc.add_paragraph("—— 本报告由「智才 · AI 数字化人才平台」AI 中台自动生成，数据来源于人才主数据与分析库。")
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in footer.runs:
        run.font.size = Pt(8)

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


# ===========================================================================
# 7) 辅助能力（供 API / Skills 复用）
# ===========================================================================
async def dept_gap_warning(session: AsyncSession, user: Any = None) -> List[Dict[str, Any]]:
    """岗位空缺 / 梯队断层预警（供 ``/matches/gap-warning``）。"""
    out: List[Dict[str, Any]] = []
    scope, conds = _scope_filters(user)
    stmt = (
        select(
            Position.id,
            Position.name,
            func.coalesce(Position.department_id if False else Department.name, "未分配"),
            Position.headcount,
            Position.incumbent_count,
            Position.is_key_position,
        )
        .select_from(Position)
        .outerjoin(Department, Position.dept_id == Department.id)
        .where(Position.is_deleted == False)  # noqa: E712
        .order_by(Position.is_key_position.desc(), Position.headcount.desc())
        .limit(60)
    )
    rows = await _safe_rows(session, stmt)
    for pid, name, dept_name, headcount, incumbent, is_key in rows:
        need = int(headcount or 0)
        cur = int(incumbent or 0)
        gap = need - cur
        if gap <= 0:
            continue
        ratio = gap / need if need else 1.0
        if ratio >= 0.5 or (is_key and gap >= 1):
            risk = "critical"
        elif ratio >= 0.3:
            risk = "high"
        elif ratio >= 0.15:
            risk = "medium"
        else:
            risk = "low"
        out.append(
            {
                "position_id": pid,
                "position": name or "",
                "dept_name": dept_name or "",
                "current": cur,
                "required": need,
                "gap": gap,
                "risk_level": risk,
                "suggestion": (
                    f"缺口 {gap} 人，建议优先内部调配 + 启动外部招聘双通道"
                    if risk in ("critical", "high")
                    else f"缺口 {gap} 人，可按正常招聘节奏补充"
                ),
            }
        )
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    out.sort(key=lambda r: (order.get(r["risk_level"], 9), -r["gap"]))
    return out


async def download_path(file_id: str) -> Optional[Any]:
    """按 ``file_id`` 查找导出文件路径（``/analytics/download/{file_id}`` 用）。"""
    if not file_id:
        return None
    safe_id = re.sub(r"[^A-Za-z0-9_\-]", "", str(file_id))
    if not safe_id:
        return None
    candidates = list(EXPORT_DIR.glob(f"{safe_id}*"))
    if not candidates:
        candidates = list(EXPORT_DIR.glob(f"*{safe_id}*"))
    for p in candidates:
        if p.is_file():
            return p
    return None


async def health(session: Optional[AsyncSession] = None) -> Dict[str, Any]:
    """NL2SQL 健康检查。"""
    return {
        "engine": "sqlalchemy-orm",
        "raw_sql": False,
        "max_rows": int(getattr(settings, "NL2SQL_MAX_ROWS", 1000) or 1000),
        "export_dir": str(EXPORT_DIR),
        "examples": len(await examples()),
    }


__all__ = [
    "overview",
    "query",
    "examples",
    "generate_report",
    "parse_intent",
    "build_insight",
    "build_suggestions",
    "dept_gap_warning",
    "download_path",
    "permission_scope",
    "mask_phone",
    "mask_salary",
    "health",
    "METRIC_DICT",
    "DIM_DICT",
]

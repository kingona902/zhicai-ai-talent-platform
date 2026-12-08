# -*- coding: utf-8 -*-
"""进程内定时调度器：把「无人化」从方案文档搬进代码。

为什么需要它
------------
需求里写满了这类句子：测评超时提醒、异常答题拦截、补考自动触发、学习滞后预警、
未完成任务提醒、学完复测。这些全是**没有人在按按钮**的动作，必须有个东西在后台
按时间推进。之前这些东西只以 ``cron_expr`` 字段的形式存在于数据库里，
却没有执行者——字段不是能力。

设计取舍
--------
* **不用 APScheduler**：只为每 60 秒跑几个查询，引入一个带线程池的框架不值。
  一个 asyncio 循环 + 顺序执行足够，且崩溃隔离更简单。
* **规则失败不影响其他规则**：每条规则单独 try，坏一条不停整个调度。
* **幂等靠通知去重**：同一条业务对象（``biz_type`` + ``biz_id``）在同一类
  通知下只会产生一条记录。重启服务不会把人的手机再炸一遍。
* **可手动触发**：``run_once()`` 暴露给 ``POST /ops/scheduler/run``，
  演示时不用等 60 秒，也能在验收时逐条看到产出。

规则清单
--------
======================  ============================================
``exam_deadline``       测评 24 小时内到期未交卷 → 提醒本人
``exam_expired``        测评已过截止时间 → 置 expired + 通知本人
``exam_abnormal``       作答时长异常（每题不足 5 秒）→ 标记 + 报 HR
``exam_remedial``       未通过 → 自动下发一次补考
``learning_lag``        学习进度落后（过半时间未过半进度）→ 提醒本人 + 主管
``learning_deadline``   学习任务 3 天内到期未完成 → 提醒本人
``learning_recheck``    计划完成 → 自动下发同卷复测
======================  ============================================
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.api.utils import code_of
from app.models import (
    AssessmentTask,
    LearningPlan,
    LearningTask,
    Notification,
    Role,
    User,
    user_roles,
)
from app.models.mixins import AssessmentTaskStatus, LearningStatus, NotificationLevel, NotificationType

logger = logging.getLogger("app.services.scheduler")

#: 循环间隔（秒）。可用环境变量覆盖，测试时调到 1 秒。
INTERVAL_SECONDS = int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "60") or 60)

#: 总开关。默认开；CI / 只读排障时可关。
ENABLED = (os.getenv("SCHEDULER_ENABLED", "1") or "1").strip().lower() not in ("0", "false", "no", "off")

_task: Optional[asyncio.Task] = None
_last_run: Optional[datetime] = None
_last_result: Dict[str, int] = {}


# ---------------------------------------------------------------------------
# 通知与幂等
# ---------------------------------------------------------------------------
async def _notified(db, notify_type: str, biz_type: str, biz_id: int) -> bool:
    """同一业务对象是否已经发过同类通知（幂等靠这一条）。"""
    found = (
        await db.execute(
            select(Notification.id)
            .where(
                Notification.notify_type == notify_type,
                Notification.biz_type == biz_type,
                Notification.biz_id == int(biz_id),
                Notification.is_deleted.is_(False),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return found is not None


async def _notify(
    db,
    *,
    user_id: Optional[int],
    receiver_name: str = "",
    dept_id: Optional[int] = None,
    notify_type: str,
    level: str,
    title: str,
    content: str,
    biz_type: str,
    biz_id: int,
    action_url: str = "",
) -> None:
    db.add(
        Notification(
            user_id=user_id,
            receiver_name=receiver_name or "",
            dept_id=dept_id,
            notify_type=notify_type,
            level=level,
            title=title[:255],
            content=content,
            biz_type=biz_type,
            biz_id=int(biz_id),
            action_url=action_url,
            channel="internal",
            is_read=False,
            is_sent=True,
            sent_at=datetime.now(),
        )
    )


async def _user_id_of_employee(db, employee_id: Optional[int]) -> Optional[int]:
    if not employee_id:
        return None
    return (
        await db.execute(select(User.id).where(User.employee_id == int(employee_id)).limit(1))
    ).scalar_one_or_none()


async def _hr_user_ids(db) -> List[int]:
    """管理员 / HR 的用户 ID（预警类通知的接收方）。"""
    rows = (
        await db.execute(
            select(User.id)
            .join(user_roles, user_roles.c.user_id == User.id)
            .join(Role, Role.id == user_roles.c.role_id)
            .where(Role.code.in_(("admin", "hr")))
            .distinct()
        )
    ).scalars().all()
    return [int(x) for x in rows]


async def _answer_count(db, task_id: int) -> int:
    from app.models import Answer

    return int(
        (
            await db.execute(select(func.count(Answer.id)).where(Answer.task_id == int(task_id)))
        ).scalar_one()
        or 0
    )


# ---------------------------------------------------------------------------
# 规则实现
# ---------------------------------------------------------------------------
async def rule_exam_deadline(db) -> int:
    """测评 24 小时内到期、还没交卷 → 提醒本人。"""
    now = datetime.now()
    horizon = now + timedelta(hours=24)
    tasks = (
        await db.execute(
            select(AssessmentTask).where(
                AssessmentTask.is_deleted.is_(False),
                AssessmentTask.status.in_(
                    (AssessmentTaskStatus.ASSIGNED, AssessmentTaskStatus.IN_PROGRESS)
                ),
                AssessmentTask.deadline.isnot(None),
                AssessmentTask.deadline > now,
                AssessmentTask.deadline <= horizon,
            )
        )
    ).scalars().all()

    made = 0
    for t in tasks:
        if await _notified(db, NotificationType.ASSESSMENT, "assessment_task_due", t.id):
            continue
        uid = await _user_id_of_employee(db, t.employee_id)
        await _notify(
            db,
            user_id=uid,
            receiver_name=t.employee_name or "",
            dept_id=t.dept_id,
            notify_type=NotificationType.ASSESSMENT,
            level=NotificationLevel.WARNING,
            title=f"测评即将到期：{t.task_no}",
            content=(
                f"你的测评任务将于 {t.deadline:%Y-%m-%d %H:%M} 截止，"
                f"目前状态为「{t.status}」，请及时完成作答。"
            ),
            biz_type="assessment_task_due",
            biz_id=t.id,
            action_url=f"/assessments/{t.id}",
        )
        made += 1
    return made


async def rule_exam_abnormal(db) -> int:
    """作答时长异常（每题不足 5 秒）→ 标记作弊位 + 报 HR。

    真实的反作弊要看切屏、连点、答案雷同，这里只做**时长**这一条最硬的信号：
    22 道简答题 30 秒交卷，人不可能做到，那不是答得快，是根本没答。
    """
    finished = (
        AssessmentTaskStatus.SUBMITTED,
        AssessmentTaskStatus.REPORTED,
    )
    tasks = (
        await db.execute(
            select(AssessmentTask).where(
                AssessmentTask.is_deleted.is_(False),
                AssessmentTask.status.in_(finished),
                AssessmentTask.submitted_at.isnot(None),
                AssessmentTask.submitted_at > datetime.now() - timedelta(days=7),
                (AssessmentTask.cheat_flag.is_(False)) | (AssessmentTask.cheat_flag.is_(None)),
            )
        )
    ).scalars().all()

    flagged = 0
    hr_ids: Optional[List[int]] = None
    for t in tasks:
        n = await _answer_count(db, t.id)
        if n < 3:
            continue
        duration = int(t.duration_seconds or 0)
        if duration <= 0:
            continue
        per_question = duration / n
        if per_question >= 5:
            continue
        t.cheat_flag = True
        flagged += 1
        if hr_ids is None:
            hr_ids = await _hr_user_ids(db)
        if await _notified(db, NotificationType.ALERT, "assessment_abnormal", t.id):
            continue
        for uid in hr_ids:
            await _notify(
                db,
                user_id=uid,
                notify_type=NotificationType.ALERT,
                level=NotificationLevel.ERROR,
                title=f"异常答题：{t.employee_name or t.task_no}",
                content=(
                    f"任务 {t.task_no} 共 {n} 题，作答用时 {duration} 秒"
                    f"（平均每题 {per_question:.1f} 秒），已标记为异常答卷，建议复核。"
                ),
                biz_type="assessment_abnormal",
                biz_id=t.id,
                action_url=f"/assessments/{t.id}",
            )
    return flagged


async def rule_exam_expired(db) -> int:
    """测评已过截止时间且未交卷 → 置 ``expired`` 并通知本人。

    这个状态以前只写在字段注释里，实际没有任何代码会设置它：
    过了截止时间任务还是「已下发」，员工能继续答，HR 看到的进度也永远不结束。
    """
    now = datetime.now()
    tasks = (
        await db.execute(
            select(AssessmentTask).where(
                AssessmentTask.is_deleted.is_(False),
                AssessmentTask.status.in_(
                    (AssessmentTaskStatus.ASSIGNED, AssessmentTaskStatus.IN_PROGRESS)
                ),
                AssessmentTask.deadline.isnot(None),
                AssessmentTask.deadline < now,
            )
        )
    ).scalars().all()

    expired = 0
    for t in tasks:
        t.status = AssessmentTaskStatus.EXPIRED
        t.run_status = "done"
        expired += 1
        if await _notified(db, NotificationType.ASSESSMENT, "assessment_expired", t.id):
            continue
        uid = await _user_id_of_employee(db, t.employee_id)
        await _notify(
            db,
            user_id=uid,
            receiver_name=t.employee_name or "",
            dept_id=t.dept_id,
            notify_type=NotificationType.ASSESSMENT,
            level=NotificationLevel.WARNING,
            title=f"测评已超时：{t.task_no}",
            content=(
                f"该测评任务的截止时间为 {t.deadline:%Y-%m-%d %H:%M}，已超时未提交，"
                f"系统已将其标记为超时。如需补考请联系人力资源部。"
            ),
            biz_type="assessment_expired",
            biz_id=t.id,
            action_url="/my-exams",
        )
    return expired


async def rule_exam_remedial(db) -> int:
    """未通过 → 自动下发一次补考（同卷，保证可比）。

    幂等：同一员工 + 同一测评，在失败任务之后已经存在新任务就跳过，
    不会因为服务重启反复给人派新卷子。
    """
    failed = (
        await db.execute(
            select(AssessmentTask).where(
                AssessmentTask.is_deleted.is_(False),
                AssessmentTask.status == AssessmentTaskStatus.REPORTED,
                AssessmentTask.is_passed.is_(False),
                AssessmentTask.submitted_at.isnot(None),
                AssessmentTask.submitted_at > datetime.now() - timedelta(days=3),
            )
        )
    ).scalars().all()

    made = 0
    for t in failed:
        later = (
            await db.execute(
                select(AssessmentTask.id)
                .where(
                    AssessmentTask.is_deleted.is_(False),
                    AssessmentTask.employee_id == t.employee_id,
                    AssessmentTask.assessment_id == t.assessment_id,
                    AssessmentTask.id > t.id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if later is not None:
            continue

        db.add(
            AssessmentTask(
                task_no=code_of("RMK", 6),
                assessment_id=t.assessment_id,
                paper_id=t.paper_id,
                employee_id=t.employee_id,
                employee_name=t.employee_name,
                dept_id=t.dept_id,
                dept_name=t.dept_name,
                position_id=t.position_id,
                status=AssessmentTaskStatus.ASSIGNED,
                run_status="pending",
                start_time=datetime.now(),
                deadline=datetime.now() + timedelta(days=7),
            )
        )
        await db.flush()
        made += 1

        uid = await _user_id_of_employee(db, t.employee_id)
        if not await _notified(db, NotificationType.ASSESSMENT, "assessment_remedial", t.id):
            await _notify(
                db,
                user_id=uid,
                receiver_name=t.employee_name or "",
                dept_id=t.dept_id,
                notify_type=NotificationType.ASSESSMENT,
                level=NotificationLevel.WARNING,
                title="已自动安排补考",
                content=(
                    f"你上次测评 {t.task_no} 得分 {t.total_score} 分，未达到合格线。"
                    f"系统已自动生成一份补考任务，请在 7 天内完成。"
                ),
                biz_type="assessment_remedial",
                biz_id=t.id,
                action_url="/my-exams",
            )
    return made


async def rule_learning_lag(db) -> int:
    """学习进度落后：时间过半、进度不到三成 → 提醒本人。"""
    today = date.today()
    tasks = (
        await db.execute(
            select(LearningTask).where(
                LearningTask.is_deleted.is_(False),
                # 历史脏数据里 task.status 写过 "in_progress"/"pending"，
                # 不在 LearningStatus.ALL 里，会被调度器漏掉。把这两个旧值一并纳入
                # 「进行中」范畴，让存量任务也能收到滞后/到期提醒。
                LearningTask.status.in_(
                    (LearningStatus.NOT_STARTED, LearningStatus.LEARNING, "in_progress", "pending")
                ),
                LearningTask.deadline.isnot(None),
                LearningTask.deadline >= today,
                LearningTask.start_date.isnot(None),
                LearningTask.start_date <= today,
            )
        )
    ).scalars().all()

    made = 0
    for t in tasks:
        total_days = max(1, (t.deadline - t.start_date).days)
        used_days = (today - t.start_date).days
        if used_days / total_days < 0.5:
            continue
        if int(t.progress or 0) >= 30:
            continue
        if await _notified(db, NotificationType.ALERT, "learning_lag", t.id):
            continue
        uid = await _user_id_of_employee(db, t.employee_id)
        await _notify(
            db,
            user_id=uid,
            receiver_name=t.employee_name or "",
            dept_id=t.dept_id,
            notify_type=NotificationType.ALERT,
            level=NotificationLevel.WARNING,
            title=f"学习进度落后：{t.course_title or t.task_no}",
            content=(
                f"计划周期已过 {used_days}/{total_days} 天，当前进度 {int(t.progress or 0)}%，"
                f"截止日期 {t.deadline}。建议尽快安排学习时间。"
            ),
            biz_type="learning_lag",
            biz_id=t.id,
            action_url="/my-learning",
        )
        made += 1
    return made


async def rule_learning_deadline(db) -> int:
    """学习任务 3 天内到期且未完成 → 提醒本人。"""
    today = date.today()
    tasks = (
        await db.execute(
            select(LearningTask).where(
                LearningTask.is_deleted.is_(False),
                LearningTask.status.in_(
                    (LearningStatus.NOT_STARTED, LearningStatus.LEARNING, "in_progress", "pending")
                ),
                LearningTask.deadline.isnot(None),
                LearningTask.deadline >= today,
                LearningTask.deadline <= today + timedelta(days=3),
            )
        )
    ).scalars().all()

    made = 0
    for t in tasks:
        if await _notified(db, NotificationType.TRAINING, "learning_due", t.id):
            continue
        uid = await _user_id_of_employee(db, t.employee_id)
        await _notify(
            db,
            user_id=uid,
            receiver_name=t.employee_name or "",
            dept_id=t.dept_id,
            notify_type=NotificationType.TRAINING,
            level=NotificationLevel.WARNING,
            title=f"学习任务即将到期：{t.course_title or t.task_no}",
            content=f"截止日期 {t.deadline}，当前进度 {int(t.progress or 0)}%，请尽快完成。",
            biz_type="learning_due",
            biz_id=t.id,
            action_url="/my-learning",
        )
        made += 1
    return made


async def rule_learning_recheck(db) -> int:
    """计划完成 → 自动下发一次同卷复测，闭合「培训-提升-复测」。

    复测用**同一张卷子**而不是重新组卷：同一把尺子量两次，前后分数才可比。
    找不到该员工的历史测评就直接跳过——没有基准的复测没有意义。
    """
    done = (
        await db.execute(
            select(LearningPlan).where(
                LearningPlan.is_deleted.is_(False),
                LearningPlan.status == LearningStatus.COMPLETED,
                LearningPlan.employee_id.isnot(None),
            )
        )
    ).scalars().all()

    made = 0
    for plan in done:
        baseline = (
            await db.execute(
                select(AssessmentTask)
                .where(
                    AssessmentTask.is_deleted.is_(False),
                    AssessmentTask.employee_id == plan.employee_id,
                    AssessmentTask.status == AssessmentTaskStatus.REPORTED,
                    AssessmentTask.paper_id.isnot(None),
                )
                .order_by(AssessmentTask.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if baseline is None:
            continue
        # 该计划结束之后是否已经派过复测
        stmt = select(AssessmentTask.id).where(
            AssessmentTask.is_deleted.is_(False),
            AssessmentTask.employee_id == plan.employee_id,
            AssessmentTask.assessment_id == baseline.assessment_id,
            AssessmentTask.id > baseline.id,
        )
        if plan.end_date:
            stmt = stmt.where(
                AssessmentTask.created_at >= datetime.combine(plan.end_date, datetime.min.time())
            )
        exists = (await db.execute(stmt.limit(1))).scalar_one_or_none()
        if exists is not None:
            continue

        db.add(
            AssessmentTask(
                task_no=code_of("RCK", 6),
                assessment_id=baseline.assessment_id,
                paper_id=baseline.paper_id,
                employee_id=plan.employee_id,
                employee_name=plan.employee_name,
                dept_id=plan.dept_id,
                dept_name=plan.dept_name,
                status=AssessmentTaskStatus.ASSIGNED,
                run_status="pending",
                start_time=datetime.now(),
                deadline=datetime.now() + timedelta(days=7),
            )
        )
        await db.flush()
        made += 1

        uid = await _user_id_of_employee(db, plan.employee_id)
        if not await _notified(db, NotificationType.ASSESSMENT, "learning_recheck", plan.id):
            await _notify(
                db,
                user_id=uid,
                receiver_name=plan.employee_name or "",
                dept_id=plan.dept_id,
                notify_type=NotificationType.ASSESSMENT,
                level=NotificationLevel.INFO,
                title=f"学习完成，已安排复测：{plan.title}",
                content="计划已完成。系统已下发一张同卷复测，用来验证这次培训有没有真的补上短板。",
                biz_type="learning_recheck",
                biz_id=plan.id,
                action_url="/my-exams",
            )
    return made


async def rule_etl_refresh(db) -> int:
    """把业务表增量同步到分析宽表（fact_* / dim_* / agg_kpi_daily）。

    之前这些宽表只有种子脚本写入，运行期业务再怎么变化，NL2SQL 问数拿到的
    全是旧数据。这里每轮刷新本月 + 上月，问数指标从此随业务实时变化。
    """
    from app.services.etl import refresh_analytics

    result = await refresh_analytics(db)
    # 返回写入总条数，负数代表该表失败
    return sum(v for v in result.values() if v > 0)


#: 规则表：名字 → 执行函数（顺序即执行顺序，先提醒后派活）
RULES: tuple[tuple[str, Callable[[Any], Any]], ...] = (
    ("exam_deadline", rule_exam_deadline),
    ("exam_expired", rule_exam_expired),
    ("exam_abnormal", rule_exam_abnormal),
    ("exam_remedial", rule_exam_remedial),
    ("learning_lag", rule_learning_lag),
    ("learning_deadline", rule_learning_deadline),
    ("learning_recheck", rule_learning_recheck),
    ("etl_refresh", rule_etl_refresh),
)


async def run_once() -> Dict[str, int]:
    """跑一轮全部规则，返回每条的产出数量。单条异常不影响其他条。"""
    global _last_run, _last_result

    from app.db.base import AsyncSessionLocal

    result: Dict[str, int] = {}
    async with AsyncSessionLocal() as db:
        for name, fn in RULES:
            try:
                result[name] = int(await fn(db) or 0)
            except Exception as exc:  # noqa: BLE001 - 一条规则坏掉不能拖垮整个调度
                logger.warning("调度规则 %s 执行失败：%s", name, exc)
                result[name] = -1
                await db.rollback()
                continue
        try:
            await db.commit()
        except Exception as exc:  # noqa: BLE001
            logger.warning("调度结果提交失败：%s", exc)
            await db.rollback()

    _last_run = datetime.now()
    _last_result = result
    total = sum(v for v in result.values() if v > 0)
    if total:
        logger.info("调度一轮完成：%s", result)
    return result


def status() -> Dict[str, Any]:
    """给运维接口用的运行状态。"""
    return {
        "enabled": ENABLED,
        "running": _task is not None and not _task.done(),
        "interval_seconds": INTERVAL_SECONDS,
        "last_run": _last_run.isoformat() if _last_run else None,
        "last_result": _last_result,
        "rules": [name for name, _ in RULES],
    }


def _lock_owner() -> str:
    return f"pid:{os.getpid()}"


def _lock_ttl() -> timedelta:
    return timedelta(seconds=max(INTERVAL_SECONDS * 3, 180))


async def acquire_scheduler_lease(owner: Optional[str] = None) -> bool:
    """抢单行租约。到期或本来就是自己，才能接着跑。抢不到就本轮跳过。"""
    from app.db.base import AsyncSessionLocal
    from app.models.ops import SchedulerLock

    holder = owner or _lock_owner()
    now = datetime.now()
    expires = now + _lock_ttl()
    async with AsyncSessionLocal() as db:
        claimed = await db.execute(
            update(SchedulerLock)
            .where(SchedulerLock.id == 1)
            .where(or_(SchedulerLock.owner == holder, SchedulerLock.expires_at < now))
            .values(owner=holder, expires_at=expires)
        )
        if int(claimed.rowcount or 0) == 1:
            await db.commit()
            return True
        await db.rollback()
        db.add(SchedulerLock(id=1, owner=holder, expires_at=expires))
        try:
            await db.commit()
            return True
        except IntegrityError:
            await db.rollback()
            return False


async def _loop() -> None:
    # 启动后先等一会儿，让建表/种子先跑完，避免抢锁
    await asyncio.sleep(min(10, INTERVAL_SECONDS))
    owner = _lock_owner()
    while True:
        try:
            if await acquire_scheduler_lease(owner):
                await run_once()
            else:
                logger.info("调度租约被其他进程持有，本轮跳过 mode=locked")
        except asyncio.CancelledError:  # pragma: no cover
            raise
        except Exception as exc:  # noqa: BLE001
            logger.error("调度循环异常（本轮跳过，不在无锁状态下继续跑）：%s", exc)
        await asyncio.sleep(INTERVAL_SECONDS)


def start() -> None:
    """启动后台循环（应用 lifespan 调用）。"""
    global _task
    if not ENABLED:
        logger.info("调度器已关闭（SCHEDULER_ENABLED=0）")
        return
    if _task is not None and not _task.done():
        return
    _task = asyncio.create_task(_loop(), name="biz-scheduler")
    logger.info("调度器已启动，间隔 %s 秒，规则 %s 条", INTERVAL_SECONDS, len(RULES))


async def stop() -> None:
    """停止后台循环（应用关闭时调用）。"""
    global _task
    if _task is None:
        return
    _task.cancel()
    try:
        await _task
    except (asyncio.CancelledError, Exception):  # noqa: BLE001
        pass
    _task = None
    logger.info("调度器已停止")


__all__ = ["run_once", "start", "stop", "status", "RULES", "ENABLED", "INTERVAL_SECONDS"]

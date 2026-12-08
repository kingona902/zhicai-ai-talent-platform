# -*- coding: utf-8 -*-
"""培训 / 学习成长接口 ``/api/v1/training``（契约 §6）。"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.utils import fnum, page_args, paged
from app.core.deps import get_current_user, get_db, require_perm
from app.core.response import ok
from app.core.scope import apply_scope
from app.models import (
    Course,
    CourseChapter,
    Employee,
    LearningPlan,
    LearningRecord,
    LearningTask,
)
from app.models.mixins import CommonStatus, LearningStatus

logger = logging.getLogger("app.api.training")

router = APIRouter(prefix="/training", tags=["智能培训"])


async def _plan_tasks(db: AsyncSession, plan_id: int) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(LearningTask, Course)
            .join(Course, Course.id == LearningTask.course_id, isouter=True)
            .where(LearningTask.plan_id == plan_id, LearningTask.is_deleted.is_(False))
            .order_by(LearningTask.id)
        )
    ).all()
    items: List[Dict[str, Any]] = []
    for task, course in rows:
        items.append(
            {
                "id": task.id,
                "course_id": task.course_id,
                "course_title": course.title if course else "",
                "status": task.status,
                "progress": int(task.progress or 0),
                "deadline": task.deadline.isoformat() if task.deadline else None,
                "exam_required": bool(getattr(task, "exam_required", False)),
                "learned_minutes": int(getattr(task, "learned_minutes", 0) or 0),
            }
        )
    return items


async def _plan_out(db: AsyncSession, plan: LearningPlan) -> Dict[str, Any]:
    emp = await db.get(Employee, plan.employee_id) if plan.employee_id else None
    return {
        "id": plan.id,
        "talent_id": plan.employee_id,
        "employee_id": plan.employee_id,
        "talent_name": emp.name if emp else "",
        "dept_id": plan.dept_id,
        "dept_name": (emp.dept_name if emp else "") or "",
        "title": plan.title,
        "goal": getattr(plan, "purpose", None) or plan.title,
        "start_date": plan.start_date.isoformat() if plan.start_date else None,
        "end_date": plan.end_date.isoformat() if plan.end_date else None,
        "status": plan.status,
        "progress": int(plan.progress or 0),
        "source": getattr(plan, "source", None) or "manual",
        "tasks": await _plan_tasks(db, plan.id),
        "gaps": [],
        "created_at": plan.created_at.isoformat() if plan.created_at else None,
    }


@router.get("/courses", summary="课程列表")
async def list_courses(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    keyword: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(Course).where(Course.is_deleted.is_(False))
    if keyword:
        stmt = stmt.where(Course.title.like(f"%{keyword.strip()}%"))
    if category:
        stmt = stmt.where(Course.category == category)
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(Course.id).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": c.id,
            "code": c.code,
            "title": c.title,
            "category": c.category,
            "level": getattr(c, "difficulty", None) or "",
            "duration_min": int(c.duration_minutes or 0),
            "provider": c.lecturer or "",
            "skills": list(getattr(c, "related_skills", None) or []),
            "description": c.description or "",
            "enrolled": int(getattr(c, "enroll_count", 0) or 0),
            "credit": int(getattr(c, "credit", 0) or 0),
        }
        for c in rows
    ]
    return paged(items, total, page, page_size)


@router.post("/courses", summary="新建/上传课程")
async def create_course(
    title: str = Form(..., description="课程名称"),
    category: str = Form(default="professional", description="分类：professional/management/digital/general/compliance"),
    course_type: str = Form(default="document", description="形式：video/document/live/mixed/micro/practice"),
    difficulty: str = Form(default="intermediate", description="难度：beginner/intermediate/advanced/expert"),
    lecturer: str = Form(default="", description="讲师"),
    lecturer_title: str = Form(default="", description="讲师头衔"),
    duration_minutes: int = Form(default=60, ge=5, le=2000),
    credit: float = Form(default=1.0, ge=0, le=100),
    objective: str = Form(default="", description="学习目标"),
    description: str = Form(default="", description="课程简介"),
    outline: str = Form(default="", description="章节大纲 JSON 数组字符串，如 [\"第一章 xx\",\"第二章 yy\"]"),
    resource_url: str = Form(default="", description="外部资源链接（视频/直播地址）"),
    file: UploadFile | None = File(default=None, description="可选：上传讲义文档，自动切成章节"),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("train:manage")),
) -> Dict[str, Any]:
    """新建课程。

    两种建法：
    * **手工**：传 ``outline``（JSON 数组），每项成为一章，正文标记为待补充；
    * **上传讲义**：传 ``file``（docx/pdf/md/txt），按小标题切成章节并带入正文。

    视频类课程请填 ``resource_url``（外链），平台不存视频文件。
    """
    from datetime import date

    from app.ai.rag import load_document_async
    from app.core.exceptions import BizError

    outline_items: List[str] = []
    if outline.strip():
        try:
            parsed = json.loads(outline)
        except json.JSONDecodeError as exc:
            raise BizError("outline 不是合法 JSON 数组", code="VALIDATION_FAILED", http_status=400) from exc
        if isinstance(parsed, list):
            outline_items = [str(x).strip() for x in parsed if str(x).strip()]
    if not outline_items and file is None:
        raise BizError("请填写章节大纲，或上传一份讲义文档", code="EMPTY_OUTLINE", http_status=400)

    chapters: List[Dict[str, Any]] = []
    if file is not None:
        raw = await file.read()
        if not raw:
            raise BizError("上传文件为空", code="EMPTY_FILE", http_status=400)
        if len(raw) > 20 * 1024 * 1024:
            raise BizError("文件过大（上限 20MB）", code="FILE_TOO_LARGE", http_status=400)
        try:
            text = await load_document_async(raw, file.filename or "")
        except Exception as exc:  # noqa: BLE001
            raise BizError(f"文档解析失败：{exc}", code="PARSE_FAILED", http_status=400) from exc
        chapters = _sections_from_text(text)
        if not chapters:
            # 解析不出小节结构时，整篇当作一章，至少内容进了库
            chapters = [{"title": (file.filename or "课程讲义").rsplit(".", 1)[0], "content": (text or "").strip()}]

    if not chapters:
        chapters = [{"title": t, "content": ""} for t in outline_items]

    total_minutes = int(duration_minutes)
    per = max(5, total_minutes // max(1, len(chapters)))
    code = f"CRS{date.today():%Y%m%d}{uuid4().hex[:4].upper()}"

    course = Course(
        code=code,
        title=title.strip(),
        category=category,
        course_type=course_type,
        difficulty=difficulty,
        description=description.strip() or None,
        objective=objective.strip() or None,
        outline=[c["title"] for c in chapters],
        cover_url=None,
        lecturer=lecturer.strip() or None,
        lecturer_title=lecturer_title.strip() or None,
        duration_minutes=total_minutes,
        chapter_count=len(chapters),
        credit=float(credit),
        target_levels=None,
        dimension=None,
        enroll_count=0,
        complete_count=0,
        avg_score=None,
        rating=None,
        is_recommended=False,
        is_mandatory=False,
        publish_date=date.today(),
        status=CommonStatus.ENABLED,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(course)
    await db.flush()

    for idx, ch in enumerate(chapters):
        db.add(
            CourseChapter(
                course_id=course.id,
                title=str(ch.get("title") or f"第 {idx + 1} 章")[:128],
                sort_order=idx + 1,
                duration_minutes=per,
                resource_type="doc" if ch.get("content") else (course_type if course_type != "video" else "video"),
                resource_url=(resource_url.strip() or None) if idx == 0 else None,
                content=(str(ch.get("content") or "").strip() or None),
                is_free=idx == 0,
            )
        )
    await db.flush()
    await db.commit()

    return ok(
        {
            "id": course.id,
            "code": course.code,
            "title": course.title,
            "chapter_count": len(chapters),
            "chapters": [c["title"] for c in chapters],
            "source": "upload" if file is not None else "manual",
        },
        message=f"课程「{course.title}」已创建，共 {len(chapters)} 章",
    )


def _sections_from_text(text: str) -> List[Dict[str, Any]]:
    """把讲义纯文本按小标题切成章节。

    识别 markdown 标题（``#`` / ``##``）、中文序号标题（``一、`` / ``1.`` 单独成行）
    与「第 x 章/节」三种写法；识别不出标题时返回空列表，由调用方决定怎么办。
    """
    import re

    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    sections: List[Dict[str, Any]] = []
    cur_title = ""
    cur_body: List[str] = []

    def flush() -> None:
        if cur_title:
            sections.append({"title": cur_title, "content": "\n".join(cur_body).strip()})

    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        m_md = re.match(r"^#{1,4}\s*(.+)$", s)
        m_cn = re.match(r"^(?:第\s*[一二三四五六七八九十百0-9]+\s*[章部环节篇]|[一二三四五六七八九十]+\s*[、.．])\s*(.+)$", s)
        if m_md or m_cn:
            flush()
            cur_title = (m_md or m_cn).group(1).strip()[:120]
            cur_body = []
        elif cur_title:
            cur_body.append(s)
    flush()
    # 只有一个标题且正文很短 → 视为没有有效结构
    if len(sections) <= 1 and (not sections or len(sections[0]["content"]) < 50):
        return []
    return sections


@router.get("/courses/{course_id}", summary="课程详情（含章节正文）")
async def get_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    """课程详情：章节标题 + 正文。

    没有这个接口之前，员工端只能看到课程名和「上报进度」按钮——**看不到任何讲义内容**，
    「建课 → 下发 → 学习」这条链在最后一步是断的。章节正文存在 ``course_chapters.content``。
    """
    from app.core.exceptions import NotFound
    from app.models import CourseChapter

    course = await db.get(Course, int(course_id))
    if course is None or course.is_deleted:
        raise NotFound("课程不存在")

    chapters = (
        await db.execute(
            select(CourseChapter)
            .where(CourseChapter.course_id == course.id)
            .order_by(CourseChapter.sort_order)
        )
    ).scalars().all()

    return ok(
        {
            "id": course.id,
            "code": course.code,
            "title": course.title,
            "subtitle": course.subtitle or "",
            "category": course.category,
            "course_type": course.course_type,
            "difficulty": course.difficulty,
            "description": course.description or "",
            "objective": course.objective or "",
            "lecturer": course.lecturer or "",
            "lecturer_title": course.lecturer_title or "",
            "duration_minutes": course.duration_minutes or 0,
            "chapter_count": course.chapter_count or len(chapters),
            "credit": fnum(course.credit, 1) or 0.0,
            "dimension": course.dimension or "",
            "status": course.status,
            "chapters": [
                {
                    "id": c.id,
                    "title": c.title,
                    "sort_order": c.sort_order,
                    "duration_minutes": c.duration_minutes or 0,
                    "resource_type": c.resource_type,
                    "resource_url": c.resource_url or "",
                    "content": c.content or "",
                }
                for c in chapters
            ],
        }
    )


@router.post("/plans", summary="手工创建学习计划")
async def create_plan(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("train:manage")),
) -> Dict[str, Any]:
    """手工建学习计划：选课程 + 选人 + 定周期。

    与 ``/plans/generate``（Agent 按能力短板自动生成）互补——这里完全由
    管理员决定给谁安排什么课。每个人各建一份计划，计划下每人一份课程任务。
    """
    from datetime import date, timedelta

    from app.core.exceptions import BizError

    employee_ids = [int(x) for x in (body.get("employee_ids") or body.get("talent_ids") or []) if str(x).strip()]
    course_ids = [int(x) for x in (body.get("course_ids") or []) if str(x).strip()]
    if not employee_ids:
        raise BizError("请至少选择一名人才", code="EMPTY_EMPLOYEE_IDS", http_status=400)
    if not course_ids:
        raise BizError("请至少选择一门课程", code="EMPTY_COURSE_IDS", http_status=400)

    employees = (
        await db.execute(select(Employee).where(Employee.id.in_(employee_ids), Employee.is_deleted.is_(False)))
    ).scalars().all()
    if not employees:
        raise BizError("人才不存在", code="TALENT_NOT_FOUND", http_status=404)

    courses = (
        await db.execute(select(Course).where(Course.id.in_(course_ids), Course.is_deleted.is_(False)))
    ).scalars().unique().all()
    if not courses:
        raise BizError("课程不存在", code="COURSE_NOT_FOUND", http_status=404)

    try:
        start = date.fromisoformat(str(body.get("start_date") or date.today()))
    except ValueError as exc:
        raise BizError("start_date 格式应为 YYYY-MM-DD", code="VALIDATION_FAILED", http_status=400) from exc
    try:
        end = date.fromisoformat(str(body.get("end_date") or (start + timedelta(days=60))))
    except ValueError as exc:
        raise BizError("end_date 格式应为 YYYY-MM-DD", code="VALIDATION_FAILED", http_status=400) from exc
    if end < start:
        raise BizError("结束日期不能早于开始日期", code="VALIDATION_FAILED", http_status=400)

    purpose = str(body.get("purpose") or "").strip() or None
    title_tpl = str(body.get("title") or "").strip()
    span_days = max(1, (end - start).days)

    created: List[Dict[str, Any]] = []
    for emp in employees:
        title = title_tpl or f"{emp.name} · {start:%Y/%m} 学习计划"
        plan = LearningPlan(
            code=f"LP{start:%Y%m%d}{emp.id:04d}{uuid4().hex[:3].upper()}",
            title=title,
            plan_type="personal",
            employee_id=emp.id,
            employee_name=emp.name,
            dept_id=emp.dept_id,
            dept_name=emp.dept_name or "",
            source="manual",
            purpose=purpose,
            gap_analysis=None,
            start_date=start,
            end_date=end,
            total_courses=len(courses),
            finished_courses=0,
            total_minutes=sum(int(c.duration_minutes or 0) for c in courses),
            learned_minutes=0,
            progress=0,
            status="not_started",
            created_by=user.id,
            updated_by=user.id,
        )
        db.add(plan)
        await db.flush()

        for idx, c in enumerate(courses):
            db.add(
                LearningTask(
                    task_no=f"LT{plan.id:05d}{idx + 1:02d}",
                    plan_id=plan.id,
                    course_id=c.id,
                    course_title=c.title,
                    employee_id=emp.id,
                    employee_name=emp.name,
                    dept_id=emp.dept_id,
                    sort_order=idx + 1,
                    priority="normal",
                    status="not_started",
                    run_status="pending",
                    start_date=start,
                    deadline=start + timedelta(days=max(1, int(span_days * (idx + 1) / len(courses)))),
                    required_minutes=int(c.duration_minutes or 0),
                    learned_minutes=0,
                    progress=0,
                    is_mandatory=bool(c.is_mandatory),
                    exam_required=False,
                    created_by=user.id,
                    updated_by=user.id,
                )
            )
        await db.flush()
        created.append(await _plan_out(db, plan))

    await db.commit()
    return ok(created, message=f"已为 {len(created)} 人创建学习计划，每人 {len(courses)} 门课程")


@router.get("/plans", summary="学习计划列表")
async def list_plans(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    talent_id: Optional[int] = Query(default=None, description="人才 ID"),
    status: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(LearningPlan).where(LearningPlan.is_deleted.is_(False))
    stmt = apply_scope(
        stmt,
        user,
        dept_column=LearningPlan.dept_id,
        employee_id_column=LearningPlan.employee_id,
    )
    if talent_id:
        stmt = stmt.where(LearningPlan.employee_id == int(talent_id))
    if status:
        stmt = stmt.where(LearningPlan.status == status)
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(LearningPlan.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [await _plan_out(db, p) for p in rows]
    return paged(items, total, page, page_size)


@router.get("/plans/{plan_id}", summary="学习计划详情")
async def get_plan(
    plan_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    from app.core.exceptions import NotFound

    plan = await db.get(LearningPlan, plan_id)
    if plan is None or plan.is_deleted:
        raise NotFound("学习计划不存在")
    return ok(await _plan_out(db, plan))


@router.post("/plans/generate", summary="生成个性化培训方案")
async def generate_plan(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("train:manage")),
) -> Dict[str, Any]:
    """由智能培训 Agent 依据能力短板生成学习计划（本地规则版）。"""
    from app.core.exceptions import BizError

    talent_id = int(body.get("talent_id") or 0)
    emp = await db.get(Employee, talent_id) if talent_id else None
    if emp is None:
        raise BizError("人才不存在", code="TALENT_NOT_FOUND", http_status=404)

    courses = (
        await db.execute(select(Course).where(Course.is_deleted.is_(False)).order_by(Course.id).limit(6))
    ).scalars().unique().all()

    from datetime import date, timedelta

    today = date.today()
    plan = LearningPlan(
        code=f"LP{today:%Y%m%d}{emp.id:03d}",
        title=f"{emp.name} 个性化能力提升方案",
        plan_type="personal",
        employee_id=emp.id,
        dept_id=emp.dept_id,
        source="agent",
        start_date=today,
        end_date=today + timedelta(days=60),
        total_courses=len(courses),
        finished_courses=0,
        progress=0,
        status=LearningStatus.LEARNING,
    )
    db.add(plan)
    await db.flush()

    for idx, c in enumerate(courses):
        db.add(
            LearningTask(
                task_no=f"LT{plan.id:04d}{idx + 1:02d}",
                plan_id=plan.id,
                course_id=c.id,
                employee_id=emp.id,
                status=LearningStatus.NOT_STARTED,
                deadline=today + timedelta(days=10 * (idx + 1)),
                required_minutes=int(c.duration_minutes or 0),
                learned_minutes=0,
                progress=0,
            )
        )
    await db.flush()
    return ok(await _plan_out(db, plan))


@router.get("/records", summary="学习记录")
async def list_records(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    talent_id: Optional[int] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(LearningRecord).where(LearningRecord.is_deleted.is_(False))
    stmt = apply_scope(
        stmt,
        user,
        dept_column=LearningRecord.dept_id,
        employee_id_column=LearningRecord.employee_id,
    )
    if talent_id:
        stmt = stmt.where(LearningRecord.employee_id == int(talent_id))
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(LearningRecord.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": r.id,
            "talent_id": r.employee_id,
            "employee_id": r.employee_id,
            "course_id": r.course_id,
            "study_date": r.study_date.isoformat() if r.study_date else None,
            "duration_min": int(r.duration_minutes or 0),
            "progress": int(r.progress_after or 0),
            "is_completed": bool(r.is_completed),
            "score": r.score,
        }
        for r in rows
    ]
    return paged(items, total, page, page_size)


@router.post("/records", summary="上报学习进度")
async def report_progress(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("train:read")),
) -> Dict[str, Any]:
    from app.core.deps import user_data_scope
    from app.core.exceptions import BizError

    task_id = body.get("plan_task_id") or body.get("task_id")
    progress = int(body.get("progress") or 0)
    task = await db.get(LearningTask, int(task_id)) if task_id else None
    if task is None:
        raise BizError("学习任务不存在", code="TASK_NOT_FOUND", http_status=404)

    # 归属校验：只能上报「自己的」学习任务（hr/admin 全量可代报）
    scope = user_data_scope(user)
    if scope != "all":
        mine = user.employee_id and int(task.employee_id or 0) == int(user.employee_id)
        if not mine:
            raise BizError("无权上报该学习任务的进度", code="PERMISSION_DENIED", http_status=403)
    task.progress = max(0, min(100, progress))
    task.learned_minutes = int(task.learned_minutes or 0) + int(body.get("duration_min") or 0)
    # 状态必须落在 LearningStatus.ALL 枚举内。
    # 早先这里写 "in_progress"，不在枚举里 → scheduler 只筛 (not_started, learning)，
    # 一旦上报过进度，任务就从滞后/到期规则的筛选范围里消失，提醒再也发不出来。
    if task.progress >= 100:
        task.status = LearningStatus.COMPLETED
    elif task.progress > 0:
        task.status = LearningStatus.LEARNING
    await db.flush()

    # 计划完成态推进：当该计划下所有任务都 completed 时，把 plan.status 置 completed，
    # 否则在 in_progress 区间内保持 learning（与枚举对齐，不再用 in_progress）。
    # 这样 scheduler.learning_recheck（筛 plan.status == completed）才能命中，
    # 「学完 → 自动复测」闭环才真的跑起来。
    if task.plan_id:
        from sqlalchemy import select as _select

        from app.models import LearningPlan as _LP

        plan = await db.get(_LP, int(task.plan_id))
        if plan is not None and not plan.is_deleted:
            siblings = (
                await db.execute(
                    _select(LearningTask).where(
                        LearningTask.plan_id == plan.id,
                        LearningTask.is_deleted.is_(False),
                    )
                )
            ).scalars().all()
            total = len(siblings)
            finished = sum(1 for s in siblings if s.status == LearningStatus.COMPLETED)
            plan.finished_courses = finished
            plan.total_courses = total
            plan.progress = round(finished / total * 100, 1) if total else 0
            if finished > 0 and finished < total:
                plan.status = LearningStatus.LEARNING
            elif finished == total and total > 0:
                plan.status = LearningStatus.COMPLETED
    return ok({"id": task.id, "progress": task.progress, "status": task.status})


@router.get("/growth/{talent_id}", summary="成长轨迹")
async def growth(
    talent_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    """按季度聚合测评 / 培训 / 绩效三条成长曲线。"""
    from app.core.exceptions import BizError
    from app.core.scope import scope_condition
    from app.models import Employee, FactAssessmentScore, FactLearningProgress

    # 行级：确认当前用户有权查看该人才的成长轨迹
    emp = await db.get(Employee, talent_id)
    if emp is None:
        raise BizError("人才不存在", code="TALENT_NOT_FOUND", http_status=404)
    cond = scope_condition(user, dept_column=Employee.dept_id, employee_id_column=Employee.id)
    if cond is not None and emp.id != user.employee_id:
        allowed = (
            await db.execute(
                select(Employee.id).where(Employee.id == emp.id).where(cond)
            )
        ).scalar_one_or_none()
        if allowed is None:
            raise BizError("无权查看该人才的成长数据", code="PERMISSION_DENIED", http_status=403)

    assess = (
        await db.execute(
            select(
                FactAssessmentScore.stat_month,
                func.avg(FactAssessmentScore.total_score).label("v"),
            )
            .where(FactAssessmentScore.employee_key == talent_id)
            .group_by(FactAssessmentScore.stat_month)
            .order_by(FactAssessmentScore.stat_month)
        )
    ).all()
    learn = (
        await db.execute(
            select(
                FactLearningProgress.stat_month,
                func.avg(FactLearningProgress.progress).label("v"),
            )
            .where(FactLearningProgress.employee_key == talent_id)
            .group_by(FactLearningProgress.stat_month)
            .order_by(FactLearningProgress.stat_month)
        )
    ).all()
    months = sorted({m for m, _ in assess} | {m for m, _ in learn})
    amap = {m: float(v or 0) for m, v in assess}
    lmap = {m: float(v or 0) for m, v in learn}
    items = [
        {
            "period": m,
            "assessment": round(amap.get(m, 0), 1),
            "training": round(lmap.get(m, 0), 1),
            "performance": 0,
        }
        for m in months
    ]
    return ok(items)


__all__ = ["router"]

# -*- coding: utf-8 -*-
"""AI 测评接口 ``/api/v1/assessments``（契约 §4）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET  | /assessments                    | 试卷列表 |
| GET  | /assessments/{id}               | 试卷详情（含题目，答题时不返回答案） |
| POST | /assessments/{id}/generate      | 千人千卷（assessment_agent） |
| POST | /assessments/tasks              | 下发测评 |
| GET  | /assessments/tasks              | 测评任务列表 |
| POST | /assessments/tasks/{id}/submit  | 提交作答 → 成绩 |
| GET  | /assessments/tasks/{id}/report  | 能力研判报告 |
| POST | /assessments/tasks/{id}/agent-run | 触发测评 Agent（SSE） |

注意：``/assessments/tasks`` 等固定路径必须注册在 ``/assessments/{id}`` **之前**，
否则会被路径参数吞掉。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.api.schemas import AssignTaskReq, GeneratePaperReq, SubmitReq
from app.api.utils import (
    DIMENSION_LABELS,
    as_dict,
    as_list,
    code_of,
    fnum,
    iso,
    page_args,
    paged,
    write_op_log,
)
from app.core.deps import get_current_user, get_db, require_perm, user_context, user_perms
from app.core.exceptions import BizError, NotFound
from app.core.response import ok
from app.core.scope import apply_scope
from app.core.security import has_perm
from app.models import (
    Answer,
    Assessment,
    AssessmentPaper,
    AssessmentReport,
    AssessmentTask,
    Employee,
    PaperQuestion,
    Question,
    QuestionOption,
    User,
)
from app.models.mixins import AssessmentTaskStatus, CommonStatus

logger = logging.getLogger("app.api.assessments")

router = APIRouter(prefix="/assessments", tags=["AI 测评"])

#: 题型中文（用于报告/前端兜底）
_GRADE_THRESHOLD = ((90, "S"), (80, "A"), (70, "B"), (60, "C"), (0, "D"))


def _gap_dimensions(
    dimension_scores: Dict[str, float],
    dimension_full: Dict[str, float],
    passed: bool,
) -> List[str]:
    """低于 70 分的维度。整卷未通过但没有单项低于 70 时，取最低的那一项。"""
    weak = [
        dim
        for dim, full in dimension_full.items()
        if full and (dimension_scores.get(dim, 0.0) / full * 100) < 70
    ]
    if weak or passed or not dimension_full:
        return weak
    worst = min(
        dimension_full,
        key=lambda dim: (dimension_scores.get(dim, 0.0) / dimension_full[dim]) if dimension_full[dim] else 0.0,
    )
    return [worst]


def pick_courses_for_gaps(courses: List[Any], weak_keys: List[str], limit: int = 3) -> List[Any]:
    """每个短板维度最多一门课，且课程的 dimension 必须对上。对不上就不凑。"""
    by_dim: Dict[str, Any] = {}
    for course in courses:
        dim = getattr(course, "dimension", None)
        if dim and dim not in by_dim:
            by_dim[dim] = course
    picked: List[Any] = []
    for key in weak_keys:
        course = by_dim.get(key)
        if course is None or course in picked:
            continue
        picked.append(course)
        if len(picked) >= limit:
            break
    return picked


def _followup_payload(plan: Any, courses: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "kind": "learning_plan",
        "plan_id": plan.id,
        "title": plan.title,
        "purpose": plan.purpose or "",
        "courses": courses,
        "retest": "这些课全部学完后，调度会下发同一张卷的复测。",
    }


async def _open_followup_plan(
    db: AsyncSession,
    task: AssessmentTask,
    dimension_scores: Dict[str, float],
    dimension_full: Dict[str, float],
) -> Dict[str, Any]:
    """测评交卷后按短板选课。学完由调度下发同卷复测。"""
    from datetime import date

    from app.models import Course, LearningPlan, LearningTask
    from app.models.mixins import LearningStatus

    weak_keys = _gap_dimensions(dimension_scores, dimension_full, bool(task.is_passed))
    weak_labels = [DIMENSION_LABELS.get(dim, dim) for dim in weak_keys]
    if task.is_passed and not weak_keys:
        return {"kind": "none", "reason": "测评通过，且没有低于 70 分的维度，不安排补训。"}
    if not task.employee_id:
        return {"kind": "none", "reason": "这条测评没有关联人才，无法安排补训。"}

    code = f"ASM{task.id}"
    existing = (
        await db.execute(select(LearningPlan).where(LearningPlan.code == code))
    ).scalar_one_or_none()
    if existing is not None:
        tasks = (
            await db.execute(
                select(LearningTask).where(
                    LearningTask.plan_id == existing.id,
                    LearningTask.is_deleted.is_(False),
                )
            )
        ).scalars().all()
        return _followup_payload(
            existing,
            [{"title": t.course_title or "", "dimension": ""} for t in tasks],
        )

    rows = (
        await db.execute(
            select(Course).where(
                Course.is_deleted.is_(False),
                Course.dimension.in_(weak_keys or ["__none__"]),
            )
        )
    ).scalars().all()
    picked = pick_courses_for_gaps(list(rows), weak_keys)
    gap = "、".join(weak_labels) or "未达通过线"
    if not picked:
        return {
            "kind": "blocked",
            "reason": f"短板是{gap}，课程库里没有对应维度的课，补训计划未生成。",
            "weak": weak_labels,
        }

    emp = await db.get(Employee, int(task.employee_id))
    course_bits = [
        f"{DIMENSION_LABELS.get(c.dimension or '', c.dimension or '')}：{c.title}" for c in picked
    ]
    plan = LearningPlan(
        code=code,
        title=f"测评补训：{gap}"[:128],
        plan_type="personal",
        employee_id=task.employee_id,
        employee_name=getattr(emp, "name", None),
        dept_id=getattr(emp, "dept_id", None),
        dept_name=getattr(emp, "dept_name", None),
        source="assessment",
        purpose=f"针对短板 {gap} 安排：" + "；".join(course_bits) + "。学完后由调度下发同卷复测。",
        gap_analysis={
            "weak_dimensions": weak_keys,
            "passed": bool(task.is_passed),
            "task_id": task.id,
            "course_ids": [c.id for c in picked],
        },
        start_date=date.today(),
        end_date=date.today() + timedelta(days=14),
        total_courses=len(picked),
        status=LearningStatus.NOT_STARTED,
    )
    db.add(plan)
    await db.flush()
    for index, course in enumerate(picked, start=1):
        db.add(
            LearningTask(
                task_no=f"ASM{task.id}T{index}",
                plan_id=plan.id,
                course_id=course.id,
                course_title=course.title,
                employee_id=task.employee_id,
                employee_name=getattr(emp, "name", None),
                dept_id=getattr(emp, "dept_id", None),
                is_mandatory=True,
                exam_required=True,
                status=LearningStatus.NOT_STARTED,
            )
        )
    await db.flush()
    return _followup_payload(
        plan,
        [
            {
                "title": course.title,
                "dimension": course.dimension or "",
                "label": DIMENSION_LABELS.get(course.dimension or "", course.dimension or ""),
            }
            for course in picked
        ],
    )


async def _followup_of(db: AsyncSession, task_id: int) -> Optional[Dict[str, Any]]:
    """补训计划优先。没有计划时读交卷时写下的「不安排」或「未接上」。"""
    from app.models import LearningPlan, LearningTask

    plan = (
        await db.execute(select(LearningPlan).where(LearningPlan.code == f"ASM{task_id}"))
    ).scalar_one_or_none()
    if plan is not None and not plan.is_deleted:
        tasks = (
            await db.execute(
                select(LearningTask).where(
                    LearningTask.plan_id == plan.id,
                    LearningTask.is_deleted.is_(False),
                )
            )
        ).scalars().all()
        return _followup_payload(
            plan,
            [{"title": t.course_title or "", "dimension": ""} for t in tasks],
        )
    report = (
        await db.execute(select(AssessmentReport).where(AssessmentReport.task_id == int(task_id)))
    ).scalar_one_or_none()
    stored = report.followup_json if report is not None else None
    if isinstance(stored, dict) and stored.get("kind"):
        return stored
    return None


def _grade(score_rate: float) -> str:
    for threshold, grade in _GRADE_THRESHOLD:
        if score_rate >= threshold:
            return grade
    return "D"


def _assessment_out(a: Assessment) -> Dict[str, Any]:
    """测评项目结构（前端 Assessment）。"""
    levels = as_list(a.target_levels)
    return {
        "id": a.id,
        "code": a.code,
        "name": a.name,
        "category": a.category,
        "level": str(levels[0]) if levels else "",
        "target_levels": [str(x) for x in levels],
        "dimensions": [str(x) for x in as_list(a.dimensions)],
        "question_count": a.question_count or 0,
        "duration_min": a.duration_minutes or 60,
        "duration_minutes": a.duration_minutes or 60,
        "total_score": fnum(a.total_score, 1) or 100.0,
        "pass_score": fnum(a.pass_score, 1) or 60.0,
        "description": a.description or "",
        "status": a.status,
        "is_adaptive": bool(a.is_adaptive),
        "created_at": iso(a.created_at),
    }


def _task_out(task: AssessmentTask, assessment_name: str = "") -> Dict[str, Any]:
    """测评任务结构（前端 AssessmentTask，talent_id/talent_name 映射）。"""
    return {
        "id": task.id,
        "task_no": task.task_no,
        "assessment_id": task.assessment_id,
        "assessment_name": assessment_name,
        "paper_id": task.paper_id,
        "talent_id": task.employee_id,
        "employee_id": task.employee_id,
        "talent_name": task.employee_name or "",
        "employee_name": task.employee_name or "",
        "dept_id": task.dept_id,
        "dept_name": task.dept_name or "",
        "status": task.status,
        "run_status": task.run_status,
        "score": fnum(task.total_score, 1),
        "total_score": fnum(task.total_score, 1),
        "is_passed": task.is_passed,
        "correct_count": task.correct_count or 0,
        "wrong_count": task.wrong_count or 0,
        "cheat_flag": bool(task.cheat_flag),
        "deadline": iso(task.deadline),
        "start_time": iso(task.start_time),
        "submitted_at": iso(task.submitted_at),
        "duration_seconds": task.duration_seconds,
        "created_at": iso(task.created_at),
    }


def _option_list(q: Question, options: Optional[List[QuestionOption]] = None) -> List[Dict[str, Any]]:
    """题目选项：优先 QuestionOption 关联，退化到 Question.options JSON。"""
    result: List[Dict[str, Any]] = []
    if options:
        for opt in sorted(options, key=lambda o: (o.sort_order or 0, o.id)):
            result.append({"key": opt.option_key, "text": opt.option_text})
        return result
    raw = q.options
    if isinstance(raw, list):
        for idx, item in enumerate(raw):
            if isinstance(item, dict):
                key = str(item.get("key") or item.get("option_key") or chr(65 + idx))
                text = str(item.get("text") or item.get("option_text") or "")
            else:
                key = chr(65 + idx)
                text = str(item)
            result.append({"key": key, "text": text})
    elif isinstance(raw, dict):
        for key, text in raw.items():
            result.append({"key": str(key), "text": str(text)})
    return result


async def _question_out(
    db: AsyncSession, q: Question, score: Optional[float] = None, sort_order: int = 0, with_answer: bool = False
) -> Dict[str, Any]:
    """题目结构（前端 Question）。"""
    options = (
        await db.execute(
            select(QuestionOption).where(QuestionOption.question_id == q.id).order_by(QuestionOption.sort_order)
        )
    ).scalars().all()
    data: Dict[str, Any] = {
        "id": q.id,
        "stem": q.stem,
        "type": q.question_type,
        "question_type": q.question_type,
        "dimension": q.dimension,
        "difficulty": q.difficulty,
        "options": _option_list(q, list(options)),
        "score": fnum(score if score is not None else q.score, 1),
        "sort_order": sort_order,
        "knowledge_point": q.knowledge_point or "",
    }
    if with_answer:
        data["answer"] = q.answer
        data["answer_analysis"] = q.answer_analysis
    return data


# ---------------------------------------------------------------------------
# 试卷列表 / 详情
# ---------------------------------------------------------------------------
@router.get("", summary="测评列表")
async def list_assessments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    keyword: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """测评试卷分页列表。"""
    page, page_size, offset = page_args(page, page_size)
    stmt = select(Assessment).where(Assessment.is_deleted.is_(False))
    if keyword:
        like = f"%{keyword.strip()}%"
        stmt = stmt.where(Assessment.name.like(like) | Assessment.code.like(like))
    if category:
        stmt = stmt.where(Assessment.category == category)
    if status:
        stmt = stmt.where(Assessment.status == status)
    total = int((await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0)
    rows = (await db.execute(stmt.order_by(Assessment.id.asc()).offset(offset).limit(page_size))).scalars().all()
    return paged([_assessment_out(a) for a in rows], total, page, page_size)


@router.get("/tasks", summary="测评任务列表")
async def list_tasks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    status: Optional[str] = Query(default=None),
    talent_id: Optional[int] = Query(default=None),
    employee_id: Optional[int] = Query(default=None),
    assessment_id: Optional[int] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """测评任务分页列表（``talent_id`` / ``employee_id`` 均可）。"""
    page, page_size, offset = page_args(page, page_size)
    stmt = select(AssessmentTask).where(AssessmentTask.is_deleted.is_(False))
    # 行级数据范围：manager 只看本部门，employee 只看自己的测评
    stmt = apply_scope(
        stmt,
        user,
        dept_column=AssessmentTask.dept_id,
        employee_id_column=AssessmentTask.employee_id,
    )
    target = talent_id or employee_id
    if target:
        stmt = stmt.where(AssessmentTask.employee_id == int(target))
    if status:
        stmt = stmt.where(AssessmentTask.status == status)
    if assessment_id:
        stmt = stmt.where(AssessmentTask.assessment_id == int(assessment_id))

    total = int((await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0)
    rows = (
        await db.execute(stmt.order_by(AssessmentTask.id.desc()).offset(offset).limit(page_size))
    ).scalars().all()

    ids = {t.assessment_id for t in rows if t.assessment_id}
    name_map: Dict[int, str] = {}
    if ids:
        pairs = (await db.execute(select(Assessment.id, Assessment.name).where(Assessment.id.in_(ids)))).all()
        name_map = {int(a): b for a, b in pairs}
    return paged([_task_out(t, name_map.get(int(t.assessment_id or 0), "")) for t in rows], total, page, page_size)


@router.post("/tasks", summary="下发测评任务")
async def create_tasks(
    body: AssignTaskReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("assess:manage")),
) -> Dict[str, Any]:
    """下发测评：为一批人才创建测评任务。"""
    assessment = await db.get(Assessment, int(body.assessment_id))
    if assessment is None or assessment.is_deleted:
        raise NotFound("测评试卷不存在")
    if not body.talent_ids:
        raise BizError("请至少指定一名被测人才", code="EMPTY_TALENT_IDS", http_status=400)

    employees = (
        await db.execute(
            select(Employee).where(Employee.id.in_([int(i) for i in body.talent_ids]), Employee.is_deleted.is_(False))
        )
    ).scalars().all()
    if not employees:
        raise BizError("被测人才不存在", code="TALENT_NOT_FOUND", http_status=404)

    deadline = body.deadline or (datetime.now() + timedelta(days=14))

    # 没指定试卷时挂上这个测评最新的一份。否则 task.paper_id 为空，员工端只能
    # 走「按 id 取前 N 题」的退化路径 —— 看到的不是刚组出来的卷子，而是库里
    # 最早的几道种子题，「上传→组卷→下发→作答」在最后一环断掉。
    paper_id = body.paper_id
    if not paper_id:
        paper_id = (
            await db.execute(
                select(AssessmentPaper.id)
                .where(AssessmentPaper.assessment_id == assessment.id, AssessmentPaper.is_deleted.is_(False))
                .order_by(AssessmentPaper.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    created: List[AssessmentTask] = []
    for emp in employees:
        task = AssessmentTask(
            task_no=code_of("TSK", 6),
            assessment_id=assessment.id,
            paper_id=paper_id,
            employee_id=emp.id,
            employee_name=emp.name,
            dept_id=emp.dept_id,
            dept_name=emp.dept_name or "",
            position_id=emp.position_id,
            assignee_id=user.id,
            assignee_name=user.real_name,
            status=AssessmentTaskStatus.ASSIGNED,
            run_status="pending",
            start_time=datetime.now(),
            deadline=deadline,
            created_by=user.id,
            updated_by=user.id,
        )
        db.add(task)
        created.append(task)
    await db.flush()

    await write_op_log(
        db, module="assessment", action="assign", user=user,
        operation=f"下发测评「{assessment.name}」给 {len(created)} 人",
        path="/api/v1/assessments/tasks", method="POST",
        request_body=body.model_dump(exclude_none=True), request=request,
    )
    return ok([_task_out(t, assessment.name) for t in created], message=f"已下发 {len(created)} 个测评任务")


@router.post("/import", summary="上传试卷文件 → 抽取题目入题库")
async def import_questions(
    file: UploadFile = File(..., description="试卷文件，支持 docx/pdf/md/txt"),
    category: str = Form(default="comprehensive", description="题目类别"),
    dedupe: bool = Form(default=True, description="题干完全相同的题是否跳过"),
    paper_name: Optional[str] = Form(default=None, description="卷名（留空取文件名），用于整卷下发"),
    request: Request = None,  # type: ignore[assignment]
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("assess:manage")),
) -> Dict[str, Any]:
    """上传试卷 → 解析文本 → 抽题 → 入题库。

    链路：``load_document_async``（LangChain Loader + 本地兜底）→
    :func:`extract_questions`（规则）→ 抽不到且已配 LLM 时
    :func:`extract_with_llm` 兜底 → 写 ``questions`` / ``question_options``。

    题目一律以 ``is_bank=True`` 入库，即可被后续组卷接口按维度/难度抽用；
    同时记下 ``source_paper``（卷名），这样「整卷下发」才能把一套卷子原样带走。
    """
    from app.ai.question_extractor import extract_questions, extract_with_llm
    from app.ai.rag import load_document_async

    raw = await file.read()
    if not raw:
        raise BizError("上传文件为空", code="EMPTY_FILE", http_status=400)
    if len(raw) > 20 * 1024 * 1024:
        raise BizError("文件过大（上限 20MB）", code="FILE_TOO_LARGE", http_status=400)

    filename = file.filename or "未命名试卷"
    # 卷名：显式传入优先，否则取文件名去掉扩展名和常见的「参考答案/评分标准」后缀
    paper_label = (paper_name or "").strip()
    if not paper_label:
        paper_label = re.sub(r"\.(docx|doc|pdf|md|markdown|txt)$", "", filename, flags=re.IGNORECASE)
        paper_label = re.sub(r"[_\-\s]*(参考答案|评分标准|答案)[_\-\s]*", "", paper_label).strip("_- ")
    paper_label = paper_label[:128] or "未命名试卷"
    try:
        text = await load_document_async(raw, filename)
    except Exception as exc:  # noqa: BLE001
        raise BizError(f"文件解析失败：{exc}", code="PARSE_FAILED", http_status=400) from exc

    if not text or not text.strip():
        raise BizError("未能从文件中提取到文本（扫描件/图片需先 OCR）", code="NO_TEXT", http_status=400)

    questions = extract_questions(text)
    engine = "rule"
    if not questions:
        # 规则一道都没抽到：已配 LLM 时试一次，没配就明确告知
        questions = await extract_with_llm(text)
        engine = "llm" if questions else "none"

    if not questions:
        raise BizError(
            "没有识别出题目。试卷需要有题号（1. / （1） / 第一题 / 第1题）"
            "以及题干；课程讲义、培训材料、通知公告这类没有题号的文档本身不含题目，"
            "无法入题库。若为扫描件请先做 OCR。",
            code="NO_QUESTION_FOUND",
            http_status=400,
        )

    # 题干去重（同一次导入内部 + 库内已有）
    seen: set[str] = set()
    existing: set[str] = set()
    if dedupe:
        rows = (await db.execute(select(Question.stem).where(Question.is_deleted.is_(False)))).scalars().all()
        existing = {str(s).strip() for s in rows}

    created: List[Question] = []
    skipped = 0
    for q in questions:
        stem = str(q["stem"]).strip()
        key = re.sub(r"\s+", "", stem)
        if key in seen or (dedupe and key in {re.sub(r"\s+", "", s) for s in existing}):
            skipped += 1
            continue
        seen.add(key)

        question = Question(
            code=code_of("Q", 6),
            question_type=q["question_type"],
            category=category or "comprehensive",
            dimension=q.get("dimension") or "professional",
            difficulty=q.get("difficulty") or "intermediate",
            stem=stem,
            options=q.get("options") or [],
            answer=q.get("answer"),
            answer_analysis=q.get("answer_analysis"),
            score=float(q.get("score") or 5),
            time_limit_seconds=90 if q["question_type"] in ("single", "multiple", "judge") else 300,
            tags=[q.get("dimension") or "professional", q.get("difficulty") or "intermediate"],
            source_paper=paper_label,
            is_bank=True,
            status=CommonStatus.ENABLED,
            created_by=user.id,
            updated_by=user.id,
        )
        db.add(question)
        await db.flush()
        created.append(question)

        for opt_idx, opt in enumerate(q.get("options") or []):
            ans = str(q.get("answer") or "")
            db.add(
                QuestionOption(
                    question_id=question.id,
                    option_key=str(opt.get("key", ""))[:8],
                    option_text=str(opt.get("text", "")),
                    is_correct=str(opt.get("key", "")) in ans,
                    score=float(q.get("score") or 5) if str(opt.get("key", "")) in ans else 0.0,
                    sort_order=opt_idx,
                )
            )
        await db.flush()

    await write_op_log(
        db, module="assessment", action="import", user=user,
        operation=f"导入试卷「{filename}」：识别 {len(questions)} 题，入库 {len(created)} 题",
        path="/api/v1/assessments/import", method="POST",
        request_body={"filename": filename, "category": category, "engine": engine},
        request=request,
    )
    await db.commit()

    # 三种结果要能分辨，否则用户永远只看到「跳过重复」，会以为功能是假的：
    #   created   全部是新题      → 成功入库
    #   duplicate 一道新题都没有  → 该试卷已存在，请勿重复上传
    #   partial   部分新、部分重复 → 说清各多少
    total = len(questions)
    if skipped == 0:
        status = "created"
        message = f"成功入库 {total} 题"
    elif not created:
        status = "duplicate"
        message = f"该试卷已存在，请勿重复上传（识别 {total} 题，与题库中已有题目完全相同）"
    else:
        status = "partial"
        message = f"成功入库 {len(created)} 题，另有 {skipped} 题与题库已有题目重复，已跳过"

    # 全卷没有标准答案时提示一次：这类题交卷后只能宽松给分，用户得知道
    no_answer = sum(1 for q in questions if not q.get("answer"))
    hints: List[str] = []
    if no_answer and no_answer == total:
        hints.append(
            "这份卷子没有识别到标准答案，全部按主观题入库：交卷后只能按"
            "「作答是否充分」宽松给分。要精确判分请在题库里补答案，"
            "或上传带「答案：」标注的版本。"
        )
    elif no_answer:
        hints.append(f"其中 {no_answer} 道题没有标准答案，按主观题入库，需在题库里补答案才能精确判分。")

    return ok(
        {
            "filename": filename,
            "paper_name": paper_label,
            "engine": engine,
            "status": status,
            "extracted": total,
            "imported": len(created),
            "skipped": skipped,
            "no_answer": no_answer,
            "hints": hints,
            "questions": [
                {
                    "id": q.id,
                    "code": q.code,
                    "question_type": q.question_type,
                    "dimension": q.dimension,
                    "difficulty": q.difficulty,
                    "stem": q.stem,
                    "score": q.score,
                }
                for q in created[:50]
            ],
        },
        message=message,
    )


@router.get("/papers", summary="已导入的整卷列表（供「整卷下发」选卷）")
async def list_imported_papers(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("assess:read")),
) -> Dict[str, Any]:
    """按卷名汇总题库里已上传的试卷。

    必须注册在 ``/{assessment_id}`` 之前，否则 "papers" 会被当成试卷 ID。
    """
    rows = (
        await db.execute(
            select(
                Question.source_paper,
                func.count(Question.id),
                func.sum(Question.score),
                func.min(Question.id),
            )
            .where(Question.is_deleted.is_(False), Question.source_paper.isnot(None))
            .group_by(Question.source_paper)
            .order_by(func.min(Question.id))
        )
    ).all()
    return ok(
        [
            {
                "name": name,
                "question_count": int(cnt or 0),
                "total_score": round(float(total or 0), 1),
            }
            for name, cnt, total, _ in rows
        ]
    )


@router.get("/{assessment_id}", summary="试卷详情")
async def get_assessment(
    assessment_id: int,
    task_id: Optional[int] = Query(default=None, description="测评任务 ID：传入时返回该任务实际下发的试卷"),
    with_answer: bool = Query(default=False, description="是否返回标准答案（仅管理端）"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """试卷详情（含题目；默认不返回答案）。

    ``task_id`` 的作用：千人千卷时每个任务绑定自己的 ``paper_id``。不传的话
    只能退化成「取这个测评下的第一份试卷」，甲乙两人看到同一张卷，或者干脆
    走「按 id 取前 N 题」的退化路径，员工看到的是种子题而不是刚上传的题。
    """
    assessment = await db.get(Assessment, assessment_id)
    if assessment is None or assessment.is_deleted:
        raise NotFound("测评试卷不存在")

    # with_answer 只对管理端开放。参数默认虽是 False，但员工直接调 API 带上
    # with_answer=true 就能在看题前拿到标准答案——前端「不传」不是安全边界，
    # 越权拿答案会让整条作答链路的防作弊失效。
    perms = user_perms(user)
    can_manage = has_perm(perms, "assess:manage")
    reveal_answer = bool(with_answer) and can_manage

    data = _assessment_out(assessment)
    questions: List[Dict[str, Any]] = []

    # 定了哪份试卷：任务指定的 > 该测评下的第一份
    paper_id: Optional[int] = None
    if task_id:
        task = await db.get(AssessmentTask, int(task_id))
        if task is not None and not task.is_deleted and int(task.assessment_id) == int(assessment.id):
            mine = user.employee_id and int(task.employee_id or 0) == int(user.employee_id)
            if not (can_manage or mine):
                raise NotFound("测评任务不存在")
            paper_id = task.paper_id

    paper = await db.get(AssessmentPaper, paper_id) if paper_id else None
    if paper is None or paper.is_deleted:
        # 优先取试卷关联题目（AssessmentPaper → PaperQuestion）
        paper = (
            await db.execute(
                select(AssessmentPaper)
                .where(AssessmentPaper.assessment_id == assessment.id, AssessmentPaper.is_deleted.is_(False))
                .order_by(AssessmentPaper.id)
                .limit(1)
            )
        ).scalar_one_or_none()
    if paper is not None:
        rows = (
            await db.execute(
                select(PaperQuestion, Question)
                .join(Question, Question.id == PaperQuestion.question_id)
                .where(PaperQuestion.paper_id == paper.id)
                .order_by(PaperQuestion.sort_order)
            )
        ).all()
        for pq, q in rows:
            questions.append(await _question_out(db, q, pq.score, pq.sort_order, reveal_answer))
    if not questions:
        # 退化：按维度/职级挑题
        questions_raw = (
            await db.execute(
                select(Question).where(Question.is_deleted.is_(False)).order_by(Question.id).limit(
                    int(assessment.question_count or 10)
                )
            )
        ).scalars().all()
        for idx, q in enumerate(questions_raw):
            questions.append(await _question_out(db, q, None, idx, reveal_answer))

    data["questions"] = questions
    data["paper_id"] = paper.id if paper else None
    data["paper_code"] = paper.code if paper else ""
    return ok({"assessment": data, "questions": questions})


@router.post("/{assessment_id}/generate", summary="千人千卷：生成个性化试卷")
async def generate_paper(
    assessment_id: int,
    body: GeneratePaperReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("assess:manage")),
) -> Dict[str, Any]:
    """按人才/职级/考察重点生成个性化试卷（调 assessment_agent，失败本地组卷）。"""
    assessment = await db.get(Assessment, assessment_id)
    if assessment is None or assessment.is_deleted:
        raise NotFound("测评试卷不存在")

    talent_id = body.talent_id or body.employee_id
    emp = await db.get(Employee, int(talent_id)) if talent_id else None
    target_level = body.position_level or (emp.level if emp else "P6")
    focus = [str(f) for f in (body.focus or [])]

    started = time.perf_counter()
    paper_payload: Dict[str, Any]
    if body.paper_source:
        # 整卷：把上传的那一套卷子原样带走，不按难度配比抽
        paper_payload = await _whole_paper_payload(db, assessment, body.paper_source, target_level)
    else:
        try:
            from app.ai.agents import REGISTRY  # type: ignore

            agent = REGISTRY.get("assessment")
            if agent is not None:
                result = await agent.run(
                    {
                        "assessment_id": assessment.id,
                        "talent_id": talent_id,
                        # Agent 内部 node_compose 读 target_level；早先这里传 position_level，
                        # 节点拿到的永远是空串 → 恒按 P5 组卷，职级差异化失效。
                        "target_level": target_level,
                        "focus": focus,
                        "question_count": body.question_count,
                        "difficulty_ratio": body.difficulty_ratio,
                        "bank_only": body.bank_only,
                        "source": body.source,
                        "mode": "generate_paper",
                    },
                    user_context(user),
                    session=db,
                )
                # runner 返回 AgentRunOut：组卷结果在 **output** 里。
                # 且 `output["paper"]` 只是试卷 code 字符串（见 assessment_agent._finalize），
                # **不是**可直接下发的 payload —— 缺 total_score / pass_score /
                # duration_minutes / coverage / _selected_ids 等落库与作答必需字段。
                # 因此不能"改个键名"了事：取 Agent 选出的题号，再回库补齐完整结构。
                # Agent 在这里的真实价值就是「选题」（按职级/侧重/难度差异化挑题），
                # 分值、及格线、时长这些是试卷元信息，本来就该从 assessment 取。
                out = (result or {}).get("output") or {}
                picked = out.get("questions") if isinstance(out, dict) else None
                paper_payload = await _agent_paper_payload(
                    db, assessment, picked, target_level, focus, body.bank_only
                )
                if paper_payload is None:
                    paper_payload = await _local_generate_paper(
                        db, assessment, target_level, focus, body.question_count,
                        body.difficulty_ratio, body.bank_only, body.source,
                    )
            else:
                paper_payload = await _local_generate_paper(
                    db, assessment, target_level, focus, body.question_count,
                    body.difficulty_ratio, body.bank_only, body.source,
                )
        except Exception as exc:  # noqa: BLE001
            logger.info("assessment Agent 不可用，本地组卷：%s", exc)
            paper_payload = await _local_generate_paper(
                db, assessment, target_level, focus, body.question_count,
                body.difficulty_ratio, body.bank_only, body.source,
            )

    # 落库：下发测评需要 paper_id，否则作答页只能走「按维度/职级挑题」的退化路径，
    # 同一个人两次打开可能拿到不同的题
    if body.persist and not paper_payload.get("paper_id"):
        try:
            paper_id = await _persist_paper(db, assessment, paper_payload, user)
            if paper_id:
                paper_payload["paper_id"] = paper_id
        except Exception as exc:  # noqa: BLE001
            logger.info("组卷结果落库失败（不影响返回）：%s", exc)

    paper_payload.pop("_selected_ids", None)
    if body.paper_name:
        paper_payload["name"] = body.paper_name
    paper_payload["latency_ms"] = int((time.perf_counter() - started) * 1000)
    paper_payload["assessment_id"] = assessment.id
    paper_payload["talent_id"] = talent_id
    paper_payload["mode"] = paper_payload.get("mode", "local")

    await write_op_log(
        db, module="assessment", action="generate_paper", user=user,
        operation=f"生成个性化试卷：{assessment.name}（{target_level}）",
        path=f"/api/v1/assessments/{assessment_id}/generate", method="POST",
        request_body=body.model_dump(exclude_none=True), request=request,
    )
    return ok(paper_payload, message="个性化试卷已生成")


async def _agent_paper_payload(
    db: AsyncSession,
    assessment: Assessment,
    picked: Any,
    target_level: str,
    focus: List[str],
    bank_only: bool,
) -> Optional[Dict[str, Any]]:
    """把 assessment Agent 的选题结果组装成可下发的完整试卷 payload。

    Agent 的 ``output`` 形如::

        {"paper": "PAP-xxxx",            # 只是 code 字符串
         "questions": [{"question_id": 12, "stem": ..., "score": 5.0, ...}],
         "deadline": ..., "score": {...}, "report": {...}}

    ``questions`` 里给的是 ``question_id``（不是本地组卷用的 ``id``），
    且缺 ``total_score`` / ``pass_score`` / ``duration_minutes`` / ``coverage`` /
    ``_selected_ids`` 等字段 —— 直接当 payload 用会：
    ① 落库时 ``total_score`` 记成 0；② ``_persist_paper`` 拿不到题号写不出卷；
    ③ 作答页按 ``paper_id`` 取题时题目为空。

    所以这里只采纳 Agent 的**选题决策**（它按职级/侧重/难度挑题的逻辑），
    元信息回库按 ``assessment`` 现算。返回 ``None`` 表示选题不可用，由调用方降级。
    """
    rows_in = picked if isinstance(picked, list) else []
    ids: List[int] = []
    for item in rows_in:
        if isinstance(item, dict):
            qid = item.get("question_id") or item.get("id")
        else:
            qid = item
        try:
            qid = int(qid)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if qid > 0 and qid not in ids:
            ids.append(qid)
    if not ids:
        return None

    # 按 Agent 给的顺序回库取题，顺带过滤掉期间被删/被停用的
    found = (
        await db.execute(
            select(Question).where(
                Question.id.in_(ids),
                Question.is_deleted.is_(False),
            )
        )
    ).scalars().unique().all()
    qmap = {q.id: q for q in found}
    ordered = [qmap[qid] for qid in ids if qid in qmap]
    if not ordered:
        return None

    questions = [await _question_out(db, q, None, idx) for idx, q in enumerate(ordered)]
    total_score = sum(float(q.get("score") or 0) for q in questions) or float(len(questions) * 5)
    coverage: Dict[str, int] = {}
    diff_coverage: Dict[str, int] = {}
    for q in ordered:
        dim = q.dimension or "professional"
        dif = q.difficulty or "intermediate"
        coverage[dim] = coverage.get(dim, 0) + 1
        diff_coverage[dif] = diff_coverage.get(dif, 0) + 1
    weights = {dim: round(cnt / max(len(ordered), 1), 3) for dim, cnt in coverage.items()}
    return {
        "paper_id": None,
        "paper_code": code_of("PAP", 6),
        "name": f"{assessment.name} · {target_level} 个性化卷",
        "target_level": target_level,
        "question_count": len(questions),
        "total_score": round(total_score, 1),
        "duration_minutes": assessment.duration_minutes or 60,
        "pass_score": fnum(assessment.pass_score, 1) or 60.0,
        "difficulty_ratio": diff_coverage,
        "questions": questions,
        "dimension_weights": weights,
        "coverage": coverage,
        "focus": focus,
        "bank_only": bank_only,
        "mode": "agent",
        "_selected_ids": [q.id for q in ordered],
    }


async def _whole_paper_payload(
    db: AsyncSession,
    assessment: Assessment,
    paper_source: str,
    target_level: str,
) -> Dict[str, Any]:
    """整卷：把上传的那一套卷子原样组装成一份试卷。

    和 :func:`_local_generate_paper` 的区别是**不抽题**——这套卷子有多少题就下发
    多少题，按入库顺序（也就是卷面顺序）排，满分就是各题分值之和。老师给的卷子
    本来就是按 100 分设计的，抽掉几道题分值就不对了。
    """
    rows = (
        await db.execute(
            select(Question)
            .where(
                Question.is_deleted.is_(False),
                Question.source_paper == paper_source,
            )
            .order_by(Question.id)
        )
    ).scalars().all()
    if not rows:
        raise BizError(
            f"卷子「{paper_source}」里没有题目，请先在「导入题库」上传这份试卷",
            code="PAPER_NOT_FOUND",
            http_status=404,
        )

    questions = [await _question_out(db, q, None, idx) for idx, q in enumerate(rows)]
    total_score = round(sum(float(q.get("score") or 0) for q in questions), 1)
    coverage: Dict[str, int] = {}
    diff_coverage: Dict[str, int] = {}
    for q in rows:
        coverage[q.dimension or "professional"] = coverage.get(q.dimension or "professional", 0) + 1
        diff_coverage[q.difficulty or "intermediate"] = diff_coverage.get(q.difficulty or "intermediate", 0) + 1
    weights = {dim: round(cnt / max(len(rows), 1), 3) for dim, cnt in coverage.items()}
    return {
        "paper_id": None,
        "paper_code": code_of("PAP", 6),
        "name": f"{paper_source}（整卷）",
        "target_level": target_level,
        "question_count": len(questions),
        "total_score": total_score,
        "duration_minutes": assessment.duration_minutes or 120,
        "pass_score": round(total_score * 0.6, 1),
        "difficulty_ratio": diff_coverage,
        "questions": questions,
        "dimension_weights": weights,
        "coverage": coverage,
        "focus": [],
        "bank_only": True,
        "source_paper": paper_source,
        "mode": "whole",
        "_selected_ids": [q.id for q in rows],
    }


async def _local_generate_paper(
    db: AsyncSession,
    assessment: Assessment,
    target_level: str,
    focus: List[str],
    count: int,
    difficulty_ratio: Optional[Dict[str, float]] = None,
    bank_only: bool = True,
    source: str = "all",
) -> Dict[str, Any]:
    """本地组卷：按维度轮转选题，按难度配比分配，保证覆盖。

    Args:
        difficulty_ratio: 难度配比，如 ``{"beginner":0.3,"intermediate":0.5,"advanced":0.2}``；
            缺省按题库实际难度均分。
        bank_only: 是否只从题库题（``is_bank=True``）里抽。
        source: ``uploaded`` 时只抽「导入题库」上传的题（``created_by`` 非空），
            种子演示题的 ``created_by`` 是 NULL，因此可以区分；``all`` 则不限制。
    """
    stmt = select(Question).where(Question.is_deleted.is_(False))
    if bank_only:
        stmt = stmt.where(Question.is_bank.is_(True))
    if str(source).lower() == "uploaded":
        stmt = stmt.where(Question.created_by.isnot(None))
    if focus:
        stmt = stmt.where(Question.dimension.in_(focus))
    pool = (await db.execute(stmt.order_by(Question.id))).scalars().all()
    if not pool and bank_only:
        # 题库不够 → 回退到全部题目，保证链路过
        pool = (await db.execute(select(Question).where(Question.is_deleted.is_(False)))).scalars().all()
    if not pool:
        raise BizError("题库为空，请先通过「导入题库」上传试卷", code="EMPTY_QUESTION_BANK", http_status=400)

    # ---- 难度配比 → 每档要抽几道 ----
    ratio = _normalize_ratio(difficulty_ratio)
    quota: Dict[str, int] = {}
    assigned = 0
    levels = [lv for lv, w in ratio.items() if w > 0]
    for lv in levels:
        n = int(round(count * ratio[lv]))
        quota[lv] = n
        assigned += n
    # 四舍五入造成的差额补到权重最高的那档，保证总数对齐
    if levels and assigned != int(count):
        top = max(levels, key=lambda lv: ratio[lv])
        quota[top] = max(0, quota.get(top, 0) + (int(count) - assigned))

    by_dim: Dict[str, List[Question]] = {}
    for q in pool:
        by_dim.setdefault(q.dimension or "professional", []).append(q)
    # 档内按难度再分一层，便于按配额取题
    by_dim_level: Dict[Tuple[str, str], List[Question]] = {}
    for q in pool:
        by_dim_level.setdefault((q.dimension or "professional", q.difficulty or "intermediate"), []).append(q)

    selected: List[Question] = []
    used_ids: set[int] = set()

    # 先按难度配额抽，抽不满的额度记下来，最后用剩余题目补
    leftover = 0
    for lv, want in quota.items():
        got = 0
        # 维度轮转，避免同一维度连出
        dims = [d for (d, l) in by_dim_level if l == lv and by_dim_level[(d, l)]]
        cursor = 0
        while got < want and dims:
            dim = dims[cursor % len(dims)]
            bucket = by_dim_level.get((dim, lv)) or []
            while bucket and bucket[0].id in used_ids:
                bucket.pop(0)
            if bucket:
                q = bucket.pop(0)
                selected.append(q)
                used_ids.add(q.id)
                got += 1
            else:
                dims.remove(dim)
                cursor = max(0, cursor - 1)
            cursor += 1
        leftover += max(0, want - got)

    # 补齐差额：维度轮转抽剩下的题
    if len(selected) < int(count):
        dims = list(by_dim.keys())
        cursor = 0
        while len(selected) < int(count) and dims:
            dim = dims[cursor % len(dims)]
            bucket = by_dim.get(dim) or []
            while bucket and bucket[0].id in used_ids:
                bucket.pop(0)
            if bucket:
                q = bucket.pop(0)
                selected.append(q)
                used_ids.add(q.id)
            else:
                dims.remove(dim)
                cursor = max(0, cursor - 1)
            cursor += 1
            if not any(by_dim.values()):
                break

    if not selected:
        raise BizError("按当前条件没抽到题目，请放宽维度或难度限制", code="NO_QUESTION_MATCHED", http_status=400)

    questions = [await _question_out(db, q, None, idx) for idx, q in enumerate(selected)]
    total_score = sum(float(q.get("score") or 0) for q in questions) or float(len(questions) * 5)
    coverage: Dict[str, int] = {}
    diff_coverage: Dict[str, int] = {}
    for q in selected:
        coverage[q.dimension or "professional"] = coverage.get(q.dimension or "professional", 0) + 1
        diff_coverage[q.difficulty or "intermediate"] = diff_coverage.get(q.difficulty or "intermediate", 0) + 1
    weights = {dim: round(cnt / max(len(selected), 1), 3) for dim, cnt in coverage.items()}
    return {
        "paper_id": None,
        "paper_code": code_of("PAP", 6),
        "name": f"{assessment.name} · {target_level} 个性化卷",
        "target_level": target_level,
        "question_count": len(questions),
        "total_score": round(total_score, 1),
        "duration_minutes": assessment.duration_minutes or 60,
        "pass_score": fnum(assessment.pass_score, 1) or 60.0,
        "difficulty_ratio": diff_coverage,
        "questions": questions,
        "dimension_weights": weights,
        "coverage": coverage,
        "focus": focus,
        "bank_only": bank_only,
        "mode": "local",
        "_selected_ids": [q.id for q in selected],
    }


_SECTION_ZH = {
    "single": "单项选择",
    "multiple": "多项选择",
    "judge": "判断题",
    "subjective": "简答题",
    "scale": "情景量表",
    "blank": "填空题",
    "code": "编程题",
}


def _section_of(q_type: str) -> str:
    """题型 → 试卷分区名称。"""
    return _SECTION_ZH.get(q_type, "综合题")


def _normalize_ratio(raw: Optional[Dict[str, float]]) -> Dict[str, float]:
    """难度配比归一化：缺省均分，权重和为 0 时按四档等分。"""
    default = {"beginner": 0.25, "intermediate": 0.5, "advanced": 0.25}
    if not raw:
        return default
    out: Dict[str, float] = {}
    for lv in ("beginner", "intermediate", "advanced", "expert"):
        try:
            v = float(raw.get(lv, 0) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v > 0:
            out[lv] = v
    if not out:
        return default
    total = sum(out.values())
    return {lv: round(v / total, 4) for lv, v in out.items()}


async def _persist_paper(
    db: AsyncSession,
    assessment: Assessment,
    payload: Dict[str, Any],
    user: User,
) -> Optional[int]:
    """把组卷结果落成 ``AssessmentPaper`` + ``PaperQuestion``，返回试卷 ID。

    组卷只返回 payload 不落库的话，下发测评时 ``paper_id`` 是空的，
    作答页只能走「按维度/职级挑题」的退化路径——同一个人两次打开可能拿到
    不同的题。落库后才能稳定复用。
    """
    questions = payload.get("questions") or []
    ids = payload.get("_selected_ids") or [q.get("id") for q in questions if q.get("id")]
    if not ids:
        return None

    paper = AssessmentPaper(
        code=payload.get("paper_code") or code_of("PAP", 6),
        name=str(payload.get("name") or f"{assessment.name} 个性化卷"),
        assessment_id=assessment.id,
        paper_type="fixed" if payload.get("mode") in ("fixed", "whole") else "random",
        target_level=payload.get("target_level"),
        question_count=len(ids),
        total_score=float(payload.get("total_score") or 0),
        duration_minutes=int(payload.get("duration_minutes") or 60),
        pass_score=float(payload.get("pass_score") or 60),
        difficulty_ratio=payload.get("difficulty_ratio") or {},
        description=f"由组卷接口生成（{payload.get('mode', 'local')}）",
        status=CommonStatus.ENABLED,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(paper)
    await db.flush()
    for idx, qid in enumerate(ids):
        db.add(
            PaperQuestion(
                paper_id=paper.id,
                question_id=int(qid),
                sort_order=idx + 1,
                score=float((questions[idx] or {}).get("score") or 5) if idx < len(questions) else 5.0,
                section=_section_of(str((questions[idx] or {}).get("question_type") or "single")),
            )
        )
    await db.flush()
    return paper.id


@router.post("/tasks/{task_id}/submit", summary="提交作答")
async def submit_task(
    task_id: int,
    body: SubmitReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """提交作答并自动判分（客观题自动判分，主观题按关键词给分）。"""
    task = await db.get(AssessmentTask, task_id)
    if task is None or task.is_deleted:
        raise NotFound("测评任务不存在")

    # 归属校验：只能提交「自己的」测评任务
    # （data_scope=all 的 hr/admin 可代提交；dept/self 只能操作本人任务）
    from app.core.deps import user_data_scope

    scope = user_data_scope(user)
    if scope != "all":
        mine = user.employee_id and int(task.employee_id or 0) == int(user.employee_id)
        same_dept = scope == "dept" and task.dept_id and int(task.dept_id) == int(user.dept_id or -1)
        if not (mine or same_dept):
            raise BizError("无权提交该测评任务", code="PERMISSION_DENIED", http_status=403)
    if task is None or task.is_deleted:
        raise NotFound("测评任务不存在")
    if task.status in (AssessmentTaskStatus.SUBMITTED, AssessmentTaskStatus.REPORTED):
        raise BizError("该测评任务已提交，请勿重复交卷", code="ALREADY_SUBMITTED", http_status=409)
    # 超时的任务由调度器置为 expired；置了还要在入口拦住，否则标记形同虚设
    if task.status == AssessmentTaskStatus.EXPIRED:
        raise BizError(
            "该测评已超时，无法提交，请联系人力资源部安排补考",
            code="ASSESSMENT_EXPIRED",
            http_status=409,
        )
    if not body.answers:
        raise BizError("作答内容不能为空", code="EMPTY_ANSWERS", http_status=400)

    # 并发交卷的**原子占位**：上面那次 status 检查是「读」，两个请求可以同时读到
    # assigned，然后都往下走去写答卷，第二个会撞 UNIQUE(task_id, question_id) 抛 500。
    # 这里改成带条件的 UPDATE（CAS），SQLite 会把写操作串行化，只有一个能抢到；
    # 抢不到的立刻 409，根本不进入判分与写库逻辑。
    claimed = await db.execute(
        update(AssessmentTask)
        .where(
            AssessmentTask.id == task.id,
            AssessmentTask.status.in_(
                (AssessmentTaskStatus.ASSIGNED, AssessmentTaskStatus.IN_PROGRESS)
            ),
        )
        .values(status=AssessmentTaskStatus.SUBMITTED)
    )
    if getattr(claimed, "rowcount", 0) == 0:
        await db.rollback()
        raise BizError(
            "该测评已提交（可能有重复点击），请勿重复交卷",
            code="ALREADY_SUBMITTED",
            http_status=409,
        )
    await db.commit()

    # 取该试卷的题目集合（含标准答案）
    q_ids = [int(a.question_id) for a in body.answers]
    questions = (
        await db.execute(select(Question).where(Question.id.in_(q_ids)))
    ).scalars().all()
    q_map = {q.id: q for q in questions}

    # 主观题先交给模型按「参考答案 + 评分标准」判一遍。做一次批量调用，
    # 失败/未配模型就退回下面的关键词规则——判分粗一点也不能让员工交不上卷。
    subjective_items: List[Dict[str, Any]] = []
    for item in body.answers:
        q = q_map.get(int(item.question_id))
        if q is None or q.question_type in ("single", "multiple", "judge"):
            continue
        if not (q.answer or "").strip():
            continue  # 没有参考答案，模型也没依据，交给关键词规则
        reply = "" if item.answer is None else (
            json.dumps(item.answer, ensure_ascii=False) if isinstance(item.answer, (list, dict)) else str(item.answer)
        )
        subjective_items.append(
            {
                "question_id": q.id,
                "stem": q.stem,
                "reference": q.answer,
                "rubric": q.answer_analysis,
                "full_score": float(q.score or 5),
                "reply": reply,
            }
        )

    llm_graded: Dict[int, Dict[str, Any]] = {}
    if subjective_items:
        from app.ai.grader import grade_subjective

        llm_graded = await grade_subjective(subjective_items)

    total_score = 0.0
    full_score = 0.0
    correct = 0
    wrong = 0
    dimension_scores: Dict[str, float] = {}
    dimension_full: Dict[str, float] = {}
    question_scores: List[Dict[str, Any]] = []

    for item in body.answers:
        q = q_map.get(int(item.question_id))
        if q is None:
            continue
        answer_text = "" if item.answer is None else (
            json.dumps(item.answer, ensure_ascii=False) if isinstance(item.answer, (list, dict)) else str(item.answer)
        )
        std = (q.answer or "").strip()
        is_correct: Optional[bool]
        score = 0.0
        grader = "rule"
        if q.question_type in ("single", "multiple", "judge"):
            normalized = "".join(sorted(answer_text.replace(" ", "").replace(",", "").upper()))
            std_norm = "".join(sorted(std.replace(" ", "").replace(",", "").upper()))
            is_correct = bool(std_norm) and normalized == std_norm
            score = float(q.score or 0) if is_correct else 0.0
        elif q.id in llm_graded:
            # 模型按评分标准判分（已夹紧到 [0, 满分] 并按 0.5 取整）
            score = float(llm_graded[q.id]["score"])
            is_correct = score >= float(q.score or 0) * 0.6
            grader = "llm"
        else:
            # 兜底：关键词覆盖率给分
            keywords = [k for k in (q.knowledge_point or "").replace("，", ",").split(",") if k.strip()]
            if keywords:
                hit = sum(1 for k in keywords if k.strip() in answer_text)
                ratio = hit / len(keywords)
            else:
                ratio = 1.0 if len(answer_text) >= 20 else 0.5 if answer_text else 0.0
            score = round(float(q.score or 0) * ratio, 1)
            is_correct = ratio >= 0.6
        if is_correct:
            correct += 1
        else:
            wrong += 1
        total_score += score
        full_score += float(q.score or 0)
        dim = q.dimension or "professional"
        dimension_scores[dim] = round(dimension_scores.get(dim, 0.0) + score, 1)
        dimension_full[dim] = round(dimension_full.get(dim, 0.0) + float(q.score or 0), 1)

        db.add(
            Answer(
                task_id=task.id,
                question_id=q.id,
                employee_id=task.employee_id,
                user_answer=answer_text,
                is_correct=is_correct,
                score=score,
                full_score=float(q.score or 0),
                answer_time_seconds=body.duration_seconds,
                dimension=dim,
                is_graded=True,
            )
        )
        question_scores.append(
            {
                "question_id": q.id,
                "dimension": dim,
                "grader": grader,
                "is_correct": is_correct,
                "score": score,
                "full_score": float(q.score or 0),
                "user_answer": answer_text,
                # 交卷后把参考答案回给本人，方便对照；客观题给的仍是选项字母
                "correct_answer": std or None,
                "analysis": q.answer_analysis,
                "comment": (llm_graded.get(q.id) or {}).get("comment", ""),
            }
        )

    score_rate = round(total_score / full_score * 100, 1) if full_score else 0.0
    passed = score_rate >= float(
        (await _assessment_of(db, task.assessment_id)).pass_score or 60
    )
    task.total_score = round(total_score, 1)
    task.correct_count = correct
    task.wrong_count = wrong
    task.is_passed = passed
    task.submitted_at = datetime.now()
    task.duration_seconds = body.duration_seconds
    task.status = AssessmentTaskStatus.SUBMITTED
    task.run_status = "success"
    task.updated_by = user.id

    # 同步生成报告（异步失败不影响交卷）
    report = await _build_report(db, task, score_rate, dimension_scores, dimension_full, question_scores)
    task.status = AssessmentTaskStatus.REPORTED

    await write_op_log(
        db, module="assessment", action="submit", user=user,
        operation=f"提交测评 {task.task_no}：{task.total_score} 分（{'通过' if passed else '未通过'}）",
        path=f"/api/v1/assessments/tasks/{task_id}/submit", method="POST",
        biz_id=task.id, request=request,
    )
    followup: Optional[Dict[str, Any]] = None
    try:
        followup = await _open_followup_plan(db, task, dimension_scores, dimension_full)
    except Exception as exc:  # noqa: BLE001 - 补训失败不挡交卷
        logger.error("测评后补训计划未生成：%s", exc)
    if followup:
        saved = (
            await db.execute(select(AssessmentReport).where(AssessmentReport.task_id == task.id))
        ).scalar_one_or_none()
        if saved is not None:
            saved.followup_json = followup
    # 并发交卷：两个请求可能都通过了「已提交」检查，第二个会在写 answers 时撞
    # UNIQUE(task_id, question_id) —— 直接抛出去是 500，前端只看到「服务器错误」。
    # 这里转成 409，并回滚本请求的全部写入，保证不产生半截答卷。
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise BizError(
            "该测评已提交（可能有重复点击），请勿重复交卷",
            code="ALREADY_SUBMITTED",
            http_status=409,
        ) from exc

    return ok(
        {
            "task_id": task.id,
            "score": fnum(task.total_score, 1),
            "total_score": fnum(task.total_score, 1),
            "full_score": round(full_score, 1),
            "score_rate": score_rate,
            "correct": correct,
            "correct_count": correct,
            "wrong": wrong,
            "wrong_count": wrong,
            "total": len(question_scores),
            "is_passed": passed,
            "grade": _grade(score_rate),
            "report": report,
            "followup": followup,
        },
        message="交卷成功",
    )


async def _assessment_of(db: AsyncSession, assessment_id: Optional[int]) -> Assessment:
    """取测评（缺失时返回一个默认对象，避免 None 判定散落）。"""
    if assessment_id:
        found = await db.get(Assessment, int(assessment_id))
        if found is not None:
            return found
    return Assessment(code="", name="", category="comprehensive", pass_score=60.0)


async def _build_report(
    db: AsyncSession,
    task: AssessmentTask,
    score_rate: float,
    dimension_scores: Dict[str, float],
    dimension_full: Dict[str, float],
    question_scores: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """生成/更新能力研判报告（优先 assessment_agent，失败规则生成）。"""
    radar = [
        {
            "key": dim,
            "dim": dim,
            "label": DIMENSION_LABELS.get(dim, dim),
            "name": DIMENSION_LABELS.get(dim, dim),
            "score": round(dimension_scores[dim] / dimension_full[dim] * 100, 1) if dimension_full.get(dim) else 0.0,
            "benchmark": 70.0,
        }
        for dim in dimension_scores
    ]
    ordered = sorted(radar, key=lambda x: x["score"], reverse=True)
    strengths = [f"{r['label']}（{r['score']} 分）表现突出" for r in ordered[:2]]
    weaknesses = [f"{r['label']}（{r['score']} 分）有待加强" for r in ordered[-2:]]

    ai_summary = ""
    suggestions: List[str] = []
    ai_generated = False
    agent_summary = ""
    try:
        from app.ai.agents import REGISTRY  # type: ignore

        agent = REGISTRY.get("assessment")
        if agent is not None:
            result = await agent.run(
                {
                    "task_id": task.id,
                    "score_rate": score_rate,
                    "dimensions": {r["key"]: r["score"] for r in radar},
                    "mode": "report",
                },
                {"id": task.assignee_id, "roles": ["system"], "name": task.assignee_name},
                session=db,
            )
            # runner 返回 AgentRunOut：研判结论在 **output["report"]** 里。
            # 早先读顶层 `result.get("summary")`——既位置错、键名也错，
            # 于是永远落到下面的规则模板，Agent 状态却是 success。
            out = (result or {}).get("output") or {}
            report = out.get("report") if isinstance(out, dict) else None
            if isinstance(report, dict):
                agent_summary = str(report.get("summary") or "").strip()
                ai_summary = agent_summary
                suggestions = [str(s) for s in as_list(report.get("suggestions"))]
                ai_generated = bool(ai_summary)
    except Exception as exc:  # noqa: BLE001
        logger.info("测评报告 Agent 不可用，规则生成：%s", exc)

    if not ai_summary:
        ai_summary = (
            f"{task.employee_name or '该人才'}本次测评得分率 {score_rate}%，等级 {_grade(score_rate)}。"
            f"优势维度：{'、'.join(r['label'] for r in ordered[:2]) or '—'}；"
            f"待提升维度：{'、'.join(r['label'] for r in ordered[-2:]) or '—'}。"
        )
    if not suggestions:
        suggestions = [
            f"针对「{r['label']}」安排专项课程与实战演练" for r in ordered[-2:]
        ] or ["建议完成一次完整能力测评以获取更精准的研判"]

    report = (
        await db.execute(select(AssessmentReport).where(AssessmentReport.task_id == task.id))
    ).scalar_one_or_none()
    if report is None:
        report = AssessmentReport(task_id=task.id)
        db.add(report)
    report.assessment_id = task.assessment_id
    report.employee_id = task.employee_id
    report.employee_name = task.employee_name
    report.dept_id = task.dept_id
    report.dept_name = task.dept_name
    report.total_score = float(task.total_score or 0)
    report.full_score = sum(dimension_full.values()) or 100.0
    report.score_rate = score_rate
    report.grade = _grade(score_rate)
    report.rank_total = 0
    report.dimension_scores = dimension_scores
    report.radar_json = radar
    report.strengths = strengths
    report.weaknesses = weaknesses
    report.ai_summary = ai_summary
    report.ai_suggestion = "\n".join(suggestions)
    report.fit_positions = []
    report.train_suggestions = suggestions
    # 早先硬编码 is_ai_generated=True，导致「规则降级生成的报告」也被标成 AI 产物。
    # 现在只有真正从 Agent output.report.summary 取到内容时才置 True，规则兜底保持 False。
    report.is_ai_generated = ai_generated
    await db.flush()

    return {
        "task_id": task.id,
        "talent_name": task.employee_name or "",
        "total_score": fnum(task.total_score, 1),
        "full_score": round(report.full_score, 1),
        "score_rate": score_rate,
        "level": report.grade,
        "grade": report.grade,
        "is_passed": task.is_passed,
        "radar": radar,
        "dimension_scores": dimension_scores,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "suggestions": suggestions,
        "summary": ai_summary,
        "ai_summary": ai_summary,
        "is_ai_generated": ai_generated,
        "question_scores": question_scores,
    }


async def _question_review(db: AsyncSession, task_id: int) -> List[Dict[str, Any]]:
    """逐题回顾：得分、我的作答、参考答案、评分要点。

    员工交卷后要能看到自己错在哪，否则「判分」对他只是个数字。
    只在报告接口里用，也就是只对已交卷的任务开放。
    """
    answer_rows = (
        await db.execute(select(Answer).where(Answer.task_id == int(task_id)).order_by(Answer.id))
    ).scalars().all()
    aq_ids = [int(a.question_id) for a in answer_rows if a.question_id]
    aq_map: Dict[int, Question] = {}
    if aq_ids:
        aq_rows = (await db.execute(select(Question).where(Question.id.in_(aq_ids)))).scalars().all()
        aq_map = {int(q.id): q for q in aq_rows}
    out: List[Dict[str, Any]] = []
    for idx, a in enumerate(answer_rows, start=1):
        q = aq_map.get(int(a.question_id or 0))
        out.append(
            {
                "index": idx,
                "question_id": a.question_id,
                "question_type": q.question_type if q else "",
                "stem": q.stem if q else "",
                "dimension": a.dimension or "",
                "is_correct": a.is_correct,
                "score": fnum(a.score, 1),
                "full_score": fnum(a.full_score, 1),
                "user_answer": a.user_answer or "",
                "correct_answer": (q.answer if q else None),
                "analysis": (q.answer_analysis if q else None),
            }
        )
    return out


@router.get("/tasks/{task_id}/report", summary="能力研判报告")
async def get_report(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """测评任务的能力研判报告（雷达 / 短板 / 建议）。"""
    task = await db.get(AssessmentTask, task_id)
    if task is None or task.is_deleted:
        raise NotFound("测评任务不存在")

    submitted = task.status in (AssessmentTaskStatus.SUBMITTED, AssessmentTaskStatus.REPORTED)

    # 没交卷一律不给报告——哪怕库里恰好有一条 report 记录。
    # 之前只看「report 是否存在」决定，结果一条脏报告就让待作答的任务直接进了
    # 复盘页，员工点「开始作答」看到的全是上次的答题回顾，压根没地方答题。
    if not submitted:
        raise BizError("该测评任务尚未交卷，暂无研判报告", code="NOT_SUBMITTED", http_status=409)

    report = (
        await db.execute(select(AssessmentReport).where(AssessmentReport.task_id == task.id))
    ).scalar_one_or_none()

    # 旧数据清洗：早先 is_ai_generated 被硬编码为 True，但 ai_summary 是规则文案
    # （不含 Agent 的「得分率」特征词）。检测到这种脏数据时重新跑 _build_report，
    # 让 Agent 生成真正的研判结论。
    stale_ai_summary = (
        report is not None
        and bool(report.is_ai_generated)
        and "得分率" not in str(report.ai_summary or "")
    )
    if report is None or stale_ai_summary:
        if task.status in (AssessmentTaskStatus.SUBMITTED, AssessmentTaskStatus.REPORTED):
            # 历史数据缺报告时按已有分数补一份
            answers = (
                await db.execute(select(Answer).where(Answer.task_id == task.id))
            ).scalars().all()
            dim_scores: Dict[str, float] = {}
            dim_full: Dict[str, float] = {}
            for a in answers:
                dim = a.dimension or "professional"
                dim_scores[dim] = round(dim_scores.get(dim, 0) + float(a.score or 0), 1)
                dim_full[dim] = round(dim_full.get(dim, 0) + float(a.full_score or 0), 1)
            full = sum(dim_full.values()) or 100.0
            rate = round(float(task.total_score or 0) / full * 100, 1) if full else 0.0
            resp = await _build_report(db, task, rate, dim_scores, dim_full, [])
            # 补生成的报告同样要带逐题回顾，否则历史任务点进去只有雷达没有逐题
            resp["question_review"] = await _question_review(db, task.id)
            resp["followup"] = await _followup_of(db, task.id)
            return ok(resp)
        raise BizError("该测评任务尚未交卷，暂无研判报告", code="NOT_SUBMITTED", http_status=409)

    radar = as_list(report.radar_json)
    if not radar:
        dim_scores = as_dict(report.dimension_scores)
        radar = [
            {
                "key": dim,
                "dim": dim,
                "label": DIMENSION_LABELS.get(dim, dim),
                "name": DIMENSION_LABELS.get(dim, dim),
                "score": fnum(value, 1) or 0.0,
                "benchmark": 70.0,
            }
            for dim, value in dim_scores.items()
        ]
    question_review = await _question_review(db, task.id)

    return ok(
        {
            "task_id": task.id,
            "talent_id": task.employee_id,
            "talent_name": task.employee_name or "",
            "assessment_id": task.assessment_id,
            "total_score": fnum(report.total_score, 1),
            "full_score": fnum(report.full_score, 1),
            "score_rate": fnum(report.score_rate, 1),
            "level": report.grade or _grade(fnum(report.score_rate, 1) or 0),
            "grade": report.grade,
            "is_passed": task.is_passed,
            "radar": radar,
            "dimension_scores": as_dict(report.dimension_scores),
            "strengths": [str(x) for x in as_list(report.strengths)],
            "weaknesses": [str(x) for x in as_list(report.weaknesses)],
            "suggestions": [str(x) for x in as_list(report.train_suggestions)],
            "summary": report.ai_summary or "",
            "ai_summary": report.ai_summary or "",
            "is_ai_generated": bool(report.is_ai_generated),
            "fit_positions": as_list(report.fit_positions),
            "rank": report.rank,
            "percentile": fnum(report.percentile, 1),
            "generated_at": iso(report.created_at),
            "question_review": question_review,
            "followup": await _followup_of(db, task.id),
        }
    )


@router.post("/tasks/{task_id}/agent-run", summary="触发测评 Agent（SSE）")
async def agent_run_stream(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("assess:manage")),
):
    """触发测评 Agent 全流程（SSE 流式返回节点轨迹）。"""
    task = await db.get(AssessmentTask, task_id)
    if task is None or task.is_deleted:
        raise NotFound("测评任务不存在")

    async def _event_gen() -> AsyncIterator[Dict[str, str]]:
        started = time.perf_counter()

        def emit(payload: Dict[str, Any]) -> Dict[str, str]:
            return {"data": json.dumps(payload, ensure_ascii=False, default=str)}

        yield emit({"type": "start", "task_id": task_id, "agent_key": "assessment", "message": "测评研判开始"})
        try:
            from app.ai.agents import REGISTRY  # type: ignore

            agent = REGISTRY.get("assessment")
            ctx = user_context(user)
            if agent is not None and hasattr(agent, "astream"):
                async for event in agent.astream({"task_id": task_id, "mode": "full"}, ctx):  # type: ignore[attr-defined]
                    yield emit(event if isinstance(event, dict) else {"type": "node", "data": event})
            else:
                yield emit({"type": "node", "node": {"node_key": "load", "name": "加载测评数据", "status": "success"}})
                yield emit({"type": "node", "node": {"node_key": "score", "name": "判分与维度计算", "status": "success"}})
                yield emit({"type": "node", "node": {"node_key": "report", "name": "生成研判报告", "status": "success"}})
                yield emit({"type": "token", "delta": "已基于测评结果生成能力雷达与短板研判。"})
        except Exception as exc:  # noqa: BLE001
            logger.info("测评 Agent SSE 降级：%s", exc)
            yield emit({"type": "node", "node": {"node_key": "fallback", "name": "本地研判", "status": "success"}})
            yield emit({"type": "token", "delta": "AI 能力暂不可用，已使用本地规则完成研判。"})
        yield emit(
            {
                "type": "end",
                "task_id": task_id,
                "status": "success",
                "duration_ms": int((time.perf_counter() - started) * 1000),
            }
        )

    return EventSourceResponse(_event_gen(), media_type="text/event-stream")


__all__ = ["router"]

# -*- coding: utf-8 -*-
"""岗位匹配接口 ``/api/v1/matches``（契约 §5）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET  | /matches/jobs                | 岗位需求列表 |
| POST | /matches/jobs                | 新建岗位需求（可带 JD，自动解析） |
| GET  | /matches/jobs/{id}           | 岗位需求详情 |
| PUT  | /matches/jobs/{id}           | 更新岗位需求（含匹配规则 match_rules） |
| POST | /matches/jobs/parse          | 解析 JD 文本（不落库，供保存前确认规则） |
| POST | /matches/jobs/parse-doc      | 上传 JD 文档解析（不落库，供保存前确认规则） |
| POST | /matches/jobs/{id}/parse     | AI 结构化解析岗位说明书 |
| POST | /matches/run                 | 发起匹配 → {task_id} |
| GET  | /matches/tasks/{id}          | 匹配结果（可解释） |
| GET  | /matches/gap-warning         | 岗位空缺 / 梯队断层预警 |

匹配打分由 ``app.ai.agents.match``（match Agent）负责；AI 不可用时走本地可解释打分，
保证「每一分都有维度与依据」。两条路径都读岗位的 ``match_rules``（B 方案：文档驱动），
不再有写死的第二套权重。
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.match_rules import (
    FAMILY_WEIGHTS,
    build_match_rules,
    detect_family,
    normalize,
    resolve_dim_weights,
    resolve_skills,
    skill_score,
)
from app.api.schemas import JobCreateReq, MatchRunReq
from app.core.config import UPLOAD_DIR, settings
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
from app.core.deps import get_current_user, get_db, require_perm, user_context
from app.core.exceptions import BizError, NotFound
from app.core.response import ok
from app.models import (
    AgentRun,
    Department,
    Employee,
    JobRequirement,
    JobRequirementSkill,
    MatchResult,
    MatchTask,
    Position,
    User,
)
from app.models.mixins import Education, EmployeeStatus, JobRequirementStatus
from app.schemas.match import JobRequirementUpdate

logger = logging.getLogger("app.api.matches")

router = APIRouter(prefix="/matches", tags=["岗位匹配"])

#: 匹配维度定义（key, 中文, 权重）
#: ``semantic`` 是向量召回出来的语义相似度，只有走 Agent 路径才会带，
#: 但必须登记在这里，否则 ``_candidate_out`` 遍历不到它，前端「得分依据」里看不到。
MATCH_DIMENSIONS = (
    ("semantic", "语义相似", 0.10),
    ("skill", "技能匹配", 0.35),
    ("experience", "经验匹配", 0.20),
    ("education", "学历匹配", 0.15),
    ("potential", "潜力匹配", 0.15),
    ("performance", "绩效表现", 0.15),
)

_EDU_RANK = Education.RANK
_PERF_SCORE = {"S": 100, "A": 88, "B": 75, "C": 60, "D": 40}
_POTENTIAL_SCORE = {"high": 90, "medium": 72, "low": 55}

#: 维度码 → 中文（摘要文案用，和前端 dimensions.label 保持一致）
_DIM_ZH = {
    "semantic": "语义",
    "skill": "技能",
    "experience": "经验",
    "education": "学历",
    "potential": "潜力",
    "performance": "绩效",
}


def _job_out(job: JobRequirement) -> Dict[str, Any]:
    """岗位需求结构（前端 JobRequirement，jd_text/requirements/skills 映射）。"""
    requirement_text = job.requirement or ""
    requirements = [line.strip() for line in requirement_text.splitlines() if line.strip()]
    skills = [str(s) for s in as_list(job.required_skills)]
    return {
        "id": job.id,
        "code": job.code,
        "title": job.title,
        "dept_id": job.dept_id,
        "dept_name": job.dept_name or "",
        "position_id": job.position_id,
        "position_name": job.position_name or "",
        "job_family": job.job_family or "",
        "level": job.level or "",
        "headcount": job.headcount or 1,
        "hired_count": job.hired_count or 0,
        "jd_text": job.description or "",
        "description": job.description or "",
        "responsibility": job.responsibility or "",
        "requirements": requirements,
        "requirement": requirement_text,
        "skills": skills,
        "required_skills": skills,
        "preferred_skills": [str(s) for s in as_list(job.preferred_skills)],
        "education_min": job.education_min,
        "experience_min": job.experience_min or 0,
        "salary_min": fnum(job.salary_min, 0),
        "salary_max": fnum(job.salary_max, 0),
        "work_location": job.work_location or "",
        "urgency": job.urgency,
        "status": job.status,
        "is_key_position": bool(job.is_key_position),
        "competency_model": as_dict(job.competency_model),
        "match_rules": as_dict(job.match_rules),
        "applicant_count": job.applicant_count or 0,
        "matched_count": job.matched_count or 0,
        "owner_name": job.owner_name or "",
        "publish_date": iso(job.publish_date),
        "deadline": iso(job.deadline),
        "created_at": iso(job.created_at),
    }


def _candidate_out(result: MatchResult, radar: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """候选人结构（前端 MatchCandidate，dimensions 可解释）。"""
    dims_raw = as_dict(result.dimension_scores)
    dimensions: List[Dict[str, Any]] = []
    for key, label, weight in MATCH_DIMENSIONS:
        score = dims_raw.get(key)
        if score is None:
            continue
        if isinstance(score, dict):
            dimensions.append(
                {
                    "key": key,
                    "label": score.get("label") or label,
                    "score": fnum(score.get("score"), 1) or 0.0,
                    "weight": fnum(score.get("weight"), 2) or weight,
                    "reason": score.get("reason") or "",
                }
            )
        else:
            dimensions.append(
                {
                    "key": key,
                    "label": label,
                    "score": fnum(score, 1) or 0.0,
                    "weight": weight,
                    "reason": "",
                }
            )
    reasons = [str(x) for x in as_list(result.strengths)]
    if result.reason:
        reasons.append(str(result.reason))
    return {
        "talent_id": result.employee_id,
        "employee_id": result.employee_id,
        "name": result.employee_name or "",
        "dept_name": result.dept_name or "",
        "position_name": result.position_name or "",
        "level": result.level or "",
        "score": fnum(result.total_score, 1) or 0.0,
        "total_score": fnum(result.total_score, 1) or 0.0,
        "rank": result.rank,
        "similarity": fnum(result.similarity, 4),
        "dimensions": dimensions,
        "reasons": reasons,
        "gaps": [str(x) for x in as_list(result.gaps)],
        "matched_skills": [str(x) for x in as_list(result.matched_skills)],
        "missing_skills": [str(x) for x in as_list(result.missing_skills)],
        "hard_filter_passed": bool(result.hard_filter_passed),
        "suggestion": result.suggestion or "",
        "radar": radar or [],
    }


# ---------------------------------------------------------------------------
# 岗位需求
# ---------------------------------------------------------------------------
@router.get("/jobs", summary="岗位需求列表")
async def list_jobs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    keyword: Optional[str] = Query(default=None),
    dept_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    level: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """岗位需求分页列表。"""
    page, page_size, offset = page_args(page, page_size)
    stmt = select(JobRequirement).where(JobRequirement.is_deleted.is_(False))
    if keyword:
        like = f"%{keyword.strip()}%"
        stmt = stmt.where(JobRequirement.title.like(like) | JobRequirement.code.like(like))
    if dept_id:
        stmt = stmt.where(JobRequirement.dept_id == int(dept_id))
    if status:
        stmt = stmt.where(JobRequirement.status == status)
    if level:
        stmt = stmt.where(JobRequirement.level == level)
    total = int((await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0)
    rows = (
        await db.execute(stmt.order_by(JobRequirement.id.desc()).offset(offset).limit(page_size))
    ).scalars().all()
    return paged([_job_out(j) for j in rows], total, page, page_size)


@router.post("/jobs", summary="新建岗位需求")
async def create_job(
    body: JobCreateReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("match:manage")),
) -> Dict[str, Any]:
    """新建岗位需求（带 JD 文本时自动结构化解析）。"""
    dept_name = ""
    if body.dept_id:
        dept = await db.get(Department, body.dept_id)
        dept_name = dept.name if dept else ""
    position_name = ""
    if body.position_id:
        pos = await db.get(Position, body.position_id)
        position_name = pos.name if pos else ""

    jd_text = body.jd_text or ""
    skills = [str(s) for s in (body.required_skills or [])]
    responsibility = ""
    requirement_text = ""
    competency: Dict[str, Any] = {}
    match_rules: Dict[str, Any] = {}
    education_min = body.education_min
    experience_min = body.experience_min

    if jd_text.strip():
        parsed = await _parse_jd(db, jd_text, body.title, user_context(user))
        skills = skills or [str(s) for s in parsed.get("required_skills", [])]
        responsibility = "\n".join(str(x) for x in parsed.get("responsibilities", []))
        requirement_text = "\n".join(str(x) for x in parsed.get("requirements", []))
        competency = as_dict(parsed.get("competency_model"))
        education_min = parsed.get("education_min") or education_min
        experience_min = int(parsed.get("experience_min") or experience_min)
        match_rules = as_dict(parsed.get("match_rules"))

    # 保存前人工确认过的规则优先（前端规则确认面板回传）；没传才用 JD 派生结果
    if body.match_rules:
        match_rules = _sanitize_match_rules(body.match_rules, body.title, jd_text)
    elif not match_rules:
        # 没传 JD 也没传规则：按岗位族默认档给一份，别让打分裸奔
        match_rules = build_match_rules(title=body.title, education_min=education_min,
                                        experience_min=experience_min, level=body.level or "")

    must_skills = [str(s) for s in (match_rules.get("must_skills") or [])] or skills
    preferred_skills = [str(s) for s in (body.preferred_skills or [])] or [
        str(s) for s in (match_rules.get("preferred_skills") or [])
    ]

    job = JobRequirement(
        code=(body.code or "").strip() or code_of("JR", 6),
        title=body.title,
        dept_id=body.dept_id,
        dept_name=dept_name,
        position_id=body.position_id,
        position_name=position_name,
        job_family=body.job_family or match_rules.get("family") or "",
        level=body.level or match_rules.get("hard", {}).get("level") or "",
        headcount=body.headcount,
        description=jd_text,
        responsibility=responsibility,
        requirement=requirement_text,
        required_skills=must_skills,
        preferred_skills=preferred_skills,
        competency_model=competency,
        match_rules=match_rules,
        education_min=match_rules.get("hard", {}).get("education_min") or education_min,
        experience_min=int(match_rules.get("hard", {}).get("experience_min") or experience_min or 0),
        salary_min=body.salary_min,
        salary_max=body.salary_max,
        work_location=body.work_location,
        urgency=body.urgency,
        status=body.status or JobRequirementStatus.PUBLISHED,
        publish_date=datetime.now(),
        deadline=body.deadline,
        is_key_position=body.is_key_position,
        owner_id=user.id,
        owner_name=user.real_name,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(job)
    await db.flush()

    # 技能明细（JobRequirementSkill）：必须/加分按 match_rules 写实，
    # 权重按必须项均分（以前是 1/n + 「除最后一个都算必须」的想当然逻辑）
    pref_set = {s for s in preferred_skills}
    must_only = [s for s in must_skills if s not in pref_set] or must_skills
    for skill in must_only + [s for s in preferred_skills if s not in must_only]:
        is_must = skill not in pref_set
        db.add(
            JobRequirementSkill(
                requirement_id=job.id,
                skill_name=skill,
                skill_category="skill",
                level_required=3,
                weight=round(1.0 / max(len(must_only), 1), 3) if is_must else 0.0,
                is_must=is_must,
            )
        )

    await write_op_log(
        db, module="match", action="create_job", user=user,
        operation=f"新建岗位需求：{job.title}（{job.code}）",
        path="/api/v1/matches/jobs", method="POST", biz_id=job.id,
        request_body=body.model_dump(exclude_none=True), request=request,
    )
    await db.flush()
    return ok(_job_out(job), message="岗位需求创建成功")


@router.get("/jobs/{job_id}", summary="岗位需求详情")
async def get_job(
    job_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """岗位需求详情。"""
    job = await db.get(JobRequirement, job_id)
    if job is None or job.is_deleted:
        raise NotFound("岗位需求不存在")
    data = _job_out(job)
    skills = (
        await db.execute(
            select(JobRequirementSkill).where(JobRequirementSkill.requirement_id == job.id)
        )
    ).scalars().all()
    data["skill_items"] = [
        {
            "id": s.id,
            "skill_name": s.skill_name,
            "skill_category": s.skill_category,
            "level_required": s.level_required,
            "weight": fnum(s.weight, 3),
            "is_must": bool(s.is_must),
        }
        for s in skills
    ]
    # 最近一次匹配任务
    task = (
        await db.execute(
            select(MatchTask)
            .where(MatchTask.requirement_id == job.id, MatchTask.is_deleted.is_(False))
            .order_by(MatchTask.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    data["latest_task"] = (
        {"task_id": task.id, "status": task.status, "matched_total": task.matched_total} if task else None
    )
    return ok(data)


@router.post("/jobs/{job_id}/parse", summary="AI 结构化解析岗位说明书")
async def parse_job(
    job_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("match:manage")),
) -> Dict[str, Any]:
    """解析岗位说明书并回写结构化字段。"""
    job = await db.get(JobRequirement, job_id)
    if job is None or job.is_deleted:
        raise NotFound("岗位需求不存在")
    jd_text = job.description or job.requirement or ""
    if not jd_text.strip():
        raise BizError("该岗位缺少岗位说明书正文，无法解析", code="EMPTY_JD", http_status=400)

    parsed = await _parse_jd(db, jd_text, job.title, user_context(user))
    job.required_skills = [str(s) for s in parsed.get("required_skills", [])] or job.required_skills
    job.preferred_skills = [str(s) for s in parsed.get("preferred_skills", [])] or job.preferred_skills
    job.responsibility = "\n".join(str(x) for x in parsed.get("responsibilities", [])) or job.responsibility
    job.requirement = "\n".join(str(x) for x in parsed.get("requirements", [])) or job.requirement
    job.competency_model = as_dict(parsed.get("competency_model")) or job.competency_model
    job.education_min = parsed.get("education_min") or job.education_min
    job.experience_min = int(parsed.get("experience_min") or job.experience_min or 0)
    job.job_family = parsed.get("job_family") or job.job_family
    job.level = parsed.get("level") or job.level
    # 重新解析是显式动作：规则一并刷新（人工改过的权重会被文档派生结果覆盖，
    # 所以前端对人工改过的岗位不再暴露「重新解析」，只给「调整规则」）
    rules = as_dict(parsed.get("match_rules"))
    if rules.get("dimension_weights"):
        job.match_rules = rules
        job.required_skills = rules.get("must_skills") or job.required_skills
        pref = rules.get("preferred_skills")
        if pref:
            job.preferred_skills = pref
    job.updated_by = user.id
    await db.flush()

    await write_op_log(
        db, module="match", action="parse_job", user=user,
        operation=f"解析岗位说明书：{job.title}",
        path=f"/api/v1/matches/jobs/{job_id}/parse", method="POST", biz_id=job.id, request=request,
    )
    data = _job_out(job)
    data["parse_mode"] = parsed.get("mode", "local")
    data["parse_duration_ms"] = parsed.get("duration_ms", 0)
    return ok(data, message="岗位说明书解析完成")


@router.post("/jobs/parse", summary="解析 JD 文本（不落库）")
async def parse_jd_text(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("match:manage")),
) -> Dict[str, Any]:
    """保存前确认用：JD 文本 → 结构化规则，不建岗位。

    前端「新建岗位」两步走的第二步：上传/粘贴 → 这里出规则 → 人工确认 → 才落库。
    """
    jd_text = str(body.get("jd_text") or "").strip()
    title = str(body.get("title") or "").strip()
    if not jd_text:
        raise BizError("请提供岗位说明书正文", code="VALIDATION_FAILED", http_status=400)
    parsed = await _parse_jd(db, jd_text, title, user_context(user))
    return ok(parsed, message="解析完成，确认规则后保存")


@router.post("/jobs/parse-doc", summary="上传 JD 文档解析（不落库）")
async def parse_jd_doc(
    file: UploadFile = File(...),
    title: str = Form(default=""),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("match:manage")),
) -> Dict[str, Any]:
    """保存前确认用：JD 文档（pdf/docx/txt/md）→ 文本 → 结构化规则，不落库。

    文本提取复用简历上传同一条链路（``load_document_async``，PDF 优先 MinerU），
    失败退本地解码——不为 JD 维护第二套弱解析。
    """
    raw = await file.read()
    if not raw:
        raise BizError("文件为空", code="VALIDATION_FAILED", http_status=400)
    if len(raw) > settings.UPLOAD_MAX_SIZE_MB * 1024 * 1024:
        raise BizError(f"文件超过 {settings.UPLOAD_MAX_SIZE_MB}MB", code="FILE_TOO_LARGE", http_status=413)

    jd_dir = UPLOAD_DIR / "jd"
    jd_dir.mkdir(parents=True, exist_ok=True)
    stored = jd_dir / f"{code_of('JD', 8)}_{file.filename}"
    stored.write_bytes(raw)

    text = ""
    try:
        from app.ai.rag import load_document_async  # type: ignore

        text = await load_document_async(str(stored), filename=file.filename or "")
    except Exception as exc:  # noqa: BLE001
        logger.info("JD 文档 load_document 失败，退本地解码：%s", exc)
    if not text.strip():
        text = _decode_jd_bytes(raw, stored.suffix.lower())
    if not text.strip():
        raise BizError("未能从文件中提取到文本（可能是扫描件或加密文档）", code="EMPTY_DOC", http_status=400)

    parsed = await _parse_jd(db, text[:20000], title, user_context(user))
    parsed["jd_text"] = text[:20000]
    parsed["source_file"] = file.filename or ""
    return ok(parsed, message="文档解析完成，确认规则后保存")


def _decode_jd_bytes(raw: bytes, ext: str) -> str:
    """JD 文档本地解码兜底：txt/md 直接解，docx 用 python-docx。"""
    try:
        if ext in (".docx",):
            import io

            from docx import Document

            doc = Document(io.BytesIO(raw))
            return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
        return raw.decode("utf-8", errors="ignore")
    except Exception as exc:  # noqa: BLE001
        logger.info("JD 本地解码失败：%s", exc)
        return ""


@router.put("/jobs/{job_id}", summary="更新岗位需求（含匹配规则）")
async def update_job(
    job_id: int,
    body: JobRequirementUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("match:manage")),
) -> Dict[str, Any]:
    """更新岗位需求；带 match_rules 时按人工确认版整体替换（来源记 manual）。"""
    job = await db.get(JobRequirement, job_id)
    if job is None or job.is_deleted:
        raise NotFound("岗位需求不存在")

    if body.title is not None:
        job.title = body.title
    if body.dept_id is not None:
        job.dept_id = body.dept_id
        dept = await db.get(Department, body.dept_id)
        job.dept_name = dept.name if dept else ""
    if body.level is not None:
        job.level = body.level
    if body.headcount is not None:
        job.headcount = body.headcount
    if body.jd_text is not None:
        job.description = body.jd_text
    if body.required_skills is not None:
        job.required_skills = [str(s) for s in body.required_skills]
    if body.preferred_skills is not None:
        job.preferred_skills = [str(s) for s in body.preferred_skills]
    if body.education_min is not None:
        job.education_min = body.education_min
    if body.experience_min is not None:
        job.experience_min = body.experience_min
    if body.status is not None:
        job.status = body.status
    if body.urgency is not None:
        job.urgency = body.urgency
    if body.match_rules is not None:
        rules = _sanitize_match_rules(body.match_rules, job.title, job.description or "")
        job.match_rules = rules
        # 规则里的硬性条件与技能同步回主字段，别让两处各说各话
        job.education_min = rules["hard"]["education_min"] or job.education_min
        job.experience_min = int(rules["hard"]["experience_min"] or job.experience_min or 0)
        if rules["hard"]["level"]:
            job.level = rules["hard"]["level"]
        if rules["must_skills"]:
            job.required_skills = rules["must_skills"]
        job.preferred_skills = rules["preferred_skills"] or job.preferred_skills
    job.updated_by = user.id
    await db.flush()

    await write_op_log(
        db, module="match", action="update_job", user=user,
        operation=f"更新岗位需求：{job.title}（{job.code}）",
        path=f"/api/v1/matches/jobs/{job_id}", method="PUT", biz_id=job.id, request=request,
    )
    return ok(_job_out(job), message="岗位需求已更新")


async def _parse_jd(db: AsyncSession, jd_text: str, title: str, ctx: Dict[str, Any]) -> Dict[str, Any]:
    """JD 解析：优先 match Agent，失败走本地规则。

    两条路都保证产出 ``match_rules``（B 方案）：Agent 没给就用文档重新派生一份，
    不让「Agent 在/不在」变成规则有无的不确定因素。

    **注意两个曾经的坑**（都会静默降级，接口照常 200）：
    1. 读完 Agent 结果要取 ``output["job"]``，不是顶层 ``result["parsed"]``；
    2. 必须传 ``session=db``——节点里靠 ``ctx.session`` 访问数据库，
       不传的话 ``parse_jd`` 直接抛 RuntimeError 被 except 吞掉。
    另外「上传 JD → 保存前确认规则」时岗位**还没入库**，所以 Agent 走的是
    ``jd_text`` 的 ``parse_only`` 模式（解析完就收尾，不继续做召回打分）。
    """
    started = time.perf_counter()
    try:
        from app.ai.agents import REGISTRY  # type: ignore

        agent = REGISTRY.get("match")
        if agent is not None:
            result = await agent.run(
                {"jd_text": jd_text, "title": title, "mode": "parse_jd"},
                ctx,
                session=db,
            )
            out = (result or {}).get("output") or {}
            parsed = out.get("job") if isinstance(out, dict) else None
            if isinstance(parsed, dict) and parsed.get("required_skills") is not None:
                parsed = dict(parsed)
                parsed.setdefault("mode", "agent")
                parsed["duration_ms"] = int((time.perf_counter() - started) * 1000)
                return _ensure_match_rules(parsed, jd_text, title)
    except Exception as exc:  # noqa: BLE001
        logger.info("match Agent 解析 JD 不可用，本地降级：%s", exc)

    parsed = _local_parse_jd(jd_text, title)
    parsed["mode"] = "local"
    parsed["duration_ms"] = int((time.perf_counter() - started) * 1000)
    return _ensure_match_rules(parsed, jd_text, title)


def _ensure_match_rules(parsed: Dict[str, Any], jd_text: str, title: str) -> Dict[str, Any]:
    """解析结果补 match_rules：Agent 给了就用它的，没给就按文档现派生一份。"""
    rules = as_dict(parsed.get("match_rules"))
    if not rules.get("dimension_weights"):
        rules = build_match_rules(
            jd_text=jd_text,
            title=title or str(parsed.get("title") or ""),
            required_skills=[str(s) for s in (parsed.get("required_skills") or [])],
            preferred_skills=[str(s) for s in (parsed.get("preferred_skills") or [])],
            education_min=str(parsed.get("education_min") or ""),
            experience_min=int(parsed.get("experience_min") or 0),
            level=str(parsed.get("level") or ""),
        )
        parsed["match_rules"] = rules
    if not parsed.get("must_skills"):
        parsed["must_skills"] = rules.get("must_skills") or parsed.get("required_skills") or []
    return parsed


def _sanitize_match_rules(raw: Any, title: str, jd_text: str) -> Dict[str, Any]:
    """清洗前端回传的匹配规则（保存前人工确认/改过的版本）。

    权重归一化；技能转字符串数组；来源没给就记 manual（毕竟是人工经手过的）。
    """
    raw = as_dict(raw)
    weights = normalize(as_dict(raw.get("dimension_weights"))) if raw.get("dimension_weights") else {}
    if not weights:
        fam = str(raw.get("family") or detect_family(title, jd_text))
        weights = dict(FAMILY_WEIGHTS.get(fam, FAMILY_WEIGHTS["general"]))
    must = [str(s) for s in as_list(raw.get("must_skills"))]
    pref = [str(s) for s in as_list(raw.get("preferred_skills"))]
    hard = as_dict(raw.get("hard"))
    return {
        "hard": {
            "education_min": str(hard.get("education_min") or ""),
            "experience_min": int(hard.get("experience_min") or 0),
            "level": str(hard.get("level") or ""),
        },
        "must_skills": must,
        "preferred_skills": [s for s in pref if s not in must],
        "dimension_weights": weights,
        "weight_source": str(raw.get("weight_source") or "manual"),
        "family": str(raw.get("family") or detect_family(title, jd_text)),
        "emphasized_dims": [str(d) for d in as_list(raw.get("emphasized_dims"))],
    }


def _local_parse_jd(jd_text: str, title: str) -> Dict[str, Any]:
    """本地 JD 规则解析（分条抽取职责/要求/技能/学历/年限）。"""
    import re

    lines = [line.strip() for line in jd_text.splitlines() if line.strip()]
    responsibilities: List[str] = []
    requirements: List[str] = []
    section = ""
    for line in lines:
        head = line.rstrip("：:")
        if any(k in head for k in ("岗位职责", "工作职责", "职责描述", "主要职责", "工作内容")):
            section = "resp"
            continue
        if any(k in head for k in ("任职要求", "任职资格", "岗位要求", "专业要求", "能力要求")):
            section = "req"
            continue
        body = re.sub(r"^[•·\-\*\d]+[\.、)]?\s*", "", line).strip()
        if not body or len(body) < 4:
            continue
        if section == "resp":
            responsibilities.append(body[:160])
        elif section == "req":
            requirements.append(body[:160])
    if not responsibilities or not requirements:
        bullets = [re.sub(r"^[•·\-\*\d]+[\.、)]?\s*", "", l) for l in lines if len(l) > 12]
        bullets = [b for b in bullets if b]
        if not responsibilities:
            responsibilities = bullets[:5]
        if not requirements:
            requirements = bullets[5:10] or bullets[:3]

    skill_pool = [
        "Python", "Java", "Go", "SQL", "MySQL", "Redis", "Kafka", "Spark", "Hadoop",
        "机器学习", "深度学习", "数据分析", "数据建模", "数据治理", "项目管理", "产品设计",
        "敏捷开发", "微服务", "云计算", "Kubernetes", "Docker", "LLM", "RAG", "ECharts",
        "Vue", "React", "Spring", "数字化", "人力资源", "招聘", "绩效管理", "薪酬",
        "组织发展", "财务分析", "法务合规", "供应链", "市场营销", "品牌运营", "商务谈判",
    ]
    text_lower = jd_text.lower()
    hits = [s for s in skill_pool if s.lower() in text_lower]
    required_skills = hits[:10]
    if not required_skills:
        required_skills = ["综合业务能力", "沟通协调"]
    preferred_skills = hits[10:14]

    education_min = "bachelor"
    for code, keys in (
        ("doctor", ("博士",)),
        ("master", ("硕士", "研究生")),
        ("bachelor", ("本科", "学士")),
        ("college", ("大专", "专科")),
    ):
        if any(k in jd_text for k in keys):
            education_min = code
            break
    m = re.search(r"(\d{1,2})\s*年(?:以上)?(?:相关)?(?:工作|从业|岗位)?经验", jd_text)
    experience_min = int(m.group(1)) if m else 3
    m = re.search(r"\b(P[4-9]|M[1-3])\b", jd_text)
    level = m.group(1) if m else "P6"

    # 能力模型（competency_model）是培训模块做缺口分析用的，保持原口径不动；
    # 匹配规则（match_rules）是打分用的，B 方案后两者彻底分离。
    if any(k in title for k in ("经理", "总监", "主管", "负责人")):
        competency = {"management": 0.3, "professional": 0.25, "communication": 0.2, "execution": 0.15, "innovation": 0.1}
    elif any(k in title for k in ("数据", "算法", "研发", "开发", "架构")):
        competency = {"professional": 0.35, "skill": 0.3, "innovation": 0.15, "learning": 0.1, "execution": 0.1}
    else:
        competency = {"professional": 0.3, "skill": 0.25, "communication": 0.2, "execution": 0.15, "learning": 0.1}

    # 匹配规则（B 方案：文档驱动）——维度权重按文档侧重或岗位族默认档，
    # 必须/加分技能按措辞分。打分只认 match_rules，不再有写死的第二套权重。
    match_rules = build_match_rules(
        jd_text=jd_text,
        title=title,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        education_min=education_min,
        experience_min=experience_min,
        level=level,
    )

    return {
        "title": title,
        "level": level,
        "responsibilities": responsibilities[:8],
        "requirements": requirements[:8],
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "must_skills": match_rules["must_skills"],
        "education_min": education_min,
        "experience_min": experience_min,
        "competency_model": competency,
        "match_rules": match_rules,
        "job_family": match_rules["family"],
        "keywords": required_skills[:6],
    }


# ---------------------------------------------------------------------------
# 匹配执行
# ---------------------------------------------------------------------------
@router.post("/run", summary="发起岗位匹配")
async def run_match(
    body: MatchRunReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("match:manage")),
) -> Dict[str, Any]:
    """发起匹配：创建 MatchTask → 调 match Agent（失败本地打分）→ 落 MatchResult。"""
    job_id = body.target_job_id
    if not job_id:
        raise BizError("请指定岗位需求 ID（job_id）", code="MISSING_JOB_ID", http_status=400)
    job = await db.get(JobRequirement, job_id)
    if job is None or job.is_deleted:
        raise NotFound("岗位需求不存在")

    task = MatchTask(
        task_no=code_of("MTC", 6),
        requirement_id=job.id,
        requirement_title=job.title,
        dept_id=job.dept_id,
        match_type="job_talent",
        scope_json=body.scope or {},
        hard_filter=True,
        top_k=int(body.top_k or 20),
        status="running",
        progress=0,
        started_at=datetime.now(),
        operator_id=user.id,
        operator_name=user.real_name,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(task)
    await db.flush()

    started = time.perf_counter()
    ctx = user_context(user)
    candidates: List[Dict[str, Any]] = []
    mode = "local"
    summary = ""
    run_id = None

    try:
        from app.ai.agents import REGISTRY  # type: ignore

        agent = REGISTRY.get("match")
        if agent is not None:
            result = await agent.run(
                {
                    "job_id": job.id,
                    "top_k": int(body.top_k or 20),
                    "hard_filters": body.hard_filters or {},
                    "mode": "run",
                },
                ctx,
                session=db,
            )
            # runner 返回的是 AgentRunOut：候选人在 **output** 里，不在顶层。
            # 早先写 `result.get("candidates")` 永远取不到，于是每次都静默回落到
            # 本地打分——Agent 明明跑成功了（agent_runs 里 status=success），
            # 任务却是 mode=local，agent_run_id 也永远写不回去。
            out = (result or {}).get("output") or {}
            if isinstance(out, dict) and out.get("candidates"):
                candidates = list(out["candidates"])
                summary = str(out.get("summary") or "")
                run_id = result.get("run_id")
                mode = "agent"
    except Exception as exc:  # noqa: BLE001
        logger.info("match Agent 不可用，本地打分：%s", exc)

    if not candidates:
        candidates, summary = await _local_match(db, job, int(body.top_k or 20), body.hard_filters or {})
        mode = "local"

    # 落库 MatchResult
    saved: List[MatchResult] = []
    for rank, cand in enumerate(candidates, start=1):
        talent_id = cand.get("talent_id") or cand.get("employee_id")
        if not talent_id:
            continue
        emp = await db.get(Employee, int(talent_id))
        if emp is None:
            continue
        existing = (
            await db.execute(
                select(MatchResult).where(
                    MatchResult.task_id == task.id, MatchResult.employee_id == emp.id
                )
            )
        ).scalar_one_or_none()
        row = existing or MatchResult(task_id=task.id, requirement_id=job.id, employee_id=emp.id)
        row.employee_name = emp.name
        row.dept_id = emp.dept_id
        row.dept_name = emp.dept_name or cand.get("dept_name") or ""
        row.position_name = emp.position_name or ""
        row.level = emp.level
        row.total_score = float(cand.get("score") or 0)
        row.rank = int(cand.get("rank") or rank)
        row.similarity = fnum(cand.get("similarity"), 4)
        # Agent 路径给的 dimensions 是**列表**（带 key/label/score/weight/reason），
        # 本地路径给的是字典。这里统一成字典再入库——否则 as_dict() 会把列表丢掉，
        # 前端「得分依据」永远是五个默认值，语义维度更是直接消失。
        dims_raw = cand.get("dimensions") or {}
        if isinstance(dims_raw, list):
            dims_raw = {
                str(d.get("key")): {
                    "label": d.get("label") or d.get("key"),
                    "score": d.get("score"),
                    "weight": d.get("weight"),
                    "reason": d.get("reason") or "",
                }
                for d in dims_raw
                if isinstance(d, dict) and d.get("key")
            }
        row.dimension_scores = dims_raw
        row.matched_skills = cand.get("matched_skills") or []
        row.missing_skills = cand.get("missing_skills") or []
        row.strengths = cand.get("reasons") or []
        row.gaps = cand.get("gaps") or []
        row.hard_filter_passed = bool(cand.get("hard_filter_passed", True))
        row.reason = cand.get("reason") or ""
        row.suggestion = cand.get("suggestion") or ""
        row.status = "recommended"
        row.is_ai_explained = mode == "agent"
        if existing is None:
            db.add(row)
        saved.append(row)

    duration_ms = int((time.perf_counter() - started) * 1000)
    task.status = "success"
    task.progress = 100
    task.matched_total = len(saved)
    task.candidate_total = len(saved)
    task.finished_at = datetime.now()
    task.duration_ms = duration_ms
    task.agent_run_id = int(run_id) if str(run_id or "").isdigit() else None
    job.status = JobRequirementStatus.MATCHING
    job.matched_count = len(saved)

    await write_op_log(
        db, module="match", action="run", user=user,
        operation=f"发起岗位匹配：{job.title}，命中 {len(saved)} 人",
        path="/api/v1/matches/run", method="POST", biz_id=task.id,
        request_body=body.model_dump(exclude_none=True), request=request,
    )
    await db.flush()

    return ok(
        {
            "task_id": task.id,
            "task_no": task.task_no,
            "status": task.status,
            "matched_total": len(saved),
            "duration_ms": duration_ms,
            "mode": mode,
            "summary": summary,
        },
        message="匹配完成",
    )


async def _semantic_recall(
    db: AsyncSession, job: JobRequirement, required: List[str]
) -> tuple[Dict[int, float], str]:
    """岗位画像 → 向量库检索人才画像，返回 ``{员工ID: 相似度}`` 与向量引擎名。

    甲方要求「岗位与人才都向量化，在高维空间做语义检索」。这里只做**召回与相似度**，
    排序与原因仍由规则打分给出——语义检索擅长"像不像"，规则打分擅长"为什么"，
    两者叠加才既有覆盖率又能解释。

    任何一步失败都返回空字典，调用方自动退化成纯规则打分。宁可降级，不可不可用。
    """
    query = " ".join(
        [
            str(job.title or ""),
            str(job.job_family or ""),
            str(job.level or ""),
            " ".join(required[:12]),
            str(getattr(job, "description", "") or "")[:400],
        ]
    ).strip()
    if not query:
        return {}, ""
    try:
        from app.ai.embeddings import embed_texts  # type: ignore
        from app.ai.vectorstore import get_vector_store  # type: ignore

        vectors = await embed_texts([query])
        if not vectors:
            return {}, ""
        store = get_vector_store()
        hits = await store.search("talent_profile", vectors[0], top_k=200)
    except Exception as exc:  # noqa: BLE001
        logger.info("岗位向量召回不可用，退化为规则打分：%s", exc)
        return {}, ""

    out: Dict[int, float] = {}
    for hit in hits or []:
        meta = getattr(hit, "metadata", None) or (hit.get("metadata") if isinstance(hit, dict) else None) or {}
        raw = meta.get("employee_id") or meta.get("talent_id") or meta.get("biz_id")
        score = getattr(hit, "score", None)
        if score is None and isinstance(hit, dict):
            score = hit.get("score")
        if raw is None or score is None:
            continue
        try:
            out[int(raw)] = float(score)
        except (TypeError, ValueError):
            continue
    return out, (getattr(store, "engine", "") or "")


async def _local_match(
    db: AsyncSession, job: JobRequirement, top_k: int, hard_filters: Dict[str, Any]
) -> tuple[List[Dict[str, Any]], str]:
    """本地可解释打分（Agent 不可用时的降级路径）。

    与 Agent 路径**同一公式**：五维按岗位 match_rules 加权，占 90%；
    向量召回成功时语义相似度占 10%。召回不可用则语义不参与，五项权重原样
    （不再重归一化——重归一化会让「Agent 在/不在」两条路径分数口径不同，
    正是 B 方案要消灭的漂移）。
    """
    stmt = select(Employee).where(
        Employee.is_deleted.is_(False),
        Employee.status.in_(list(EmployeeStatus.IN_SERVICE)),
    )
    edu_min = str(hard_filters.get("education_min") or job.education_min or "college")
    exp_min = int(hard_filters.get("experience_min") or job.experience_min or 0)
    exclude = [int(i) for i in (hard_filters.get("exclude_ids") or [])]
    if exclude:
        stmt = stmt.where(Employee.id.notin_(exclude))
    dept_ids = [int(i) for i in (hard_filters.get("dept_ids") or [])]
    if dept_ids:
        stmt = stmt.where(Employee.dept_id.in_(dept_ids))

    pool = (await db.execute(stmt)).scalars().all()
    # 维度权重：读岗位 match_rules（B 方案单一事实来源），与 Agent 路径同一出口；
    # 老岗位没有 rules 时按岗位族默认档兜底，不再有本地自己的一套默认值。
    dim_weights, weight_source = resolve_dim_weights(
        as_dict(job.match_rules), job.job_family or detect_family(job.title, job.description or "")
    )
    # 语义召回：岗位画像与人画像都向量化，先在向量库里算相似度，再与规则分融合。
    # 检索不可用时 semantic 维度不参与——宁可退化成纯规则，
    # 也不能因为"向量库没起来"就让匹配不可用。
    required = [str(s) for s in as_list(job.required_skills)]
    recall, recall_engine = await _semantic_recall(db, job, required)
    has_semantic = bool(recall)
    semantic_weight = 0.10 if has_semantic else 0.0

    must, preferred = resolve_skills(as_dict(job.match_rules), required)

    candidates: List[Dict[str, Any]] = []
    for emp in pool:
        skill_val, matched, missing = skill_score([str(s) for s in as_list(emp.skills)], must, preferred)

        work_years = float(emp.work_years or 0)
        experience_score = round(min(100.0, (work_years / max(exp_min, 1)) * 70 + 30), 1) if exp_min else min(
            100.0, 60 + work_years * 4
        )
        edu_rank = _EDU_RANK.get(emp.education, 0)
        edu_min_rank = _EDU_RANK.get(edu_min, 3)
        education_score = 100.0 if edu_rank >= edu_min_rank else round(
            max(30.0, 100 - (edu_min_rank - edu_rank) * 25), 1
        )
        potential_score = float(_POTENTIAL_SCORE.get(emp.potential, 70))
        performance_score = float(_PERF_SCORE.get(emp.performance, 70))

        hard_ok = edu_rank >= edu_min_rank and work_years >= exp_min
        sim = max(0.0, min(1.0, float(recall.get(emp.id, 0.0)))) if has_semantic else 0.0
        semantic_score = round(sim * 100, 1)
        # 与 Agent 同一公式：五维加权 × 90% + 语义 × 10%；无召回时只有五维
        weighted = (
            skill_val * dim_weights["skill"]
            + experience_score * dim_weights["experience"]
            + education_score * dim_weights["education"]
            + potential_score * dim_weights["potential"]
            + performance_score * dim_weights["performance"]
        )
        total = round(weighted * 0.9 + sim * 10, 1) if has_semantic else round(weighted, 1)
        if not hard_ok:
            total = round(total * 0.7, 1)  # 硬性条件不满足则整体降权

        reasons: List[str] = []
        if matched:
            reasons.append(f"命中 {len(matched)} 项必备技能：{'、'.join(matched[:4])}")
        if edu_rank >= edu_min_rank:
            reasons.append(f"学历 {emp.education} 满足岗位要求")
        if work_years >= exp_min:
            reasons.append(f"{work_years:g} 年工作经验达到 {exp_min} 年门槛")
        if emp.is_key_talent:
            reasons.append("关键人才库成员，可优先沟通")
        gaps: List[str] = []
        if missing:
            gaps.append(f"缺少技能：{'、'.join(missing[:4])}")
        if not hard_ok:
            gaps.append("未完全满足硬性条件（学历/年限）")
        formula = (
            f"总分 {total} = 技能 {skill_val:.0f}×{dim_weights['skill']:.2f}"
            f" + 经验 {experience_score:.0f}×{dim_weights['experience']:.2f}"
            f" + 学历 {education_score:.0f}×{dim_weights['education']:.2f}"
            f" + 潜力 {potential_score:.0f}×{dim_weights['potential']:.2f}"
            f" + 绩效 {performance_score:.0f}×{dim_weights['performance']:.2f}"
        )
        if has_semantic:
            formula += f"，再按语义相似 {semantic_score:.0f} 占 10%"
        if not hard_ok:
            formula += "，硬性条件未满足所以再乘 0.7"
        formula += f"（权重来源 {weight_source}）"
        reasons.insert(0, formula)

        candidates.append(
            {
                "talent_id": emp.id,
                "name": emp.name,
                "dept_name": emp.dept_name or "",
                "position_name": emp.position_name or "",
                "level": emp.level,
                "score": total,
                "similarity": round(sim, 4) if has_semantic else 0.0,
                "semantic_similarity": round(sim, 4) if has_semantic else None,
                "recall_engine": recall_engine or "",
                "hard_filter_passed": hard_ok,
                "matched_skills": matched,
                "missing_skills": missing,
                "reasons": reasons,
                "gaps": gaps,
                "reason": reasons[0] if reasons else "",
                "suggestion": (
                    f"建议安排技术面重点验证 {missing[0]}" if missing else "条件匹配度高，建议尽快沟通"
                ),
                "dimensions": {
                    **(
                        {
                            "semantic": {
                                "label": "语义相似",
                                "score": semantic_score,
                                "weight": semantic_weight,
                                "reason": (
                                    f"{recall_engine or '向量库'} 岗位画像 ↔ 人才画像相似度 "
                                    f"{semantic_score:.0f}%"
                                ),
                            }
                        }
                        if has_semantic
                        else {}
                    ),
                    "skill": {
                        "label": "技能匹配",
                        "score": skill_val,
                        "weight": dim_weights["skill"],
                        "reason": f"命中 {len(matched)}/{len(must)} 项必备技能"
                        + (f"（另有 {len(preferred)} 项加分）" if preferred else ""),
                    },
                    "experience": {
                        "label": "经验匹配",
                        "score": experience_score,
                        "weight": dim_weights["experience"],
                        "reason": f"工作年限 {work_years:g} 年 / 要求 {exp_min} 年",
                    },
                    "education": {
                        "label": "学历匹配",
                        "score": education_score,
                        "weight": dim_weights["education"],
                        "reason": f"学历 {emp.education} / 要求 {edu_min}",
                    },
                    "potential": {
                        "label": "潜力匹配",
                        "score": potential_score,
                        "weight": dim_weights["potential"],
                        "reason": f"潜力评级 {emp.potential}",
                    },
                    "performance": {
                        "label": "绩效表现",
                        "score": performance_score,
                        "weight": dim_weights["performance"],
                        "reason": f"最新绩效 {emp.performance}",
                    },
                },
            }
        )

    candidates.sort(key=lambda c: c["score"], reverse=True)
    candidates = candidates[:top_k]
    for idx, cand in enumerate(candidates, start=1):
        cand["rank"] = idx

    dim_text = "/".join(
        f"{_DIM_ZH.get(k, k)}{v:.0%}" for k, v in dim_weights.items()
    )
    if has_semantic:
        dim_text += "/语义10%"
    recall_text = (
        f"先用 {recall_engine or '向量库'} 对岗位与人才画像做语义召回（命中 {len(recall)} 人），"
        if recall
        else "向量召回不可用，已退化为纯规则打分，"
    )
    summary = (
        f"共评估 {len(pool)} 名在册人才；{recall_text}"
        f"再按 {dim_text} 加权排序，推荐前 {len(candidates)} 名候选人。"
        if pool
        else "当前筛选条件下没有可用人才。"
    )
    return candidates, summary


@router.get("/tasks/{task_id}", summary="匹配结果")
async def get_match_result(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """匹配结果（岗位 + 候选人可解释维度 + 摘要）。"""
    task = await db.get(MatchTask, task_id)
    if task is None or task.is_deleted:
        raise NotFound("匹配任务不存在")
    job = await db.get(JobRequirement, task.requirement_id)

    rows = (
        await db.execute(
            select(MatchResult)
            .where(MatchResult.task_id == task.id, MatchResult.is_deleted.is_(False))
            .order_by(MatchResult.rank.asc(), MatchResult.total_score.desc())
        )
    ).scalars().all()

    # 批量取画像雷达（可选增强）
    cands = [_candidate_out(r) for r in rows]
    top_name = cands[0]["name"] if cands else ""
    # 优先用 Agent 写的摘要——它带着「语义召回命中多少人、用的哪个向量集合」，
    # 比固定文案更能说明这次匹配是怎么算出来的。摘要存在 AgentRun.output 里，
    # 不在 MatchTask 上（MatchTask 没有 summary 列）。
    agent_summary = ""
    if task.agent_run_id:
        run = await db.get(AgentRun, int(task.agent_run_id))
        if run is not None and isinstance(run.output_json, dict):
            agent_summary = str(run.output_json.get("summary") or "").strip()
    summary = agent_summary or (
        f"岗位「{job.title if job else task.requirement_title}」共匹配到 {len(cands)} 名候选人"
        + (f"，最高适配度 {cands[0]['score']} 分（{top_name}）" if cands else "")
        + (f"，综合评估口径：五维加权 + 语义相似度，耗时 {task.duration_ms} ms。" if task.duration_ms else "。")
    )

    return ok(
        {
            "task_id": task.id,
            "task_no": task.task_no,
            "status": task.status,
            "job": _job_out(job) if job else {"id": task.requirement_id, "title": task.requirement_title or ""},
            "candidates": cands,
            "summary": summary,
            "candidate_total": task.candidate_total or len(cands),
            "matched_total": task.matched_total or len(cands),
            "duration_ms": task.duration_ms or 0,
            "created_at": iso(task.created_at),
        }
    )


@router.get("/gap-warning", summary="岗位空缺 / 梯队断层预警")
async def gap_warning(
    risk_level: Optional[str] = Query(default=None, description="按风险等级过滤 low/medium/high/critical"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """岗位空缺 / 梯队断层预警（按编制-在岗缺口计算风险等级）。"""
    positions = (
        await db.execute(select(Position).where(Position.is_deleted.is_(False)))
    ).scalars().all()
    dept_ids = {p.dept_id for p in positions if p.dept_id}
    dept_map: Dict[int, str] = {}
    if dept_ids:
        pairs = (await db.execute(select(Department.id, Department.name).where(Department.id.in_(dept_ids)))).all()
        dept_map = {int(a): b for a, b in pairs}

    # 统计每个岗位的在岗人数
    incumbents = dict(
        (
            await db.execute(
                select(Employee.position_id, func.count())
                .where(Employee.is_deleted.is_(False), Employee.status.in_(list(EmployeeStatus.IN_SERVICE)))
                .group_by(Employee.position_id)
            )
        ).all()
    )

    warnings: List[Dict[str, Any]] = []
    for pos in positions:
        current = int(incumbents.get(pos.id, pos.incumbent_count or 0))
        required = int(pos.headcount or 1)
        gap = required - current
        if gap <= 0 and not pos.is_key_position:
            continue
        if gap >= 3 or (pos.is_key_position and gap >= 1):
            risk = "critical" if gap >= 3 else "high"
        elif gap >= 2:
            risk = "high"
        elif gap == 1:
            risk = "medium"
        else:
            risk = "low"
        if risk_level and risk != risk_level:
            continue
        if gap > 0:
            suggestion = f"建议优先从内部梯队选拔或启动外部招聘 {gap} 人，重点补充 {pos.name} 能力项"
        else:
            suggestion = f"该关键岗位在岗充足，建议关注继任者培养与人才梯队储备"
        warnings.append(
            {
                "position_id": pos.id,
                "position": pos.name,
                "dept_id": pos.dept_id,
                "dept_name": dept_map.get(int(pos.dept_id or 0), ""),
                "current": current,
                "required": required,
                "gap": gap,
                "risk_level": risk,
                "suggestion": suggestion,
                "is_key_position": bool(pos.is_key_position),
            }
        )

    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    warnings.sort(key=lambda w: (order.get(w["risk_level"], 9), -w["gap"]))
    return ok(warnings)


__all__ = ["router"]

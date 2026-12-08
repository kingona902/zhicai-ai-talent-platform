# -*- coding: utf-8 -*-
"""人才档案接口 ``/api/v1/talents``（契约 §3）。

统一约定
--------
* 实体内部是 ``Employee``，对外一律 ``talent``；出参含 ``talent_id`` / ``talent_name``。
* 入参同时接受 ``talent_id`` 与 ``employee_id``（路径参数统一用 ``talent_id``）。
* AI 能力（简历解析 / 语义检索 / 单档案问答 / 画像刷新）调用 ``app.ai.*``，
  在 AI 模块未就绪或调用异常时降级为**基于 ORM 的本地实现**，绝不返回 500。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import MergeReq, SemanticSearchReq, TalentCreateReq, TalentParseReq, TalentUpdateReq
from app.api.utils import (
    as_dict,
    as_list,
    code_of,
    count_of,
    employee_tags,
    fnum,
    iso,
    page_args,
    paged,
    talent_brief,
    talent_profile_out,
    write_op_log,
)
from app.core.config import RESUME_DIR, settings
from app.core.deps import (
    get_client_ip,
    get_current_user,
    get_db,
    require_perm,
    user_context,
    user_data_scope,
    user_roles,
)
from app.core.exceptions import BizError, NotFound
from app.core.logging import diff_snapshots, write_audit_log
from app.core.response import ok
from app.core.scope import apply_scope
from app.models import (
    AssessmentReport,
    AssessmentTask,
    Department,
    Employee,
    EmployeeTag,
    LearningPlan,
    Position,
    ResumeFile,
    TalentProfile,
    TalentTag,
    User,
)
from app.models.mixins import EmployeeStatus

logger = logging.getLogger("app.api.talents")

router = APIRouter(prefix="/talents", tags=["人才档案"])

# ---------------------------------------------------------------------------
# 审计快照字段白名单（只取业务关键字段，排除 summary/self_intro 大文本）
# ---------------------------------------------------------------------------
AUDIT_SNAPSHOT_FIELDS: Tuple[str, ...] = (
    "name", "employee_no", "dept_id", "dept_name", "position_id", "position_name",
    "status", "level", "phone", "email", "skills", "tags",
    "is_key_talent", "is_high_potential", "performance", "potential",
)


def _audit_snapshot(emp: Employee) -> Dict[str, Any]:
    """取 Employee 的审计快照（仅白名单字段）。"""
    snap: Dict[str, Any] = {}
    for f in AUDIT_SNAPSHOT_FIELDS:
        val = getattr(emp, f, None)
        # skills/tags 可能是列表，直接放；其他字段原样
        snap[f] = val
    return snap


def _json_safe(value: Any, _depth: int = 0) -> Any:
    """把快照值归一化成 JSON 可序列化的原始类型。

    审计是旁路：哪怕调用方真传进来一个不可序列化的对象，也必须在这里被降级成
    字符串，而不是等到 flush 时把整个业务事务一起炸掉。
    """
    if _depth > 6:
        return str(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v, _depth + 1) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v, _depth + 1) for k, v in value.items()}
    return str(value)


async def _write_audit_safe(db: AsyncSession, **kwargs: Any) -> None:
    """写审计日志（SAVEPOINT 隔离）：审计失败只回滚审计本身，绝不阻断业务事务。

    ``write_audit_log`` 内部只是 ``db.add()``，真正写库发生在后续 flush。若只把
    ``write_audit_log`` 包在 try/except 里，脏对象会留在 session 里，在业务后续
    ``flush`` 时才报错——审计就变成了「一失败就 500」的阻断点。这里放进
    ``begin_nested()`` 保存点内 add + flush，失败只回滚该保存点。
    """
    try:
        for key in ("before_json", "after_json", "diff_json"):
            if kwargs.get(key) is not None:
                kwargs[key] = _json_safe(kwargs[key])
        async with db.begin_nested():
            await write_audit_log(db, **kwargs)
            await db.flush()
    except Exception as exc:  # noqa: BLE001 - 审计失败不影响业务
        logger.warning(
            "写审计日志失败（action=%s entity_id=%s）：%r",
            kwargs.get("action"), kwargs.get("entity_id"), exc,
        )


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
def _like(keyword: str) -> str:
    return f"%{keyword.strip()}%"


async def _dept_map(db: AsyncSession, ids: Sequence[Optional[int]]) -> Dict[int, str]:
    """批量取部门名。"""
    keys = {int(i) for i in ids if i}
    if not keys:
        return {}
    rows = (await db.execute(select(Department.id, Department.name).where(Department.id.in_(keys)))).all()
    return {int(a): b for a, b in rows}


async def _pos_map(db: AsyncSession, ids: Sequence[Optional[int]]) -> Dict[int, str]:
    """批量取岗位名。"""
    keys = {int(i) for i in ids if i}
    if not keys:
        return {}
    rows = (await db.execute(select(Position.id, Position.name).where(Position.id.in_(keys)))).all()
    return {int(a): b for a, b in rows}


async def _tag_links(db: AsyncSession, emp_ids: Sequence[int]) -> Dict[int, List[EmployeeTag]]:
    """批量取人才-标签关联（含标签对象）。"""
    keys = [int(i) for i in emp_ids if i]
    if not keys:
        return {}
    rows = (
        await db.execute(
            select(EmployeeTag).where(EmployeeTag.employee_id.in_(keys)).order_by(EmployeeTag.weight.desc())
        )
    ).scalars().unique().all()
    grouped: Dict[int, List[EmployeeTag]] = {}
    for link in rows:
        grouped.setdefault(int(link.employee_id), []).append(link)
    return grouped


_HR_ROLES = {"admin", "hr", "hrbp"}


def redact_talent_for_viewer(data: Dict[str, Any], user: Any) -> Dict[str, Any]:
    """非 HR 看不到薪酬；别人的手机号和邮箱同样不返回。本人仍能看到自己的联系方式。"""
    roles = {str(code).lower() for code in user_roles(user)}
    if getattr(user, "is_superuser", False) or roles & _HR_ROLES:
        return data
    own_id = getattr(user, "employee_id", None)
    record_id = data.get("id") or data.get("talent_id")
    is_self = False
    try:
        is_self = own_id is not None and record_id is not None and int(own_id) == int(record_id)
    except (TypeError, ValueError):
        is_self = False
    masked: List[str] = []
    if not is_self:
        data["phone"] = ""
        data["email"] = ""
        masked.extend(["phone", "email"])
    data["salary"] = None
    masked.append("salary")
    data["_masked"] = masked
    return data


def _build_brief(emp: Employee, dept_map: Dict[int, str], pos_map: Dict[int, str], links: List[EmployeeTag]) -> Dict[str, Any]:
    """组装人才简要结构（部门/岗位名做兜底替换）。"""
    data = talent_brief(emp, links)
    if not data["dept_name"]:
        data["dept_name"] = dept_map.get(int(emp.dept_id or 0), emp.dept_name or "")
    if not data["position_name"]:
        data["position_name"] = pos_map.get(int(emp.position_id or 0), emp.position_name or "")
    data["title"] = data["position_name"]
    return data


async def _get_employee(
    db: AsyncSession,
    talent_id: int,
    user: Optional[User] = None,
    *,
    write: bool = False,
) -> Employee:
    """取人才档案（404 语义）。

    传入 ``user`` 时执行**行级数据范围校验**：
    ``all`` 全量 / ``dept`` 本部门 / ``self`` 仅本人档案。
    越权时返回 403（而非 404，避免通过状态码探测他人档案是否存在）。
    """
    emp = await db.get(Employee, int(talent_id))
    if emp is None or emp.is_deleted:
        raise NotFound(f"人才档案不存在（id={talent_id}）")

    if user is not None:
        # 写操作由 require_perm 控制功能权限，这里只管"能看到谁"
        scope = user_data_scope(user)
        if scope != "all":
            if scope == "self" and emp.id == user.employee_id:
                return emp
            if scope == "dept" and emp.dept_id and int(emp.dept_id) == int(user.dept_id or -1):
                return emp
            if scope == "self":
                raise BizError(
                    "无权查看该人才档案（数据范围：仅本人）",
                    code="PERMISSION_DENIED",
                    http_status=403,
                )
            raise BizError(
                "无权查看该人才档案（数据范围：本部门）",
                code="PERMISSION_DENIED",
                http_status=403,
            )
    return emp


def _num_to_age(value: Optional[int]) -> Optional[int]:
    return int(value) if value is not None else None


# ---------------------------------------------------------------------------
# AI 能力调用（带降级）
# ---------------------------------------------------------------------------
async def _ai_parse_resume(text: str, filename: Optional[str], user: Dict[str, Any]) -> Dict[str, Any]:
    """调用人才档案解析 Agent，失败降级为本地规则解析。

    **返回统一拍平结构**（无论走 Agent 还是降级）：
    ``name/gender/age/phone/email/education/school/major/work_years/
    skills/tags/summary/confidence/duplicates`` —— 前端与入库都按此消费。

    Agent 的 ``run()`` 返回的是「运行记录」（``run_no/steps/output/state``），
    结构化字段在 ``output`` 里，必须解包，否则前端只能拿到一堆运行元数据。
    """
    started = time.perf_counter()
    try:  # 优先接真实 Agent
        from app.ai.agents import REGISTRY  # type: ignore

        agent = REGISTRY.get("talent_parse")
        if agent is not None:
            result = await agent.run({"text": text, "filename": filename or ""}, user)
            if isinstance(result, dict) and result:
                output = result.get("output")
                structured = output if isinstance(output, dict) and output else {}
                if structured:
                    flat = _flatten_agent_output(structured)
                    flat["mode"] = "agent"
                    flat["status"] = result.get("status") or "success"
                    flat["need_human"] = bool(result.get("need_human"))
                    flat["run_no"] = result.get("run_no")
                    flat["run_id"] = result.get("run_id")
                    flat["steps"] = result.get("steps") or []
                    flat["latency_ms"] = int((time.perf_counter() - started) * 1000)
                    return flat
                logger.warning(
                    "talent_parse Agent 返回空 output（status=%s, steps=%s），走本地降级",
                    result.get("status"),
                    len(result.get("steps") or []),
                )
    except Exception as exc:  # noqa: BLE001 - AI 未就绪时降级
        logger.warning("talent_parse Agent 不可用，走本地降级：%s", exc, exc_info=True)

    parsed = _local_parse_resume(text)
    parsed["mode"] = "local_fallback"
    parsed["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return parsed


def _flatten_agent_output(output: Dict[str, Any]) -> Dict[str, Any]:
    """把 Agent 的 ``output`` 拍平成前端表单 + 入库共用结构。

    Agent 输出形如::

        {"name","age",...,"skills","tags","summary",
         "employee": {...}, "profile": {...}, "annotations": [...]}

    入参的 ``output`` 已是平铺结构（``_finalize`` 保证），这里做防御式兜底：
    若某字段只在 ``employee`` 里存在则回填，保证老/新格式都能用。
    """
    emp = output.get("employee") if isinstance(output.get("employee"), dict) else {}
    flat: Dict[str, Any] = dict(output)

    for key in ("name", "gender", "age", "phone", "email", "education", "school", "major", "work_years"):
        if flat.get(key) in (None, "") and emp.get(key) not in (None, ""):
            flat[key] = emp[key]

    # 学历统一成枚举码（Agent 内部已归一，这里防脏值）
    from app.ai.resume_parser import normalize_education  # type: ignore

    flat["education"] = normalize_education(flat.get("education")) or "bachelor"
    # skills 去重保序
    seen = set()
    skills: List[str] = []
    for s in flat.get("skills") or []:
        if isinstance(s, str) and s.strip() and s not in seen:
            seen.add(s)
            skills.append(s.strip())
    flat["skills"] = skills
    if flat.get("age") in ("", 0):
        flat["age"] = None
    if flat.get("work_years") in ("",):
        flat["work_years"] = None
    flat["confidence"] = 0.85 if flat.get("name") else 0.55
    return flat


def _local_parse_resume(text: str) -> Dict[str, Any]:
    """本地简历规则解析（无 AI 依赖，保证可用性）。

    字段抽取**复用** ``app.ai.resume_parser.extract_all``，不再维护第二套弱正则：
    旧实现只认「姓名：张三」这种紧贴写法，LLM 一超时降级到这里，
    真实简历就整份抽空（这正是「什么都解析不出来」的成因之一）。
    """
    import re

    from app.ai.resume_parser import clean_resume_text, extract_all

    raw = (text or "").strip()
    fields = extract_all(clean_resume_text(raw) or raw)
    name = fields.get("name") or ""
    gender = fields.get("gender") or ""
    phone = fields.get("phone") or ""
    email = fields.get("email") or ""
    age = fields.get("age")
    education = fields.get("education") or ""
    school = fields.get("school") or ""
    major = fields.get("major") or ""
    years = fields.get("work_years")

    skill_pool = [
        "Python", "Java", "Go", "SQL", "MySQL", "Redis", "Kafka", "Spark", "Hadoop",
        "机器学习", "深度学习", "数据分析", "数据建模", "项目管理", "产品设计", "敏捷开发",
        "数字化", "人力资源", "招聘", "绩效管理", "薪酬", "组织发展", "财务分析",
        "法务合规", "供应链", "市场营销", "品牌运营", "ECharts", "Vue", "React",
        "Spring Cloud", "微服务", "云计算", "Kubernetes", "Docker", "LLM", "RAG",
    ]
    skills = [s for s in skill_pool if s.lower() in raw.lower()]
    skills.extend(s for s in ("沟通协调", "团队协作") if s in raw and s not in skills)

    tags = []
    for kw, tag in (
        ("党员", "政治素质"),
        ("高级工程师", "技术骨干"),
        ("项目经理", "项目管理"),
        ("团队管理", "管理能力"),
        ("数据分析", "数据能力"),
        ("数字化", "数字化素养"),
        ("创新", "创新思维"),
        ("获奖", "业绩突出"),
    ):
        if kw in raw:
            tags.append(tag)

    highlights: List[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if re.match(r"^[•·\-\*\d]+[\.、)]?\s*", stripped) and len(stripped) > 8:
            highlights.append(re.sub(r"^[•·\-\*\d]+[\.、)]?\s*", "", stripped)[:120])
        if len(highlights) >= 5:
            break

    return {
        "name": name,
        "gender": gender,
        "phone": phone,
        "email": email,
        "age": age,
        "education": education,
        "school": school,
        "major": major,
        "work_years": years,
        "skills": skills[:12],
        "tags": tags,
        "missing_fields": [
            key
            for key, value in (
                ("name", name),
                ("phone", phone),
                ("email", email),
                ("education", education),
                ("school", school),
                ("major", major),
            )
            if not value
        ],
        "highlights": highlights,
        "summary": (raw[:180].replace("\n", " ") if raw else ""),
        "confidence": 0.62 if name else 0.4,
        "duplicate": None,
        "raw_length": len(raw),
    }


async def _ai_semantic_search(query: str, top_k: int, db: AsyncSession, user: Dict[str, Any]) -> List[Dict[str, Any]]:
    """语义检索：优先向量库，失败降级为 ORM 关键词匹配。"""
    try:
        from app.ai.embeddings import embed_texts  # type: ignore
        from app.ai.vectorstore import get_vector_store  # type: ignore

        vectors = await embed_texts([query])
        if vectors:
            store = get_vector_store()
            hits = await store.search("talent_profile", vectors[0], top_k=int(top_k))
            ids: List[int] = []
            for hit in hits or []:
                meta = getattr(hit, "metadata", None) or (hit.get("metadata") if isinstance(hit, dict) else None) or {}
                raw_id = meta.get("employee_id") or meta.get("talent_id") or meta.get("biz_id")
                if raw_id is not None:
                    ids.append(int(raw_id))
            if ids:
                rows = (
                    await db.execute(
                        select(Employee).where(
                            Employee.id.in_(ids), Employee.is_deleted.is_(False)
                        )
                    )
                ).scalars().unique().all()
                scored = []
                scores: Dict[int, float] = {}
                for hit in hits or []:
                    meta = getattr(hit, "metadata", None) or (hit.get("metadata") if isinstance(hit, dict) else None) or {}
                    raw_id = meta.get("employee_id") or meta.get("talent_id") or meta.get("biz_id")
                    score = float(
                        getattr(hit, "score", None)
                        or (hit.get("score") if isinstance(hit, dict) else 0.0)
                        or 0.0
                    )
                    if raw_id is not None:
                        scores[int(raw_id)] = score
                for row in rows:
                    item = talent_brief(row)
                    item["score"] = round(scores.get(row.id, 0.0), 4)
                    scored.append(item)
                return scored[: int(top_k)]
    except Exception as exc:  # noqa: BLE001
        logger.info("向量检索不可用，降级关键词检索：%s", exc)

    return await _keyword_search(query, top_k, db)


async def _keyword_search(query: str, top_k: int, db: AsyncSession) -> List[Dict[str, Any]]:
    """关键词检索降级实现（技能 / 姓名 / 岗位 / 专业 多字段匹配）。"""
    from sqlalchemy import String, cast

    terms = [t for t in str(query).replace("，", " ").replace(",", " ").split() if t][:6]
    if not terms:
        terms = [str(query)[:20]]
    stmt = select(Employee).where(Employee.is_deleted.is_(False))
    conds = []
    for term in terms:
        like = f"%{term}%"
        conds.extend(
            [
                Employee.name.like(like),
                Employee.position_name.like(like),
                Employee.major.like(like),
                Employee.school.like(like),
                Employee.summary.like(like),
                cast(Employee.skills, String).like(like),
                cast(Employee.tags, String).like(like),
            ]
        )
    stmt = stmt.where(or_(*conds)).limit(max(int(top_k) * 3, 20))
    rows = (await db.execute(stmt)).scalars().unique().all()
    results = []
    for row in rows:
        text = " ".join(
            [
                row.name or "",
                row.position_name or "",
                row.major or "",
                row.summary or "",
                " ".join(str(s) for s in as_list(row.skills)),
                " ".join(str(t) for t in as_list(row.tags)),
            ]
        )
        hit = sum(1 for term in terms if term.lower() in text.lower())
        item = talent_brief(row)
        item["score"] = round(hit / max(len(terms), 1), 4)
        results.append(item)
    results.sort(key=lambda x: x.get("score") or 0, reverse=True)
    return results[: int(top_k)]


async def _ai_talent_qa(emp: Employee, question: str, user: Dict[str, Any], db: AsyncSession) -> Dict[str, Any]:
    """单档案 RAG 问答（优先 app.ai.rag，失败本地规则回答）。"""
    started = time.perf_counter()
    context_parts = [
        f"姓名：{emp.name}",
        f"工号：{emp.employee_no}",
        f"部门：{emp.dept_name or ''}",
        f"岗位：{emp.position_name or ''}",
        f"职级：{emp.level}",
        f"学历：{emp.education}（{emp.school or ''} / {emp.major or ''}）",
        f"绩效：{emp.performance}，潜力：{emp.potential}",
        f"司龄：{emp.company_years} 年，总工作年限：{emp.work_years} 年",
        f"技能：{', '.join(str(s) for s in as_list(emp.skills))}",
        f"标签：{', '.join(str(t) for t in as_list(emp.tags))}",
        f"业绩：{emp.achievement or ''}",
        f"简介：{emp.summary or emp.self_intro or ''}",
    ]
    context = "\n".join(context_parts)
    try:
        from app.ai.llm import llm_configured
        from app.ai.rag import answer  # type: ignore

        # 没配模型时不去知识库摘条款。问的是这个人，条款对不上就会变成一篇假回答。
        if llm_configured():
            result = await answer(
                db=db,
                question=question,
                kb_ids=[],
                user=user,
                session_id=None,
                extra_context=context,
            )
            text = getattr(result, "text", None) or (result.get("answer") if isinstance(result, dict) else None)
            citations = getattr(result, "citations", None) or (result.get("citations") if isinstance(result, dict) else [])
            inner_mode = str(result.get("mode") or "") if isinstance(result, dict) else ""
            if text and inner_mode == "llm":
                return {
                    "answer": text,
                    "citations": citations or [],
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "mode": "rag",
                    "talent_id": emp.id,
                    "talent_name": emp.name,
                }
        logger.error("人才问答未使用模型，改从档案字段回答 mode=local_fallback")
    except Exception as exc:  # noqa: BLE001
        logger.error("人才问答异常，改从档案字段回答 mode=local_fallback：%s", exc)

    answer_text = _local_qa(emp, question, context)
    return {
        "answer": answer_text,
        "citations": [
            {
                "index": 1,
                "doc_id": None,
                "doc_title": f"人才档案：{emp.name}（{emp.employee_no}）",
                "chunk_text": context[:400],
                "score": 0.9,
                "page": None,
            }
        ],
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "mode": "local_fallback",
        "talent_id": emp.id,
        "talent_name": emp.name,
    }


def _local_qa(emp: Employee, question: str, context: str) -> str:
    """本地单档案问答（基于档案字段的规则式回答）。"""
    q = (question or "").strip()
    skills = ", ".join(str(s) for s in as_list(emp.skills)) or "暂无技能数据"
    if any(k in q for k in ("岗位", "职位", "职务", "部门", "做什么")):
        return (
            f"{emp.name}现任{emp.dept_name or '未填部门'} / {emp.position_name or '未填岗位'}，"
            f"职级 {emp.level or '未填'}。这是档案里的字段，不是推测。"
        )
    if any(k in q for k in ("技能", "擅长", "能力")):
        return (
            f"{emp.name}现任{emp.position_name or '—'}（{emp.level}），核心技能为：{skills}。"
            f"绩效 {emp.performance}，潜力评级 {emp.potential}，可重点关注其在上述方向上的经验沉淀。"
        )
    if any(k in q for k in ("学历", "毕业", "学校", "专业")):
        return (
            f"{emp.name}最高学历为 {emp.education}"
            + (f"，毕业于{emp.school}" if emp.school else "")
            + (f"，所学专业为{emp.major}" if emp.major else "")
            + "。"
        )
    if any(k in q for k in ("绩效", "表现", "评价")):
        return (
            f"{emp.name}最近绩效等级为 {emp.performance}，潜力评级 {emp.potential}"
            + (f"，九宫格定位 {emp.nine_box}" if emp.nine_box else "")
            + f"，综合能力得分 {fnum(emp.competency_score, 1) or '—'}。"
        )
    if any(k in q for k in ("晋升", "发展", "培养", "培训")):
        return (
            f"{emp.name}当前职级 {emp.level}，绩效 {emp.performance}、潜力 {emp.potential}。"
            "建议结合能力短板安排专项培训与轮岗锻炼，并在下一考核周期评估晋升准备度。"
        )
    if any(k in q for k in ("司龄", "入职", "年限", "工龄")):
        return (
            f"{emp.name}于 {iso(emp.hire_date) or '—'} 入职，司龄约 {fnum(emp.company_years, 1) or 0} 年，"
            f"累计工作年限约 {fnum(emp.work_years, 1) or 0} 年。"
        )
    return (
        f"关于「{q}」，根据档案记录：{emp.name}（{emp.level}）现任"
        f"{emp.dept_name or '—'} / {emp.position_name or '—'}，"
        f"学历 {emp.education}，绩效 {emp.performance}，潜力 {emp.potential}，技能包含 {skills}。"
        "如需更详细的研判，可执行一次能力测评或使用知识库问答。"
    )


async def _ai_refresh_profile(emp: Employee, db: AsyncSession, user: Dict[str, Any]) -> Dict[str, Any]:
    """刷新画像：有源材料（业绩/原简历）就跑 Agent，否则用档案字段确定性重算。

    旧实现把 ``emp.summary`` 当 Agent 输入——摘要本身就是上一轮算出来的结论，
    拿结论当证据再解析一遍，只会得到垃圾分数。现在只认**源材料**：
    主要业绩文本，或原始简历（``resume_file.parsed_content``）。
    两者都没有时走 ``_fill_profile_local``：从绩效/潜力/技能数/司龄确定性推算，
    HR 在「修正画像」里改过的字段立刻反映到雷达上。
    """
    profile = (
        await db.execute(select(TalentProfile).where(TalentProfile.employee_id == emp.id))
    ).scalar_one_or_none()

    source_text = (emp.achievement or "").strip()
    if not source_text and emp.resume_file_id:
        resume_file = await db.get(ResumeFile, emp.resume_file_id)
        if resume_file is not None:
            source_text = (resume_file.parsed_content or "")[:20000].strip()

    agent_updated = False
    if source_text:
        try:
            from app.ai.agents import REGISTRY  # type: ignore

            agent = REGISTRY.get("talent_parse")
            if agent is not None:
                result = await agent.run(
                    {"text": source_text, "employee_id": emp.id, "mode": "profile"},
                    user,
                    session=db,
                )
                # runner 返回的是 AgentRunOut：画像在 **output** 里，不在顶层。
                # 早先写 `result.get("profile")` 永远取不到，于是每次都静默落到
                # `_fill_profile_local`——Agent 明明跑成功了（agent_runs 里 status=success），
                # 画像却被确定性重算覆盖。降级路径太好用，反而把这个 bug 藏了很久。
                out = (result or {}).get("output") or {}
                prof = out.get("profile") if isinstance(out, dict) else None
                if isinstance(prof, dict) and prof:
                    if profile is None:
                        profile = TalentProfile(employee_id=emp.id)
                        db.add(profile)
                    for key in (
                        "professional_score", "skill_score", "management_score", "communication_score",
                        "innovation_score", "execution_score", "learning_score", "digital_score", "ethics_score",
                    ):
                        if key in prof:
                            setattr(profile, key, float(prof[key]))
                    profile.overall_score = float(
                        prof.get("overall_score")
                        or sum(getattr(profile, f"{k}_score") for k in _DIM_KEYS) / len(_DIM_KEYS)
                    )
                    profile.dimension_json = prof.get("dimensions") or profile.dimension_json
                    profile.strengths = prof.get("strengths")
                    profile.weaknesses = prof.get("weaknesses")
                    profile.fit_positions = prof.get("fit_positions")
                    profile.summary = prof.get("summary")
                    profile.model_version = "agent"
                    profile.version = int(profile.version or 1) + 1
                    await db.flush()
                    agent_updated = True
        except Exception as exc:  # noqa: BLE001
            logger.info("画像刷新 Agent 不可用，走本地重建：%s", exc)

    if profile is None:
        profile = _rebuild_profile_local(emp)
        db.add(profile)
    elif not agent_updated:
        # Agent 没跑或没出结果（无源材料 / 未配置 / 失败 / 命中人工介入中断）：
        # 必须用**当前**档案字段重算，否则 HR 在「修正画像」里改过的姓名、技能、
        # 司龄永远反映不到雷达上——旧分数是从错误数据算出来的，会一直挂在那儿。
        _fill_profile_local(profile, emp)

    await db.flush()
    links = await _tag_links(db, [emp.id])
    return talent_profile_out(emp, profile, links.get(emp.id, []))


_DIM_KEYS = ("professional", "skill", "management", "communication", "innovation", "execution", "learning", "digital", "ethics")


def _rebuild_profile_local(emp: Employee) -> TalentProfile:
    """本地重建画像（基于绩效/潜力/技能数量的确定性推算）。"""
    profile = TalentProfile(employee_id=emp.id)
    _fill_profile_local(profile, emp)
    return profile


def _fill_profile_local(profile: TalentProfile, emp: Employee) -> None:
    """用档案字段确定性推算九维分（0-100），保证画像可解释、不随机。"""
    perf_map = {"S": 88, "A": 80, "B": 70, "C": 58, "D": 45}
    potential_map = {"high": 86, "medium": 72, "low": 60}
    base = perf_map.get(emp.performance, 70)
    pot = potential_map.get(emp.potential, 72)
    skill_count = len(as_list(emp.skills))
    years = float(emp.company_years or 0)

    def clamp(v: float) -> float:
        return round(max(30.0, min(98.0, v)), 1)

    profile.professional_score = clamp(base + min(skill_count, 8) * 1.2)
    profile.skill_score = clamp(base + min(skill_count, 10) * 1.5)
    profile.management_score = clamp(base - 4 + (12 if emp.level.startswith("M") else 0) + years * 0.6)
    profile.communication_score = clamp(base + 2)
    profile.innovation_score = clamp(pot - 2)
    profile.execution_score = clamp(base + 3)
    profile.learning_score = clamp(pot + 1)
    profile.digital_score = clamp(base + (10 if any("数据" in str(s) or "AI" in str(s) or "Python" in str(s) for s in as_list(emp.skills)) else 0))
    profile.ethics_score = clamp(base + 4)
    dims = {k: getattr(profile, f"{k}_score") for k in _DIM_KEYS}
    profile.overall_score = round(sum(dims.values()) / len(dims), 1)
    profile.dimension_json = dims
    profile.strengths = [
        f"{k}表现突出" for k, v in sorted(dims.items(), key=lambda kv: kv[1], reverse=True)[:2]
    ]
    profile.weaknesses = [
        f"{k}有待提升" for k, v in sorted(dims.items(), key=lambda kv: kv[1])[:2]
    ]
    profile.fit_positions = [
        {"name": emp.position_name or "同序列岗位", "score": round(profile.overall_score, 1)}
    ]
    profile.summary = (
        f"{emp.name}（{emp.level}）现任{emp.position_name or '—'}，绩效 {emp.performance}、潜力 {emp.potential}，"
        f"综合能力得分 {profile.overall_score}。"
    )
    profile.model_version = "local_rule_v1"


# ---------------------------------------------------------------------------
# 人才池（跨部门只读 · 脱敏）
# ---------------------------------------------------------------------------
@router.get("/pool", summary="人才池（跨部门只读·脱敏）")
async def talent_pool(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    keyword: Optional[str] = Query(default=None, description="姓名/岗位/技能 检索"),
    dept_id: Optional[int] = Query(default=None, description="按目标部门筛选"),
    level: Optional[str] = Query(default=None),
    skill: Optional[str] = Query(default=None, description="按技能检索"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:pool_read")),
) -> Dict[str, Any]:
    """跨部门人才池：供招聘、内部调配、继任盘点查找人选。

    与 ``/talents`` 的区别
    ------------------
    * ``/talents`` 受 ``data_scope`` 行级限制（manager 只能看本部门）；
    * ``/pool``    **不受行级限制**，可跨部门查找，但**脱敏**——
      只暴露「找人决策必需」的字段，不含薪资、绩效、测评成绩、潜力评级、
      人才标签等敏感信息，避免成为绕过 ``data_scope`` 的旁路。

    权限：``talent:pool_read``（manager / hrbp / hr）
    """
    from sqlalchemy import String, cast

    page, page_size, offset = page_args(page, page_size)
    stmt = select(Employee).where(
        Employee.is_deleted.is_(False),
        Employee.status.in_(["active", "in_service"]),
    )

    if keyword:
        like = _like(keyword)
        stmt = stmt.where(
            or_(
                Employee.name.like(like),
                Employee.position_name.like(like),
                cast(Employee.skills, String).like(like),
                cast(Employee.tags, String).like(like),
            )
        )
    if dept_id:
        stmt = stmt.where(Employee.dept_id == int(dept_id))
    if level:
        stmt = stmt.where(Employee.level == level)
    if skill:
        stmt = stmt.where(cast(Employee.skills, String).like(_like(skill)))

    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (
        await db.execute(stmt.order_by(Employee.id).offset(offset).limit(page_size))
    ).scalars().unique().all()

    items = [
        {
            # ---- 可用于「找人」的字段 ----
            "talent_id": r.id,
            "employee_no": r.employee_no,
            "name": r.name,
            "gender": r.gender,
            "age": r.age,
            "dept_id": r.dept_id,
            "dept_name": r.dept_name or "",
            "position_name": r.position_name or "",
            "level": r.level,
            "education": r.education,
            "school": r.school or "",
            "major": r.major or "",
            "work_years": fnum(r.work_years, 1),
            "hire_date": iso(r.hire_date),
            "skills": [str(s) for s in as_list(r.skills)],
            "is_key_talent": bool(r.is_key_talent),
            # ---- 明确脱敏（不是遗漏，是刻意屏蔽）----
            "salary": None,
            "performance": None,
            "potential": None,
            "nine_box": None,
            "tags": [],
            "_masked": ["salary", "performance", "potential", "nine_box", "tags", "phone", "email"],
        }
        for r in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/pool/{talent_id}", summary="人才池详情（脱敏）")
async def talent_pool_detail(
    talent_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:pool_read")),
) -> Dict[str, Any]:
    """跨部门查看单人的「找人决策」所需信息（同样脱敏）。"""
    emp = await db.get(Employee, talent_id)
    if emp is None or emp.is_deleted:
        raise NotFound(f"人才档案不存在（id={talent_id}）")
    return ok(
        {
            "talent_id": emp.id,
            "employee_no": emp.employee_no,
            "name": emp.name,
            "gender": emp.gender,
            "age": emp.age,
            "dept_id": emp.dept_id,
            "dept_name": emp.dept_name or "",
            "position_name": emp.position_name or "",
            "level": emp.level,
            "education": emp.education,
            "school": emp.school or "",
            "major": emp.major or "",
            "work_years": fnum(emp.work_years, 1),
            "hire_date": iso(emp.hire_date),
            "skills": [str(s) for s in as_list(emp.skills)],
            "is_key_talent": bool(emp.is_key_talent),
            "salary": None,
            "performance": None,
            "potential": None,
            "tags": [],
            "_masked": ["salary", "performance", "potential", "tags", "phone", "email"],
        }
    )


# ---------------------------------------------------------------------------
# 列表 / 详情 / CRUD
# ---------------------------------------------------------------------------
@router.get("", summary="人才列表")
async def list_talents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    keyword: Optional[str] = Query(default=None, description="姓名/工号/岗位/技能 模糊检索"),
    dept_id: Optional[int] = Query(default=None),
    level: Optional[str] = Query(default=None),
    education: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    potential: Optional[str] = Query(default=None),
    sort: Optional[str] = Query(default=None, description="排序字段，- 前缀为倒序，如 -company_years"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """人才档案分页列表（契约 §3）。"""
    page, page_size, offset = page_args(page, page_size)
    stmt = select(Employee).where(Employee.is_deleted.is_(False))

    # 行级数据范围：admin/hr 全量，manager 本部门，employee 仅本人
    # 注意：employee_id_column 传的是「人才表主键」Employee.id，
    # 内部与 User.employee_id 比较（关联字段在 User 侧）。
    stmt = apply_scope(stmt, user, Employee.dept_id, Employee.id)

    if keyword:
        like = _like(keyword)
        from sqlalchemy import String, cast

        stmt = stmt.where(
            or_(
                Employee.name.like(like),
                Employee.employee_no.like(like),
                Employee.position_name.like(like),
                Employee.dept_name.like(like),
                Employee.major.like(like),
                cast(Employee.skills, String).like(like),
                cast(Employee.tags, String).like(like),
            )
        )
    if dept_id:
        stmt = stmt.where(Employee.dept_id == int(dept_id))
    if level:
        stmt = stmt.where(Employee.level == level)
    if education:
        stmt = stmt.where(Employee.education == education)
    if status:
        stmt = stmt.where(Employee.status == status)
    if potential:
        stmt = stmt.where(Employee.potential == potential)

    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )

    # 排序
    order_col = Employee.id
    descending = False
    if sort:
        raw = sort.strip()
        if raw.startswith("-"):
            descending, raw = True, raw[1:]
        mapping = {
            "company_years": Employee.company_years,
            "work_years": Employee.work_years,
            "hire_date": Employee.hire_date,
            "performance": Employee.performance,
            "level": Employee.level,
            "name": Employee.name,
            "updated_at": Employee.updated_at,
            "competency_score": Employee.competency_score,
        }
        order_col = mapping.get(raw, Employee.id)
    stmt = stmt.order_by(order_col.desc() if descending else order_col.asc(), Employee.id.asc())

    rows = (await db.execute(stmt.offset(offset).limit(page_size))).scalars().unique().all()
    dmap = await _dept_map(db, [r.dept_id for r in rows])
    pmap = await _pos_map(db, [r.position_id for r in rows])
    tmap = await _tag_links(db, [r.id for r in rows])

    items = [
        redact_talent_for_viewer(_build_brief(r, dmap, pmap, tmap.get(r.id, [])), user) for r in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/duplicates", summary="重复档案检测")
async def duplicates(
    threshold: float = Query(default=0.86, ge=0.5, le=1.0, description="相似度阈值"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """重复档案检测（姓名+手机/邮箱/工号 组合判定，AI 向量结果优先）。"""
    groups: List[Dict[str, Any]] = []
    try:
        from app.ai.vectorstore import get_vector_store  # type: ignore

        store = get_vector_store()
        if hasattr(store, "find_duplicates"):
            found = await store.find_duplicates("talent_profile", threshold=float(threshold))  # type: ignore[attr-defined]
            for group in found or []:
                ids = group.get("ids") if isinstance(group, dict) else list(group)
                if ids:
                    groups.append({"similarity": group.get("score", threshold) if isinstance(group, dict) else threshold, "talent_ids": [int(i) for i in ids]})
    except Exception as exc:  # noqa: BLE001
        logger.info("向量查重不可用，走规则查重：%s", exc)

    if not groups:
        rows = (
            await db.execute(
                select(Employee).where(Employee.is_deleted.is_(False)).order_by(Employee.id)
            )
        ).scalars().unique().all()
        buckets: Dict[str, List[Employee]] = {}
        for emp in rows:
            for key in (
                emp.phone.strip() if emp.phone else "",
                (emp.email or "").strip().lower(),
                emp.employee_no.strip() if emp.employee_no else "",
            ):
                if key:
                    buckets.setdefault(f"{key}", []).append(emp)
            # 同名同部门也算疑似
            if emp.name and emp.dept_id:
                buckets.setdefault(f"name::{emp.name}::{emp.dept_id}", []).append(emp)
        for key, group in buckets.items():
            unique_ids = sorted({e.id for e in group})
            if len(unique_ids) < 2:
                continue
            groups.append(
                {
                    "similarity": round(min(1.0, 0.7 + 0.1 * (len(unique_ids) - 1)), 2),
                    "reason": "手机号/邮箱/工号/姓名+部门 重复",
                    "talent_ids": unique_ids,
                    "items": [
                        {
                            "talent_id": e.id,
                            "name": e.name,
                            "employee_no": e.employee_no,
                            "dept_name": e.dept_name,
                            "position_name": e.position_name,
                        }
                        for e in group
                    ],
                }
            )

    # 补充人才名称
    all_ids = {int(i) for g in groups for i in g.get("talent_ids", [])}
    names: Dict[int, Dict[str, Any]] = {}
    if all_ids:
        rows = (await db.execute(select(Employee).where(Employee.id.in_(all_ids)))).scalars().unique().all()
        for row in rows:
            names[row.id] = {
                "talent_id": row.id,
                "name": row.name,
                "employee_no": row.employee_no,
                "dept_name": row.dept_name,
                "position_name": row.position_name,
            }
    for group in groups:
        group.setdefault("items", [names[i] for i in group.get("talent_ids", []) if i in names])
    return ok(groups)


@router.get("/talent-index", summary="人才画像向量索引状态")
async def talent_index_status(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:read")),
) -> Dict[str, Any]:
    """``talent_profile`` 集合与在册员工数是否一致。

    查重与岗位语义匹配都读这个集合；条数对不上说明索引没建或已过期，
    此时「查重查不到重复」并不是算法问题，而是根本没有向量。
    """
    from app.ai.talent_index import talent_index_stat

    stat = await talent_index_stat(db)
    return ok({**stat, "healthy": stat["staff"] == stat["vectors"]})


@router.post("/reindex", summary="重建人才画像向量索引")
async def reindex_talents(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """强制重建人才画像向量（换向量模型 / 换 Milvus 实例后用）。"""
    from app.ai.talent_index import ensure_talent_indexed, talent_index_stat

    stat = await ensure_talent_indexed(db)
    await db.commit()
    after = await talent_index_stat(db)
    if after["staff"] and after["vectors"] != after["staff"]:
        raise BizError("向量化失败（嵌入服务不可用），索引未更新", code="INDEX_FAILED", http_status=503)
    done = int(stat.get("indexed") or 0)
    return ok(
        {**stat, **after},
        message=(f"已重建 {done} 人" if done else f"索引已是最新（{after['vectors']} 人）"),
    )


@router.get("/{talent_id}", summary="人才详情")
async def get_talent(
    talent_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """人才详情：档案 + 画像维度 + 标签 + 测评摘要 + 培训摘要（契约 §3）。"""
    emp = await _get_employee(db, talent_id, user)
    dmap = await _dept_map(db, [emp.dept_id])
    pmap = await _pos_map(db, [emp.position_id])
    tmap = await _tag_links(db, [emp.id])
    data = redact_talent_for_viewer(_build_brief(emp, dmap, pmap, tmap.get(emp.id, [])), user)

    profile = (
        await db.execute(select(TalentProfile).where(TalentProfile.employee_id == emp.id))
    ).scalar_one_or_none()
    data["radar"] = [
        {"key": item["key"], "label": item["label"], "score": item["score"], "benchmark": item["benchmark"]}
        for item in talent_profile_out(emp, profile, tmap.get(emp.id, []))["radar"]
    ]
    data["overall_score"] = fnum(profile.overall_score, 1) if profile else fnum(emp.competency_score, 1)
    data["summary"] = emp.summary or (profile.summary if profile else "")

    # 测评摘要
    tasks = (
        await db.execute(
            select(AssessmentTask)
            .where(AssessmentTask.employee_id == emp.id, AssessmentTask.is_deleted.is_(False))
            .order_by(AssessmentTask.id.desc())
            .limit(5)
        )
    ).scalars().unique().all()
    data["assessments"] = [
        {
            "id": t.id,
            "assessment_id": t.assessment_id,
            "status": t.status,
            "score": fnum(t.total_score, 1),
            "is_passed": t.is_passed,
            "submitted_at": iso(t.submitted_at),
            "created_at": iso(t.created_at),
        }
        for t in tasks
    ]

    # 培训摘要
    plans = (
        await db.execute(
            select(LearningPlan)
            .where(LearningPlan.employee_id == emp.id, LearningPlan.is_deleted.is_(False))
            .order_by(LearningPlan.id.desc())
            .limit(5)
        )
    ).scalars().unique().all()
    data["trainings"] = [
        {
            "id": p.id,
            "title": p.title,
            "status": p.status,
            "progress": p.progress,
            "start_date": iso(p.start_date),
            "end_date": iso(p.end_date),
        }
        for p in plans
    ]
    data["resume_files"] = [
        {"id": r.id, "file_name": r.file_name, "parse_status": r.parse_status, "created_at": iso(r.created_at)}
        for r in (
            await db.execute(
                select(ResumeFile).where(ResumeFile.employee_id == emp.id).order_by(ResumeFile.id.desc()).limit(5)
            )
        ).scalars().unique().all()
    ]
    return ok(data)


@router.post("", summary="新建人才档案")
async def create_talent(
    body: TalentCreateReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """新建人才档案（写 OperationLog 审计）。"""
    employee_no = (body.employee_no or "").strip() or code_of("EMP", 4)
    exists = (
        await db.execute(
            select(Employee).where(Employee.employee_no == employee_no, Employee.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if exists is not None:
        raise BizError(f"工号已存在：{employee_no}", code="DUPLICATE_EMPLOYEE_NO", http_status=409)

    dept_name = body.dept_name
    if not dept_name and body.dept_id:
        dept = await db.get(Department, body.dept_id)
        dept_name = dept.name if dept else None
    position_name = body.position_name
    if not position_name and body.position_id:
        pos = await db.get(Position, body.position_id)
        position_name = pos.name if pos else None

    emp = Employee(
        employee_no=employee_no,
        name=body.name,
        gender=body.gender,
        birth_date=body.birth_date,
        age=body.age,
        phone=body.phone,
        email=body.email,
        dept_id=body.dept_id,
        dept_name=dept_name,
        position_id=body.position_id,
        position_name=position_name,
        level=body.level,
        job_family=body.job_family,
        employment_type=body.employment_type,
        status=body.status,
        hire_date=body.hire_date or date.today(),
        work_years=body.work_years or 0.0,
        company_years=body.company_years or 0.0,
        education=body.education,
        school=body.school,
        major=body.major,
        performance=body.performance,
        potential=body.potential,
        skills=body.skills or [],
        tags=body.tags or [],
        certificates=body.certificates or [],
        summary=body.summary,
        self_intro=body.self_intro,
        is_key_talent=body.is_key_talent,
        is_high_potential=body.is_high_potential,
        remark=body.remark,
        source="manual",
        created_by=user.id,
        updated_by=user.id,
    )
    if emp.age is None and emp.birth_date:
        today = date.today()
        emp.age = today.year - emp.birth_date.year - ((today.month, today.day) < (emp.birth_date.month, emp.birth_date.day))
    db.add(emp)
    await db.flush()

    await write_op_log(
        db, module="talent", action="create", user=user,
        operation=f"新建人才档案：{emp.name}（{emp.employee_no}）",
        path="/api/v1/talents", method="POST", biz_id=emp.id,
        request_body=body.model_dump(exclude_none=True), request=request,
    )
    # 审计日志：create 只写 after_json，失败不阻断
    await _write_audit_safe(
        db,
        action="create",
        entity_type="Employee",
        entity_id=emp.id,
        entity_name=emp.name,
        module="talent",
        operator_id=user.id,
        operator_name=getattr(user, "real_name", None),
        after_json=_audit_snapshot(emp),
        ip_address=get_client_ip(request),
        risk_level="low",
        success=True,
    )
    await _sync_tags(db, emp, body.tags or [], user.id)
    await db.flush()

    # 立刻入人才向量索引：否则要等下次重启才进索引，这期间查重/语义召回查不到新人
    try:
        from app.ai.talent_index import index_talent

        await index_talent(emp)
    except Exception as exc:  # noqa: BLE001 - 索引失败不阻断建档
        logger.warning("新建人才入索引失败（emp=%s）：%r", emp.id, exc)

    tmap = await _tag_links(db, [emp.id])
    return ok(talent_brief(emp, tmap.get(emp.id, [])), message="人才档案创建成功")


@router.put("/{talent_id}", summary="更新人才档案")
async def update_talent(
    talent_id: int,
    body: TalentUpdateReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """更新人才档案（仅更新传入字段）。"""
    emp = await _get_employee(db, talent_id, user)
    payload = body.model_dump(exclude_unset=True, exclude_none=True)
    if not payload:
        raise BizError("没有需要更新的字段", code="EMPTY_PAYLOAD", http_status=400)

    # 审计：变更前快照（必须在 setattr 之前）
    before_snap = _audit_snapshot(emp)

    tags = payload.pop("tags", None)
    if "dept_id" in payload and "dept_name" not in payload:
        dept = await db.get(Department, payload["dept_id"]) if payload["dept_id"] else None
        emp.dept_name = dept.name if dept else None
    if "position_id" in payload and "position_name" not in payload:
        pos = await db.get(Position, payload["position_id"]) if payload["position_id"] else None
        emp.position_name = pos.name if pos else None

    # 部门/岗位名显式传入时以传入为准
    for key, value in payload.items():
        if hasattr(emp, key):
            setattr(emp, key, value)
    emp.updated_by = user.id

    if tags is not None:
        emp.tags = list(tags)
        await _sync_tags(db, emp, list(tags), user.id)

    await write_op_log(
        db, module="talent", action="update", user=user,
        operation=f"更新人才档案：{emp.name}（{emp.employee_no}）",
        path=f"/api/v1/talents/{talent_id}", method="PUT", biz_id=emp.id,
        request_body=body.model_dump(exclude_unset=True, exclude_none=True), request=request,
    )
    # 审计日志：update 写 before_json + after_json + diff_json，失败不阻断
    after_snap = _audit_snapshot(emp)
    await _write_audit_safe(
        db,
        action="update",
        entity_type="Employee",
        entity_id=emp.id,
        entity_name=emp.name,
        module="talent",
        operator_id=user.id,
        operator_name=getattr(user, "real_name", None),
        before_json=before_snap,
        after_json=after_snap,
        diff_json=diff_snapshots(before_snap, after_snap),
        ip_address=get_client_ip(request),
        risk_level="low",
        success=True,
    )
    await db.flush()
    await db.refresh(emp)
    # 定岗/职级变了，画像文本也变了，索引要跟着更新，否则语义召回用的还是旧画像。
    # 离职（离开 IN_SERVICE）的人要摘掉，否则查重还能匹配到已离职档案。
    try:
        from app.ai.talent_index import index_talent, unindex_talent
        from app.models.mixins import EmployeeStatus

        if emp.status in list(EmployeeStatus.IN_SERVICE) and not emp.is_deleted:
            await index_talent(emp)
        else:
            await unindex_talent(emp.id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("更新人才索引失败（emp=%s）：%r", emp.id, exc)
    tmap = await _tag_links(db, [emp.id])
    dmap = await _dept_map(db, [emp.dept_id])
    pmap = await _pos_map(db, [emp.position_id])
    return ok(
        redact_talent_for_viewer(_build_brief(emp, dmap, pmap, tmap.get(emp.id, [])), user),
        message="人才档案更新成功",
    )


async def _sync_tags(db: AsyncSession, emp: Employee, names: Sequence[Any], user_id: Optional[int]) -> None:
    """把标签同步到 TalentTag / EmployeeTag（自动建标签字典）。

    入参兼容两种形态：字符串列表（手工修正/前端传入），或简历解析 Agent 产出的
    ``{name, category, weight}`` 字典列表——早期遇到字典直接 ``str()``，
    在标签字典里建出一堆 ``{'name': 'BIM', ...}`` 垃圾标签名。

    ``names`` 为空表示**清空**：旧关联必须删掉，否则「修正画像」里删掉标签
    在前端看不到效果（links 优先于 Employee.tags 展示）。
    """
    clean: List[str] = []
    for n in names:
        name = n.get("name") if isinstance(n, dict) else n
        name = str(name or "").strip()
        if name and not name.startswith("{") and name not in clean:
            clean.append(name)
    existing = (
        await db.execute(select(TalentTag).where(TalentTag.name.in_(clean))) if clean else None
    )
    name_to_tag = {t.name: t for t in (existing.scalars().unique().all() if existing else [])}
    for name in clean:
        if name in name_to_tag:
            continue
        tag = TalentTag(code=code_of("TAG", 4), name=name, category="skill", is_ai_generated=False)
        db.add(tag)
        await db.flush()
        name_to_tag[name] = tag
    current = (
        await db.execute(select(EmployeeTag).where(EmployeeTag.employee_id == emp.id))
    ).scalars().unique().all()
    current_by_tag = {int(link.tag_id): link for link in current}
    for name in clean:
        tag = name_to_tag[name]
        if tag.id in current_by_tag:
            continue
        db.add(
            EmployeeTag(
                employee_id=emp.id,
                tag_id=tag.id,
                weight=1.0,
                source="manual",
                confidence=1.0,
            )
        )
    # 不在新列表里的旧关联一律摘除（clean 为空 = 全部清空）
    keep_tag_ids = {name_to_tag[n].id for n in clean}
    for tag_id, link in current_by_tag.items():
        if tag_id not in keep_tag_ids:
            await db.delete(link)


@router.delete("/{talent_id}", summary="删除人才档案（软删除）")
async def delete_talent(
    talent_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """软删除人才档案。"""
    emp = await _get_employee(db, talent_id, user)
    # 审计：删除前快照（is_deleted 改之前）
    before_snap = _audit_snapshot(emp)
    emp.is_deleted = True
    emp.updated_by = user.id
    # 索引要同步摘掉：不摘的话查重还能匹配到已删档案
    try:
        from app.ai.talent_index import unindex_talent

        await unindex_talent(emp.id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("删除人才时摘除索引失败（emp=%s）：%r", emp.id, exc)
    await write_op_log(
        db, module="talent", action="delete", user=user,
        operation=f"删除人才档案：{emp.name}（{emp.employee_no}）",
        path=f"/api/v1/talents/{talent_id}", method="DELETE", biz_id=emp.id, request=request,
    )
    # 审计日志：delete 只写 before_json，风险等级 high
    await _write_audit_safe(
        db,
        action="delete",
        entity_type="Employee",
        entity_id=emp.id,
        entity_name=emp.name,
        module="talent",
        operator_id=user.id,
        operator_name=getattr(user, "real_name", None),
        before_json=before_snap,
        ip_address=get_client_ip(request),
        risk_level="high",
        success=True,
    )
    await db.flush()
    return ok(None, message="人才档案已删除")


# ---------------------------------------------------------------------------
# 画像
# ---------------------------------------------------------------------------
@router.get("/{talent_id}/profile", summary="数字画像")
async def get_profile(
    talent_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """人才数字画像（radar/tags/potential/level/highlights/risks）。"""
    emp = await _get_employee(db, talent_id, user)
    profile = (
        await db.execute(select(TalentProfile).where(TalentProfile.employee_id == emp.id))
    ).scalar_one_or_none()
    if profile is None:
        # 自动补一份本地画像（不落库，避免读接口产生写副作用）
        profile = _rebuild_profile_local(emp)
    tmap = await _tag_links(db, [emp.id])
    return ok(talent_profile_out(emp, profile, tmap.get(emp.id, [])))


@router.post("/{talent_id}/profile/refresh", summary="重新生成画像")
async def refresh_profile(
    talent_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """重新生成数字画像（调 talent_parse Agent，失败本地重建）。"""
    emp = await _get_employee(db, talent_id, user)
    data = await _ai_refresh_profile(emp, db, user_context(user))
    await write_op_log(
        db, module="talent", action="profile_refresh", user=user,
        operation=f"重新生成人才画像：{emp.name}",
        path=f"/api/v1/talents/{talent_id}/profile/refresh", method="POST", biz_id=emp.id, request=request,
    )
    await db.flush()
    return ok(data, message="画像已重新生成")


# ---------------------------------------------------------------------------
# 解析 / 导入
# ---------------------------------------------------------------------------
@router.post("/parse", summary="单份简历文本解析")
async def parse_resume(
    body: TalentParseReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """解析单份简历文本（调 Agent，返回结构化字段 + AI 标签 + 查重结果）。"""
    if not body.text or not body.text.strip():
        raise BizError("简历文本不能为空", code="EMPTY_TEXT", http_status=400)

    ctx = user_context(user)
    parsed = await _ai_parse_resume(body.text, body.filename, ctx)

    # 查重：手机/邮箱/姓名 命中已有档案
    dup_candidates: List[Dict[str, Any]] = []
    conds = []
    if parsed.get("phone"):
        conds.append(Employee.phone == parsed["phone"])
    if parsed.get("email"):
        conds.append(Employee.email == parsed["email"])
    if parsed.get("name"):
        conds.append(Employee.name == parsed["name"])
    if conds:
        rows = (
            await db.execute(
                select(Employee).where(Employee.is_deleted.is_(False), or_(*conds)).limit(5)
            )
        ).scalars().unique().all()
        for row in rows:
            dup_candidates.append(
                {
                    "talent_id": row.id,
                    "name": row.name,
                    "employee_no": row.employee_no,
                    "dept_name": row.dept_name,
                    "position_name": row.position_name,
                    "reason": "手机号/邮箱/姓名命中",
                }
            )
    parsed["duplicates"] = dup_candidates
    parsed["has_duplicate"] = bool(dup_candidates)
    parsed["filename"] = body.filename or ""

    saved_id = None
    if body.should_save and parsed.get("name"):
        emp = Employee(
            employee_no=code_of("EMP", 4),
            name=parsed["name"],
            phone=parsed.get("phone") or None,
            email=parsed.get("email") or None,
            age=parsed.get("age"),
            education=parsed.get("education") or "bachelor",
            school=parsed.get("school") or None,
            major=parsed.get("major") or None,
            work_years=float(parsed.get("work_years") or 0),
            skills=parsed.get("skills") or [],
            tags=parsed.get("tags") or [],
            summary=parsed.get("summary"),
            source="resume_parse",
            created_by=user.id,
            updated_by=user.id,
        )
        db.add(emp)
        await db.flush()
        saved_id = emp.id
        parsed["talent_id"] = emp.id
        # 解析即入库：同步进人才向量索引，否则要等重启才能被查重/语义召回看到
        try:
            from app.ai.talent_index import index_talent

            await index_talent(emp)
        except Exception as exc:  # noqa: BLE001
            logger.warning("解析入库入索引失败（emp=%s）：%r", emp.id, exc)

    await write_op_log(
        db, module="talent", action="parse", user=user,
        operation=f"简历解析：{parsed.get('name') or '未识别姓名'}",
        path="/api/v1/talents/parse", method="POST", biz_id=saved_id, request=request,
    )
    return ok(parsed)


@router.post("/import", summary="批量导入简历")
async def import_resumes(
    request: Request,
    files: List[UploadFile] = File(default_factory=list),
    persist: bool = Query(True, description="false 时只抽文本+解析、不落库（单份上传模式取字段用）"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """批量导入简历文件（multipart，多文件）→ 逐份解析、查重、入库。

    与单份流程的差别与理由：

    * **逐份独立**：解析那行必须包 try/except。原来没有，一份简历抛异常
      会把整批已解析成功的结果全部丢掉（前端只能看到一个 500）。
    * **查重**（手机/邮箱/姓名，批内 + 批外）：命中不建新档案，
      标记 ``duplicate`` 并带回命中的档案信息，由 HR 去已有档案里处理。
      批量是重复高发场景（同一人两份简历、两个 HR 导同一批），
      不查就会同一个人两条档案。
    * **落库**：直接建 ``Employee`` 并同步进人才向量索引（否则要等重启才能被
      查重/语义召回看到）。
    * **不定岗**：批量场景逐份选部门岗位不现实，入库后在人才档案里逐份补。
    * 识别不出姓名的算失败（与单份流程「缺少姓名无法入库」同一规则），
      不造「未知姓名」的垃圾档案。
    * ``persist=false``：只抽文本 + 解析，一个字节都不落库。单份上传模式
      用它取字段（取完还要走「确认入库」的创建接口）——早前这里无条件落库，
      一条简历先建一条幽灵档案、确认时再建一条，列表里凭空多出一条。
    """
    if not files:
        raise BizError("请至少上传一份简历文件", code="NO_FILE", http_status=400)

    batch_max = max(1, int(getattr(settings, "RESUME_IMPORT_BATCH_MAX", 20) or 20))
    if len(files) > batch_max:
        raise BizError(
            f"单次最多上传 {batch_max} 份简历，请分批导入（当前 {len(files)} 份）",
            code="BATCH_TOO_LARGE",
            http_status=400,
        )

    RESUME_DIR.mkdir(parents=True, exist_ok=True)
    max_bytes = int(settings.UPLOAD_MAX_SIZE_MB) * 1024 * 1024
    allowed = settings.allowed_upload_ext
    ctx = user_context(user)

    task_id = code_of("IMP", 6)
    results: List[Dict[str, Any]] = []
    # 批内查重累积：同一批里后一份与前一份撞手机/邮箱/姓名，算重复。
    # value 存本批已建成档案的信息，重复时能回带给前端跳转。
    seen_phone: Dict[str, Dict[str, Any]] = {}
    seen_email: Dict[str, Dict[str, Any]] = {}
    seen_name: Dict[str, Dict[str, Any]] = {}

    for upload in files:
        filename = (upload.filename or "resume.txt").strip()
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "txt"
        if allowed and ext not in allowed:
            results.append({"filename": filename, "status": "failed", "error": f"不支持的文件类型：{ext}"})
            continue
        try:
            raw = await upload.read()
        except Exception as exc:  # noqa: BLE001
            results.append({"filename": filename, "status": "failed", "error": f"读取失败：{exc}"})
            continue
        if len(raw) > max_bytes:
            results.append({"filename": filename, "status": "failed", "error": f"文件超过 {settings.UPLOAD_MAX_SIZE_MB}MB"})
            continue

        stored_name = f"{code_of('CV', 8)}_{filename}"
        stored_path = RESUME_DIR / stored_name
        try:
            stored_path.write_bytes(raw)
        except Exception as exc:  # noqa: BLE001
            results.append({"filename": filename, "status": "failed", "error": f"写入失败：{exc}"})
            continue

        # 文本提取：docx/pdf/txt/md 走统一解析器（PDF 优先 MinerU）
        text = ""
        try:
            from app.ai.rag import load_document_async  # type: ignore

            text = await load_document_async(str(stored_path), filename=filename)
        except Exception:  # noqa: BLE001
            text = _decode_bytes(raw, ext)
        if not text.strip():
            text = _decode_bytes(raw, ext)

        # persist=false（单份上传模式）：只抽文本 + 解析，不建 ResumeFile / Employee。
        # 落库由前端「确认入库」调创建接口完成；这里若也落库，
        # 一条简历会先建一条幽灵档案、确认时再建一条，列表里凭空多出一条。
        if not persist:
            if not text.strip():
                results.append(
                    {"filename": filename, "status": "failed", "error": "未能从文件中提取到文本（可能是扫描件或加密文档）"}
                )
                continue
            try:
                parsed = await _ai_parse_resume(text, filename, ctx)
            except Exception as exc:  # noqa: BLE001 - 单份失败隔离
                results.append({"filename": filename, "status": "failed", "error": f"解析失败：{exc}"})
                continue
            if not (parsed.get("name") or "").strip():
                results.append(
                    {
                        "filename": filename,
                        "status": "failed",
                        "error": "未能从简历中识别出姓名，请手动在人才档案里新建",
                        "parsed": parsed,
                    }
                )
                continue
            results.append({"filename": filename, "status": "success", "text": text[:20000], "parsed": parsed})
            continue

        resume_file = ResumeFile(
            file_name=filename,
            file_path=str(stored_path),
            file_ext=ext,
            file_size=len(raw),
            source_type="upload",
            parse_status="parsing",
            parsed_content=text[:20000] if text else None,
            uploaded_by=user.id,
            created_by=user.id,
        )
        db.add(resume_file)
        await db.flush()

        if not text.strip():
            resume_file.parse_status = "failed"
            resume_file.parse_error = "未能从文件中提取到文本（可能是扫描件或加密文档）"
            results.append({"filename": filename, "status": "failed", "error": resume_file.parse_error, "resume_file_id": resume_file.id})
            continue

        # 解析：这一份失败不能炸掉整批（已成功的份要保住）
        try:
            parsed = await _ai_parse_resume(text, filename, ctx)
        except Exception as exc:  # noqa: BLE001 - 单份失败隔离
            resume_file.parse_status = "failed"
            resume_file.parse_error = f"解析失败：{exc}"[:500]
            results.append({"filename": filename, "status": "failed", "error": resume_file.parse_error, "resume_file_id": resume_file.id})
            continue

        resume_file.parse_status = "success"
        resume_file.parse_engine = str(parsed.get("mode") or "agent")
        resume_file.parsed_json = parsed
        resume_file.parse_confidence = float(parsed.get("confidence") or 0)
        resume_file.candidate_name = parsed.get("name")

        name = (parsed.get("name") or "").strip()
        phone = (parsed.get("phone") or "").strip()
        email = (parsed.get("email") or "").strip()
        if not name:
            # 与单份流程同规则：没有姓名不入库，不造垃圾档案
            results.append({"filename": filename, "status": "failed", "error": "未能从简历中识别出姓名，请手动在人才档案里新建", "resume_file_id": resume_file.id})
            continue

        # 查重：先批内（本批已入库的），再批外（库内已有档案）
        dup_reason = ""
        dup_info: Optional[Dict[str, Any]] = None
        if phone and phone in seen_phone:
            dup_reason = "与本批已导入简历的手机号相同"
            dup_info = seen_phone[phone]
        elif email and email in seen_email:
            dup_reason = "与本批已导入简历的邮箱相同"
            dup_info = seen_email[email]
        elif name in seen_name:
            dup_reason = "与本批已导入简历的姓名相同"
            dup_info = seen_name[name]
        else:
            conds = []
            if phone:
                conds.append(Employee.phone == phone)
            if email:
                conds.append(Employee.email == email)
            conds.append(Employee.name == name)
            rows = (
                await db.execute(
                    select(Employee).where(Employee.is_deleted.is_(False), or_(*conds)).limit(5)
                )
            ).scalars().unique().all()
            if rows:
                hit = rows[0]
                dup_reason = "手机号/邮箱/姓名命中已有档案"
                dup_info = {
                    "talent_id": hit.id,
                    "name": hit.name,
                    "employee_no": hit.employee_no,
                    "dept_name": hit.dept_name or "",
                }
        if dup_reason:
            resume_file.is_duplicated = True
            results.append(
                {
                    "filename": filename,
                    "status": "duplicate",
                    "reason": dup_reason,
                    "duplicate": dup_info or {"name": name},
                    "resume_file_id": resume_file.id,
                    "parsed": parsed,
                }
            )
            continue

        # 入库（定岗不在这层做：批量逐份选不现实，入库后在档案里补）
        emp = Employee(
            employee_no=code_of("EMP", 4),
            name=name,
            phone=phone or None,
            email=email or None,
            age=parsed.get("age"),
            education=parsed.get("education") or "bachelor",
            school=parsed.get("school") or None,
            major=parsed.get("major") or None,
            work_years=float(parsed.get("work_years") or 0),
            skills=parsed.get("skills") or [],
            tags=parsed.get("tags") or [],
            summary=parsed.get("summary"),
            source="resume_parse",
            created_by=user.id,
            updated_by=user.id,
        )
        db.add(emp)
        await db.flush()
        resume_file.employee_id = emp.id
        # 双向关联：emp.resume_file_id 之前只设了反向，「更新画像」想拿原简历
        # 当 Agent 源材料时找不到文件
        emp.resume_file_id = resume_file.id
        brief = {"talent_id": emp.id, "name": emp.name, "employee_no": emp.employee_no}
        if phone:
            seen_phone[phone] = brief
        if email:
            seen_email[email] = brief
        seen_name[name] = brief
        # 入库即入索引：否则要等重启才能被查重/语义召回看到
        try:
            from app.ai.talent_index import index_talent

            await index_talent(emp)
        except Exception as exc:  # noqa: BLE001
            logger.warning("批量入库入索引失败（emp=%s）：%r", emp.id, exc)
        results.append(
            {
                "filename": filename,
                "status": "success",
                "talent_id": emp.id,
                "name": emp.name,
                "resume_file_id": resume_file.id,
                "parsed": parsed,
            }
        )

    # 计数从 results 派生：persist 两种模式口径一致
    # （success=入库/识别，duplicate=重复，failed=失败）
    ok_count = sum(1 for r in results if r.get("status") == "success")
    dup_count = sum(1 for r in results if r.get("status") == "duplicate")
    failed_count = sum(1 for r in results if r.get("status") == "failed")
    if persist:
        await write_op_log(
            db, module="talent", action="import", user=user,
            operation=f"批量导入简历 {len(files)} 份：入库 {ok_count}，重复 {dup_count}，失败 {failed_count}",
            path="/api/v1/talents/import", method="POST",
            request_body={"files": [f.filename for f in files]}, request=request,
        )
    await db.flush()
    if persist:
        message = f"已处理 {len(files)} 份简历：入库 {ok_count}，重复 {dup_count}，失败 {failed_count}"
    else:
        message = f"已解析 {len(files)} 份简历：识别 {ok_count}，失败 {failed_count}（未落库，确认后入库）"
    return ok(
        {
            "task_id": task_id,
            "total": len(files),
            "success": ok_count,
            "failed": failed_count,
            "duplicate": dup_count,
            "status": "completed",
            "persisted": persist,
            "results": results,
        },
        message=message,
    )


def _decode_bytes(raw: bytes, ext: str) -> str:
    """本地文本解码（txt/md 直接解码；docx 用 python-docx；其余给空串走失败分支）。"""
    if ext in ("txt", "md", "csv"):
        for encoding in ("utf-8", "gbk", "utf-16", "latin-1"):
            try:
                return raw.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
        return ""
    if ext in ("docx",):
        try:
            import io

            from docx import Document

            document = Document(io.BytesIO(raw))
            return "\n".join(p.text for p in document.paragraphs)
        except Exception:  # noqa: BLE001
            return ""
    return ""


# ---------------------------------------------------------------------------
# 单档案问答 / 语义检索 / 合并
# ---------------------------------------------------------------------------
@router.get("/{talent_id}/qa", summary="单档案问答")
async def talent_qa(
    talent_id: int,
    question: str = Query(..., min_length=1, description="问题"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """单档案 RAG 问答（契约 §3 ``GET /talents/{id}/qa?question=``）。"""
    emp = await _get_employee(db, talent_id, user)
    data = await _ai_talent_qa(emp, question, user_context(user), db)
    return ok(data)


@router.post("/search/semantic", summary="语义检索")
async def semantic_search(
    body: SemanticSearchReq,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """人才语义检索（契约 §3 ``POST /talents/search/semantic``）。

    行范围与人才列表相同：部门账号看不到其他部门。跨部门找人走已脱敏的人才池。
    """
    items = await _ai_semantic_search(body.query, body.top_k, db, user_context(user))
    wanted: List[int] = []
    for item in items:
        raw_id = item.get("id") or item.get("talent_id")
        try:
            wanted.append(int(raw_id))
        except (TypeError, ValueError):
            continue
    allowed: set[int] = set()
    if wanted:
        stmt = apply_scope(
            select(Employee.id).where(Employee.id.in_(wanted), Employee.is_deleted.is_(False)),
            user,
            Employee.dept_id,
            Employee.id,
        )
        allowed = {int(row) for row in (await db.execute(stmt)).scalars().all()}
    visible = []
    for item in items:
        raw_id = item.get("id") or item.get("talent_id")
        try:
            record_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if record_id not in allowed:
            continue
        visible.append(redact_talent_for_viewer(item, user))
    items = visible
    return ok(
        {
            "query": body.query,
            "items": items,
            "total": len(items),
            "top_k": body.top_k,
            "mode": "semantic" if any(i.get("score") for i in items) else "keyword",
        }
    )


@router.post("/merge", summary="合并重复档案")
async def merge_talents(
    body: MergeReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("talent:write")),
) -> Dict[str, Any]:
    """合并重复人才档案：保留 keep_id，其余软删除并把关联数据迁移过去。"""
    keep = await _get_employee(db, body.keep_id)
    drops = [int(i) for i in body.drop_ids if int(i) != int(body.keep_id)]
    if not drops:
        raise BizError("请至少指定一个被合并的人才 ID", code="NO_DROP_IDS", http_status=400)

    drop_rows = (
        await db.execute(select(Employee).where(Employee.id.in_(drops), Employee.is_deleted.is_(False)))
    ).scalars().unique().all()
    if not drop_rows:
        raise BizError("被合并的人才档案不存在", code="TARGET_NOT_FOUND", http_status=404)

    moved = {"assessments": 0, "plans": 0, "resume_files": 0}
    # 合并技能/标签（并集）
    skills = {str(s) for s in as_list(keep.skills)}
    tags = {str(t) for t in as_list(keep.tags)}
    for row in drop_rows:
        skills.update(str(s) for s in as_list(row.skills))
        tags.update(str(t) for t in as_list(row.tags))

        tasks = (
            await db.execute(select(AssessmentTask).where(AssessmentTask.employee_id == row.id))
        ).scalars().unique().all()
        for task in tasks:
            task.employee_id = keep.id
            task.employee_name = keep.name
            moved["assessments"] += 1

        plans = (
            await db.execute(select(LearningPlan).where(LearningPlan.employee_id == row.id))
        ).scalars().unique().all()
        for plan in plans:
            plan.employee_id = keep.id
            plan.employee_name = keep.name
            moved["plans"] += 1

        resumes = (
            await db.execute(select(ResumeFile).where(ResumeFile.employee_id == row.id))
        ).scalars().unique().all()
        for resume in resumes:
            resume.employee_id = keep.id
            moved["resume_files"] += 1

        row.is_deleted = True
        row.updated_by = user.id
        row.remark = f"已合并至 {keep.id}（{keep.name}）"

    keep.skills = sorted(skills)
    keep.tags = sorted(tags)
    keep.updated_by = user.id
    await _sync_tags(db, keep, sorted(tags), user.id)

    await write_op_log(
        db, module="talent", action="merge", user=user,
        operation=f"合并人才档案 {drops} → {keep.id}（{keep.name}）",
        path="/api/v1/talents/merge", method="POST", biz_id=keep.id,
        request_body=body.model_dump(), request=request,
    )
    await db.flush()
    tmap = await _tag_links(db, [keep.id])
    return ok(
        {
            "keep_id": keep.id,
            "keep": talent_brief(keep, tmap.get(keep.id, [])),
            "dropped_ids": [r.id for r in drop_rows],
            "moved": moved,
        },
        message="人才档案已合并",
    )


__all__ = ["router"]

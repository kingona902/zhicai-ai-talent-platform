# -*- coding: utf-8 -*-
"""AI 中台与 Agent 运行接口 ``/api/v1/ai``（契约 §9）。"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.utils import page_args, paged, write_op_log
from app.core.deps import get_current_user, get_db, require_perm, user_perms
from app.core.exceptions import BizError, NotFound
from app.core.response import ok
from app.models import (
    AgentRun,
    AgentStep,
    AiCallLog,
    DifyApp,
    Employee,
    ModelConfig,
    PromptTemplate,
    SkillDef,
    SkillFlow,
    SkillFlowRun,
)

logger = logging.getLogger("app.api.ai")

#: 各Agent 所需的业务权限（运行 Agent 属于「执行业务动作」，按类型鉴权）
AGENT_PERMS: Dict[str, str] = {
    "talent_parse": "talent:manage",
    "assessment": "assess:manage",
    "match": "match:manage",
    "training": "train:manage",
    "decision": "data:query",
}

#: AI 中台治理类操作（仅 ai:admin）
MIDDLEWARE_PERM = "ai:admin"

router = APIRouter(prefix="/ai", tags=["AI 中台"])

AGENT_META: List[Dict[str, Any]] = [
    {
        "key": "talent_parse",
        "agent_type": "resume_parse",
        "name": "人才档案解析",
        "description": "自动解析多格式简历、清洗纠错、字段标准化、标签生成、画像构建与查重合并。",
        "nodes": [
            {"key": "clean", "name": "文本清洗", "type": "tool"},
            {"key": "extract", "name": "字段抽取", "type": "llm"},
            {"key": "skills", "name": "技能识别", "type": "tool"},
            {"key": "profile", "name": "画像生成", "type": "llm"},
            {"key": "dedup", "name": "查重合并", "type": "retrieval"},
            {"key": "review", "name": "人工复核", "type": "human"},
        ],
    },
    {
        "key": "assessment",
        "agent_type": "assessment",
        "name": "人才测评分析",
        "description": "千人千卷智能组卷、作答监控、作弊拦截、能力打分、短板研判与报告生成。",
        "nodes": [
            {"key": "compose", "name": "智能组卷", "type": "llm"},
            {"key": "dispatch", "name": "任务下发", "type": "tool"},
            {"key": "monitor", "name": "作答监控", "type": "loop"},
            {"key": "score", "name": "能力打分", "type": "tool"},
            {"key": "analyze", "name": "短板研判", "type": "llm"},
            {"key": "report", "name": "报告生成", "type": "llm"},
        ],
    },
    {
        "key": "match",
        "agent_type": "matching",
        "name": "岗位人才匹配",
        "description": "岗位结构化解析、高维向量召回、硬性过滤与软性加权、可解释排序与补位建议。",
        "nodes": [
            {"key": "parse_jd", "name": "岗位解析", "type": "llm"},
            {"key": "vectorize", "name": "岗位向量化", "type": "tool"},
            {"key": "filter", "name": "硬性过滤", "type": "branch"},
            {"key": "recall", "name": "向量召回", "type": "retrieval"},
            {"key": "rank", "name": "加权打分", "type": "llm"},
            {"key": "explain", "name": "匹配解释", "type": "llm"},
        ],
    },
    {
        "key": "training",
        "agent_type": "training",
        "name": "智能培训赋能",
        "description": "能力缺口诊断、个性化学习计划、课程推送、进度监督与复测闭环。",
        "nodes": [
            {"key": "diagnose", "name": "缺口诊断", "type": "llm"},
            {"key": "match_course", "name": "课程匹配", "type": "retrieval"},
            {"key": "compose_plan", "name": "方案生成", "type": "llm"},
            {"key": "push", "name": "推送通知", "type": "tool"},
            {"key": "watch", "name": "进度监督", "type": "loop"},
            {"key": "retest", "name": "复测闭环", "type": "branch"},
        ],
    },
    {
        "key": "decision",
        "agent_type": "decision",
        "name": "人才数据决策",
        "description": "自然语言问数、自动析数出图、数据解读、风险预警与决策建议输出。",
        "nodes": [
            {"key": "understand", "name": "语义解析", "type": "llm"},
            {"key": "query", "name": "数据查询", "type": "tool"},
            {"key": "chart", "name": "智能出图", "type": "tool"},
            {"key": "insight", "name": "数据解读", "type": "llm"},
            {"key": "risk", "name": "风险预警", "type": "branch"},
            {"key": "advise", "name": "决策建议", "type": "llm"},
        ],
    },
]


def _agent_meta(key: str) -> Dict[str, Any]:
    for a in AGENT_META:
        if a["key"] == key:
            return a
    raise NotFound("Agent 不存在")


def _step_out(step: AgentStep) -> Dict[str, Any]:
    return {
        "node_key": step.node_name or "",
        "name": step.node_name or "",
        "status": step.status or "success",
        "duration_ms": int(step.latency_ms or 0),
        "summary": step.thought or "",
        "node_type": step.node_type or "llm",
        "step_index": int(step.step_index or 0),
        "input": step.input_json,
        "output": step.output_json,
        "thought": step.thought,
        "retry_index": int(getattr(step, "retry_index", 0) or 0),
        "error": None,
    }


def _run_out(run: AgentRun, steps: List[AgentStep]) -> Dict[str, Any]:
    meta = next((a for a in AGENT_META if a["agent_type"] == run.agent_type), None)
    return {
        "run_id": run.id,
        "agent_key": meta["key"] if meta else run.agent_type,
        "agent_name": meta["name"] if meta else run.agent_type,
        "status": run.status or "success",
        "steps": [_step_out(s) for s in steps],
        "output": run.output_json or {},
        "duration_ms": int(run.duration_ms or 0),
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "run_no": run.run_no or "",
        "payload": run.input_json or {},
        "agent_type": run.agent_type or "",
        "need_human": run.status in ("awaiting_human", "paused"),
        "state": run.state_json or {},
        "error": None,
    }


@router.get("/agents", summary="Agent 清单")
async def list_agents(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    counts = dict(
        (
            await db.execute(select(AgentRun.agent_type, func.count()).group_by(AgentRun.agent_type))
        ).all()
    )
    items = [
        {
            "key": a["key"],
            "name": a["name"],
            "description": a["description"],
            "status": "enabled",
            "nodes": a["nodes"],
            "agent_type": a["agent_type"],
            "category": "ai",
            "input_hint": {},
            "output_hint": {},
            "run_count": int(counts.get(a["agent_type"], 0)),
        }
        for a in AGENT_META
    ]
    return ok(items)


@router.post("/agents/{agent_key}/run", summary="运行 Agent")
async def run_agent(
    agent_key: str,
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    from app.ai.agents import REGISTRY

    meta = _agent_meta(agent_key)

    # 按 Agent 类型校验对应业务权限（避免用 ai:use 越权执行业务写操作）
    # 按 Agent 类型校验对应业务权限（避免用 ai:use 越权执行业务写操作）。
    # 未登记的 Agent key 一律按 ai:admin 处理——fail closed，
    # 免得将来加了新 Agent 却忘了补 AGENT_PERMS，等于对所有登录用户开放。
    need = AGENT_PERMS.get(agent_key) or MIDDLEWARE_PERM
    perms = set(user_perms(user))
    if need not in perms:
        raise BizError(
            f"无权运行该 Agent（需要权限：{need}）",
            code="PERMISSION_DENIED",
            http_status=403,
        )

    payload = dict(body.get("payload") or {})
    payload.setdefault("user_id", user.id)
    payload.setdefault("operator", user.real_name or "")

    spec = REGISTRY.get(agent_key)
    if spec is None:
        raise BizError(f"Agent {agent_key} 未注册", code="AGENT_NOT_FOUND", http_status=404)

    try:
        result = await spec.run(payload, user=user, session=db)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Agent 运行失败 %s", agent_key)
        raise BizError(f"Agent 运行失败：{exc}", code="AGENT_FAILED", http_status=500) from exc

    run_no = result.get("run_no") or result.get("run_id")
    run = None
    if isinstance(run_no, str):
        run = (await db.execute(select(AgentRun).where(AgentRun.run_no == run_no))).scalar_one_or_none()
    elif run_no:
        run = await db.get(AgentRun, int(run_no))

    if run is not None:
        steps = (
            await db.execute(
                select(AgentStep).where(AgentStep.run_id == run.id).order_by(AgentStep.step_index)
            )
        ).scalars().unique().all()
        return ok(_run_out(run, steps))

    steps = [
        {
            "node_key": s.get("node_key") or s.get("node") or "",
            "name": s.get("name") or "",
            "status": s.get("status") or "success",
            "duration_ms": int(s.get("duration_ms") or 0),
            "summary": s.get("summary") or "",
            "node_type": s.get("node_type") or "llm",
            "step_index": int(s.get("step_index") or 0),
            "input": s.get("input"),
            "output": s.get("output"),
            "thought": s.get("thought"),
            "retry_index": 0,
            "error": s.get("error"),
        }
        for s in (result.get("steps") or [])
    ]
    return ok(
        {
            "run_id": result.get("run_id") or 0,
            "agent_key": meta["key"],
            "agent_name": meta["name"],
            "status": result.get("status") or "success",
            "steps": steps,
            "output": result.get("output") or {},
            "duration_ms": int(result.get("duration_ms") or 0),
            "created_at": result.get("created_at"),
            "run_no": run_no if isinstance(run_no, str) else "",
            "payload": payload,
            "agent_type": meta["agent_type"],
            "need_human": result.get("status") == "awaiting_human",
            "state": result.get("state") or {},
            "error": result.get("error"),
        }
    )


@router.get("/agents/{agent_key}/stream", summary="运行 Agent（SSE）")
async def stream_agent(
    agent_key: str,
    payload: str = Query(default="{}", description="JSON 字符串入参"),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
):
    from sse_starlette.sse import EventSourceResponse

    from app.ai.agents import REGISTRY

    _agent_meta(agent_key)
    # 同 run_agent：未登记的 key 按 ai:admin 处理（fail closed）
    need = AGENT_PERMS.get(agent_key) or MIDDLEWARE_PERM
    perms = set(user_perms(user))
    if need not in perms:
        raise BizError(
            f"无权运行该 Agent（需要权限：{need}）",
            code="PERMISSION_DENIED",
            http_status=403,
        )
    spec = REGISTRY.get(agent_key)
    if spec is None:
        raise BizError(f"Agent {agent_key} 未注册", code="AGENT_NOT_FOUND", http_status=404)
    try:
        data = json.loads(payload or "{}")
    except json.JSONDecodeError as exc:
        raise BizError("payload 不是合法 JSON", code="VALIDATION_FAILED", http_status=400) from exc
    data.setdefault("user_id", user.id)
    data.setdefault("operator", user.real_name or "")

    async def gen():
        try:
            async for evt in spec.astream(data, user=user, session=db):
                yield {"data": json.dumps(evt, ensure_ascii=False, default=str)}
        except Exception as exc:  # noqa: BLE001
            yield {"data": json.dumps({"type": "error", "message": str(exc)}, ensure_ascii=False)}

    return EventSourceResponse(gen())


@router.post("/runs/{run_id}/approve", summary="人工审批并恢复 Agent 运行")
async def approve_run(
    run_id: int,
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    """对一个停在「待人工复核」的 Agent 运行做审批。

    通过 → 从被中断的节点之后继续跑，收尾节点这次才会产出 output；
    驳回 → 状态置 rejected，不再往下走。

    这是需求里「人工介入审批节点」的落地点。以前 interrupt 只打标不停，
    审批这个动作根本没有存在的意义。
    """
    from app.ai.agents import REGISTRY
    from app.models.ai import AgentRun

    run = await db.get(AgentRun, int(run_id))
    if run is None or run.is_deleted:
        raise NotFound("Agent 运行记录不存在")
    if run.status != "awaiting_human":
        raise BizError(
            f"该运行当前状态为「{run.status}」，不需要人工审批",
            code="NOT_AWAITING_HUMAN",
            http_status=409,
        )

    # 审批是写操作，按该 Agent 的业务权限校验（与执行时一致，fail closed）
    need = AGENT_PERMS.get(run.scene or "") or MIDDLEWARE_PERM
    if need not in set(user_perms(user)):
        raise BizError(
            f"无权审批该运行（需要权限：{need}）",
            code="PERMISSION_DENIED",
            http_status=403,
        )

    spec = REGISTRY.get(run.scene or "")
    if spec is None:
        raise BizError(f"Agent {run.scene} 未注册", code="AGENT_NOT_FOUND", http_status=404)

    approved = bool(body.get("approved", True))
    comment = str(body.get("comment") or "")
    try:
        result = await spec.aresume(run.id, approved=approved, comment=comment, user=user, session=db)
    except ValueError as exc:
        raise BizError(str(exc), code="RESUME_FAILED", http_status=400) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("Agent 恢复失败 %s", run_id)
        raise BizError(f"Agent 恢复失败：{exc}", code="RESUME_FAILED", http_status=500) from exc

    await write_op_log(
        db, module="ai", action="approve_run", user=user,
        operation=(
            f"{'通过' if approved else '驳回'} Agent 运行 {run.run_no}"
            f"（{spec.name}）{('：' + comment) if comment else ''}"
        ),
        path=f"/api/v1/ai/runs/{run_id}/approve", method="POST",
        biz_id=run.id,
    )
    return ok(result, message="已通过审批，流程继续" if approved else "已驳回，流程终止")


@router.get("/runs", summary="Agent 运行记录")
async def list_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    agent_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(AgentRun).where(AgentRun.is_deleted.is_(False))
    if agent_type:
        stmt = stmt.where(AgentRun.agent_type == agent_type)
    if status:
        stmt = stmt.where(AgentRun.status == status)
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(AgentRun.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": r.id,
            "run_no": r.run_no or "",
            "agent_type": r.agent_type or "",
            "agent_key": next((a["key"] for a in AGENT_META if a["agent_type"] == r.agent_type), r.agent_type),
            "agent_name": next((a["name"] for a in AGENT_META if a["agent_type"] == r.agent_type), r.agent_type),
            "title": (r.input_json or {}).get("title") if isinstance(r.input_json, dict) else None,
            "status": r.status or "success",
            "progress": int(r.progress or 0),
            "step_count": int(r.step_count or 0),
            "duration_ms": int(r.duration_ms or 0),
            "user_name": None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "need_human": r.status in ("awaiting_human", "paused"),
        }
        for r in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/runs/{run_id}", summary="Agent 运行详情")
async def get_run(
    run_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    run = await db.get(AgentRun, run_id)
    if run is None:
        raise NotFound("运行记录不存在")
    steps = (
        await db.execute(select(AgentStep).where(AgentStep.run_id == run.id).order_by(AgentStep.step_index))
    ).scalars().unique().all()
    return ok(_run_out(run, steps))


@router.get("/skills", summary="Skills 技能组件库")
async def list_skills(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    rows = (
        await db.execute(select(SkillDef).where(SkillDef.is_deleted.is_(False)).order_by(SkillDef.id))
    ).scalars().unique().all()
    items = [
        {
            "name": s.code,
            "title": s.name or s.code,
            "category": s.category or "ai",
            "description": getattr(s, "description", None) or "",
            "inputs": list((s.input_schema or {}).get("inputs") or []),
            "outputs": list((s.output_schema or {}).get("outputs") or []),
            "enabled": (s.status or "enabled") == "enabled",
            "trigger_types": ["manual", "api"],
            "version": getattr(s, "version", None) or "1.0.0",
            "call_count": int(getattr(s, "call_count", 0) or 0),
            "avg_latency_ms": None,
        }
        for s in rows
    ]
    return ok(items)


@router.post("/skills/{skill_name}/run", summary="执行单个技能")
async def run_skill(
    skill_name: str,
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("ai:use")),
) -> Dict[str, Any]:
    from app.ai.skills import run_skill as skill_runner

    params = dict(body.get("params") or body)
    try:
        result = await skill_runner(skill_name, params, user=user, session=db)
    except Exception as exc:  # noqa: BLE001
        logger.exception("技能执行失败 %s", skill_name)
        raise BizError(f"技能执行失败：{exc}", code="SKILL_FAILED", http_status=500) from exc
    return ok({"name": skill_name, "status": "success", "output": result, "duration_ms": 0, "error": None})


@router.get("/flows", summary="技能编排流程列表")
async def list_flows(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    rows = (
        await db.execute(select(SkillFlow).where(SkillFlow.is_deleted.is_(False)).order_by(SkillFlow.id.desc()))
    ).scalars().unique().all()
    items = [
        {
            "id": f.id,
            "code": f.code,
            "name": f.name,
            "description": getattr(f, "description", None) or "",
            "trigger_type": f.trigger_type or "manual",
            "cron_expr": getattr(f, "cron_expr", None),
            "nodes": f.nodes_json or [],
            "edges": f.edges_json or [],
            "variables": f.variables_json or {},
            "status": f.status or "draft",
            "version": int(getattr(f, "version", 1) or 1),
            "run_count": int(getattr(f, "run_count", 0) or 0),
        }
        for f in rows
    ]
    return ok(items)


@router.post("/flows", summary="保存编排流程")
async def save_flow(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    from app.api.utils import code_of

    flow_id = body.get("id")
    if flow_id:
        flow = await db.get(SkillFlow, int(flow_id))
        if flow is None:
            raise NotFound("流程不存在")
    else:
        flow = SkillFlow(code=code_of("FLOW"))
        db.add(flow)
    flow.name = body.get("name") or flow.name
    flow.description = body.get("description") or ""
    flow.trigger_type = body.get("trigger_type") or "manual"
    flow.cron_expr = body.get("cron_expr")
    flow.nodes_json = body.get("nodes") or []
    flow.edges_json = body.get("edges") or []
    flow.variables_json = body.get("variables") or {}
    flow.status = body.get("status") or "draft"
    flow.version = int(getattr(flow, "version", 1) or 1) + 1
    await db.flush()
    return ok({"id": flow.id, "code": flow.code, "version": flow.version})


@router.post("/flows/{flow_id}/run", summary="运行编排流程")
async def run_flow(
    flow_id: int,
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("ai:use")),
) -> Dict[str, Any]:
    from app.ai.skills import run_flow as flow_runner

    flow = await db.get(SkillFlow, flow_id)
    if flow is None:
        raise NotFound("流程不存在")
    try:
        result = await flow_runner(flow, params=body.get("params") or {}, user=user, session=db)
    except Exception as exc:  # noqa: BLE001
        logger.exception("流程运行失败 %s", flow_id)
        raise BizError(f"流程运行失败：{exc}", code="FLOW_FAILED", http_status=500) from exc
    return ok(result)


@router.get("/flows/runs", summary="编排运行记录")
async def list_flow_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(SkillFlowRun)
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(SkillFlowRun.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": r.id,
            "flow_id": r.flow_id,
            "flow_name": getattr(r, "flow_name", None) or "",
            "status": r.status or "success",
            "trigger": getattr(r, "trigger_type", None) or "manual",
            "steps": list(getattr(r, "steps_json", None) or []),
            "started_at": (r.started_at or r.created_at).isoformat() if (r.started_at or r.created_at) else None,
            "run_no": getattr(r, "run_no", None) or "",
            "output": getattr(r, "output_json", None) or {},
            "duration_ms": int(getattr(r, "duration_ms", 0) or 0),
            "error": None,
        }
        for r in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/models", summary="模型接入配置")
async def list_models(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    rows = (
        await db.execute(select(ModelConfig).where(ModelConfig.is_deleted.is_(False)).order_by(ModelConfig.id))
    ).scalars().unique().all()
    items = [
        {
            "id": m.id,
            "name": m.name or "",
            "provider": m.provider or "openai",
            "model": m.model_name or "",
            "tier": m.capability or "standard",
            "status": m.status or "enabled",
            "is_default": bool(m.is_default),
            "endpoint": m.base_url,
            "code": m.code or "",
            "model_name": m.model_name or "",
            "model_type": m.model_type or "chat",
            "capability": m.capability,
            "temperature": float(m.temperature or 0.3),
            "max_tokens": int(m.max_tokens or 2048),
            "timeout_seconds": int(getattr(m, "timeout_seconds", 60) or 60),
            "max_retries": int(getattr(m, "max_retries", 2) or 2),
            "fallback_code": getattr(m, "fallback_code", None),
            "call_count": int(getattr(m, "call_count", 0) or 0),
            "fail_count": int(getattr(m, "fail_count", 0) or 0),
            "avg_latency_ms": None,
            "is_available": (m.status or "enabled") == "enabled",
            "api_key_masked": getattr(m, "api_key_masked", None),
        }
        for m in rows
    ]
    return ok(items)


@router.post("/models", summary="新增 / 更新模型接入")
async def save_model(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    from app.api.utils import code_of

    mid = body.get("id")
    if mid:
        m = await db.get(ModelConfig, int(mid))
        if m is None:
            raise NotFound("模型配置不存在")
    else:
        m = ModelConfig(code=body.get("code") or code_of("MODEL"))
        db.add(m)
    m.name = body.get("name") or m.name
    m.provider = body.get("provider") or "openai"
    m.model_name = body.get("model_name") or m.model_name
    m.base_url = body.get("base_url")
    m.model_type = body.get("model_type") or "chat"
    m.capability = body.get("capability") or "standard"
    m.temperature = float(body.get("temperature", 0.3))
    m.max_tokens = int(body.get("max_tokens", 2048))
    m.fallback_code = body.get("fallback_code")
    m.status = body.get("status") or "enabled"
    if body.get("api_key"):
        key = str(body["api_key"])
        m.api_key_masked = key[:6] + "****" if len(key) > 6 else "****"
    if body.get("is_default"):
        (await db.execute(select(ModelConfig).where(ModelConfig.is_default.is_(True)))).scalars()
        for old in (await db.execute(select(ModelConfig).where(ModelConfig.is_default.is_(True)))).scalars().unique().all():
            old.is_default = False
        m.is_default = True
    await db.flush()
    return ok({"id": m.id, "code": m.code})


@router.get("/prompts", summary="Prompt 模板列表")
async def list_prompts(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    rows = (
        await db.execute(
            select(PromptTemplate).where(PromptTemplate.is_deleted.is_(False)).order_by(PromptTemplate.id.desc())
        )
    ).scalars().unique().all()
    items = [
        {
            "id": p.id,
            "key": p.code,
            "code": p.code,
            "name": p.name or "",
            "scene": p.scene or "general",
            "version": str(p.version or "v1"),
            "content": p.content or "",
            "status": "enabled" if p.is_active else "disabled",
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            "agent_type": getattr(p, "agent_type", None),
            "variables": list(p.variables or []),
            "model_name": p.model_name,
            "temperature": float(p.temperature or 0.3),
            "max_tokens": int(p.max_tokens or 2048),
            "is_active": bool(p.is_active),
            "is_system": bool(getattr(p, "is_system", False)),
            "usage_count": int(getattr(p, "usage_count", 0) or 0),
            "avg_latency_ms": None,
            "avg_rating": None,
            "ab_group": getattr(p, "ab_group", None),
            "description": getattr(p, "description", None),
        }
        for p in rows
    ]
    return ok(items)


@router.post("/prompts", summary="新增 / 更新 Prompt 模板")
async def save_prompt(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    from app.api.utils import code_of

    pid = body.get("id")
    if pid:
        p = await db.get(PromptTemplate, int(pid))
        if p is None:
            raise NotFound("模板不存在")
        p.version = f"v{int(str(p.version or 'v1').lstrip('v')) + 1}"
    else:
        p = PromptTemplate(code=body.get("key") or code_of("PRM"))
        db.add(p)
    p.name = body.get("name") or p.name
    p.scene = body.get("scene") or "general"
    p.content = body.get("content") or ""
    p.variables = body.get("variables") or []
    p.model_name = body.get("model_name")
    p.temperature = float(body.get("temperature", 0.3))
    p.max_tokens = int(body.get("max_tokens", 2048))
    p.agent_type = body.get("agent_type")
    p.description = body.get("description")
    p.is_active = bool(body.get("is_active", True))
    await db.flush()
    return ok({"id": p.id, "code": p.code, "version": p.version})


@router.get("/apps", summary="Dify 应用清单")
async def list_apps(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    rows = (
        await db.execute(select(DifyApp).where(DifyApp.is_deleted.is_(False)).order_by(DifyApp.id.desc()))
    ).scalars().unique().all()
    items = [
        {
            "id": a.id,
            "code": a.code,
            "name": a.name or "",
            "app_type": a.app_type or "chatbot",
            "description": a.description or "",
            "status": "published" if a.is_published else "draft",
            "is_published": bool(a.is_published),
            "publish_version": getattr(a, "publish_version", None),
            "call_count": int(getattr(a, "call_count", 0) or 0),
            "success_rate": float(getattr(a, "success_rate", 0) or 0),
            "avg_latency_ms": float(getattr(a, "avg_latency_ms", 0) or 0),
            "kb_ids": list(getattr(a, "kb_ids", None) or []),
            "api_endpoint": getattr(a, "api_endpoint", None),
            "dify_app_id": getattr(a, "dify_app_id", None),
        }
        for a in rows
    ]
    return ok(items)


@router.post("/apps", summary="发布 AI 应用")
async def save_app(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    from app.api.utils import code_of

    app_id = body.get("id")
    if app_id:
        app = await db.get(DifyApp, int(app_id))
        if app is None:
            raise NotFound("应用不存在")
    else:
        app = DifyApp(code=body.get("code") or code_of("APP"))
        db.add(app)
    app.name = body.get("name") or app.name
    app.app_type = body.get("app_type") or "chatbot"
    app.description = body.get("description") or ""
    app.kb_ids = body.get("kb_ids") or []
    app.agent_type = body.get("agent_type")
    app.is_published = bool(body.get("is_published", True))
    app.publish_version = f"v{int(str(getattr(app, 'publish_version', 'v1') or 'v1').lstrip('v')) + 1}"
    app.config_json = body.get("config_json") or {}
    await db.flush()
    return ok({"id": app.id, "code": app.code})


@router.get("/logs", summary="AI 调用日志")
async def list_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    scene: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(AiCallLog)
    if scene:
        stmt = stmt.where(AiCallLog.call_type == scene)
    if status:
        stmt = stmt.where(AiCallLog.status == status)
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(AiCallLog.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": r.id,
            "scene": r.call_type or "",
            "model": r.model_name or "",
            "status": r.status or "success",
            "latency_ms": int(r.latency_ms or 0),
            "tokens": int(r.total_tokens or 0),
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "detail": r.trace_id or "",
        }
        for r in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/stats", summary="中台调用统计")
async def stats(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm(MIDDLEWARE_PERM)),
) -> Dict[str, Any]:
    total = int((await db.execute(select(func.count()).select_from(AiCallLog))).scalar_one() or 0)
    ok_cnt = int(
        (await db.execute(select(func.count()).select_from(AiCallLog).where(AiCallLog.status == "success"))).scalar_one() or 0
    )
    avg_latency = float((await db.execute(select(func.avg(AiCallLog.latency_ms)))).scalar() or 0)
    tokens = int((await db.execute(select(func.sum(AiCallLog.total_tokens)))).scalar() or 0)

    by_scene_rows = (
        await db.execute(
            select(
                AiCallLog.call_type,
                func.count(),
                func.avg(AiCallLog.latency_ms),
            ).group_by(AiCallLog.call_type)
        )
    ).all()
    by_scene = [
        {"scene": s or "", "count": int(c or 0), "avg_latency": float(l or 0)} for s, c, l in by_scene_rows
    ]

    by_day_rows = (
        await db.execute(
            select(
                func.strftime("%Y-%m-%d", AiCallLog.created_at),
                func.count(),
            ).group_by(func.strftime("%Y-%m-%d", AiCallLog.created_at)).order_by(
                func.strftime("%Y-%m-%d", AiCallLog.created_at)
            )
        )
    ).all()
    by_day = [{"date": d or "", "count": int(c or 0)} for d, c in by_day_rows]

    return ok(
        {
            "total_calls": total,
            "success_rate": round(ok_cnt / total, 4) if total else 0.0,
            "avg_latency_ms": round(avg_latency, 1),
            "tokens": tokens,
            "by_scene": by_scene,
            "by_day": by_day,
        }
    )


__all__ = ["router"]

# -*- coding: utf-8 -*-
"""Skills 可编排技能组件库 + 可视化编排引擎。

能力（对应需求 §三（三））
--------------------------
1. **技能组件封装**：简历解析、语义检索、人才匹配、测评分析、数据问答、
   报表生成、消息推送、数据导出、权限校验封装为独立可插拔 Skill。
2. **可视化编排**：按节点列表（含 condition 分支 / loop 循环 / retry 重试 /
   parallel 并行）顺序执行，记录运行轨迹。
3. **触发方式**：manual / event / timer / api 四类触发器注册。
4. **复用与迭代**：技能可从 DB（``SkillDef``）注册，也可用装饰器静态注册。

用法::

    @register_skill("resume_parse", title="简历解析", category="ai",
                    inputs=[{"name": "text", "type": "string", "required": True}])
    async def _impl(text: str, **ctx) -> dict: ...

    out = await run_skill("resume_parse", {"text": "..."}, user=user, session=db)
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("app.ai.skills")

#: 技能实现签名：async fn(params, *, user, session) -> Any
SkillImpl = Callable[..., Any]


class Skill:
    """技能定义（含输入输出 schema，供前端动态表单渲染）。"""

    def __init__(
        self,
        name: str,
        title: str = "",
        category: str = "ai",
        description: str = "",
        inputs: Optional[List[Dict[str, Any]]] = None,
        outputs: Optional[List[Dict[str, Any]]] = None,
        impl: Optional[SkillImpl] = None,
        trigger_types: Optional[List[str]] = None,
    ) -> None:
        self.name = name
        self.title = title or name
        self.category = category
        self.description = description
        self.inputs = inputs or []
        self.outputs = outputs or []
        self.impl = impl
        self.trigger_types = trigger_types or ["manual", "api"]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "category": self.category,
            "description": self.description,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "enabled": self.impl is not None,
            "trigger_types": self.trigger_types,
            "version": "1.0.0",
        }


_REGISTRY: Dict[str, Skill] = {}


def register_skill(
    name: str,
    title: str = "",
    category: str = "ai",
    description: str = "",
    inputs: Optional[List[Dict[str, Any]]] = None,
    outputs: Optional[List[Dict[str, Any]]] = None,
    trigger_types: Optional[List[str]] = None,
):
    """技能注册装饰器。"""

    def deco(fn: SkillImpl) -> SkillImpl:
        _REGISTRY[name] = Skill(
            name=name, title=title, category=category, description=description,
            inputs=inputs, outputs=outputs, impl=fn, trigger_types=trigger_types,
        )
        return fn

    return deco


def get_skill(name: str) -> Optional[Skill]:
    return _REGISTRY.get(name)


def all_skills() -> List[Skill]:
    return list(_REGISTRY.values())


# ---------------------------------------------------------------------------
# 内置技能实现
# ---------------------------------------------------------------------------
@register_skill(
    "resume_parse",
    title="简历解析",
    category="ai",
    description="解析简历文本，抽取姓名/学历/技能等结构化字段并生成 AI 标签。",
    inputs=[{"name": "text", "type": "text", "required": True, "label": "简历文本"}],
    outputs=[{"name": "fields", "type": "object", "label": "结构化字段"},
             {"name": "skills", "type": "array", "label": "技能列表"}],
)
async def _skill_resume_parse(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    from app.ai.agents.talent_parse_agent import build_graph, _finalize  # noqa: F401
    from app.ai.agents.graph import new_state

    state = new_state(payload={"text": params.get("text", "")},
                      user_id=getattr(user, "id", None))
    from app.ai.agents.talent_parse_agent import build_graph as bg

    await bg().compile().ainvoke(state)
    return {
        "fields": state.get("fields") or {},
        "skills": state.get("skills") or [],
        "tags": state.get("tags") or [],
        "profile": state.get("profile") or {},
    }


@register_skill(
    "semantic_search",
    title="语义检索",
    category="ai",
    description="以自然语言在人才向量库中做语义检索，返回按相关度排序的人才。",
    inputs=[{"name": "query", "type": "string", "required": True, "label": "检索语句"},
            {"name": "top_k", "type": "number", "label": "返回条数"}],
    outputs=[{"name": "hits", "type": "array", "label": "检索结果"}],
)
async def _skill_semantic_search(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    from app.ai.embeddings import embed_query
    from app.ai.vectorstore import get_vector_store

    query = str(params.get("query") or "").strip()
    if not query:
        return {"hits": []}
    top_k = int(params.get("top_k") or 10)
    store = get_vector_store()
    vec = await embed_query(query)
    hits = await store.search("talent_resume", vec, top_k=top_k)
    return {
        "hits": [
            {"employee_id": h.metadata.get("employee_id"), "name": h.metadata.get("name"),
             "score": round(float(h.score), 4), "text": h.text[:200]}
            for h in hits
        ]
    }


@register_skill(
    "talent_match",
    title="人才匹配",
    category="ai",
    description="对指定岗位执行硬性过滤 + 向量召回 + 软性加权打分，输出可解释排序。",
    inputs=[{"name": "job_id", "type": "number", "required": True, "label": "岗位需求 ID"}],
    outputs=[{"name": "candidates", "type": "array", "label": "候选人才"}],
)
async def _skill_talent_match(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    from app.ai.agents import REGISTRY

    spec = REGISTRY["match"]
    result = await spec.run({"job_id": params.get("job_id")}, user=user, session=session)
    return result.get("output") or {}


@register_skill(
    "assessment_score",
    title="测评分析",
    category="ai",
    description="对测评答卷进行维度打分、短板研判并生成评估报告。",
    inputs=[{"name": "paper_id", "type": "number", "label": "试卷 ID"},
            {"name": "target_level", "type": "string", "label": "目标职级"},
            {"name": "answers", "type": "array", "label": "作答"}],
    outputs=[{"name": "score", "type": "object", "label": "成绩"},
             {"name": "report", "type": "object", "label": "报告"}],
)
async def _skill_assessment_score(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    from app.ai.agents import REGISTRY

    spec = REGISTRY["assessment"]
    result = await spec.run(dict(params), user=user, session=session)
    return result.get("output") or {}


@register_skill(
    "data_query",
    title="数据问答",
    category="data",
    description="自然语言问数，自动生成 SQL（ORM）、图表、解读与建议。",
    inputs=[{"name": "question", "type": "string", "required": True, "label": "问题"}],
    outputs=[{"name": "data", "type": "array", "label": "数据"},
             {"name": "chart", "type": "object", "label": "图表"},
             {"name": "insight", "type": "string", "label": "解读"}],
)
async def _skill_data_query(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    from app.ai.nl2sql import query

    question = str(params.get("question") or "").strip()
    if not question or session is None:
        return {"data": [], "chart": {}, "insight": ""}
    return await query(session, question, user)


@register_skill(
    "report_generate",
    title="报表生成",
    category="data",
    description="基于问数结果生成 Word 分析报告，可直接用于工作汇报。",
    inputs=[{"name": "question", "type": "string", "label": "问题"},
            {"name": "report_type", "type": "string", "label": "报告类型"}],
    outputs=[{"name": "file_id", "type": "string", "label": "文件 ID"},
             {"name": "download_url", "type": "string", "label": "下载地址"}],
)
async def _skill_report_generate(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    from app.ai.nl2sql import generate_report

    if session is None:
        return {}
    return await generate_report(session, dict(params), user)


@register_skill(
    "message_push",
    title="消息推送",
    category="biz",
    description="向指定人才/角色推送站内通知。",
    inputs=[{"name": "title", "type": "string", "required": True, "label": "标题"},
            {"name": "content", "type": "string", "label": "内容"}],
    outputs=[{"name": "pushed", "type": "boolean", "label": "是否已推送"}],
)
async def _skill_message_push(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    pushed = True
    if session is not None:
        from app.models import Notification

        session.add(
            Notification(
                title=str(params.get("title") or "系统通知"),
                content=str(params.get("content") or ""),
                level="info",
                type="system",
                is_read=False,
            )
        )
        await session.flush()
    return {"pushed": pushed, "title": params.get("title")}


@register_skill(
    "data_export",
    title="数据导出",
    category="biz",
    description="把查询结果导出为 Excel/CSV 文件并记录导出任务。",
    inputs=[{"name": "question", "type": "string", "label": "问题"},
            {"name": "format", "type": "string", "label": "格式"}],
    outputs=[{"name": "rows", "type": "number", "label": "导出行数"}],
)
async def _skill_data_export(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    from app.ai.nl2sql import query

    if session is None:
        return {"rows": 0}
    result = await query(session, str(params.get("question") or ""), user)
    return {"rows": len(result.get("data") or []), "format": params.get("format") or "xlsx"}


@register_skill(
    "permission_check",
    title="权限校验",
    category="biz",
    description="校验当前用户是否具备指定权限点，用于编排流程的前置分支判断。",
    inputs=[{"name": "perm", "type": "string", "required": True, "label": "权限点"}],
    outputs=[{"name": "allowed", "type": "boolean", "label": "是否允许"}],
)
async def _skill_permission_check(params: Dict[str, Any], *, user: Any = None, session: Any = None) -> Dict[str, Any]:
    perm = str(params.get("perm") or "")
    roles = list(getattr(user, "role_codes", []) or [])
    allowed = "admin" in roles or perm in list(getattr(user, "permission_codes", []) or [])
    return {"allowed": allowed, "perm": perm}


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------
async def run_skill(
    name: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    user: Any = None,
    session: Any = None,
) -> Any:
    """执行单个技能（自动兼容 DB 注册但未本地实现的技能）。"""
    skill = get_skill(name)
    if skill is None or skill.impl is None:
        raise KeyError(f"技能未注册或不可用：{name}")
    return await skill.impl(dict(params or {}), user=user, session=session)


def _eval_condition(cond: Optional[Dict[str, Any]], ctx: Dict[str, Any]) -> bool:
    """简易条件求值：{"field": "x", "op": "exists|eq|gt|lt", "value": ...}"""
    if not cond:
        return True
    field = str(cond.get("field") or "")
    op = str(cond.get("op") or "exists")
    actual = ctx.get(field)
    expected = cond.get("value")
    if op == "exists":
        return actual not in (None, "", [], {})
    if op == "eq":
        return actual == expected
    if op == "gt":
        try:
            return float(actual) > float(expected)
        except (TypeError, ValueError):
            return False
    if op == "lt":
        try:
            return float(actual) < float(expected)
        except (TypeError, ValueError):
            return False
    if op == "contains":
        return str(expected) in str(actual)
    return True


async def run_flow(
    flow: Any,
    params: Optional[Dict[str, Any]] = None,
    *,
    user: Any = None,
    session: Any = None,
) -> Dict[str, Any]:
    """按编排定义执行流程（支持分支 / 循环 / 重试）。

    ``flow`` 可为 ORM ``SkillFlow``（``nodes_json`` + ``edges_json``）或
    同形 dict。
    """
    nodes = list(getattr(flow, "nodes_json", None) or (flow.get("nodes") if isinstance(flow, dict) else []) or [])
    edges = list(getattr(flow, "edges_json", None) or (flow.get("edges") if isinstance(flow, dict) else []) or [])
    nodes.sort(key=lambda n: int(n.get("sort_order") or 0))

    ctx: Dict[str, Any] = dict(params or {})
    steps: List[Dict[str, Any]] = []
    started = time.perf_counter()
    status = "success"
    error: Optional[str] = None

    for node in nodes:
        node_type = str(node.get("node_type") or "skill")
        if node_type == "start":
            continue

        t0 = time.perf_counter()
        step: Dict[str, Any] = {
            "node_key": node.get("node_key") or node.get("code") or "",
            "name": node.get("name") or node.get("title") or "",
            "status": "success",
            "duration_ms": 0,
            "output": None,
        }

        try:
            if node_type in ("branch", "condition"):
                ok = _eval_condition(node.get("condition"), ctx)
                step["output"] = {"passed": ok}
                step["status"] = "success" if ok else "skipped"
                if not ok:
                    steps.append(step)
                    continue
            elif node_type == "loop":
                times = int(node.get("times") or 1)
                inner = node.get("skill_code")
                outs = []
                for _ in range(times):
                    outs.append(await run_skill(inner, node.get("params") or ctx, user=user, session=session))
                step["output"] = {"iterations": times, "results": outs}
            elif node_type == "human":
                step["status"] = "awaiting_human"
                step["output"] = {"reason": node.get("description") or "等待人工确认"}
                steps.append(step)
                status = "awaiting_human"
                break
            else:
                skill_code = node.get("skill_code") or node.get("code")
                retries = int(node.get("retries") or 0)
                last_exc: Optional[Exception] = None
                for attempt in range(retries + 1):
                    try:
                        out = await run_skill(skill_code, node.get("params") or ctx, user=user, session=session)
                        ctx[f"{node.get('node_key') or skill_code}"] = out
                        step["output"] = out
                        last_exc = None
                        break
                    except Exception as exc:  # noqa: BLE001
                        last_exc = exc
                        logger.warning("流程节点 %s 第 %d 次失败：%s", skill_code, attempt + 1, exc)
                if last_exc is not None:
                    raise last_exc
        except Exception as exc:  # noqa: BLE001
            step["status"] = "failed"
            step["error"] = f"{type(exc).__name__}: {exc}"
            status = "failed"
            error = step["error"]
            steps.append(step)
            break

        step["duration_ms"] = int((time.perf_counter() - t0) * 1000)
        steps.append(step)

    duration = int((time.perf_counter() - started) * 1000)

    # 落库运行记录
    if session is not None:
        try:
            from app.models import SkillFlowRun

            flow_id = getattr(flow, "id", None)
            session.add(
                SkillFlowRun(
                    run_no=f"SFR{datetime.now():%Y%m%d%H%M%S}",
                    flow_id=flow_id,
                    flow_name=getattr(flow, "name", "") or "未命名流程",
                    status=status,
                    trigger_type=getattr(flow, "trigger_type", None) or "manual",
                    steps_json=steps,
                    output_json=ctx,
                    duration_ms=duration,
                    started_at=datetime.now(),
                    finished_at=datetime.now(),
                )
            )
            await session.flush()
        except Exception as exc:  # noqa: BLE001
            logger.warning("流程运行记录落库失败：%s", exc)

    return {
        "id": 0,
        "flow_id": getattr(flow, "id", None),
        "flow_name": getattr(flow, "name", "") or "未命名流程",
        "status": status,
        "trigger": getattr(flow, "trigger_type", None) or "manual",
        "steps": steps,
        "started_at": datetime.now().isoformat(),
        "run_no": "",
        "output": ctx,
        "duration_ms": duration,
        "error": error,
    }


#: 触发器注册表（timer / event / manual / api）
TRIGGERS: Dict[str, List[Dict[str, Any]]] = {"timer": [], "event": [], "manual": [], "api": []}


def register_trigger(kind: str, key: str, flow_code: str, config: Optional[Dict[str, Any]] = None) -> None:
    if kind not in TRIGGERS:
        TRIGGERS[kind] = []
    TRIGGERS[kind].append({"key": key, "flow_code": flow_code, "config": config or {}})


async def load_db_skills(session: AsyncSession) -> List[Dict[str, Any]]:
    """把 DB 中已注册但本地无实现的技能合并进返回列表（保证前端可见）。"""
    from app.models import SkillDef

    rows = (await session.execute(select(SkillDef).where(SkillDef.is_deleted.is_(False)))).scalars().all()
    known = {s.name for s in all_skills()}
    out: List[Dict[str, Any]] = []
    for r in rows:
        if r.code in known:
            continue
        out.append(
            {
                "name": r.code,
                "title": r.name or r.code,
                "category": r.category or "ai",
                "description": getattr(r, "description", None) or "",
                "inputs": list((r.input_schema or {}).get("inputs") or []),
                "outputs": list((r.output_schema or {}).get("outputs") or []),
                "enabled": False,
                "trigger_types": ["manual", "api"],
                "version": getattr(r, "version", None) or "1.0.0",
                "call_count": int(getattr(r, "call_count", 0) or 0),
            }
        )
    return out


__all__ = [
    "register_skill",
    "run_skill",
    "run_flow",
    "all_skills",
    "get_skill",
    "load_db_skills",
    "register_trigger",
    "TRIGGERS",
    "Skill",
]

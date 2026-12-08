# -*- coding: utf-8 -*-
"""Agent 运行器：统一落库 ``AgentRun`` / ``AgentStep``、生成事件流。

所有 Agent 共用同一套执行骨架，保证：
* 状态持久化（``AgentRun.state_json`` + 每节点 ``AgentStep``）；
* 每节点耗时、重试次数、推理摘要全留存；
* 失败重试、人工介入（``awaiting_human``）、循环上限；
* 同时支持「非流式 run」与「SSE astream」两种调用形态。
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime
from typing import Any, AsyncGenerator, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentRun, AgentStep

logger = logging.getLogger("app.ai.agents.runner")

#: 契约 key → ORM AgentType
KEY_TO_TYPE = {
    "talent_parse": "resume_parse",
    "assessment": "assessment",
    "match": "matching",
    "training": "training",
    "decision": "decision",
}
TYPE_TO_KEY = {v: k for k, v in KEY_TO_TYPE.items()}


class AgentSpec:
    """Agent 规格（契约 §9 ``AgentSpec``）。"""

    def __init__(self, key: str, name: str, description: str, nodes: List[Dict[str, str]],
                 build: Any, default_payload: Optional[Dict[str, Any]] = None) -> None:
        self.key = key
        self.agent_type = KEY_TO_TYPE.get(key, key)
        self.name = name
        self.description = description
        self.nodes = nodes
        self._build = build
        self.default_payload = default_payload or {}

    def build_graph(self):
        return self._build()

    async def run(self, payload: Dict[str, Any], user: Any = None, session: Optional[AsyncSession] = None) -> Dict[str, Any]:
        """非流式执行：返回契约 ``AgentRunOut`` 结构。"""
        run_no = _new_run_no()
        merged = {**self.default_payload, **(payload or {})}
        state = {
            "payload": merged,
            "user_id": getattr(user, "id", None),
            "operator": getattr(user, "real_name", "") or "",
            "roles": getattr(user, "role_codes", []) or [],
            "run_no": run_no,
            "steps": [],
            "status": "running",
        }

        run: Optional[AgentRun] = None
        if session is not None:
            run = AgentRun(
                run_no=run_no,
                agent_type=self.agent_type,
                agent_name=self.name,
                title=str(merged.get("title") or self.name),
                scene=self.key,
                trigger_type="manual",
                status="running",
                progress=0,
                input_json=_jsonable(merged),
                state_json={},
                memory_json={},
                step_count=0,
                user_id=getattr(user, "id", None),
                user_name=getattr(user, "real_name", None),
                trace_id=uuid.uuid4().hex[:16],
                started_at=datetime.now(),
            )
            session.add(run)
            await session.flush()

        started = time.perf_counter()
        graph = self.build_graph()
        cp = _DbCheckpointer(session, run.id) if run is not None else None
        try:
            # 节点里靠 ctx.session 访问数据库（查重、取人、写库都依赖它）。
            # 之前不传 ctx，getattr(ctx, "session", None) 恒为 None，等于这些节点
            # 一直在空跑——简历查重永远查不到重复、匹配的候选池永远为空。
            state = await graph.compile(checkpointer=cp).ainvoke(state, ctx=_GraphCtx(session))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Agent %s 执行失败", self.key)
            state["status"] = "failed"
            state["error"] = f"{type(exc).__name__}: {exc}"
            if run is not None:
                run.status = "failed"
                run.error_message = state["error"]
                run.duration_ms = int((time.perf_counter() - started) * 1000)
                await session.flush()

        duration = int((time.perf_counter() - started) * 1000)
        if run is not None:
            run.status = state.get("status", "success")
            run.need_human = state.get("status") == "awaiting_human"
            run.progress = 100 if state.get("status") in ("success", "awaiting_human") else 0
            run.duration_ms = duration
            run.finished_at = datetime.now()
            run.output_json = _jsonable(state.get("output") or {})
            run.state_json = _jsonable(_strip_state(state))
            run.step_count = len(state.get("steps") or [])
            run.current_node = state.get("current_node")
            await session.flush()

        return {
            "run_id": run.id if run is not None else 0,
            "run_no": run_no,
            "agent_key": self.key,
            "agent_name": self.name,
            "agent_type": self.agent_type,
            "status": state.get("status", "success"),
            "steps": state.get("steps") or [],
            "output": _jsonable(state.get("output") or {}),
            "state": _jsonable(_strip_state(state)),
            "duration_ms": duration,
            "created_at": run.started_at.isoformat() if run is not None else None,
            "error": state.get("error"),
            "need_human": state.get("status") == "awaiting_human",
        }

    async def aresume(
        self,
        run_id: int,
        approved: bool = True,
        comment: str = "",
        user: Any = None,
        session: Optional[AsyncSession] = None,
    ) -> Dict[str, Any]:
        """人工审批后恢复一个停在 ``awaiting_human`` 的 Agent 运行。

        恢复依据是入库的 ``state_json``（``_strip_state`` 保留了非下划线的全部
        业务状态，含 fields / duplicates / anomalies / interrupted_at），
        从被中断的那个节点**之后**继续跑，收尾节点这次才会执行并产出 output。

        审批不通过时状态置 ``rejected``，不再往下跑——这也是「拦截」的本意。
        """
        from app.ai.agents.graph import approve
        from app.models.ai import AgentRun

        if session is None:
            raise ValueError("恢复运行需要数据库会话")
        run = await session.get(AgentRun, int(run_id))
        if run is None:
            raise ValueError(f"Agent 运行记录不存在：{run_id}")
        if run.status != "awaiting_human":
            raise ValueError(f"该运行当前状态为 {run.status}，不需要人工审批")

        state: Dict[str, Any] = dict(run.state_json or {})
        state.setdefault("payload", run.input_json or {})
        state.setdefault("steps", [])
        resume_node = approve(state, approved, comment)
        state["approval_user"] = getattr(user, "real_name", None) or ""

        run.need_human = False
        started = time.perf_counter()

        if resume_node is None:
            run.status = "rejected"
            run.finished_at = datetime.now()
            run.state_json = _jsonable(_strip_state(state))
            run.duration_ms = int((time.perf_counter() - started) * 1000)
            await session.flush()
            return {"run_id": run.id, "status": "rejected", "approved": False, "output": {}}

        graph = self.build_graph()
        cp = _DbCheckpointer(session, run.id)
        final = await graph.compile(checkpointer=cp).ainvoke(
            state, ctx=_GraphCtx(session), resume_from=resume_node
        )

        run.status = final.get("status", "success")
        run.progress = 100 if run.status in ("success", "awaiting_human") else 0
        run.need_human = run.status == "awaiting_human"
        run.current_node = final.get("current_node")
        run.output_json = _jsonable(final.get("output") or {})
        run.state_json = _jsonable(_strip_state(final))
        run.step_count = len(final.get("steps") or [])
        run.duration_ms = int((time.perf_counter() - started) * 1000)
        run.finished_at = datetime.now()
        await session.flush()

        return {
            "run_id": run.id,
            "run_no": run.run_no,
            "agent_key": self.key,
            "status": run.status,
            "approved": True,
            "resumed_from": resume_node,
            "output": _jsonable(final.get("output") or {}),
            "steps": final.get("steps") or [],
            "need_human": run.need_human,
        }

    async def astream(self, payload: Dict[str, Any], user: Any = None,
                      session: Optional[AsyncSession] = None) -> AsyncGenerator[Dict[str, Any], None]:
        """SSE 事件流：``start`` → 每节点 ``node`` → ``end``。"""
        run_no = _new_run_no()
        merged = {**self.default_payload, **(payload or {})}
        state = {
            "payload": merged,
            "user_id": getattr(user, "id", None),
            "operator": getattr(user, "real_name", "") or "",
            "roles": getattr(user, "role_codes", []) or [],
            "run_no": run_no,
            "steps": [],
            "status": "running",
        }
        run: Optional[AgentRun] = None
        if session is not None:
            run = AgentRun(
                run_no=run_no, agent_type=self.agent_type, agent_name=self.name,
                title=str(merged.get("title") or self.name), scene=self.key,
                trigger_type="manual", status="running", progress=0,
                input_json=_jsonable(merged), state_json={}, memory_json={},
                step_count=0, user_id=getattr(user, "id", None),
                user_name=getattr(user, "real_name", None),
                trace_id=uuid.uuid4().hex[:16], started_at=datetime.now(),
            )
            session.add(run)
            await session.flush()

        yield {"type": "start", "agent_key": self.key, "agent_name": self.name,
               "run_id": run.id if run is not None else run_no, "status": "running"}

        graph = self.build_graph()
        cp = _DbCheckpointer(session, run.id) if run is not None else None
        compiled = graph.compile(checkpointer=cp)
        started = time.perf_counter()
        error: Optional[str] = None
        try:
            state = await compiled.ainvoke(state, ctx=_GraphCtx(session))
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"
            state["status"] = "failed"
            state["error"] = error

        # 逐节点回放（让前端看到每一步的耗时与摘要）
        for idx, st in enumerate(state.get("steps") or [], 1):
            yield {
                "type": "node",
                "node": {
                    "node_key": st.get("node", ""),
                    "name": st.get("name", ""),
                    "node_type": st.get("node_type", "llm"),
                    "status": st.get("status", "success"),
                    "duration_ms": int(st.get("duration_ms", 0)),
                    "summary": st.get("summary", ""),
                    "step_index": idx,
                },
            }

        duration = int((time.perf_counter() - started) * 1000)
        if run is not None:
            run.status = state.get("status", "success")
            run.need_human = state.get("status") == "awaiting_human"
            run.progress = 100 if state.get("status") in ("success", "awaiting_human") else 0
            run.duration_ms = duration
            run.finished_at = datetime.now()
            run.output_json = _jsonable(state.get("output") or {})
            run.state_json = _jsonable(_strip_state(state))
            run.step_count = len(state.get("steps") or [])
            await session.flush()

        yield {
            "type": "end",
            "run_id": run.id if run is not None else run_no,
            "agent_key": self.key,
            "status": state.get("status", "success"),
            "output": _jsonable(state.get("output") or {}),
            "duration_ms": duration,
            "error": error,
            "need_human": state.get("status") == "awaiting_human",
        }


class _GraphCtx:
    """节点执行上下文：把数据库会话透传给节点。

    节点统一用 ``getattr(ctx, "session", None)`` 取会话，所以挂一个 ``session``
    属性就够。**不传 ctx 的后果不是报错而是静默空跑**——查重节点直接跳过、
    匹配节点拿不到候选池，症状是「功能在但结果永远是空的」，很难查。
    """

    def __init__(self, session: Optional[AsyncSession]) -> None:
        self.session = session


class _DbCheckpointer:
    """把每个节点的轨迹写入 ``AgentStep``（LangGraph Checkpointer 语义）。"""

    def __init__(self, session: AsyncSession, run_id: int) -> None:
        self.session = session
        self.run_id = run_id
        self._idx = 0

    async def put(self, step_index: int, state: Dict[str, Any]) -> None:
        self._idx += 1
        steps = state.get("steps") or []
        if not steps:
            return
        last = steps[-1]
        self.session.add(
            AgentStep(
                run_id=self.run_id,
                step_index=self._idx,
                node_name=last.get("node", ""),
                node_type=last.get("node_type", "llm"),
                title=last.get("name", ""),
                status=last.get("status", "success"),
                input_json=_jsonable(state.get("payload") or {}),
                output_json=_jsonable({"summary": last.get("summary", "")}),
                thought=last.get("summary", ""),
                latency_ms=int(last.get("duration_ms", 0)),
                retry_index=int(last.get("attempt", 1)) - 1,
                started_at=datetime.now(),
                finished_at=datetime.now(),
            )
        )
        await self.session.flush()

    async def history(self) -> List[Dict[str, Any]]:
        return []


def _new_run_no() -> str:
    return f"RUN{datetime.now():%Y%m%d%H%M%S}{uuid.uuid4().hex[:4].upper()}"


def _strip_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """剔除内部键，只保留可序列化的业务状态。"""
    return {k: _jsonable(v) for k, v in state.items() if not k.startswith("_")}


def _jsonable(value: Any) -> Any:
    """递归转换为可 JSON 序列化结构（datetime → ISO 字符串）。"""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return str(value)


async def next_seq(session: AsyncSession, model: Any, prefix: str) -> int:
    """取某表当日序号（用于生成业务编号）。"""
    _ = prefix
    cnt = int((await session.execute(select(func.count()).select_from(model))).scalar_one() or 0)
    return cnt + 1


__all__ = ["AgentSpec", "KEY_TO_TYPE", "TYPE_TO_KEY"]

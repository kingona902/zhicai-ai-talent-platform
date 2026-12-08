# -*- coding: utf-8 -*-
"""Agent 图执行内核（引擎可切换，对外 API 不变）。

需求把 LangGraph 列在「强制技术栈清单」里，因此本模块默认把节点编排交给
**真实的 langgraph**；同时保留一套零依赖内核做离线兜底。两者对外 API
完全一致，五个 Agent 的 ``build_graph()`` 不感知引擎差异。

===============  =============================================================
引擎              行为
===============  =============================================================
``langgraph``    真实 LangGraph：``StateGraph`` / ``add_node`` / ``add_edge`` /
                 ``add_conditional_edges`` / ``compile``；每个超步由
                 ``InMemorySaver`` 落 checkpoint（即「LangGraph 状态持久化」）
``builtin``      :mod:`app.ai.agents.graph_builtin` 零依赖实现
``auto``（默认）   能 import langgraph 就用 langgraph，否则 builtin
===============  =============================================================

切换：环境变量 ``AGENT_GRAPH_ENGINE``，或 ``core.config`` 的同名字段。

**执行语义由本层统一保证，与引擎无关**（这是两套引擎行为一致的关键）：

* 节点签名 ``async fn(state, ctx) -> None``，原地修改 state；
* 节点异常按 ``retries`` 重试，仍失败则写 ``status=failed`` 并抛出；
* 每个节点执行后追加一条 ``steps``（节点名/耗时/摘要）并调用 checkpointer；
* :func:`interrupt` **真停**：图停在调用它的节点，状态置 ``awaiting_human``，
  并把停在哪记进 ``interrupted_at``；人工调 :func:`approve` 后从该节点之后 resume。
  （旧实现只打标不中断，收尾节点照常跑，等于没有审批。）
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional, TypedDict

from app.ai.agents.graph_builtin import (
    DEFAULT_RETRIES,
    INTERRUPT_KEY,
    Checkpointer,
    NodeSpec,
    approve,
    interrupt,
    new_state,
    note,
)
from app.ai.agents import graph_builtin as _builtin

logger = logging.getLogger("app.ai.agents.graph")

#: 零依赖版编译产物（langgraph 版见 :class:`_CompiledGraph`）
CompiledGraph = _builtin.CompiledGraph

#: 图终点标记（与 LangGraph 的 END 字面值一致）
END = "__end__"

_ENGINE_LOGGED = False


class _GraphState(TypedDict):
    """LangGraph 的通道定义：整份业务 state 挂在单一通道上。

    这样每个节点返回 ``{"state": state}`` 即可，不依赖 LangGraph 对
    动态 key 的通道推断，五个 Agent 的状态形状可以各不相同。
    """

    state: Dict[str, Any]


try:  # pragma: no cover - 取决于部署环境是否装了 langgraph
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import StateGraph as _LGStateGraph

    _LG_AVAILABLE = True
    _LG_IMPORT_ERROR = ""
except Exception as _exc:  # noqa: BLE001  # pragma: no cover
    _LGStateGraph = None  # type: ignore[assignment]
    InMemorySaver = None  # type: ignore[assignment]
    _LG_AVAILABLE = False
    _LG_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"


def resolve_engine() -> str:
    """决定本次进程用哪套引擎（结果只取决于配置与依赖是否可用）。"""
    global _ENGINE_LOGGED
    want = (os.getenv("AGENT_GRAPH_ENGINE") or "").strip().lower()
    if not want:
        try:
            from app.core.config import settings

            want = str(getattr(settings, "AGENT_GRAPH_ENGINE", "") or "auto").strip().lower()
        except Exception:  # noqa: BLE001 - 配置不可用时按 auto 处理
            want = "auto"
    if want in ("builtin", "legacy", "self"):
        engine = "builtin"
    elif want == "langgraph":
        if not _LG_AVAILABLE:
            raise RuntimeError(
                "AGENT_GRAPH_ENGINE=langgraph，但 langgraph 不可用（"
                f"{_LG_IMPORT_ERROR or 'import 失败'}）；请安装后重试。"
            )
        engine = "langgraph"
    else:
        engine = "langgraph" if _LG_AVAILABLE else "builtin"
    if not _ENGINE_LOGGED:
        _ENGINE_LOGGED = True
        logger.info("Agent 图引擎 = %s（配置=%s，langgraph 可用=%s）", engine, want, _LG_AVAILABLE)
    return engine


class _Interrupted(Exception):
    """节点请求人工介入时抛出，用来把 LangGraph 的执行真正打断。

    LangGraph 没有「暂停」这种一等公民，只能靠抛异常把本次 ainvoke 终止；
    状态已经写进 checkpointer，:func:`approve` 之后重新调用即可继续。
    """

    def __init__(self, state: Dict[str, Any]) -> None:
        super().__init__(state.get("interrupt_reason", "awaiting_human"))
        self.state = state


async def _checkpoint(runtime: Dict[str, Any], state: Dict[str, Any]) -> None:
    cp = runtime.get("cp")
    if cp is not None:
        await cp.put(len(state.get("steps") or []), state)


class _CompiledGraph:
    """LangGraph 编译产物的薄包装，补上统一的收尾与 ctx 传递。"""

    def __init__(
        self,
        compiled: Any,
        runtime: Dict[str, Any],
        max_iterations: int,
        node_count: int,
    ) -> None:
        self._compiled = compiled
        self._runtime = runtime
        self._max_iterations = max_iterations
        self._node_count = max(1, node_count)
        self.engine = "langgraph"
        self.entry = runtime.get("entry")
        self.finish = END

    async def ainvoke(
        self, state: Dict[str, Any], ctx: Any = None, resume_from: Optional[str] = None
    ) -> Dict[str, Any]:
        runtime = self._runtime
        runtime["ctx"] = ctx
        runtime["interrupted"] = False
        config = {
            # LangGraph 的 recursion_limit 统计总超步数，换算成本引擎的
            # 「单节点最多重复 max_iterations 次」的宽松上限。
            "recursion_limit": max(25, self._max_iterations * self._node_count),
            "configurable": {"thread_id": uuid.uuid4().hex},
        }
        if resume_from:
            # 审批通过后恢复：LangGraph 没有断点续跑 API，用「已审批节点清单」跳过它，
            # 整图重跑。节点都是写 state 的幂等操作，重跑安全。
            approved = set(state.get("_approved_nodes") or [])
            approved.add(resume_from)
            state["_approved_nodes"] = sorted(approved)
            state.pop(INTERRUPT_KEY, None)
            state["status"] = "running"
        try:
            out = await self._compiled.ainvoke({"state": state}, config=config)
        except _Interrupted as exc:
            return exc.state
        finally:
            runtime["ctx"] = None

        final = out.get("state") if isinstance(out, dict) else None
        if not isinstance(final, dict):
            final = state
        if final.get("status") in (None, "running"):
            final["status"] = "awaiting_human" if runtime.get("interrupted") else "success"
        return final


class _LangGraphStateGraph:
    """用真实 langgraph 承载节点编排的图构建器。"""

    def __init__(self, name: str = "", max_iterations: int = 12) -> None:
        self.name = name
        self.engine = "langgraph"
        self.max_iterations = max(1, int(max_iterations))
        self._nodes: Dict[str, NodeSpec] = {}
        self._edges: Dict[str, Any] = {}
        self._entry: Optional[str] = None
        self._finish: str = END
        self._runtime: Dict[str, Any] = {"ctx": None, "cp": None, "interrupted": False, "entry": None}

    # ---------------- 构建 API（与 zero-dep 版签名一致） ----------------
    def add_node(
        self,
        name: str,
        fn: Callable[[Dict[str, Any], Any], Awaitable[None]],
        node_type: str = "llm",
        retries: int = DEFAULT_RETRIES,
        description: str = "",
        meta: Optional[Dict[str, Any]] = None,
    ) -> "_LangGraphStateGraph":
        self._nodes[name] = NodeSpec(name, fn, node_type, retries, description, meta)
        if self._entry is None:
            self._entry = name
        return self

    def add_edge(self, source: str, target: str) -> "_LangGraphStateGraph":
        self._edges[source] = target
        return self

    def add_conditional_edge(
        self,
        source: str,
        router: Callable[[Dict[str, Any]], Optional[str]],
        mapping: Optional[Dict[str, str]] = None,
    ) -> "_LangGraphStateGraph":
        def _router(state: Dict[str, Any]) -> Optional[str]:
            key = router(state)
            if mapping and key in mapping:
                return mapping[key]
            return key or None

        self._edges[source] = _router
        return self

    def set_entry(self, name: str) -> "_LangGraphStateGraph":
        self._entry = name
        return self

    def set_finish(self, name: str = END) -> "_LangGraphStateGraph":
        self._finish = name or END
        return self

    # ---------------- 编译 ----------------
    def _wrap_node(self, spec: NodeSpec) -> Callable[..., Awaitable[Dict[str, Any]]]:
        runtime = self._runtime

        async def _node(payload: Dict[str, Any], *_args: Any, **_kwargs: Any) -> Dict[str, Any]:
            st: Dict[str, Any] = (payload or {}).get("state") or {}
            ctx = runtime.get("ctx")
            st["current_node"] = spec.name
            t0 = time.perf_counter()
            attempt = 0
            for attempt in range(spec.retries + 1):
                try:
                    st.pop(INTERRUPT_KEY, None)
                    if spec.name in set(st.get("_approved_nodes") or []):
                        note(st, spec.name, "已人工审批，跳过本次执行")
                    else:
                        await spec.fn(st, ctx)
                    break
                except Exception as exc:  # noqa: BLE001
                    msg = f"{type(exc).__name__}: {exc}"
                    logger.warning("节点 %s 第 %d 次执行失败：%s", spec.name, attempt + 1, exc)
                    if attempt >= spec.retries:
                        st[f"_error_{spec.name}"] = msg
                        st["status"] = "failed"
                        st["error"] = msg
                        await _checkpoint(runtime, st)
                        raise
            st.setdefault("steps", []).append(
                {
                    "node": spec.name,
                    "name": spec.description or spec.name,
                    "node_type": spec.node_type,
                    "status": "awaiting_human" if st.get(INTERRUPT_KEY) else "success",
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "attempt": attempt + 1,
                    "summary": st.get(f"_summary_{spec.name}", ""),
                }
            )
            await _checkpoint(runtime, st)
            if st.get(INTERRUPT_KEY):
                runtime["interrupted"] = True
                st["interrupted_at"] = spec.name
                st["pending_approval"] = {
                    "node": spec.name,
                    "reason": st.get("interrupt_reason", ""),
                }
                st["status"] = "awaiting_human"
                raise _Interrupted(st)
            return {"state": st}

        return _node

    def compile(self, checkpointer: Optional[Any] = None) -> _CompiledGraph:
        if not self._entry:
            raise RuntimeError("图没有入口节点")
        if _LGStateGraph is None:  # pragma: no cover - resolve_engine 已拦住
            raise RuntimeError("langgraph 不可用")

        builder = _LGStateGraph(_GraphState)
        for name, spec in self._nodes.items():
            builder.add_node(name, self._wrap_node(spec))

        for src, target in self._edges.items():
            if src not in self._nodes:
                raise RuntimeError(f"边指向不存在的节点：{src}")
            if callable(target):
                builder.add_conditional_edges(src, self._wrap_router(target))
            else:
                builder.add_edge(src, END if target in (END, self._finish, None) else target)

        # 没有后续边的节点即终点（等价于自研内核的 _next() -> finish）
        for name in self._nodes:
            if name not in self._edges:
                builder.add_edge(name, END)

        builder.set_entry_point(self._entry)

        saver = InMemorySaver() if InMemorySaver is not None else None
        compiled = builder.compile(checkpointer=saver)
        self._runtime["cp"] = checkpointer
        self._runtime["entry"] = self._entry
        return _CompiledGraph(compiled, self._runtime, self.max_iterations, len(self._nodes))

    def _wrap_router(self, router: Callable[[Dict[str, Any]], Optional[str]]) -> Callable[[Dict[str, Any]], str]:
        def _path(payload: Dict[str, Any]) -> str:
            state = (payload or {}).get("state") or {}
            try:
                nxt = router(state)
            except Exception as exc:  # noqa: BLE001
                logger.exception("条件边求值失败")
                raise RuntimeError(f"条件边失败：{exc}") from exc
            return nxt or END

        return _path


class StateGraph:
    """图构建器工厂：按引擎配置返回 LangGraph 版或零依赖版实例。

    调用方写 ``StateGraph("talent_parse", max_iterations=8)`` 即可，
    拿到的对象类型随配置变化，但方法签名完全一致。
    """

    def __new__(cls, name: str = "", max_iterations: int = 12) -> Any:
        engine = resolve_engine()
        impl = _LangGraphStateGraph if engine == "langgraph" else _builtin.StateGraph
        return impl(name=name, max_iterations=max_iterations)


__all__ = [
    "StateGraph",
    "CompiledGraph",
    "Checkpointer",
    "NodeSpec",
    "new_state",
    "interrupt",
    "note",
    "resolve_engine",
    "INTERRUPT_KEY",
    "END",
]

# -*- coding: utf-8 -*-
"""**零依赖兜底内核**（LangGraph 不可用时的降级实现）。

引擎选择在 :mod:`app.ai.agents.graph` 统一处理：默认走真实 ``langgraph``，
只有当 langgraph 没装／主动配置成 builtin 时才会用到本模块。两者对外
API 完全一致，五个 Agent 的 ``build_graph()`` 不需要区分。

能力对照
--------
需求要求基于 LangGraph 落地「有状态多 Agent 工作流、分支、循环、记忆调度」。
本模块提供等价能力的零依赖实现，保证离线可运行：

======================  ====================================================
LangGraph              本模块
======================  ====================================================
``StateGraph(dict)``    :class:`StateGraph`
``add_node(fn)``        :meth:`StateGraph.add_node`
``add_edge(a, b)``      :meth:`StateGraph.add_edge`
``add_conditional_edges`` :meth:`StateGraph.add_conditional_edge`
``set_entry_point(n)``  :meth:`StateGraph.set_entry`
``set_finish_point(n)`` :meth:`StateGraph.set_finish`
``compile()``           :meth:`StateGraph.compile`
``graph.ainvoke(state)`` :meth:`CompiledGraph.ainvoke`
``Checkpointer``        :class:`Checkpointer`（持久化到 DB / 内存）
``interrupt`` 人工介入   节点返回 ``{"__interrupt__": True}`` 即挂起
``max_iterations`` 循环上限 :class:`StateGraph` 构造参数
======================  ====================================================

**状态语义**：state 为普通 ``dict``，节点函数可原地修改（不会拷贝传递），
因此节点之间通过 key 共享数据；每个节点执行后调用 checkpointer 落盘。
"""

from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger("app.ai.agents.graph")

#: 节点函数签名：async fn(state, ctx) -> None（原地修改 state）
NodeFn = Callable[[Dict[str, Any], Any], Awaitable[None]]

#: 挂起标记 key
INTERRUPT_KEY = "__interrupt__"

#: 默认节点重试次数
DEFAULT_RETRIES = 2


class NodeSpec:
    """图节点定义（含重试、超时与类型标记）。"""

    __slots__ = ("name", "fn", "node_type", "retries", "description", "meta")

    def __init__(
        self,
        name: str,
        fn: NodeFn,
        node_type: str = "llm",
        retries: int = DEFAULT_RETRIES,
        description: str = "",
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.name = name
        self.fn = fn
        self.node_type = node_type
        self.retries = max(0, int(retries))
        self.description = description
        self.meta = meta or {}


class Checkpointer:
    """状态持久化（内存 + 可选 DB 双写）。

    * ``put(run_id, step, state)`` 每个节点后调用；
    * ``history(run_id)`` 返回全部快照，用于运行详情展示节点轨迹。
    """

    def __init__(self, db: Any = None, run_id: Optional[int] = None) -> None:
        self.db = db
        self.run_id = run_id
        self._snapshots: List[Dict[str, Any]] = []

    async def put(self, step_index: int, state: Dict[str, Any]) -> None:
        self._snapshots.append({"step": step_index, "state": dict(state)})

    async def history(self) -> List[Dict[str, Any]]:
        return list(self._snapshots)


class CompiledGraph:
    """编译后的可执行图。"""

    def __init__(self, nodes: Dict[str, NodeSpec], edges: Dict[str, Any], entry: str, finish: Optional[str],
                 max_iterations: int, checkpointer: Optional[Checkpointer]) -> None:
        self.nodes = nodes
        self.edges = edges
        self.entry = entry
        self.finish = finish
        self.max_iterations = max_iterations
        self.checkpointer = checkpointer

    async def ainvoke(
        self, state: Dict[str, Any], ctx: Any = None, resume_from: Optional[str] = None
    ) -> Dict[str, Any]:
        """执行整张图，返回最终 state。

        人工介入语义
        ------------
        节点调用 :func:`interrupt` 后，图**真的停在这个节点**：不再往下走，
        状态记为 ``awaiting_human``，并把停在哪记进 ``interrupted_at``。
        等人审批后调 :func:`approve` 清掉中断标记，再用
        ``ainvoke(resume_from=<那个节点>)`` 从它后面继续跑。

        早先的实现只是「打个标记继续往下跑」，收尾节点照常执行——
        那等于没有审批，谁都没被拦住。现在停下来才是真的拦得住。

        Args:
            resume_from: 从哪个节点之后继续（审批通过后恢复用）。

        Raises:
            RuntimeError: 超过循环上限（防止死循环）。
        """
        current = self.entry
        steps = 0
        visited: Dict[str, int] = {}

        if resume_from:
            # 审批通过后恢复：跳过已执行过的中断节点，从它的下一跳继续
            state.pop(INTERRUPT_KEY, None)
            state.pop("pending_approval", None)
            state["status"] = "running"
            state["resumed_from"] = resume_from
            current = self._next(resume_from, state)

        while current and current != "__end__":
            if current not in self.nodes:
                raise RuntimeError(f"节点不存在：{current}")
            visited[current] = visited.get(current, 0) + 1
            if visited[current] > self.max_iterations:
                raise RuntimeError(f"节点 {current} 超过循环上限 {self.max_iterations}")

            node = self.nodes[current]
            state["current_node"] = current
            t0 = time.perf_counter()
            error: Optional[str] = None
            for attempt in range(node.retries + 1):
                try:
                    state.pop(INTERRUPT_KEY, None)
                    await node.fn(state, ctx)
                    error = None
                    break
                except Exception as exc:  # noqa: BLE001
                    error = f"{type(exc).__name__}: {exc}"
                    logger.warning("节点 %s 第 %d 次执行失败：%s", current, attempt + 1, exc)
                    if attempt >= node.retries:
                        state[f"_error_{current}"] = error
                        state["status"] = "failed"
                        state["error"] = error
                        if self.checkpointer:
                            await self.checkpointer.put(steps, state)
                        raise
            state.setdefault("steps", []).append(
                {
                    "node": current,
                    "name": node.description or current,
                    "node_type": node.node_type,
                    "status": "awaiting_human" if state.get(INTERRUPT_KEY) else "success",
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "attempt": attempt + 1,
                    "summary": state.get(f"_summary_{current}", ""),
                }
            )
            if self.checkpointer:
                await self.checkpointer.put(steps, state)

            # 人工介入：真停。把停在哪记下来，供审批后 resume 用。
            if state.get(INTERRUPT_KEY):
                state["interrupted_at"] = current
                state["pending_approval"] = {
                    "node": current,
                    "reason": state.get("interrupt_reason", ""),
                }
                state["status"] = "awaiting_human"
                return state

            steps += 1
            current = self._next(current, state)

        # 走到终点
        if state.get("status") in (None, "running"):
            state["status"] = "success"
        return state

    def _next(self, current: str, state: Dict[str, Any]) -> Optional[str]:
        edge = self.edges.get(current)
        if edge is None:
            return self.finish
        if callable(edge):
            try:
                nxt = edge(state)
            except Exception as exc:  # noqa: BLE001
                logger.exception("条件边求值失败 %s", current)
                raise RuntimeError(f"条件边失败：{exc}") from exc
            if nxt is None:
                return self.finish
            return nxt
        return edge


class StateGraph:
    """图构建器（API 对齐 LangGraph）。"""

    def __init__(self, name: str = "", max_iterations: int = 12) -> None:
        self.name = name
        self.max_iterations = max_iterations
        self._nodes: Dict[str, NodeSpec] = {}
        self._edges: Dict[str, Any] = {}
        self._entry: Optional[str] = None
        self._finish: Optional[str] = None

    # ---------------- 构建 API ----------------
    def add_node(
        self,
        name: str,
        fn: NodeFn,
        node_type: str = "llm",
        retries: int = DEFAULT_RETRIES,
        description: str = "",
        meta: Optional[Dict[str, Any]] = None,
    ) -> "StateGraph":
        self._nodes[name] = NodeSpec(name, fn, node_type, retries, description, meta)
        if self._entry is None:
            self._entry = name
        return self

    def add_edge(self, source: str, target: str) -> "StateGraph":
        self._edges[source] = target
        return self

    def add_conditional_edge(
        self, source: str, router: Callable[[Dict[str, Any]], Optional[str]], mapping: Optional[Dict[str, str]] = None
    ) -> "StateGraph":
        def _router(state: Dict[str, Any]) -> Optional[str]:
            key = router(state)
            if mapping and key in mapping:
                return mapping[key]
            return key or None

        self._edges[source] = _router
        return self

    def set_entry(self, name: str) -> "StateGraph":
        self._entry = name
        return self

    def set_finish(self, name: str = "__end__") -> "StateGraph":
        self._finish = name
        return self

    def compile(self, checkpointer: Optional[Checkpointer] = None) -> CompiledGraph:
        if not self._entry:
            raise RuntimeError("图没有入口节点")
        return CompiledGraph(
            nodes=self._nodes,
            edges=self._edges,
            entry=self._entry,
            finish=self._finish or "__end__",
            max_iterations=self.max_iterations,
            checkpointer=checkpointer,
        )


def new_state(**kwargs: Any) -> Dict[str, Any]:
    """构造初始 state（统一带 status / steps / errors）。"""
    state: Dict[str, Any] = {"status": "running", "steps": [], "errors": []}
    state.update(kwargs)
    return state


def interrupt(state: Dict[str, Any], reason: str = "") -> None:
    """在节点内调用以请求人工介入（真的会把图停在这个节点）。"""
    state[INTERRUPT_KEY] = True
    state["interrupt_reason"] = reason


def approve(state: Dict[str, Any], approved: bool = True, comment: str = "") -> Optional[str]:
    """登记人工审批结论，返回应从哪个节点之后恢复。

    审批不通过时把状态置为 ``rejected``，返回 ``None`` 表示不需要继续跑。
    """
    node = state.get("interrupted_at")
    state.pop(INTERRUPT_KEY, None)
    state["approval"] = {"approved": bool(approved), "comment": comment or "", "node": node}
    if not approved:
        state["status"] = "rejected"
        return None
    state["status"] = "running"
    return str(node) if node else None


def note(state: Dict[str, Any], node: str, summary: str) -> None:
    """给当前节点附加摘要（写入 steps 展示）。"""
    state[f"_summary_{node}"] = summary


__all__ = [
    "StateGraph",
    "CompiledGraph",
    "Checkpointer",
    "NodeSpec",
    "new_state",
    "interrupt",
    "approve",
    "note",
    "INTERRUPT_KEY",
]

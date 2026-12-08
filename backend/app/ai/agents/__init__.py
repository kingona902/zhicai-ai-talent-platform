# -*- coding: utf-8 -*-
"""AI 智能体集群：五大 Agent 注册表 + 图执行内核 + 统一运行器。

对外契约
--------
* :data:`REGISTRY` —— ``{契约 key: AgentSpec}``，key 取值：
  ``talent_parse`` / ``assessment`` / ``match`` / ``training`` / ``decision``
* 每个 ``AgentSpec`` 提供 ``run(payload, user, session)`` 与
  ``astream(payload, user, session)`` 两种形态；
* 节点轨迹、耗时、重试、人工介入全部落库（``AgentRun`` / ``AgentStep``）。
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.ai.agents.runner import AgentSpec

from .assessment_agent import SPEC as ASSESSMENT_SPEC
from .decision_agent import SPEC as DECISION_SPEC
from .match_agent import SPEC as MATCH_SPEC
from .talent_parse_agent import SPEC as TALENT_PARSE_SPEC
from .training_agent import SPEC as TRAINING_SPEC

#: Agent 注册表（契约 key → 规格）
REGISTRY: Dict[str, AgentSpec] = {
    TALENT_PARSE_SPEC.key: TALENT_PARSE_SPEC,
    ASSESSMENT_SPEC.key: ASSESSMENT_SPEC,
    MATCH_SPEC.key: MATCH_SPEC,
    TRAINING_SPEC.key: TRAINING_SPEC,
    DECISION_SPEC.key: DECISION_SPEC,
}


def specs() -> List[Dict[str, Any]]:
    """Agent 清单（供 API 层透出）。"""
    return [
        {
            "key": s.key,
            "agent_type": s.agent_type,
            "name": s.name,
            "description": s.description,
            "status": "enabled",
            "nodes": s.nodes,
            "default_payload": s.default_payload,
        }
        for s in REGISTRY.values()
    ]


async def run(agent_key: str, payload: Dict[str, Any], user: Any = None, session: Any = None) -> Dict[str, Any]:
    """按 key 执行某个 Agent。"""
    spec = REGISTRY.get(agent_key)
    if spec is None:
        raise KeyError(f"未知 Agent：{agent_key}")
    return await spec.run(payload, user=user, session=session)


__all__ = ["REGISTRY", "specs", "run", "AgentSpec"]

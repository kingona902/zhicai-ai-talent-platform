# -*- coding: utf-8 -*-
"""AI 中台 / Agent / Skills 契约 ``/ai``。

前端类型：``AgentRun`` / ``AgentSpec`` / ``SkillDef`` / ``SkillFlowRun`` / ``AiCallLog`` /
``AiStats`` / ``PromptTemplate`` / ``ModelConfig``。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------
class AgentNodeSpec(BaseModel):
    """Agent 节点声明 ``{key,name}``。"""

    model_config = ConfigDict(from_attributes=True)

    key: str
    name: str = ""
    type: str = Field(default="llm", description="llm/tool/branch/loop/human/retrieval/skill/start/end")
    description: Optional[str] = None


class AgentSpec(BaseModel):
    """Agent 清单项（前端 ``AgentSpec``）。"""

    model_config = ConfigDict(from_attributes=True)

    key: str = Field(description="契约 key：talent_parse/assessment/match/training/decision")
    name: str = ""
    description: str = ""
    status: str = "enabled"
    nodes: List[AgentNodeSpec] = Field(default_factory=list)
    #: 扩展
    agent_type: Optional[str] = Field(default=None, description="ORM AgentType，如 resume_parse")
    category: str = "ai"
    input_hint: Dict[str, Any] = Field(default_factory=dict)
    output_hint: Dict[str, Any] = Field(default_factory=dict)


class AgentRunReq(BaseModel):
    """运行 Agent 入参。"""

    payload: Dict[str, Any] = Field(default_factory=dict, description="Agent 业务入参")
    stream: bool = False
    async_run: bool = False
    title: Optional[str] = None


class AgentRunStep(BaseModel):
    """节点轨迹（前端 ``AgentNode``）。"""

    model_config = ConfigDict(from_attributes=True)

    node_key: str = ""
    name: str = ""
    status: str = "success"
    duration_ms: int = 0
    summary: str = ""
    #: 扩展
    node_type: str = "llm"
    step_index: int = 0
    input: Optional[Dict[str, Any]] = None
    output: Optional[Dict[str, Any]] = None
    thought: Optional[str] = None
    retry_index: int = 0
    error: Optional[str] = None


class AgentRunOut(BaseModel):
    """Agent 运行结果（前端 ``AgentRun``）。"""

    model_config = ConfigDict(from_attributes=True)

    run_id: Union[int, str] = Field(description="运行记录 ID；未落库时为 run_no")
    agent_key: str = Field(default="", description="契约 key")
    agent_name: str = ""
    status: str = Field(default="success", description="pending/running/success/failed/paused/awaiting_human")
    steps: List[AgentRunStep] = Field(default_factory=list)
    output: Dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = 0
    created_at: Optional[datetime] = None
    #: 扩展
    run_no: str = ""
    payload: Dict[str, Any] = Field(default_factory=dict)
    agent_type: str = ""
    need_human: bool = False
    state: Dict[str, Any] = Field(default_factory=dict, description="Checkpoint 状态快照")
    error: Optional[str] = None


class AgentRunListItem(BaseModel):
    """运行记录列表项。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    run_no: str = ""
    agent_type: str = ""
    agent_key: str = ""
    agent_name: str = ""
    title: Optional[str] = None
    status: str = "success"
    progress: int = 0
    step_count: int = 0
    duration_ms: Optional[int] = None
    user_name: Optional[str] = None
    created_at: Optional[datetime] = None
    need_human: bool = False


# ---------------------------------------------------------------------------
# SSE
# ---------------------------------------------------------------------------
class SSEEvent(BaseModel):
    """SSE 事件（契约 ``data: {json}``，``type ∈ start|node|token|citation|chart|end|error``）。"""

    model_config = ConfigDict(from_attributes=True)

    type: str = Field(description="start/node/token/citation/chart/end/error")
    run_id: Optional[Union[int, str]] = None
    agent_key: Optional[str] = None
    #: node 事件
    node: Optional[AgentRunStep] = None
    #: token 事件
    delta: Optional[str] = None
    #: citation 事件
    citation: Optional[Dict[str, Any]] = None
    #: chart 事件
    chart: Optional[Dict[str, Any]] = None
    #: end 事件
    output: Optional[Dict[str, Any]] = None
    duration_ms: Optional[int] = None
    status: Optional[str] = None
    #: error 事件
    message: Optional[str] = None
    data: Optional[Any] = None


# ---------------------------------------------------------------------------
# Skills
# ---------------------------------------------------------------------------
class SkillIO(BaseModel):
    """技能输入/输出项（前端 ``inputs: {name,type,required,label}``）。"""

    model_config = ConfigDict(from_attributes=True)

    name: str
    type: str = "string"
    required: bool = False
    label: Optional[str] = None
    description: Optional[str] = None


class SkillDefOut(BaseModel):
    """技能清单项（前端 ``SkillDef``）。"""

    model_config = ConfigDict(from_attributes=True)

    name: str = Field(description="技能编码，如 resume_parse")
    title: str = ""
    category: str = "ai"
    description: str = ""
    inputs: List[SkillIO] = Field(default_factory=list)
    outputs: List[SkillIO] = Field(default_factory=list)
    enabled: bool = True
    #: 扩展
    trigger_types: List[str] = Field(default_factory=lambda: ["manual", "api"])
    version: str = "1.0.0"
    call_count: int = 0
    avg_latency_ms: Optional[float] = None


class SkillRunReq(BaseModel):
    """单技能执行入参。"""

    params: Dict[str, Any] = Field(default_factory=dict)
    context: Dict[str, Any] = Field(default_factory=dict, description="上游节点上下文")


class SkillRunOut(BaseModel):
    """单技能执行结果。"""

    name: str = ""
    status: str = "success"
    output: Dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = 0
    error: Optional[str] = None


class SkillFlowNodeSpec(BaseModel):
    """编排节点（画布 DSL）。"""

    model_config = ConfigDict(from_attributes=True)

    node_key: str
    node_type: str = Field(default="skill", description="start/skill/branch/loop/human/end/notify")
    name: Optional[str] = None
    skill_code: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    condition: Optional[Dict[str, Any]] = None
    next_nodes: List[str] = Field(default_factory=list)
    sort_order: int = 0
    x: Optional[float] = None
    y: Optional[float] = None


class SkillFlowEdgeSpec(BaseModel):
    """编排连线。"""

    model_config = ConfigDict(from_attributes=True)

    source: str
    target: str
    condition: Optional[Dict[str, Any]] = None
    label: Optional[str] = None


class SkillFlowSchema(BaseModel):
    """流程定义（nodes_json + edges_json）。"""

    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    code: Optional[str] = None
    name: str = Field(min_length=1, max_length=128)
    description: Optional[str] = None
    trigger_type: str = Field(default="manual", description="manual/cron/event/api/webhook")
    cron_expr: Optional[str] = None
    event_key: Optional[str] = None
    nodes: List[SkillFlowNodeSpec] = Field(default_factory=list)
    edges: List[SkillFlowEdgeSpec] = Field(default_factory=list)
    variables: Dict[str, Any] = Field(default_factory=dict)
    status: str = "draft"
    version: int = 1
    run_count: int = 0


class SkillFlowRunStep(BaseModel):
    """编排运行节点轨迹（前端 ``steps: {name,status,duration_ms,output}``）。"""

    model_config = ConfigDict(from_attributes=True)

    name: str = ""
    status: str = "success"
    duration_ms: int = 0
    output: Optional[Any] = None
    node_key: str = ""
    error: Optional[str] = None


class SkillFlowRunOut(BaseModel):
    """编排运行记录（前端 ``SkillFlowRun``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: Union[int, str] = 0
    flow_id: Optional[int] = None
    flow_name: str = ""
    status: str = "success"
    trigger: str = Field(default="manual", description="触发方式，对应 trigger_type")
    steps: List[SkillFlowRunStep] = Field(default_factory=list)
    started_at: Optional[datetime] = None
    #: 扩展
    run_no: str = ""
    output: Dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = 0
    error: Optional[str] = None


class SkillFlowRunReq(BaseModel):
    """运行编排流程入参。"""

    params: Dict[str, Any] = Field(default_factory=dict)
    trigger_type: str = "manual"


# ---------------------------------------------------------------------------
# Prompt / Model
# ---------------------------------------------------------------------------
class PromptOut(BaseModel):
    """Prompt 模板（前端 ``PromptTemplate``）。

    前端 ``key`` 对应 ORM ``code``；``version`` 为字符串版本（如 ``v1``）。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str = Field(default="", description="模板编码，对应 code")
    name: str = ""
    scene: str = "general"
    version: Union[str, int] = "v1"
    content: str = ""
    status: str = "enabled"
    updated_at: Optional[datetime] = None
    #: 扩展
    code: str = ""
    agent_type: Optional[str] = None
    variables: List[str] = Field(default_factory=list)
    model_name: Optional[str] = None
    temperature: float = 0.3
    max_tokens: int = 2048
    is_active: bool = True
    is_system: bool = False
    usage_count: int = 0
    avg_latency_ms: Optional[float] = None
    avg_rating: Optional[float] = None
    ab_group: Optional[str] = None
    description: Optional[str] = None


class PromptCreate(BaseModel):
    """新增 / 更新 Prompt（含版本）。"""

    key: Optional[str] = Field(default=None, description="模板编码；为空则按 name 生成")
    name: str = Field(min_length=1, max_length=128)
    scene: str = "general"
    content: str = Field(min_length=1)
    version: Optional[str] = "v1"
    agent_type: Optional[str] = None
    variables: List[str] = Field(default_factory=list)
    model_name: Optional[str] = None
    temperature: float = 0.3
    max_tokens: int = 2048
    description: Optional[str] = None
    is_active: bool = True


class PromptCompareReq(BaseModel):
    """Prompt 版本效果对比入参。"""

    key: str
    versions: List[str] = Field(default_factory=list, description="留空则对比全部版本")
    inputs: Dict[str, Any] = Field(default_factory=dict)
    model: Optional[str] = None


class PromptCompareItem(BaseModel):
    """单版本对比结果。"""

    version: str = ""
    content: str = ""
    output: str = ""
    latency_ms: int = 0
    tokens: int = 0
    rating: Optional[float] = None
    score: float = Field(default=0.0, description="规则化质量分 0-5")


class PromptCompareResult(BaseModel):
    """对比结果。"""

    key: str = ""
    items: List[PromptCompareItem] = Field(default_factory=list)
    best_version: str = ""
    summary: str = ""


class ModelConfigOut(BaseModel):
    """模型接入配置（前端 ``ModelConfig``）。

    前端 ``model`` 对应 ORM ``model_name``；``tier`` 对应 ``capability``；
    ``endpoint`` 对应 ``base_url``。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str = ""
    provider: str = "openai"
    model: str = Field(default="", description="模型名，对应 model_name")
    tier: str = Field(default="standard", description="fast/standard/reasoning，对应 capability")
    status: str = "enabled"
    is_default: bool = False
    endpoint: Optional[str] = Field(default=None, description="BaseURL")
    #: 扩展
    code: str = ""
    model_name: str = ""
    model_type: str = "chat"
    capability: Optional[str] = None
    temperature: float = 0.3
    max_tokens: int = 2048
    timeout_seconds: int = 60
    max_retries: int = 2
    fallback_code: Optional[str] = None
    call_count: int = 0
    fail_count: int = 0
    avg_latency_ms: Optional[float] = None
    is_available: bool = True
    api_key_masked: Optional[str] = None


class ModelConfigCreate(BaseModel):
    """新增 / 更新模型配置。"""

    code: Optional[str] = None
    name: str = Field(min_length=1, max_length=128)
    provider: str = "openai"
    model_name: str = Field(min_length=1, max_length=64)
    base_url: Optional[str] = None
    api_key: Optional[str] = Field(default=None, description="明文写入后仅脱敏存库")
    api_key_env: Optional[str] = None
    model_type: str = "chat"
    capability: str = "standard"
    temperature: float = 0.3
    max_tokens: int = 2048
    timeout_seconds: int = 60
    max_retries: int = 2
    fallback_code: Optional[str] = None
    priority: int = 100
    weight: int = 100
    is_default: bool = False
    status: str = "enabled"


class AiCallLogOut(BaseModel):
    """AI 调用日志（前端 ``AiCallLog``）。

    前端 ``model`` 对应 ``model_name``；``tokens`` 对应 ``total_tokens``。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    scene: Optional[str] = None
    model: str = Field(default="", description="模型名")
    status: str = "success"
    latency_ms: int = 0
    tokens: int = Field(default=0, description="总 token")
    created_at: Optional[datetime] = None
    detail: Optional[str] = None
    #: 扩展
    call_type: str = "chat"
    provider: Optional[str] = None
    model_name: Optional[str] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost: Optional[float] = None
    trace_id: Optional[str] = None
    error_message: Optional[str] = None
    is_fallback: bool = False


class AiStatsItem(BaseModel):
    """分组统计项。"""

    model_config = ConfigDict(from_attributes=True)

    scene: str = ""
    count: int = 0
    avg_latency: float = 0.0


class AiStatsDay(BaseModel):
    """按天统计项。"""

    model_config = ConfigDict(from_attributes=True)

    date: str = ""
    count: int = 0


class AiStats(BaseModel):
    """中台统计（前端 ``AiStats``）。"""

    model_config = ConfigDict(from_attributes=True)

    total_calls: int = 0
    success_rate: float = 0.0
    avg_latency_ms: float = 0.0
    tokens: int = 0
    by_scene: List[AiStatsItem] = Field(default_factory=list)
    by_day: List[AiStatsDay] = Field(default_factory=list)
    #: 扩展
    by_model: List[Dict[str, Any]] = Field(default_factory=list)
    failed_calls: int = 0
    range_days: int = 7


# ---------------------------------------------------------------------------
# 通用 AI 请求
# ---------------------------------------------------------------------------
class ChatReq(BaseModel):
    """通用对话入参（Dify chat app / 调试台）。"""

    messages: List[Dict[str, str]] = Field(default_factory=list, description="[{role,content}]")
    model: Optional[str] = None
    temperature: float = 0.3
    json_mode: bool = False


class ChatResp(BaseModel):
    """通用对话应答。"""

    content: str = ""
    model: str = ""
    tokens: int = 0
    latency_ms: int = 0
    mode: str = "local"


__all__ = [
    "AgentNodeSpec",
    "AgentSpec",
    "AgentRunReq",
    "AgentRunStep",
    "AgentRunOut",
    "AgentRunListItem",
    "SSEEvent",
    "SkillIO",
    "SkillDefOut",
    "SkillRunReq",
    "SkillRunOut",
    "SkillFlowNodeSpec",
    "SkillFlowEdgeSpec",
    "SkillFlowSchema",
    "SkillFlowRunStep",
    "SkillFlowRunOut",
    "SkillFlowRunReq",
    "PromptOut",
    "PromptCreate",
    "PromptCompareReq",
    "PromptCompareItem",
    "PromptCompareResult",
    "ModelConfigOut",
    "ModelConfigCreate",
    "AiCallLogOut",
    "AiStatsItem",
    "AiStatsDay",
    "AiStats",
    "ChatReq",
    "ChatResp",
]

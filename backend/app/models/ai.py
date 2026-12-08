# -*- coding: utf-8 -*-
"""AI 中台模型（Agent 运行 / 技能库 / 工作流 / Prompt / 模型配置 / Dify 管控）。

表清单
------
* ``agent_runs``       Agent 运行记录（LangGraph 有状态工作流的一次执行）
* ``agent_steps``      Agent 节点轨迹（每个节点/分支/循环的输入输出与耗时）
* ``skill_defs``       Skills 技能组件定义（可插拔能力）
* ``skill_flows``      技能编排流程（可视化画布 DSL）
* ``skill_flow_runs``  流程运行记录
* ``prompt_templates`` Prompt 模板（版本管理 / 效果对比）
* ``model_configs``    大模型接入配置（多模型 / 负载均衡 / 降级顺序）
* ``ai_call_logs``     AI 调用日志（全链路）
* ``dify_apps``        Dify 应用（低代码发布）
* ``dify_kb_bindings`` Dify 知识库绑定
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.mixins import (
    AgentType,
    AuditMixin,
    CommonStatus,
    TaskStatus,
    TimestampMixin,
    TriggerType,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.models.user import User


class AgentRun(Base, AuditMixin):
    """Agent 运行记录（一次完整的多节点工作流执行）。

    ``state_json`` 保存 LangGraph 的持久化状态快照，支持断点恢复与人工介入。
    """

    __tablename__ = "agent_runs"
    __table_args__ = (
        UniqueConstraint("run_no", name="uq_agent_runs_run_no"),
        Index("ix_agent_runs_agent_type", "agent_type"),
        Index("ix_agent_runs_status", "status"),
        Index("ix_agent_runs_user_id", "user_id"),        {"comment": "Agent 运行记录表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="运行 ID")
    run_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="运行编号（唯一，如 RUN20260101001）")
    agent_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=AgentType.RESUME_PARSE, server_default=AgentType.RESUME_PARSE,
        comment="Agent 类型：resume_parse/assessment/matching/training/decision",
    )
    agent_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="Agent 名称（中文）")
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="运行标题/任务描述")
    scene: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="业务场景标识")
    trigger_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TriggerType.MANUAL, server_default=TriggerType.MANUAL,
        comment="触发方式：manual/cron/event/api/webhook",
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskStatus.PENDING, server_default=TaskStatus.PENDING,
        comment="状态：pending/queued/running/success/failed/canceled/timeout/paused",
    )
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="进度百分比 0-100")
    current_node: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="当前执行节点名")
    input_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="输入参数 JSON")
    output_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="输出结果 JSON")
    state_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="LangGraph 状态快照 JSON（支持断点恢复）")
    memory_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="Agent 记忆片段 JSON")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="错误信息")
    error_node: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="出错节点")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="重试次数")
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default="2", comment="最大重试次数")
    need_human: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否需要人工介入"
    )
    human_approved: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, comment="人工审批结果")
    approved_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="审批人用户 ID")
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="审批时间")
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="节点执行数")
    llm_call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="LLM 调用次数")
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="总 token 消耗")
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="总耗时（毫秒）")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开始时间")
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="结束时间")
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, comment="触发用户 ID"
    )
    user_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="触发用户姓名（冗余）")
    model_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="使用的模型名")
    trace_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True, comment="链路追踪 ID")
    biz_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="关联业务类型：employee/assess/match/train/report")
    biz_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联业务主键")
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    steps: Mapped[List["AgentStep"]] = relationship(
        "AgentStep", back_populates="run", cascade="all, delete-orphan", lazy="noload",
        order_by="AgentStep.step_index",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AgentRun {self.id} {self.run_no} {self.agent_type}>"


class AgentStep(Base, TimestampMixin):
    """Agent 节点轨迹（每个 LangGraph 节点/分支/循环的一次执行）。"""

    __tablename__ = "agent_steps"
    __table_args__ = (
        Index("ix_agent_steps_run_id", "run_id"),
        Index("ix_agent_steps_node_name", "node_name"),
        Index("ix_agent_steps_status", "status"),
        {"comment": "Agent 节点轨迹表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="步骤 ID")
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False, comment="运行 ID"
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="步骤序号（从 1 开始）")
    node_name: Mapped[str] = mapped_column(String(64), nullable=False, comment="节点名称，如 parse/score/branch_human")
    node_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="llm", server_default="llm",
        comment="节点类型：llm/tool/branch/loop/human/retrieval/skill/start/end",
    )
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="步骤标题（展示用）")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskStatus.RUNNING, server_default=TaskStatus.RUNNING,
        comment="状态：running/success/failed/canceled/timeout/paused",
    )
    input_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="节点输入 JSON")
    output_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="节点输出 JSON")
    thought: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="推理过程 / Chain of Thought")
    tool_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="调用的工具/Skill 名")
    skill_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="Skill 编码")
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="输入 token")
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="输出 token")
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="总 token")
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="耗时（毫秒）")
    retry_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="重试序号")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="错误信息")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开始时间")
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="结束时间")

    run: Mapped["AgentRun"] = relationship("AgentRun", back_populates="steps", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AgentStep run={self.run_id} #{self.step_index} {self.node_name}>"


class SkillDef(Base, AuditMixin):
    """Skills 技能组件定义（可插拔 AI / 业务能力）。"""

    __tablename__ = "skill_defs"
    __table_args__ = (
        UniqueConstraint("code", name="uq_skill_defs_code"),
        Index("ix_skill_defs_category", "category"),
        Index("ix_skill_defs_status", "status"),
        {"comment": "Skills 技能组件库表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="技能 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="技能编码（唯一），如 resume_parse")
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="技能名称（中文）")
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ai", server_default="ai",
        comment="分类：ai(智能能力)/business(业务能力)/data(数据能力)/notify(通知)/system(系统)",
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="技能说明")
    input_schema: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="输入参数 Schema JSON")
    output_schema: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="输出 Schema JSON")
    params_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="可视化配置参数 JSON 数组")
    impl_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="builtin", server_default="builtin",
        comment="实现方式：builtin(内置)/http(HTTP 调用)/llm(Prompt)/dify(Dify 应用)",
    )
    impl_ref: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="实现引用（函数路径/URL/Dify App ID）")
    trigger_types: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="支持的触发方式 JSON 数组")
    prompt_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="关联 Prompt 模板编码")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60", comment="超时秒数")
    retry_policy: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="重试策略 JSON")
    version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0.0", server_default="1.0.0", comment="版本号")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否内置技能")
    is_reusable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否可复用")
    call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="累计调用次数")
    success_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="成功次数")
    avg_latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均耗时（毫秒）")
    doc_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="技能文档地址")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    flow_nodes: Mapped[List["SkillFlowNode"]] = relationship("SkillFlowNode", back_populates="skill", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SkillDef {self.code}>"


class SkillFlow(Base, AuditMixin):
    """技能编排流程（可视化画布 DSL，可拖拽组合多个 Skill）。"""

    __tablename__ = "skill_flows"
    __table_args__ = (
        UniqueConstraint("code", name="uq_skill_flows_code"),
        Index("ix_skill_flows_trigger_type", "trigger_type"),
        Index("ix_skill_flows_status", "status"),
        {"comment": "技能编排流程表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="流程 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="流程编码（唯一）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="流程名称")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="流程说明")
    trigger_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TriggerType.MANUAL, server_default=TriggerType.MANUAL,
        comment="触发方式：manual/cron/event/api/webhook",
    )
    cron_expr: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="Cron 表达式（定时触发）")
    event_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="事件标识（事件触发）")
    nodes_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="画布节点 JSON（x/y/type/skill_code/params）")
    edges_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="画布连线 JSON（source/target/condition）")
    variables_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="全局变量 JSON")
    canvas_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="完整画布 DSL（含主题/缩放等）")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="版本号")
    node_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="节点数")
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="运行次数")
    dify_workflow_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Dify 工作流 ID")
    owner_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="创建人用户 ID")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.DRAFT, server_default=CommonStatus.DRAFT,
        comment="状态：enabled/disabled/draft",
    )

    nodes: Mapped[List["SkillFlowNode"]] = relationship(
        "SkillFlowNode", back_populates="flow", cascade="all, delete-orphan", lazy="noload"
    )
    runs: Mapped[List["SkillFlowRun"]] = relationship(
        "SkillFlowRun", back_populates="flow", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SkillFlow {self.code}>"


class SkillFlowNode(Base, TimestampMixin):
    """技能流程节点（画布节点与被编排的 Skill 的关联）。"""

    __tablename__ = "skill_flow_nodes"
    __table_args__ = (
        UniqueConstraint("flow_id", "node_key", name="uq_skill_flow_nodes_flow_node_key"),
        Index("ix_skill_flow_nodes_flow_id", "flow_id"),
        Index("ix_skill_flow_nodes_skill_id", "skill_id"),
        {"comment": "技能流程节点表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="节点 ID")
    flow_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("skill_flows.id", ondelete="CASCADE"), nullable=False, comment="流程 ID"
    )
    node_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="节点标识（画布内唯一）")
    node_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="skill", server_default="skill",
        comment="节点类型：start/skill/branch/loop/human/end/notify",
    )
    name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="节点名称")
    skill_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("skill_defs.id", ondelete="SET NULL"), nullable=True, comment="关联技能 ID"
    )
    skill_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="关联技能编码（冗余）")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="执行顺序")
    position_x: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="画布 X 坐标")
    position_y: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="画布 Y 坐标")
    params_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="节点参数 JSON")
    condition_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="分支条件 JSON")
    next_nodes: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="后继节点 key JSON 数组")
    retry_policy: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="节点级重试策略")

    flow: Mapped["SkillFlow"] = relationship("SkillFlow", back_populates="nodes", lazy="noload")
    skill: Mapped[Optional["SkillDef"]] = relationship("SkillDef", back_populates="flow_nodes", lazy="joined")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SkillFlowNode {self.node_key}>"


class SkillFlowRun(Base, AuditMixin):
    """技能流程运行记录。"""

    __tablename__ = "skill_flow_runs"
    __table_args__ = (
        UniqueConstraint("run_no", name="uq_skill_flow_runs_run_no"),
        Index("ix_skill_flow_runs_flow_id", "flow_id"),
        Index("ix_skill_flow_runs_status", "status"),
        {"comment": "技能流程运行记录表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="运行 ID")
    run_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="运行编号（唯一）")
    flow_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("skill_flows.id", ondelete="CASCADE"), nullable=False, comment="流程 ID"
    )
    flow_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="流程名称（冗余）")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskStatus.PENDING, server_default=TaskStatus.PENDING,
        comment="状态：pending/running/success/failed/canceled",
    )
    trigger_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TriggerType.MANUAL, server_default=TriggerType.MANUAL, comment="触发方式"
    )
    input_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="输入 JSON")
    output_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="输出 JSON")
    node_results: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="各节点执行结果 JSON 数组")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="错误信息")
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="执行节点数")
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="耗时（毫秒）")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开始时间")
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="结束时间")
    operator_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="操作人用户 ID")

    flow: Mapped["SkillFlow"] = relationship("SkillFlow", back_populates="runs", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SkillFlowRun {self.run_no}>"


class PromptTemplate(Base, AuditMixin):
    """Prompt 模板（版本管理 / 效果对比 / 场景专属）。"""

    __tablename__ = "prompt_templates"
    __table_args__ = (
        UniqueConstraint("code", "version", name="uq_prompt_templates_code_version"),
        Index("ix_prompt_templates_scene", "scene"),
        Index("ix_prompt_templates_status", "status"),
        {"comment": "Prompt 模板表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="模板 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="模板编码（如 resume_parse_v1）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="模板名称")
    scene: Mapped[str] = mapped_column(
        String(32), nullable=False, default="general", server_default="general",
        comment="应用场景：resume_parse/assessment/matching/training/decision/rag_qa/nl2sql/general",
    )
    agent_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="关联 Agent 类型")
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="Prompt 正文（支持 {变量} 占位）")
    variables: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="变量列表 JSON 数组")
    model_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="推荐模型")
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.3, server_default="0.3", comment="温度")
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=2048, server_default="2048", comment="最大 token")
    version: Mapped[str] = mapped_column(String(16), nullable=False, default="v1", server_default="v1", comment="版本号")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否启用版本")
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否系统内置")
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="使用次数")
    avg_latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均响应耗时（毫秒）")
    avg_rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均效果评分 1-5")
    ab_group: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="AB 实验分组：A/B")
    dify_prompt_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Dify Prompt ID")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="模板说明")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PromptTemplate {self.code}@{self.version}>"


class ModelConfig(Base, AuditMixin):
    """大模型接入配置（多模型负载均衡 / 故障切换 / 分级调用）。"""

    __tablename__ = "model_configs"
    __table_args__ = (
        UniqueConstraint("code", name="uq_model_configs_code"),
        Index("ix_model_configs_provider", "provider"),
        Index("ix_model_configs_status", "status"),
        {"comment": "大模型接入配置表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="配置 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="配置编码（唯一），如 deepseek_chat")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="配置名称")
    provider: Mapped[str] = mapped_column(
        String(32), nullable=False, default="openai", server_default="openai",
        comment="提供方：openai/deepseek/ollama/qwen/zhipu/local",
    )
    model_name: Mapped[str] = mapped_column(String(64), nullable=False, comment="模型名，如 deepseek-chat")
    base_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="API BaseURL")
    api_key_masked: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="API Key（脱敏展示，真实值存 env）")
    api_key_env: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="API Key 所在环境变量名")
    model_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="chat", server_default="chat",
        comment="模型类型：chat/embedding/rerank/vision",
    )
    capability: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True, comment="能力分级：strong(复杂推理)/standard(通用)/fast(轻量)",
    )
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.3, server_default="0.3", comment="默认温度")
    max_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=2048, server_default="2048", comment="最大输出 token")
    context_window: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="上下文窗口大小")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60", comment="超时秒数")
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default="2", comment="重试次数")
    fallback_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="故障降级到的配置编码")
    weight: Mapped[int] = mapped_column(Integer, nullable=False, default=100, server_default="100", comment="负载均衡权重")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100, server_default="100", comment="优先级（越小越优先）")
    input_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="输入单价（元/千 token）")
    output_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="输出单价（元/千 token）")
    call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="累计调用次数")
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="失败次数")
    avg_latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均耗时（毫秒）")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否默认模型")
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="当前是否可用")
    extra_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="扩展参数 JSON")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ModelConfig {self.code} {self.model_name}>"


class AiCallLog(Base, TimestampMixin):
    """AI 调用日志（全链路：LLM / Embedding / RAG / Agent / Dify）。"""

    __tablename__ = "ai_call_logs"
    __table_args__ = (
        Index("ix_ai_call_logs_call_type", "call_type"),
        Index("ix_ai_call_logs_status", "status"),
        Index("ix_ai_call_logs_user_id", "user_id"),        Index("ix_ai_call_logs_trace_id", "trace_id"),
        {"comment": "AI 调用日志表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="日志 ID")
    call_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="chat", server_default="chat",
        comment="调用类型：chat/embedding/rerank/rag/agent/dify/nl2sql",
    )
    scene: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="业务场景")
    provider: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="提供方")
    model_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="模型名")
    prompt_template_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="Prompt 模板 ID")
    agent_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="Agent 运行 ID")
    session_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="会话 ID")
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="调用用户 ID")
    request_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="请求参数 JSON（脱敏）")
    response_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="响应文本（截断）")
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="输入 token")
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="输出 token")
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="总 token")
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="耗时（毫秒）")
    cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="预估成本（元）")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="success", server_default="success", comment="状态：success/failed/timeout",
    )
    error_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="错误码")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="错误信息")
    retry_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="重试序号")
    is_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否降级调用")
    trace_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="链路追踪 ID")
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="客户端 IP")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AiCallLog {self.id} {self.call_type} {self.model_name}>"


class DifyApp(Base, AuditMixin):
    """Dify 应用（低代码发布：Agent 流程 / RAG 问答 / 数据分析）。"""

    __tablename__ = "dify_apps"
    __table_args__ = (
        UniqueConstraint("code", name="uq_dify_apps_code"),
        Index("ix_dify_apps_app_type", "app_type"),
        Index("ix_dify_apps_status", "status"),
        {"comment": "Dify 应用表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="应用 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="应用编码（唯一）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="应用名称")
    app_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="chatbot", server_default="chatbot",
        comment="应用类型：chatbot/agent/workflow/completion/text2sql",
    )
    mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="chat", server_default="chat", comment="交互模式：chat/completion/workflow"
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="应用说明")
    dify_app_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Dify 平台应用 ID")
    api_key_masked: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="应用 API Key（脱敏）")
    api_endpoint: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="调用地址")
    model_config_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="默认模型配置 ID")
    prompt_template_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="默认 Prompt 模板 ID")
    kb_ids: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="关联知识库 ID JSON 数组")
    agent_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="对应平台 Agent 类型")
    icon: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="图标标识")
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否已发布")
    publish_version: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="发布版本")
    call_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="调用次数")
    success_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="成功率（0-1）")
    avg_latency_ms: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均耗时（毫秒）")
    last_call_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="最近调用时间")
    config_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="应用配置 JSON")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    kb_bindings: Mapped[List["DifyKbBinding"]] = relationship(
        "DifyKbBinding", back_populates="app", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DifyApp {self.code} {self.name}>"


class DifyKbBinding(Base, TimestampMixin):
    """Dify 知识库绑定（Dify 知识库 ID ↔ 平台知识库 / Milvus 集合）。"""

    __tablename__ = "dify_kb_bindings"
    __table_args__ = (
        UniqueConstraint("dify_kb_id", "kb_id", name="uq_dify_kb_bindings_kb_pair"),
        Index("ix_dify_kb_bindings_app_id", "app_id"),
        Index("ix_dify_kb_bindings_kb_id", "kb_id"),
        {"comment": "Dify 知识库绑定表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="绑定 ID")
    app_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("dify_apps.id", ondelete="CASCADE"), nullable=True, comment="Dify 应用 ID"
    )
    kb_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, comment="平台知识库 ID"
    )
    kb_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="知识库名称（冗余）")
    dify_kb_id: Mapped[str] = mapped_column(String(128), nullable=False, comment="Dify 知识库 ID")
    dify_dataset_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Dify 数据集名称")
    milvus_collection: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="Milvus 集合名")
    embedding_model: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="Dify 侧 Embedding 模型")
    sync_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="synced", server_default="synced",
        comment="同步状态：pending/syncing/synced/failed",
    )
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="最近同步时间")
    doc_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="同步文档数")
    config_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="检索配置 JSON")

    app: Mapped[Optional["DifyApp"]] = relationship("DifyApp", back_populates="kb_bindings", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DifyKbBinding dify={self.dify_kb_id} kb={self.kb_id}>"


__all__ = [
    "AgentRun",
    "AgentStep",
    "SkillDef",
    "SkillFlow",
    "SkillFlowNode",
    "SkillFlowRun",
    "PromptTemplate",
    "ModelConfig",
    "AiCallLog",
    "DifyApp",
    "DifyKbBinding",
]

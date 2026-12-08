# -*- coding: utf-8 -*-
"""API 层请求体扩展模型。

**设计原则**：契约模型（``app/schemas/**``，由 AI 中台队友维护）是唯一事实来源。
本文件**只做增量扩展**，不重复定义已有契约模型：

1. 复用 ``app.schemas`` 中的模型作为基类；
2. 仅补充 API 层需要的兼容别名/便捷字段（如 ``talent_id`` ↔ ``employee_id``）；
3. 统一 ``extra="allow"``，前端多传展示字段时不会 422。

因此本文件**不会**与 ``app/schemas`` 冲突，也不覆盖对方定义。
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

# ---------------- 复用契约模型 ----------------
from app.schemas.assessment import AnswerItem as AnswerItem  # noqa: F401  (复用)
from app.schemas.assessment import AssignTaskReq as AssignTaskReq  # noqa: F401
from app.schemas.assessment import GeneratePaperReq as GeneratePaperReq  # noqa: F401
from app.schemas.assessment import SubmitReq as SubmitReq  # noqa: F401
from app.schemas.auth import LoginReq as LoginReq  # noqa: F401
from app.schemas.auth import ChangePasswordReq as ChangePasswordReq  # noqa: F401
from app.schemas.auth import SendSmsCodeReq as SendSmsCodeReq  # noqa: F401
from app.schemas.auth import RegisterReq as RegisterReq  # noqa: F401
from app.schemas.auth import ResetPasswordReq as ResetPasswordReq  # noqa: F401
from app.schemas.auth import ForgotPasswordReq as ForgotPasswordReq  # noqa: F401
from app.schemas.auth import AdminCreateUserReq as AdminCreateUserReq  # noqa: F401
from app.schemas.employee import MergeReq as MergeReq  # noqa: F401
from app.schemas.employee import ResumeParseReq as ResumeParseReq  # noqa: F401
from app.schemas.employee import SemanticSearchReq as SemanticSearchReq  # noqa: F401
from app.schemas.employee import TalentCreate as _TalentCreate  # noqa: F401
from app.schemas.employee import TalentUpdate as _TalentUpdate  # noqa: F401
from app.schemas.knowledge import KnowledgeBaseCreate as KnowledgeBaseCreate  # noqa: F401
from app.schemas.knowledge import KnowledgeQueryReq as KnowledgeQueryReq  # noqa: F401
from app.schemas.match import JobRequirementCreate as JobCreateReq  # noqa: F401
from app.schemas.match import MatchRunReq as _MatchRunReq  # noqa: F401
from app.schemas.training import GeneratePlanReq as GeneratePlanReq  # noqa: F401
from app.schemas.training import ReportProgressReq as ReportProgressReq  # noqa: F401
from app.schemas.analytics import NLQueryReq as AnalyticsQueryReq  # noqa: F401
from app.schemas.analytics import ReportReq as _AnalyticsReportReq  # noqa: F401
from app.schemas.ai import AgentRunReq as _AgentRunReq  # noqa: F401
from app.schemas.ai import ModelConfigCreate as ModelSaveReq  # noqa: F401
from app.schemas.ai import PromptCreate as PromptSaveReq  # noqa: F401
from app.schemas.ai import SkillFlowSchema as FlowSaveReq  # noqa: F401
from app.schemas.dify import DifyAppCreate as AppPublishReq  # noqa: F401


class _Loose(BaseModel):
    """允许额外字段的基类。"""

    model_config = ConfigDict(extra="allow", populate_by_name=True)


# ---------------------------------------------------------------------------
# 人才档案（在契约模型上补齐展示型字段）
# ---------------------------------------------------------------------------
class TalentCreateReq(_TalentCreate):
    """新建人才档案（契约模型 + 部门/岗位名称等冗余字段）。"""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    dept_name: Optional[str] = None
    position_name: Optional[str] = None
    job_family: Optional[str] = None
    employment_type: str = "full_time"
    certificates: List[str] = Field(default_factory=list)
    self_intro: Optional[str] = None
    is_key_talent: bool = False
    is_high_potential: bool = False
    remark: Optional[str] = None


class TalentUpdateReq(_TalentUpdate):
    """更新人才档案（契约模型 + 冗余展示字段）。"""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    dept_name: Optional[str] = None
    position_name: Optional[str] = None
    job_family: Optional[str] = None
    employment_type: Optional[str] = None
    certificates: Optional[List[str]] = None
    self_intro: Optional[str] = None
    is_high_potential: Optional[bool] = None
    remark: Optional[str] = None


class TalentParseReq(ResumeParseReq):
    """简历解析入参（``save`` 为 ``auto_create`` 的便捷别名）。"""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    text: str = Field(default="", description="简历纯文本")
    save: bool = Field(default=False, description="是否解析后直接入库（别名 auto_create）")

    @property
    def should_save(self) -> bool:
        return bool(self.save or getattr(self, "auto_create", False))


# ---------------------------------------------------------------------------
# 匹配（补齐 requirement_id 别名）
# ---------------------------------------------------------------------------
class MatchRunReq(_MatchRunReq):
    """发起匹配（``job_id`` 为契约字段，``requirement_id`` 作兼容别名）。

    ``job_id`` 在契约模型中必填，这里放宽为可选以兼容只传 ``requirement_id`` 的调用方。
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    job_id: Optional[int] = Field(default=None, description="岗位需求 ID")
    requirement_id: Optional[int] = Field(default=None, description="job_id 别名")
    hard_filters: Dict[str, Any] = Field(default_factory=dict, description="硬性过滤条件")
    scope: Dict[str, Any] = Field(default_factory=dict)

    @property
    def target_job_id(self) -> int:
        return int(self.job_id or self.requirement_id or 0)


# ---------------------------------------------------------------------------
# 分析报告（format 支持 string 兜底）
# ---------------------------------------------------------------------------
class AnalyticsReportReq(_AnalyticsReportReq):
    """生成报告入参。"""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    format: str = Field(default="docx", description="docx/pdf")


# ---------------------------------------------------------------------------
# AI 中台：Agent 运行
# ---------------------------------------------------------------------------
class AgentRunReq(_AgentRunReq):
    """运行 Agent（兼容 ``async_mode`` 命名）。"""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    async_mode: bool = Field(default=False, description="是否后台异步执行")


class SkillRunReq(_Loose):
    """单技能执行入参（``args`` 或平铺字段均可）。"""

    args: Dict[str, Any] = Field(default_factory=dict)

    def flat_args(self) -> Dict[str, Any]:
        """合并 ``args`` 与平铺字段（平铺字段优先级更低）。"""
        merged: Dict[str, Any] = dict(self.args or {})
        for key, value in (self.model_extra or {}).items():
            merged.setdefault(key, value)
        return merged


__all__ = [
    "LoginReq",
    "ChangePasswordReq",
    "SendSmsCodeReq",
    "RegisterReq",
    "ResetPasswordReq",
    "ForgotPasswordReq",
    "AdminCreateUserReq",
    "TalentCreateReq",
    "TalentUpdateReq",
    "TalentParseReq",
    "MergeReq",
    "SemanticSearchReq",
    "ResumeParseReq",
    "GeneratePaperReq",
    "AssignTaskReq",
    "SubmitReq",
    "AnswerItem",
    "JobCreateReq",
    "MatchRunReq",
    "GeneratePlanReq",
    "ReportProgressReq",
    "KnowledgeBaseCreate",
    "KnowledgeQueryReq",
    "AnalyticsQueryReq",
    "AnalyticsReportReq",
    "AgentRunReq",
    "SkillRunReq",
    "FlowSaveReq",
    "ModelSaveReq",
    "PromptSaveReq",
    "AppPublishReq",
]

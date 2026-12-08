# -*- coding: utf-8 -*-
"""岗位匹配契约 ``/matches``。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import RadarDimension


class JobRequirementOut(BaseModel):
    """岗位需求（前端 ``JobRequirement``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str = ""
    title: str = ""
    dept_id: Optional[int] = None
    dept_name: Optional[str] = None
    level: Optional[str] = None
    headcount: int = 1
    jd_text: str = Field(default="", description="岗位说明书正文，对应 ORM description")
    requirements: List[str] = Field(default_factory=list, description="任职要求逐条")
    skills: List[str] = Field(default_factory=list, description="必备技能，对应 required_skills")
    status: str = "published"
    created_at: Optional[datetime] = None
    #: 扩展
    position_id: Optional[int] = None
    position_name: Optional[str] = None
    job_family: Optional[str] = None
    hired_count: int = 0
    preferred_skills: List[str] = Field(default_factory=list)
    education_min: str = "bachelor"
    experience_min: int = 3
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    urgency: str = "normal"
    is_key_position: bool = False
    competency_model: Dict[str, float] = Field(default_factory=dict)
    publish_date: Optional[datetime] = None
    deadline: Optional[datetime] = None
    match_rules: Dict[str, Any] = Field(
        default_factory=dict,
        description="匹配规则（B 方案）：硬性条件/必须技能/加分技能/维度权重/权重来源",
    )


class JobRequirementCreate(BaseModel):
    """新建岗位需求（可带 JD 文本自动解析）。"""

    title: str = Field(min_length=1, max_length=128)
    code: Optional[str] = None
    dept_id: Optional[int] = None
    position_id: Optional[int] = None
    job_family: Optional[str] = None
    level: Optional[str] = None
    headcount: int = Field(default=1, ge=1)
    jd_text: Optional[str] = Field(default=None, description="岗位说明书正文，传了则自动 AI 解析")
    required_skills: List[str] = Field(default_factory=list)
    preferred_skills: List[str] = Field(default_factory=list)
    education_min: str = "bachelor"
    experience_min: int = 0
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    work_location: Optional[str] = None
    urgency: str = "normal"
    is_key_position: bool = False
    deadline: Optional[datetime] = None
    status: Optional[str] = Field(default=None, description="状态，默认 published")
    auto_parse: bool = Field(default=True, description="是否调用匹配 Agent 解析 JD")
    match_rules: Optional[Dict[str, Any]] = Field(
        default=None,
        description="保存前人工确认过的匹配规则；传了就不再从 JD 重新派生（权重来源记 manual）",
    )


class JobRequirementUpdate(BaseModel):
    """更新岗位需求。"""

    title: Optional[str] = None
    dept_id: Optional[int] = None
    level: Optional[str] = None
    headcount: Optional[int] = None
    jd_text: Optional[str] = None
    required_skills: Optional[List[str]] = None
    preferred_skills: Optional[List[str]] = None
    education_min: Optional[str] = None
    experience_min: Optional[int] = None
    status: Optional[str] = None
    urgency: Optional[str] = None
    match_rules: Optional[Dict[str, Any]] = None


class ParsedJob(BaseModel):
    """岗位说明书结构化解析结果。"""

    title: str = ""
    level: str = "P6"
    dept_name: Optional[str] = None
    responsibilities: List[str] = Field(default_factory=list)
    requirements: List[str] = Field(default_factory=list)
    required_skills: List[str] = Field(default_factory=list)
    preferred_skills: List[str] = Field(default_factory=list)
    must_skills: List[str] = Field(default_factory=list)
    education_min: str = "bachelor"
    experience_min: int = 3
    competency_model: Dict[str, float] = Field(default_factory=dict)
    match_rules: Dict[str, Any] = Field(default_factory=dict)
    keywords: List[str] = Field(default_factory=list)
    summary: str = ""
    duration_ms: int = 0
    mode: str = "local"


class HardFilters(BaseModel):
    """硬性过滤条件。"""

    education_min: Optional[str] = Field(default=None, description="最低学历")
    experience_min: Optional[int] = Field(default=None, description="最低工作年限")
    level_min: Optional[str] = Field(default=None, description="最低职级，如 P5")
    level_max: Optional[str] = Field(default=None, description="最高职级")
    dept_ids: List[int] = Field(default_factory=list)
    status_in: List[str] = Field(default_factory=lambda: ["active", "probation", "leave"])
    exclude_ids: List[int] = Field(default_factory=list)


class MatchRunReq(BaseModel):
    """发起匹配。"""

    job_id: int
    top_k: int = Field(default=20, ge=1, le=200)
    hard_filters: HardFilters = Field(default_factory=HardFilters)
    use_vector: bool = Field(default=True, description="是否启用向量召回")


class MatchRunResp(BaseModel):
    """发起匹配应答。"""

    task_id: int
    task_no: str = ""
    status: str = "running"
    run_id: Optional[int] = None


class MatchDimension(BaseModel):
    """匹配维度明细（前端 ``MatchDimension``）—— 可解释性的核心。"""

    model_config = ConfigDict(from_attributes=True)

    key: str = Field(description="维度编码：skill/experience/education/potential/performance")
    label: str = Field(default="", description="维度中文名")
    score: float = Field(default=0.0, description="维度得分 0-100")
    weight: float = Field(default=0.0, description="权重 0-1")
    reason: Optional[str] = Field(default=None, description="该维度打分依据")


class MatchCandidate(BaseModel):
    """匹配候选人（前端 ``MatchCandidate``）。"""

    model_config = ConfigDict(from_attributes=True)

    talent_id: int
    name: str = ""
    dept_name: Optional[str] = None
    position_name: Optional[str] = None
    level: Optional[str] = None
    score: float = 0.0
    dimensions: List[MatchDimension] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    gaps: List[str] = Field(default_factory=list)
    #: 扩展
    rank: Optional[int] = None
    radar: List[RadarDimension] = Field(default_factory=list)
    similarity: Optional[float] = None
    hard_filter_passed: bool = True
    matched_skills: List[str] = Field(default_factory=list)
    missing_skills: List[str] = Field(default_factory=list)
    suggestion: Optional[str] = None
    education: Optional[str] = None
    work_years: float = 0.0


class MatchResultOut(BaseModel):
    """匹配结果（前端 ``MatchResult``）。"""

    model_config = ConfigDict(from_attributes=True)

    task_id: int
    job: Optional[JobRequirementOut] = None
    candidates: List[MatchCandidate] = Field(default_factory=list)
    summary: str = ""
    created_at: Optional[datetime] = None
    #: 扩展
    candidate_total: int = 0
    matched_total: int = 0
    duration_ms: int = 0
    run_id: Optional[int] = None


class GapWarningOut(BaseModel):
    """岗位空缺/梯队断层预警（前端 ``GapWarning``）。"""

    model_config = ConfigDict(from_attributes=True)

    position_id: Optional[int] = None
    position: str = ""
    dept_name: str = ""
    current: int = 0
    required: int = 0
    gap: int = 0
    risk_level: str = Field(default="medium", description="low/medium/high/critical")
    suggestion: str = ""


class MatchExplanation(BaseModel):
    """单条匹配的可解释性明细（供详情弹窗）。"""

    talent_id: int
    total_score: float = 0.0
    dimensions: List[MatchDimension] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    gaps: List[str] = Field(default_factory=list)
    advice: str = ""


__all__ = [
    "JobRequirementOut",
    "JobRequirementCreate",
    "JobRequirementUpdate",
    "ParsedJob",
    "HardFilters",
    "MatchRunReq",
    "MatchRunResp",
    "MatchDimension",
    "MatchCandidate",
    "MatchResultOut",
    "GapWarningOut",
    "MatchExplanation",
]

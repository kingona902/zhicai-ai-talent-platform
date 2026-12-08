# -*- coding: utf-8 -*-
"""人才档案契约 ``/talents``（ORM 实体：``Employee``）。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import RadarDimension


class TalentTagOut(BaseModel):
    """人才标签（前端 ``TalentTag``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: Optional[int] = None
    name: str = ""
    category: str = "skill"
    weight: Optional[float] = None


class TalentListItem(BaseModel):
    """人才列表项（前端 ``Talent``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_no: str = ""
    name: str = ""
    gender: Optional[str] = None
    age: Optional[int] = None
    birth_date: Optional[date] = None
    education: str = "bachelor"
    school: Optional[str] = None
    major: Optional[str] = None
    dept_id: Optional[int] = None
    dept_name: Optional[str] = None
    position_id: Optional[int] = None
    position_name: Optional[str] = None
    level: str = "P5"
    title: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    hire_date: Optional[date] = None
    tenure_years: float = Field(default=0.0, description="司龄（年），对应 ORM company_years")
    performance: str = "B"
    potential: str = "medium"
    status: str = "active"
    skills: List[str] = Field(default_factory=list)
    tags: List[TalentTagOut] = Field(default_factory=list)
    match_score: Optional[float] = None
    is_key_talent: bool = False
    updated_at: Optional[datetime] = None


class TalentDetail(TalentListItem):
    """人才详情（含画像维度、履历、测评摘要、培训摘要）。"""

    work_years: float = 0.0
    company_years: float = 0.0
    previous_company: Optional[str] = None
    manager_name: Optional[str] = None
    work_location: Optional[str] = None
    job_family: Optional[str] = None
    employment_type: str = "full_time"
    regular_date: Optional[date] = None
    leave_date: Optional[date] = None
    salary: Optional[float] = Field(default=None, description="月薪（employee 角色脱敏）")
    performance_score: Optional[float] = None
    potential_score: Optional[float] = None
    competency_score: Optional[float] = None
    engagement_score: Optional[float] = None
    nine_box: Optional[str] = None
    is_high_potential: bool = False
    succession_ready: Optional[str] = None
    project_count: int = 0
    certificates: List[str] = Field(default_factory=list)
    languages: List[str] = Field(default_factory=list)
    achievement: Optional[str] = None
    summary: Optional[str] = None
    self_intro: Optional[str] = None
    source: str = "seed"
    skill_levels: Dict[str, Any] = Field(default_factory=dict)
    last_assess_at: Optional[datetime] = None
    last_train_at: Optional[datetime] = None
    #: 画像雷达（详情页直接可用）
    radar: List[RadarDimension] = Field(default_factory=list)
    #: 测评摘要
    assessment_summary: Optional[Dict[str, Any]] = None
    #: 培训摘要
    training_summary: Optional[Dict[str, Any]] = None
    #: 履历
    career_history: List[Dict[str, Any]] = Field(default_factory=list)


class TalentCreate(BaseModel):
    """新建人才。"""

    name: str = Field(min_length=1, max_length=64)
    employee_no: Optional[str] = Field(default=None, description="留空则自动生成")
    gender: Optional[str] = None
    birth_date: Optional[date] = None
    age: Optional[int] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    dept_id: Optional[int] = None
    position_id: Optional[int] = None
    level: str = "P5"
    education: str = "bachelor"
    school: Optional[str] = None
    major: Optional[str] = None
    hire_date: Optional[date] = None
    work_years: float = 0.0
    company_years: float = 0.0
    performance: str = "B"
    potential: str = "medium"
    status: str = "active"
    skills: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    salary: Optional[float] = None
    manager_id: Optional[int] = None
    summary: Optional[str] = None


class TalentUpdate(BaseModel):
    """更新人才（全部可选）。"""

    name: Optional[str] = None
    gender: Optional[str] = None
    birth_date: Optional[date] = None
    age: Optional[int] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    dept_id: Optional[int] = None
    position_id: Optional[int] = None
    level: Optional[str] = None
    education: Optional[str] = None
    school: Optional[str] = None
    major: Optional[str] = None
    hire_date: Optional[date] = None
    work_years: Optional[float] = None
    company_years: Optional[float] = None
    performance: Optional[str] = None
    potential: Optional[str] = None
    status: Optional[str] = None
    skills: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    salary: Optional[float] = None
    manager_id: Optional[int] = None
    summary: Optional[str] = None
    is_key_talent: Optional[bool] = None


class TalentQuery(BaseModel):
    """人才列表查询入参（契约 ``?page&page_size&keyword&dept_id&level&education&status&sort``）。"""

    keyword: Optional[str] = None
    dept_id: Optional[int] = None
    level: Optional[str] = None
    education: Optional[str] = None
    status: Optional[str] = None
    performance: Optional[str] = None
    potential: Optional[str] = None
    is_key_talent: Optional[bool] = None
    sort: Optional[str] = Field(default=None, description="如 updated_at:desc / age:asc")


class FitPosition(BaseModel):
    """适配岗位建议。"""

    name: str
    score: float = 0.0


class TalentProfileOut(BaseModel):
    """人才数字画像（前端 ``TalentProfile``）。"""

    model_config = ConfigDict(from_attributes=True)

    talent_id: int
    name: str = ""
    level: str = "P5"
    potential: str = "medium"
    overall_score: float = 0.0
    radar: List[RadarDimension] = Field(default_factory=list)
    tags: List[TalentTagOut] = Field(default_factory=list)
    highlights: List[str] = Field(default_factory=list)
    risks: List[str] = Field(default_factory=list)
    fit_positions: List[FitPosition] = Field(default_factory=list)
    summary: str = ""
    generated_at: Optional[str] = None
    #: 扩展字段
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    nine_box: Optional[str] = None
    develop_suggestion: Optional[str] = None


class ResumeParseReq(BaseModel):
    """单份简历解析入参。"""

    text: Optional[str] = Field(default=None, description="简历纯文本")
    filename: Optional[str] = Field(default=None, description="文件名（用于判定格式）")
    file_path: Optional[str] = Field(default=None, description="服务器已上传文件路径")
    dedupe: bool = Field(default=True, description="是否执行查重")
    auto_create: bool = Field(default=False, description="是否直接创建人才档案")


class ParsedField(BaseModel):
    """单个解析字段（带置信度与来源）。"""

    value: Any = None
    confidence: float = 0.0
    source: str = "rule"


class ResumeParseResult(BaseModel):
    """简历解析结果（talent_parse Agent 输出）。"""

    success: bool = True
    fields: Dict[str, Any] = Field(default_factory=dict, description="结构化字段：name/phone/email/education/...")
    field_meta: Dict[str, ParsedField] = Field(default_factory=dict, description="字段置信度明细")
    skills: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    profile: List[RadarDimension] = Field(default_factory=list)
    summary: str = ""
    duplicates: List[Dict[str, Any]] = Field(default_factory=list, description="重复档案 [{id,name,similarity}]")
    anomalies: List[Dict[str, Any]] = Field(default_factory=list, description="异常纠错 [{field,message,level}]")
    raw_excerpt: str = ""
    run_id: Optional[int] = None
    duration_ms: int = 0
    mode: str = "local"


class DuplicateGroup(BaseModel):
    """重复档案组。"""

    keep: Dict[str, Any] = Field(default_factory=dict)
    duplicates: List[Dict[str, Any]] = Field(default_factory=list)
    similarity: float = 0.0
    reason: str = ""


class MergeReq(BaseModel):
    """合并重复档案。"""

    keep_id: int = Field(description="保留的档案 ID")
    drop_ids: List[int] = Field(default_factory=list, description="被合并掉的档案 ID")


class SemanticSearchReq(BaseModel):
    """语义检索入参。"""

    query: str = Field(min_length=1, description="检索语句，如「3 年以上 Python 数据开发经验」")
    top_k: int = Field(default=10, ge=1, le=100)


class SemanticSearchItem(BaseModel):
    """语义检索命中项。"""

    talent_id: int
    name: str = ""
    dept_name: Optional[str] = None
    level: Optional[str] = None
    score: float = 0.0
    snippet: str = ""
    skills: List[str] = Field(default_factory=list)


class TalentQaReq(BaseModel):
    """单档案 RAG 问答入参。"""

    question: str = Field(min_length=1)


__all__ = [
    "TalentTagOut",
    "TalentListItem",
    "TalentDetail",
    "TalentCreate",
    "TalentUpdate",
    "TalentQuery",
    "FitPosition",
    "TalentProfileOut",
    "ResumeParseReq",
    "ParsedField",
    "ResumeParseResult",
    "DuplicateGroup",
    "MergeReq",
    "SemanticSearchReq",
    "SemanticSearchItem",
    "TalentQaReq",
]

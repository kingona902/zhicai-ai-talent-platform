# -*- coding: utf-8 -*-
"""岗位需求与人才匹配模型（招聘侧核心）。

表清单
------
* ``job_requirements``       岗位需求（招聘岗位 + 岗位说明书正文）
* ``job_requirement_skills`` 岗位需求-技能要求明细（权重、必备/加分）
* ``match_tasks``            匹配任务（一次批量匹配的运行记录）
* ``match_results``          匹配结果（人才 x 需求，含维度得分与解释）
* ``match_feedbacks``        匹配反馈（HR 采纳/淘汰，用于模型迭代）

匹配分值约定
------------
``total_score`` 0-100；``hard_filter_passed`` 表示硬性条件（学历/年限/职级）是否满足；
``dimension_scores`` 为 JSON，形如 ``{"skill": 88, "experience": 75, "education": 90, "potential": 70}``。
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
    AuditMixin,
    CommonStatus,
    JobRequirementStatus,
    MatchStatus,
    TaskStatus,
    TimestampMixin,
    UrgencyLevel,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.models.employee import Employee
    from app.models.user import Department, Position, User


class JobRequirement(Base, AuditMixin):
    """岗位需求（招聘岗位）。

    ``description`` 为岗位说明书正文（800-1500 字），可直接用于 RAG 切片与向量化。
    """

    __tablename__ = "job_requirements"
    __table_args__ = (
        UniqueConstraint("code", name="uq_job_requirements_code"),
        Index("ix_job_requirements_dept_id", "dept_id"),
        Index("ix_job_requirements_status", "status"),
        Index("ix_job_requirements_position_id", "position_id"),
        Index("ix_job_requirements_urgency", "urgency"),
        {"comment": "岗位需求表（招聘岗位 + 岗位说明书）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="需求 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="需求编号（唯一，如 JR202601001）")
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="岗位名称/招聘标题")
    dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, comment="需求部门 ID"
    )
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="需求部门名称（冗余）")
    position_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="SET NULL"), nullable=True, comment="对应岗位 ID"
    )
    position_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="对应岗位名称（冗余）")
    job_family: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="职位族")
    level: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="目标职级，如 P6/M1")
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="需求人数")
    hired_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="已招聘人数")

    # ------------------------------ 岗位说明书 ------------------------------
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="岗位说明书正文（岗位职责+任职要求，800-1500 字）")
    responsibility: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="岗位职责（分条）")
    requirement: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="任职要求（分条）")
    required_skills: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="必备技能 JSON 数组")
    preferred_skills: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="加分技能 JSON 数组")
    competency_model: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, comment="能力模型权重 JSON，如 {\"professional\":0.3,\"skill\":0.3,...}"
    )
    #: 匹配规则（B 方案：文档驱动的单一事实来源）。
    #: 形如 ``{"hard": {...}, "must_skills": [...], "preferred_skills": [...],
    #: "dimension_weights": {"skill": .4, ...}, "weight_source": "doc|family_default|manual",
    #: "family": "tech|management|general"}``。打分（Agent 与本地降级）都读它，
    #: 不再有写死的第二套权重。
    match_rules: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="匹配规则 JSON")
    education_min: Mapped[str] = mapped_column(
        String(32), nullable=False, default="bachelor", server_default="bachelor", comment="最低学历"
    )
    experience_min: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3", comment="最低工作年限")
    major_preferred: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="优先专业 JSON 数组")
    salary_min: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="薪资下限（元/月）")
    salary_max: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="薪资上限（元/月）")
    work_location: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="工作地点")
    urgency: Mapped[str] = mapped_column(
        String(16), nullable=False, default=UrgencyLevel.NORMAL, server_default=UrgencyLevel.NORMAL,
        comment="紧急程度：low/normal/high/urgent",
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=JobRequirementStatus.PUBLISHED, server_default=JobRequirementStatus.PUBLISHED,
        comment="状态：draft/published/matching/interviewing/offered/filled/closed/paused",
    )
    publish_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="发布日期")
    deadline: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="期望到岗/截止日期")
    applicant_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="投递/匹配人数")
    matched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="已匹配人数")
    owner_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="招聘负责人用户 ID")
    owner_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="招聘负责人姓名")
    hiring_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="招聘原因：新增/替补/扩编")
    job_purpose: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="岗位设置目的")
    embedding_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="岗位向量库主键（Milvus PK）")
    is_key_position: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否关键岗位"
    )
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    department: Mapped[Optional["Department"]] = relationship("Department", foreign_keys=[dept_id], lazy="noload")
    position: Mapped[Optional["Position"]] = relationship("Position", foreign_keys=[position_id], lazy="noload")
    skill_items: Mapped[List["JobRequirementSkill"]] = relationship(
        "JobRequirementSkill", back_populates="requirement", cascade="all, delete-orphan", lazy="noload"
    )
    match_tasks: Mapped[List["MatchTask"]] = relationship(
        "MatchTask", back_populates="requirement", cascade="all, delete-orphan", lazy="noload"
    )
    match_results: Mapped[List["MatchResult"]] = relationship(
        "MatchResult", back_populates="requirement", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<JobRequirement {self.id} {self.title}>"


class JobRequirementSkill(Base, TimestampMixin):
    """岗位需求-技能要求明细。"""

    __tablename__ = "job_requirement_skills"
    __table_args__ = (
        UniqueConstraint("requirement_id", "skill_name", name="uq_job_requirement_skills_req_skill"),
        Index("ix_job_requirement_skills_requirement_id", "requirement_id"),
        Index("ix_job_requirement_skills_skill_name", "skill_name"),
        {"comment": "岗位需求技能要求表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="技能要求 ID")
    requirement_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("job_requirements.id", ondelete="CASCADE"), nullable=False, comment="岗位需求 ID"
    )
    skill_name: Mapped[str] = mapped_column(String(64), nullable=False, comment="技能名称")
    skill_category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="professional", server_default="professional",
        comment="技能分类：professional/technical/management/soft/digital",
    )
    level_required: Mapped[int] = mapped_column(Integer, nullable=False, default=3, server_default="3", comment="要求熟练度 1-5")
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1", comment="权重")
    is_must: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否必备技能")
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="技能要求说明")

    requirement: Mapped["JobRequirement"] = relationship("JobRequirement", back_populates="skill_items", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<JobRequirementSkill {self.skill_name}>"


class MatchTask(Base, AuditMixin):
    """匹配任务（一次批量匹配的运行记录，含 Agent 调度信息）。"""

    __tablename__ = "match_tasks"
    __table_args__ = (
        UniqueConstraint("task_no", name="uq_match_tasks_task_no"),
        Index("ix_match_tasks_requirement_id", "requirement_id"),
        Index("ix_match_tasks_status", "status"),
        {"comment": "匹配任务表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="匹配任务 ID")
    task_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="任务编号（唯一，如 MTC202601001）")
    requirement_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("job_requirements.id", ondelete="CASCADE"), nullable=False, comment="岗位需求 ID"
    )
    requirement_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="岗位名称（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="部门 ID（冗余）")
    match_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="hybrid", server_default="hybrid",
        comment="匹配方式：vector(向量)/rule(规则)/hybrid(混合)",
    )
    scope_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="匹配范围条件 JSON（部门/职级/状态等）")
    hard_filter: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否启用硬性条件过滤")
    top_k: Mapped[int] = mapped_column(Integer, nullable=False, default=20, server_default="20", comment="返回候选人数")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskStatus.PENDING, server_default=TaskStatus.PENDING,
        comment="任务状态：pending/queued/running/success/failed/canceled",
    )
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="进度百分比 0-100")
    candidate_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="参与匹配总人数")
    matched_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="命中人数")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开始时间")
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="结束时间")
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="耗时（毫秒）")
    error_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="失败原因")
    agent_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联 Agent 运行 ID")
    operator_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="操作人用户 ID")
    operator_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="操作人姓名")
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    requirement: Mapped["JobRequirement"] = relationship("JobRequirement", back_populates="match_tasks", lazy="noload")
    results: Mapped[List["MatchResult"]] = relationship(
        "MatchResult", back_populates="task", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MatchTask {self.id} {self.task_no}>"


class MatchResult(Base, AuditMixin):
    """匹配结果（人才 × 岗位需求）。"""

    __tablename__ = "match_results"
    __table_args__ = (
        Index("ix_match_results_task_id", "task_id"),
        Index("ix_match_results_requirement_id", "requirement_id"),
        Index("ix_match_results_employee_id", "employee_id"),
        Index("ix_match_results_total_score", "total_score"),
        Index("ix_match_results_status", "status"),
        {"comment": "匹配结果表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="匹配结果 ID")
    task_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("match_tasks.id", ondelete="CASCADE"), nullable=True, comment="匹配任务 ID"
    )
    requirement_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("job_requirements.id", ondelete="CASCADE"), nullable=False, comment="岗位需求 ID"
    )
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, comment="人才档案 ID"
    )
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="人才姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="人才部门 ID（冗余）")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="人才部门名称（冗余）")
    position_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="人才现任岗位（冗余）")
    level: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="人才职级（冗余）")

    total_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="综合匹配得分 0-100")
    rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="排名（1 为最佳）")
    similarity: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="向量余弦相似度（0-1）")
    dimension_scores: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, comment="维度得分 JSON，如 {\"skill\":88,\"experience\":75}"
    )
    skill_match_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="技能匹配分")
    experience_match_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="经验匹配分")
    education_match_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="学历匹配分")
    potential_match_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="潜力/成长匹配分")
    hard_filter_passed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1", comment="是否通过硬性条件"
    )
    hard_filter_detail: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="硬性条件命中明细")
    matched_skills: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="命中技能 JSON 数组")
    missing_skills: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="缺失技能 JSON 数组")
    strengths: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="匹配优势（AI 生成）JSON 数组")
    gaps: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="存在短板（AI 生成）JSON 数组")
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="匹配原因解释（AI 生成）")
    suggestion: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="适配建议（AI 生成）")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=MatchStatus.RECOMMENDED, server_default=MatchStatus.RECOMMENDED,
        comment="跟进状态：recommended/contacted/interview/offer/rejected/hired/withdrawn",
    )
    is_favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否收藏")
    is_ai_explained: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1", comment="是否 AI 生成解释"
    )
    reviewed_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="审核人用户 ID")
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="审核时间")

    task: Mapped[Optional["MatchTask"]] = relationship("MatchTask", back_populates="results", lazy="noload")
    requirement: Mapped["JobRequirement"] = relationship("JobRequirement", back_populates="match_results", lazy="noload")
    employee: Mapped["Employee"] = relationship("Employee", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MatchResult req={self.requirement_id} emp={self.employee_id} score={self.total_score}>"


class MatchFeedback(Base, TimestampMixin):
    """匹配反馈（HR 采纳/淘汰，用于匹配模型与 Prompt 迭代）。"""

    __tablename__ = "match_feedbacks"
    __table_args__ = (
        Index("ix_match_feedbacks_result_id", "result_id"),
        Index("ix_match_feedbacks_employee_id", "employee_id"),
        {"comment": "匹配反馈表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="反馈 ID")
    result_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("match_results.id", ondelete="CASCADE"), nullable=True, comment="匹配结果 ID"
    )
    requirement_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="岗位需求 ID")
    employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="人才档案 ID")
    action: Mapped[str] = mapped_column(
        String(32), nullable=False, default="adopt", server_default="adopt",
        comment="反馈动作：adopt(采纳)/reject(淘汰)/interview(约面)/hire(录用)",
    )
    rating: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="人工评分 1-5（与 AI 分对比）")
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="反馈意见")
    operator_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="操作人用户 ID")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<MatchFeedback {self.action}>"


__all__ = [
    "JobRequirement",
    "JobRequirementSkill",
    "MatchTask",
    "MatchResult",
    "MatchFeedback",
]

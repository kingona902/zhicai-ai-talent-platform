# -*- coding: utf-8 -*-
"""智能培训契约 ``/training``。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CourseOut(BaseModel):
    """课程（前端 ``Course``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str = ""
    title: str = ""
    category: str = "professional"
    level: str = Field(default="intermediate", description="难度，对应 difficulty")
    duration_min: int = Field(default=60, description="总时长（分钟），对应 duration_minutes")
    provider: str = Field(default="", description="讲师，对应 lecturer")
    skills: List[str] = Field(default_factory=list, description="关联技能，对应 related_skills")
    description: str = ""
    enrolled: Optional[int] = Field(default=None, description="报名人数，对应 enroll_count")
    #: 扩展
    course_type: str = "video"
    chapter_count: int = 0
    credit: float = 1.0
    dimension: Optional[str] = None
    target_levels: List[str] = Field(default_factory=list)
    is_mandatory: bool = False
    is_recommended: bool = False
    rating: Optional[float] = None
    avg_score: Optional[float] = None
    complete_count: int = 0
    status: str = "enabled"


class LearningTaskItem(BaseModel):
    """学习任务项（前端 ``LearningTaskItem``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    course_id: int
    course_title: str = ""
    status: str = "not_started"
    progress: int = 0
    deadline: Optional[date] = None
    exam_required: bool = False
    #: 扩展
    required_minutes: int = 0
    learned_minutes: int = 0
    priority: str = "normal"
    is_mandatory: bool = False
    sort_order: int = 1
    skills: List[str] = Field(default_factory=list)


class SkillGap(BaseModel):
    """能力缺口项（前端 ``gaps: {skill,current,target}``）。"""

    model_config = ConfigDict(from_attributes=True)

    skill: str
    current: float = 0.0
    target: float = 100.0
    gap: float = 0.0
    dimension: Optional[str] = None


class LearningPlanOut(BaseModel):
    """学习计划（前端 ``LearningPlan``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    talent_id: Optional[int] = Field(default=None, description="对应 employee_id")
    talent_name: str = ""
    dept_name: Optional[str] = None
    title: str = ""
    goal: str = Field(default="", description="培养目的，对应 purpose")
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    status: str = "not_started"
    progress: int = 0
    tasks: List[LearningTaskItem] = Field(default_factory=list)
    gaps: List[SkillGap] = Field(default_factory=list)
    #: 扩展
    code: str = ""
    plan_type: str = "personal"
    source: str = "ai_agent"
    total_courses: int = 0
    finished_courses: int = 0
    total_minutes: int = 0
    learned_minutes: int = 0
    ai_suggestion: Optional[str] = None
    agent_run_id: Optional[int] = None


class GeneratePlanReq(BaseModel):
    """为人才生成个性化培训方案。"""

    talent_id: Optional[int] = None
    employee_id: Optional[int] = None
    focus: List[str] = Field(default_factory=list, description="聚焦能力维度")
    target_position_id: Optional[int] = Field(default=None, description="目标岗位（用于取 competency_model）")
    duration_weeks: int = Field(default=12, ge=1, le=52)
    max_courses: int = Field(default=6, ge=1, le=20)


class LearningRecordOut(BaseModel):
    """学习记录。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    talent_id: Optional[int] = None
    talent_name: str = ""
    course_id: Optional[int] = None
    course_title: str = ""
    study_date: Optional[date] = None
    duration_minutes: int = 0
    progress_after: Optional[int] = None
    is_completed: bool = False
    score: Optional[float] = None


class ReportProgressReq(BaseModel):
    """上报学习进度。"""

    plan_task_id: int = Field(description="学习任务 ID")
    progress: int = Field(default=0, ge=0, le=100)
    duration_min: int = Field(default=0, ge=0, description="本次学习时长（分钟）")
    score: Optional[float] = None


class GrowthPoint(BaseModel):
    """成长轨迹点（前端 ``GrowthPoint``）。"""

    model_config = ConfigDict(from_attributes=True)

    period: str = Field(description="周期 YYYY-MM")
    assessment: float = 0.0
    training: float = 0.0
    performance: float = 0.0


class GrowthTrajectory(BaseModel):
    """成长轨迹。"""

    talent_id: int
    talent_name: str = ""
    points: List[GrowthPoint] = Field(default_factory=list)
    trend: str = Field(default="flat", description="up/flat/down")
    summary: str = ""


class TrainingPlanResult(BaseModel):
    """培训 Agent 输出。"""

    success: bool = True
    plan: Optional[LearningPlanOut] = None
    gaps: List[SkillGap] = Field(default_factory=list)
    recommended_courses: List[CourseOut] = Field(default_factory=list)
    warnings: List[Dict[str, Any]] = Field(default_factory=list, description="滞后预警 [{task_id,level,message}]")
    retest_suggestion: str = ""
    run_id: Optional[int] = None
    duration_ms: int = 0
    node_trace: List[Dict[str, Any]] = Field(default_factory=list)


__all__ = [
    "CourseOut",
    "LearningTaskItem",
    "SkillGap",
    "LearningPlanOut",
    "GeneratePlanReq",
    "LearningRecordOut",
    "ReportProgressReq",
    "GrowthPoint",
    "GrowthTrajectory",
    "TrainingPlanResult",
]

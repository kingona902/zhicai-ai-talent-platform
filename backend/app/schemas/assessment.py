# -*- coding: utf-8 -*-
"""AI 测评契约 ``/assessments``。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import RadarDimension


class AssessmentOut(BaseModel):
    """测评项目（前端 ``Assessment``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str = ""
    name: str = ""
    category: str = "comprehensive"
    level: str = Field(default="", description="适用职级，取 target_levels 首项")
    question_count: int = 0
    duration_min: int = Field(default=60, description="建议时长（分钟），对应 duration_minutes")
    description: str = ""
    status: str = "enabled"
    is_adaptive: bool = False
    pass_score: float = 60.0
    total_score: float = 100.0


class QuestionOptionOut(BaseModel):
    """题目选项（前端 ``QuestionOption``）。"""

    model_config = ConfigDict(from_attributes=True)

    key: str
    text: str


class QuestionOut(BaseModel):
    """题目（前端 ``Question``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    stem: str = ""
    type: str = Field(default="single", description="题型，对应 ORM question_type")
    dimension: str = "professional"
    difficulty: str = "intermediate"
    options: List[QuestionOptionOut] = Field(default_factory=list)
    score: float = 5.0
    sort_order: int = 0


class AssessmentDetail(AssessmentOut):
    """试卷详情（答题时不返回答案）。"""

    questions: List[QuestionOut] = Field(default_factory=list)
    target_levels: List[str] = Field(default_factory=list)
    dimensions: List[str] = Field(default_factory=list)


class AssessmentTaskOut(BaseModel):
    """测评任务（前端 ``AssessmentTask``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    assessment_id: int
    assessment_name: str = ""
    talent_id: Optional[int] = Field(default=None, description="被测人才 ID，对应 employee_id")
    talent_name: str = Field(default="", description="对应 employee_name")
    dept_name: Optional[str] = None
    status: str = "assigned"
    score: Optional[float] = None
    deadline: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    is_passed: Optional[bool] = None
    cheat_flag: bool = False


class GeneratePaperReq(BaseModel):
    """千人千卷：生成个性化试卷。"""

    talent_id: Optional[int] = Field(default=None, description="目标人才档案 ID")
    employee_id: Optional[int] = Field(default=None, description="同 talent_id（兼容命名）")
    position_level: str = Field(default="P6", description="目标职级，如 P6/M1")
    focus: List[str] = Field(default_factory=list, description="考察重点维度，如 ['professional','digital']")
    question_count: int = Field(default=10, ge=3, le=50)
    assessment_id: Optional[int] = None
    difficulty_ratio: Dict[str, float] = Field(
        default_factory=lambda: {"beginner": 0.3, "intermediate": 0.5, "advanced": 0.2}
    )
    bank_only: bool = Field(default=True, description="只从题库题（is_bank=True）里抽；题库不够时自动回退")
    source: str = Field(
        default="all",
        description="题目来源：all=全部题库题；uploaded=仅「导入题库」上传的题（created_by 非空）",
    )
    paper_source: Optional[str] = Field(
        default=None,
        description="整卷下发：填卷名则把该卷题目原样带走（忽略 question_count / difficulty_ratio）",
    )
    paper_name: Optional[str] = Field(default=None, description="自定义试卷名称")
    persist: bool = Field(default=True, description="是否把组卷结果落库为 AssessmentPaper（下发测评需要 paper_id）")


class GeneratedPaper(BaseModel):
    """组卷结果（assessment_agent 输出）。"""

    paper_id: Optional[int] = None
    paper_code: str = ""
    name: str = ""
    target_level: str = "P6"
    question_count: int = 0
    total_score: float = 0.0
    duration_minutes: int = 60
    difficulty_ratio: Dict[str, float] = Field(default_factory=dict)
    questions: List[QuestionOut] = Field(default_factory=list)
    dimension_weights: Dict[str, float] = Field(default_factory=dict)
    coverage: Dict[str, int] = Field(default_factory=dict)
    run_id: Optional[int] = None
    duration_ms: int = 0


class AssignTaskReq(BaseModel):
    """下发测评。"""

    assessment_id: int
    talent_ids: List[int] = Field(default_factory=list, description="被测人才 ID 列表")
    deadline: Optional[datetime] = None
    paper_id: Optional[int] = None


class AnswerItem(BaseModel):
    """单题作答。"""

    question_id: int
    answer: Optional[Any] = Field(default=None, description="选项 key / 文本 / 数字")


class SubmitReq(BaseModel):
    """提交作答。"""

    answers: List[AnswerItem] = Field(default_factory=list)
    duration_seconds: Optional[int] = None


class QuestionScore(BaseModel):
    """单题判分结果。"""

    question_id: int
    dimension: str = "professional"
    is_correct: Optional[bool] = None
    score: float = 0.0
    full_score: float = 0.0
    user_answer: Optional[str] = None
    correct_answer: Optional[str] = None
    analysis: Optional[str] = None


class AssessmentReportOut(BaseModel):
    """能力研判报告（前端 ``AssessmentReport`` + 扩展）。"""

    model_config = ConfigDict(from_attributes=True)

    task_id: int
    talent_name: str = ""
    total_score: float = 0.0
    level: str = Field(default="", description="等级 S/A/B/C/D，对应 grade")
    radar: List[RadarDimension] = Field(default_factory=list)
    strengths: List[str] = Field(default_factory=list)
    weaknesses: List[str] = Field(default_factory=list)
    suggestions: List[str] = Field(default_factory=list)
    summary: str = ""
    #: 扩展
    dimension_scores: Dict[str, float] = Field(default_factory=dict)
    full_score: float = 100.0
    score_rate: float = 0.0
    is_passed: Optional[bool] = None
    rank: Optional[int] = None
    percentile: Optional[float] = None
    question_scores: List[QuestionScore] = Field(default_factory=list)
    fit_positions: List[Dict[str, Any]] = Field(default_factory=list)
    run_id: Optional[int] = None


class SubmitResult(BaseModel):
    """交卷应答。"""

    task_id: int
    total_score: float = 0.0
    correct_count: int = 0
    wrong_count: int = 0
    is_passed: Optional[bool] = None
    grade: Optional[str] = None
    report: Optional[AssessmentReportOut] = None
    duration_ms: int = 0


class MonitorEvent(BaseModel):
    """答题监控/异常事件（超时、切屏、作弊拦截）。"""

    task_id: int
    event: str = Field(description="timeout/switch_screen/fast_answer/cheat_blocked")
    level: str = "warning"
    detail: str = ""
    occurred_at: Optional[datetime] = None


__all__ = [
    "AssessmentOut",
    "QuestionOptionOut",
    "QuestionOut",
    "AssessmentDetail",
    "AssessmentTaskOut",
    "GeneratePaperReq",
    "GeneratedPaper",
    "AssignTaskReq",
    "AnswerItem",
    "SubmitReq",
    "QuestionScore",
    "AssessmentReportOut",
    "SubmitResult",
    "MonitorEvent",
]

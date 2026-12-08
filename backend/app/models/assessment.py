# -*- coding: utf-8 -*-
"""测评模块模型（题库 → 试卷 → 任务 → 答卷 → 报告）。

表清单
------
* ``assessments``        测评（测评项目/主题，如「2026 年度管理者领导力测评」）
* ``questions``          题目（题库，含选项 JSON、维度、难度、分值）
* ``question_options``   选项（选择题选项明细，便于单独统计选项分布）
* ``assessment_papers``  试卷（固定卷 / 自适应卷）
* ``paper_questions``    试卷-题目关联（题序、分值覆盖）
* ``assessment_tasks``   测评任务（下发给某人的一次作答）
* ``answers``            答题明细
* ``assessment_reports`` 测评报告（得分、维度、AI 研判）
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
    AssessmentTaskStatus,
    AuditMixin,
    CommonStatus,
    QuestionType,
    TaskStatus,
    TimestampMixin,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.models.employee import Employee
    from app.models.user import Department, Position, User


class Assessment(Base, AuditMixin):
    """测评项目（一个测评主题可派生多套试卷与多个任务）。"""

    __tablename__ = "assessments"
    __table_args__ = (
        UniqueConstraint("code", name="uq_assessments_code"),
        Index("ix_assessments_category", "category"),
        Index("ix_assessments_status", "status"),
        {"comment": "测评项目表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="测评 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="测评编码（唯一）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="测评名称")
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="comprehensive", server_default="comprehensive",
        comment="测评类别：comprehensive(综合)/professional(专业)/management(管理)/potential(潜力)/personality(性格)/digital(数字化)",
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="测评说明")
    target_levels: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="适用职级 JSON 数组，如 [\"P6\",\"P7\"]")
    target_positions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="适用岗位 ID JSON 数组")
    dimensions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="测评维度 JSON 数组")
    question_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="题目总数")
    total_score: Mapped[float] = mapped_column(Float, nullable=False, default=100, server_default="100", comment="总分")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60", comment="建议时长（分钟）")
    pass_score: Mapped[float] = mapped_column(Float, nullable=False, default=60, server_default="60", comment="合格分数线")
    is_adaptive: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否 AI 自适应组卷（千人千卷）"
    )
    ai_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="AI 组卷/评卷 Prompt 模板")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED,
        comment="状态：enabled/disabled/draft",
    )
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="创建人用户 ID")

    papers: Mapped[List["AssessmentPaper"]] = relationship(
        "AssessmentPaper", back_populates="assessment", cascade="all, delete-orphan", lazy="noload"
    )
    tasks: Mapped[List["AssessmentTask"]] = relationship(
        "AssessmentTask", back_populates="assessment", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Assessment {self.id} {self.name}>"


class Question(Base, AuditMixin):
    """题目（题库主表）。

    选项统一存放在 ``options`` JSON 字段（``[{"key": "A", "text": "..."}]``），
    同时用 :class:`QuestionOption` 做明细行以便统计选项分布。
    """

    __tablename__ = "questions"
    __table_args__ = (
        Index("ix_questions_type", "question_type"),
        Index("ix_questions_dimension", "dimension"),
        Index("ix_questions_category", "category"),
        Index("ix_questions_difficulty", "difficulty"),
        {"comment": "题库表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="题目 ID")
    code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True, comment="题目编码")
    question_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default=QuestionType.SINGLE, server_default=QuestionType.SINGLE,
        comment="题型：single/multiple/judge/blank/subjective/scale/code",
    )
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="comprehensive", server_default="comprehensive", comment="题目所属类别"
    )
    dimension: Mapped[str] = mapped_column(
        String(32), nullable=False, default="professional", server_default="professional",
        comment="考察维度：professional/skill/management/communication/innovation/execution/learning/digital/ethics",
    )
    difficulty: Mapped[str] = mapped_column(
        String(16), nullable=False, default="intermediate", server_default="intermediate",
        comment="难度：beginner/intermediate/advanced/expert",
    )
    stem: Mapped[str] = mapped_column(Text, nullable=False, comment="题干")
    options: Mapped[Optional[list]] = mapped_column(
        JSON, nullable=True, comment="选项 JSON：[{\"key\":\"A\",\"text\":\"...\"}]"
    )
    answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="标准答案（选择题为选项 key，简答为参考答案）")
    answer_analysis: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="答案解析")
    score: Mapped[float] = mapped_column(Float, nullable=False, default=5, server_default="5", comment="默认分值")
    time_limit_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="单题建议作答秒数")
    knowledge_point: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="知识点标签")
    source_paper: Mapped[Optional[str]] = mapped_column(
        String(128), nullable=True, index=True,
        comment="来源卷名（上传试卷时按文件名记，用于「整卷下发」把一套卷子原样带走）",
    )
    position_ids: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="适用岗位 ID JSON 数组")
    tags: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="题目标签 JSON 数组")
    is_bank: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否题库题（可复用）")
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="被组卷次数")
    correct_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="历史正确率（0-1，用于难度校准）")
    attachment: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="附件（编程题/案例分析材料）")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="创建人用户 ID")

    option_items: Mapped[List["QuestionOption"]] = relationship(
        "QuestionOption", back_populates="question", cascade="all, delete-orphan", lazy="noload"
    )
    paper_links: Mapped[List["PaperQuestion"]] = relationship(
        "PaperQuestion", back_populates="question", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Question {self.id} {self.question_type}>"


class QuestionOption(Base, TimestampMixin):
    """题目选项明细（用于选项分布统计与错项分析）。"""

    __tablename__ = "question_options"
    __table_args__ = (
        UniqueConstraint("question_id", "option_key", name="uq_question_options_question_key"),
        Index("ix_question_options_question_id", "question_id"),
        {"comment": "题目选项表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="选项 ID")
    question_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, comment="题目 ID"
    )
    option_key: Mapped[str] = mapped_column(String(8), nullable=False, comment="选项标识 A/B/C/D")
    option_text: Mapped[str] = mapped_column(Text, nullable=False, comment="选项内容")
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否正确答案")
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="该选项分值（量表题用）")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="选项排序")
    selected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="被选中次数")

    question: Mapped["Question"] = relationship("Question", back_populates="option_items", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<QuestionOption {self.option_key}>"


class AssessmentPaper(Base, AuditMixin):
    """试卷（固定卷 / AI 自适应卷）。"""

    __tablename__ = "assessment_papers"
    __table_args__ = (
        UniqueConstraint("code", name="uq_assessment_papers_code"),
        Index("ix_assessment_papers_assessment_id", "assessment_id"),
        {"comment": "试卷表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="试卷 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="试卷编码（唯一）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="试卷名称")
    assessment_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("assessments.id", ondelete="CASCADE"), nullable=True, comment="所属测评 ID"
    )
    paper_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="fixed", server_default="fixed",
        comment="卷型：fixed(固定卷)/adaptive(AI 自适应)/random(随机抽题)",
    )
    target_level: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="目标职级，如 P6")
    target_position_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="SET NULL"), nullable=True, comment="目标岗位 ID"
    )
    question_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="题目数量")
    total_score: Mapped[float] = mapped_column(Float, nullable=False, default=100, server_default="100", comment="总分")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60", comment="考试时长（分钟）")
    pass_score: Mapped[float] = mapped_column(Float, nullable=False, default=60, server_default="60", comment="合格分")
    difficulty_ratio: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, comment="难度配比 JSON，如 {\"easy\":0.5,\"medium\":0.3,\"hard\":0.2}"
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="试卷说明")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    assessment: Mapped[Optional["Assessment"]] = relationship("Assessment", back_populates="papers", lazy="noload")
    questions: Mapped[List["PaperQuestion"]] = relationship(
        "PaperQuestion", back_populates="paper", cascade="all, delete-orphan", lazy="noload"
    )
    tasks: Mapped[List["AssessmentTask"]] = relationship("AssessmentTask", back_populates="paper", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AssessmentPaper {self.id} {self.name}>"


class PaperQuestion(Base, TimestampMixin):
    """试卷-题目关联（题序、卷面分值）。"""

    __tablename__ = "paper_questions"
    __table_args__ = (
        UniqueConstraint("paper_id", "question_id", name="uq_paper_questions_paper_question"),
        Index("ix_paper_questions_paper_id", "paper_id"),
        Index("ix_paper_questions_question_id", "question_id"),
        {"comment": "试卷题目关联表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="关联 ID")
    paper_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("assessment_papers.id", ondelete="CASCADE"), nullable=False, comment="试卷 ID"
    )
    question_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, comment="题目 ID"
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="题序（从 1 开始）")
    score: Mapped[float] = mapped_column(Float, nullable=False, default=5, server_default="5", comment="卷面分值")
    section: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="题目分区：单选/多选/综合")

    paper: Mapped["AssessmentPaper"] = relationship("AssessmentPaper", back_populates="questions", lazy="noload")
    question: Mapped["Question"] = relationship("Question", back_populates="paper_links", lazy="joined")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<PaperQuestion paper={self.paper_id} q={self.question_id}>"


class AssessmentTask(Base, AuditMixin):
    """测评任务（下发 → 作答 → 交卷 → 阅卷 → 报告）。"""

    __tablename__ = "assessment_tasks"
    __table_args__ = (
        UniqueConstraint("task_no", name="uq_assessment_tasks_task_no"),
        Index("ix_assessment_tasks_employee_id", "employee_id"),
        Index("ix_assessment_tasks_assessment_id", "assessment_id"),
        Index("ix_assessment_tasks_status", "status"),
        Index("ix_assessment_tasks_assignee", "assignee_id"),
        {"comment": "测评任务表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="任务 ID")
    task_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="任务编号（唯一，如 ASM202601001）")
    assessment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("assessments.id", ondelete="CASCADE"), nullable=False, comment="测评 ID"
    )
    paper_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("assessment_papers.id", ondelete="SET NULL"), nullable=True, comment="试卷 ID"
    )
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, comment="被测人才档案 ID"
    )
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="被测人姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, comment="被测人部门 ID"
    )
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="被测人部门名称（冗余）")
    position_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="被测人岗位 ID")
    assignee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="下发人用户 ID")
    assignee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="下发人姓名（冗余）")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AssessmentTaskStatus.ASSIGNED, server_default=AssessmentTaskStatus.ASSIGNED,
        comment="任务状态：draft/assigned/in_progress/submitted/grading/reported/expired/canceled",
    )
    run_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskStatus.PENDING, server_default=TaskStatus.PENDING,
        comment="执行状态（Agent 调度用）：pending/queued/running/success/failed/timeout",
    )
    start_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="计划开始时间")
    deadline: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="截止时间")
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="交卷时间")
    duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="实际作答耗时（秒）")
    total_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="得分")
    correct_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="答对题数")
    wrong_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="答错题数")
    is_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, comment="是否通过")
    cheat_flag: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否触发异常答题/作弊标记"
    )
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="补考次数")
    agent_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联 Agent 运行 ID")
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    assessment: Mapped["Assessment"] = relationship("Assessment", back_populates="tasks", lazy="noload")
    paper: Mapped[Optional["AssessmentPaper"]] = relationship("AssessmentPaper", back_populates="tasks", lazy="noload")
    employee: Mapped[Optional["Employee"]] = relationship(
        "Employee", foreign_keys=[employee_id], lazy="noload"
    )
    answers: Mapped[List["Answer"]] = relationship(
        "Answer", back_populates="task", cascade="all, delete-orphan", lazy="noload"
    )
    report: Mapped[Optional["AssessmentReport"]] = relationship(
        "AssessmentReport", back_populates="task", uselist=False, cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AssessmentTask {self.id} {self.task_no}>"


class Answer(Base, TimestampMixin):
    """答题明细。"""

    __tablename__ = "answers"
    __table_args__ = (
        UniqueConstraint("task_id", "question_id", name="uq_answers_task_question"),
        Index("ix_answers_task_id", "task_id"),
        Index("ix_answers_question_id", "question_id"),
        {"comment": "答题明细表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="答题 ID")
    task_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("assessment_tasks.id", ondelete="CASCADE"), nullable=False, comment="测评任务 ID"
    )
    question_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, comment="题目 ID"
    )
    employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="应试人人才档案 ID")
    user_answer: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="用户作答内容")
    is_correct: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, comment="是否答对")
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="本题得分")
    full_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="本题满分")
    answer_time_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="作答耗时（秒）")
    dimension: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="考察维度（冗余便于统计）")
    ai_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="AI 评语（主观题）")
    is_graded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否已阅卷")

    task: Mapped["AssessmentTask"] = relationship("AssessmentTask", back_populates="answers", lazy="noload")
    question: Mapped["Question"] = relationship("Question", lazy="joined")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Answer task={self.task_id} q={self.question_id}>"


class AssessmentReport(Base, TimestampMixin):
    """测评报告（总分 / 维度分 / 排名 / AI 研判）。"""

    __tablename__ = "assessment_reports"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_assessment_reports_task_id"),
        Index("ix_assessment_reports_employee_id", "employee_id"),
        Index("ix_assessment_reports_assessment_id", "assessment_id"),
        {"comment": "测评报告表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="报告 ID")
    task_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("assessment_tasks.id", ondelete="CASCADE"), nullable=False, comment="测评任务 ID"
    )
    assessment_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="测评 ID（冗余）")
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, comment="人才档案 ID"
    )
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="被测人姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="部门 ID（冗余）")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称（冗余）")
    total_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="总分")
    full_score: Mapped[float] = mapped_column(Float, nullable=False, default=100, server_default="100", comment="满分")
    score_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="得分率（0-1）")
    grade: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="等级：S/A/B/C/D")
    rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="本次测评排名")
    rank_total: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="参与排名总人数")
    percentile: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="百分位（0-100）")
    dimension_scores: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, comment="维度得分 JSON，如 {\"professional\": 82.5, \"skill\": 76}"
    )
    radar_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="雷达图数据 JSON")
    strengths: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="优势项 JSON 数组")
    weaknesses: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="短板项 JSON 数组")
    ai_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="AI 综合研判（结论）")
    ai_suggestion: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="AI 提升建议")
    fit_positions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="适配岗位建议 JSON 数组")
    train_suggestions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="推荐培训课程 ID JSON 数组")
    followup_json: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, comment="交卷后的下一步：补训计划、不安排或未接上"
    )
    is_ai_generated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1", comment="是否 AI 生成"
    )
    report_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="报告文件地址（PDF/Word）")
    agent_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联 Agent 运行 ID")

    task: Mapped["AssessmentTask"] = relationship("AssessmentTask", back_populates="report", lazy="noload")
    employee: Mapped[Optional["Employee"]] = relationship("Employee", foreign_keys=[employee_id], lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AssessmentReport task={self.task_id} score={self.total_score}>"


__all__ = [
    "Assessment",
    "Question",
    "QuestionOption",
    "AssessmentPaper",
    "PaperQuestion",
    "AssessmentTask",
    "Answer",
    "AssessmentReport",
]

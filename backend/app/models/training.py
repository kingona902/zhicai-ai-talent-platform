# -*- coding: utf-8 -*-
"""培训 / 学习 / 考试模型。

表清单
------
* ``courses``         课程（视频/文档/直播/微课，含章节大纲 JSON）
* ``course_chapters`` 课程章节（学时、资源、顺序）
* ``learning_plans``  学习计划（个人/岗位/部门级，含周期与目标）
* ``learning_tasks``  学习任务（计划下的具体课程任务，含截止与状态）
* ``learning_records``学习记录（学时、进度、完成情况，学习轨迹）
* ``exams``           课程考试/考核（试卷关联）
* ``exam_records``    考试记录（成绩、通过情况）
"""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    Date,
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
    CourseType,
    DifficultyLevel,
    LearningStatus,
    TaskStatus,
    TimestampMixin,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.models.employee import Employee
    from app.models.user import Department, Position, User


class Course(Base, AuditMixin):
    """课程。"""

    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("code", name="uq_courses_code"),
        Index("ix_courses_category", "category"),
        Index("ix_courses_course_type", "course_type"),
        Index("ix_courses_level", "difficulty"),
        Index("ix_courses_status", "status"),
        {"comment": "课程表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="课程 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="课程编码（唯一，如 CRS2026001）")
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="课程名称")
    subtitle: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="副标题")
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="professional", server_default="professional",
        comment="课程分类：professional(专业)/management(管理)/digital(数字化)/general(通用)/compliance(合规)",
    )
    course_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CourseType.VIDEO, server_default=CourseType.VIDEO,
        comment="课程形式：video/document/live/mixed/micro/practice",
    )
    difficulty: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DifficultyLevel.INTERMEDIATE, server_default=DifficultyLevel.INTERMEDIATE,
        comment="难度：beginner/intermediate/advanced/expert",
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="课程简介（可用于 RAG 切片）")
    objective: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="学习目标")
    outline: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="课程大纲 JSON 数组")
    cover_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="封面图 URL")
    lecturer: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="讲师姓名")
    lecturer_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="讲师头衔")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60, server_default="60", comment="总时长（分钟）")
    chapter_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="章节数")
    credit: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1", comment="学分")
    related_skills: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="关联技能 JSON 数组")
    target_levels: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="适用职级 JSON 数组")
    dimension: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="提升能力维度")
    enroll_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="报名人数")
    complete_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="完成人数")
    avg_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均考核分")
    rating: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="课程评分（0-5）")
    is_recommended: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否推荐课程"
    )
    is_mandatory: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否必修"
    )
    publish_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="发布日期")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="创建人用户 ID")

    chapters: Mapped[List["CourseChapter"]] = relationship(
        "CourseChapter", back_populates="course", cascade="all, delete-orphan", lazy="noload"
    )
    learning_tasks: Mapped[List["LearningTask"]] = relationship("LearningTask", back_populates="course", lazy="noload")
    learning_records: Mapped[List["LearningRecord"]] = relationship("LearningRecord", back_populates="course", lazy="noload")
    exams: Mapped[List["Exam"]] = relationship("Exam", back_populates="course", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Course {self.id} {self.title}>"


class CourseChapter(Base, TimestampMixin):
    """课程章节（学时/资源/顺序）。"""

    __tablename__ = "course_chapters"
    __table_args__ = (
        UniqueConstraint("course_id", "sort_order", name="uq_course_chapters_course_order"),
        Index("ix_course_chapters_course_id", "course_id"),
        {"comment": "课程章节表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="章节 ID")
    course_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, comment="课程 ID"
    )
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="章节标题")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="章节顺序")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15, server_default="15", comment="章节时长（分钟）")
    resource_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="video", server_default="video", comment="资源类型：video/doc/live/exercise"
    )
    resource_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="资源地址")
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="章节正文/讲义（可用于 RAG）")
    is_free: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否免费试看")

    course: Mapped["Course"] = relationship("Course", back_populates="chapters", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<CourseChapter {self.sort_order} {self.title}>"


class LearningPlan(Base, AuditMixin):
    """学习计划（个人 / 岗位 / 部门级培养方案）。"""

    __tablename__ = "learning_plans"
    __table_args__ = (
        UniqueConstraint("code", name="uq_learning_plans_code"),
        Index("ix_learning_plans_employee_id", "employee_id"),
        Index("ix_learning_plans_dept_id", "dept_id"),
        Index("ix_learning_plans_status", "status"),
        {"comment": "学习计划表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="计划 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="计划编号（唯一，如 PLN2026001）")
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="计划名称")
    plan_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="personal", server_default="personal",
        comment="计划类型：personal(个人)/position(岗位)/dept(部门)/onboarding(新人)/succession(梯队)",
    )
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=True, comment="目标人才档案 ID"
    )
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="目标人才姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, comment="目标部门 ID"
    )
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="目标部门名称（冗余）")
    position_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="目标岗位 ID")
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ai_agent", server_default="ai_agent",
        comment="计划来源：ai_agent(智能培训 Agent)/assessment(测评驱动)/manual(手工)/annual(年度)",
    )
    purpose: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="培养目的 / 能力缺口说明")
    gap_analysis: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="能力缺口分析 JSON")
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="计划开始日期")
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="计划结束日期")
    total_courses: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="课程总数")
    finished_courses: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="已完成课程数")
    total_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="计划总学时（分钟）")
    learned_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="已学学时（分钟）")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="整体进度百分比 0-100")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=LearningStatus.NOT_STARTED, server_default=LearningStatus.NOT_STARTED,
        comment="状态：not_started/learning/completed/failed/overdue/waived",
    )
    agent_run_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="生成该计划的 Agent 运行 ID")
    ai_suggestion: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="AI 培养建议")
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    employee: Mapped[Optional["Employee"]] = relationship("Employee", foreign_keys=[employee_id], lazy="noload")
    department: Mapped[Optional["Department"]] = relationship("Department", foreign_keys=[dept_id], lazy="noload")
    tasks: Mapped[List["LearningTask"]] = relationship(
        "LearningTask", back_populates="plan", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<LearningPlan {self.id} {self.title}>"


class LearningTask(Base, AuditMixin):
    """学习任务（计划下的具体课程任务）。"""

    __tablename__ = "learning_tasks"
    __table_args__ = (
        UniqueConstraint("task_no", name="uq_learning_tasks_task_no"),
        Index("ix_learning_tasks_plan_id", "plan_id"),
        Index("ix_learning_tasks_employee_id", "employee_id"),
        Index("ix_learning_tasks_course_id", "course_id"),
        Index("ix_learning_tasks_status", "status"),
        {"comment": "学习任务表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="学习任务 ID")
    task_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="任务编号（唯一）")
    plan_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("learning_plans.id", ondelete="CASCADE"), nullable=True, comment="所属计划 ID"
    )
    course_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, comment="课程 ID"
    )
    course_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="课程名称（冗余）")
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=True, comment="目标人才档案 ID"
    )
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="目标人才姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="部门 ID（冗余）")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="任务顺序")
    priority: Mapped[str] = mapped_column(
        String(16), nullable=False, default="normal", server_default="normal", comment="优先级：low/normal/high/urgent"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=LearningStatus.NOT_STARTED, server_default=LearningStatus.NOT_STARTED,
        comment="状态：not_started/learning/completed/failed/overdue/waived",
    )
    run_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskStatus.PENDING, server_default=TaskStatus.PENDING,
        comment="Agent 调度状态",
    )
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="开始日期")
    deadline: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="截止日期")
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="完成时间")
    required_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="要求学时（分钟）")
    learned_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="已学学时（分钟）")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="进度 0-100")
    is_mandatory: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否必修")
    exam_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否需考试")
    remind_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="提醒次数")
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    plan: Mapped[Optional["LearningPlan"]] = relationship("LearningPlan", back_populates="tasks", lazy="noload")
    course: Mapped["Course"] = relationship("Course", back_populates="learning_tasks", lazy="noload")
    employee: Mapped[Optional["Employee"]] = relationship("Employee", foreign_keys=[employee_id], lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<LearningTask {self.id} {self.task_no}>"


class LearningRecord(Base, TimestampMixin):
    """学习记录（学时轨迹，用于成长台账与趋势分析）。"""

    __tablename__ = "learning_records"
    __table_args__ = (
        Index("ix_learning_records_employee_id", "employee_id"),
        Index("ix_learning_records_course_id", "course_id"),
        Index("ix_learning_records_task_id", "task_id"),
        Index("ix_learning_records_study_date", "study_date"),
        {"comment": "学习记录表（学时轨迹）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="学习记录 ID")
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=True, comment="人才档案 ID"
    )
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="人才姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="部门 ID（冗余）")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称（冗余）")
    course_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("courses.id", ondelete="SET NULL"), nullable=True, comment="课程 ID"
    )
    course_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="课程名称（冗余）")
    task_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="学习任务 ID")
    chapter_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="章节 ID")
    study_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="学习日期（时序统计维度）")
    start_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开始学习时间")
    end_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="结束学习时间")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="本次学时（分钟）")
    progress_before: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="学习前进度 %")
    progress_after: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="学习后进度 %")
    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="本次是否完成课程")
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="课后练习/考试得分")
    device: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="学习设备：pc/mobile")
    is_valid: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1", comment="是否有效学时（防挂机刷课）"
    )
    invalid_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="无效原因")

    employee: Mapped[Optional["Employee"]] = relationship("Employee", foreign_keys=[employee_id], lazy="noload")
    course: Mapped[Optional["Course"]] = relationship("Course", back_populates="learning_records", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<LearningRecord emp={self.employee_id} course={self.course_id}>"


class Exam(Base, AuditMixin):
    """课程考试 / 考核。"""

    __tablename__ = "exams"
    __table_args__ = (
        UniqueConstraint("code", name="uq_exams_code"),
        Index("ix_exams_course_id", "course_id"),
        {"comment": "考试表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="考试 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="考试编码（唯一）")
    title: Mapped[str] = mapped_column(String(128), nullable=False, comment="考试名称")
    course_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("courses.id", ondelete="SET NULL"), nullable=True, comment="关联课程 ID"
    )
    paper_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("assessment_papers.id", ondelete="SET NULL"), nullable=True, comment="关联试卷 ID"
    )
    exam_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="course", server_default="course",
        comment="考试类型：course(课后)/final(结业)/cert(认证)",
    )
    question_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="题目数")
    total_score: Mapped[float] = mapped_column(Float, nullable=False, default=100, server_default="100", comment="总分")
    pass_score: Mapped[float] = mapped_column(Float, nullable=False, default=60, server_default="60", comment="合格分")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30", comment="考试时长")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=2, server_default="2", comment="最大尝试次数")
    start_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开放开始时间")
    end_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开放结束时间")
    participant_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="参考人数")
    pass_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="通过人数")
    pass_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="通过率（0-1）")
    avg_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均分")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="考试说明")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    course: Mapped[Optional["Course"]] = relationship("Course", back_populates="exams", lazy="noload")
    records: Mapped[List["ExamRecord"]] = relationship(
        "ExamRecord", back_populates="exam", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Exam {self.id} {self.title}>"


class ExamRecord(Base, AuditMixin):
    """考试记录（成绩、通过情况）。"""

    __tablename__ = "exam_records"
    __table_args__ = (
        Index("ix_exam_records_exam_id", "exam_id"),
        Index("ix_exam_records_employee_id", "employee_id"),
        Index("ix_exam_records_exam_time", "exam_time"),
        {"comment": "考试记录表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="考试记录 ID")
    exam_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, comment="考试 ID"
    )
    exam_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="考试名称（冗余）")
    course_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="课程 ID（冗余）")
    course_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="课程名称（冗余）")
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=True, comment="人才档案 ID"
    )
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="人才姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="部门 ID（冗余）")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称（冗余）")
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="第几次尝试")
    score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="得分")
    full_score: Mapped[float] = mapped_column(Float, nullable=False, default=100, server_default="100", comment="满分")
    is_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否通过")
    exam_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="考试时间（时序维度）")
    duration_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="用时（秒）")
    wrong_questions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="错题 ID JSON 数组")
    certificate_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="证书编号")

    exam: Mapped["Exam"] = relationship("Exam", back_populates="records", lazy="noload")
    employee: Mapped[Optional["Employee"]] = relationship("Employee", foreign_keys=[employee_id], lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ExamRecord exam={self.exam_id} emp={self.employee_id} score={self.score}>"


__all__ = ["Course", "CourseChapter", "LearningPlan", "LearningTask", "LearningRecord", "Exam", "ExamRecord"]

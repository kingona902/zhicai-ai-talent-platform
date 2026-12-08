# -*- coding: utf-8 -*-
"""人才档案 / 简历 / 标签 / 画像模型。

表清单
------
* ``employees``        人才档案（核心主数据，字段名对 schemas/api 层稳定）
* ``resume_files``     简历文件（原始上传件 + 解析结果）
* ``talent_tags``      人才标签字典（技能/能力/素质/特质多级标签体系）
* ``employee_tags``    人才-标签关联（含标签权重、来源）
* ``talent_profiles``  人才画像（多维度评分 JSON + 向量摘要）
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
from app.models.mixins import AuditMixin, EmployeeStatus, TimestampMixin

if TYPE_CHECKING:  # pragma: no cover
    from app.models.user import Department, Position, User


class Employee(Base, AuditMixin):
    """人才档案（员工主数据 + 人才画像基础字段）。

    字段稳定约定（schemas/api 层按此对齐）：
        id, employee_no, name, gender, birth_date, age, phone, email,
        dept_id, position_id, level, education, school, major,
        hire_date, work_years, company_years(司龄), performance, potential,
        nine_box, status, skills(JSON), tags(JSON), salary, manager_id,
        avatar, summary, is_key_talent, source, resume_file_id, user_id
    """

    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("employee_no", name="uq_employees_employee_no"),
        Index("ix_employees_dept_id", "dept_id"),
        Index("ix_employees_position_id", "position_id"),
        Index("ix_employees_status", "status"),
        Index("ix_employees_level", "level"),
        Index("ix_employees_education", "education"),
        Index("ix_employees_performance", "performance"),
        Index("ix_employees_potential", "potential"),
        Index("ix_employees_hire_date", "hire_date"),
        Index("ix_employees_dept_status", "dept_id", "status"),
        {"comment": "人才档案表（员工主数据 + 画像基础字段）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="人才档案 ID")
    employee_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="工号（唯一）")
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True, comment="姓名")
    gender: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="性别：male/female/other")
    birth_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="出生日期")
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="年龄（冗余便于统计）")
    phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="手机号")
    email: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="邮箱")
    id_card_masked: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="身份证号（脱敏存储）")
    avatar: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="头像 URL")

    # ------------------------------ 组织归属 ------------------------------
    dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, comment="所属部门 ID"
    )
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称（冗余）")
    position_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="SET NULL"), nullable=True, comment="岗位 ID"
    )
    position_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="岗位名称（冗余）")
    manager_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="直属上级（人才档案 ID）")
    manager_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="直属上级姓名（冗余）")
    work_location: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="工作地点")

    # ------------------------------ 任职信息 ------------------------------
    level: Mapped[str] = mapped_column(
        String(8), nullable=False, default="P5", server_default="P5", comment="职级：P4-P9 / M1-M3"
    )
    job_family: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="职位族")
    employment_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="full_time", server_default="full_time",
        comment="用工类型：full_time/part_time/intern/outsourced",
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=EmployeeStatus.ACTIVE, server_default=EmployeeStatus.ACTIVE,
        comment="在职状态：active/probation/leave/resigned/retired/transferred",
    )
    hire_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="入职日期")
    regular_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="转正日期")
    leave_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="离职日期")
    leave_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="离职原因")
    work_years: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0", comment="总工作年限")
    company_years: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0", comment="司龄（年）")
    previous_company: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="上一家单位")
    salary: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="当前月薪（元）")

    # ------------------------------ 教育背景 ------------------------------
    education: Mapped[str] = mapped_column(
        String(32), nullable=False, default="bachelor", server_default="bachelor",
        comment="最高学历：high_school/college/bachelor/master/doctor/other",
    )
    school: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="毕业院校")
    major: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="所学专业")

    # ------------------------------ 人才评价 ------------------------------
    performance: Mapped[str] = mapped_column(
        String(8), nullable=False, default="B", server_default="B", comment="最新绩效等级：S/A/B/C/D"
    )
    performance_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="绩效分数（0-100）")
    potential: Mapped[str] = mapped_column(
        String(16), nullable=False, default="medium", server_default="medium", comment="潜力评级：high/medium/low"
    )
    potential_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="潜力分数（0-100）")
    nine_box: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="九宫格分类：star/future_star/core_talent/...")
    competency_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="综合能力得分（0-100）")
    engagement_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="敬业度/稳定性得分（0-100）")
    is_key_talent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否关键人才（梯队储备）"
    )
    is_high_potential: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否高潜人才"
    )
    succession_ready: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True, comment="继任准备度：ready_1y/ready_2y/ready_3y/not_ready"
    )

    # ------------------------------ 技能 / 标签 ------------------------------
    skills: Mapped[Optional[list]] = mapped_column(
        JSON, nullable=True, comment="技能列表，JSON 数组，如 [\"Python\",\"数据建模\"]"
    )
    skill_levels: Mapped[Optional[dict]] = mapped_column(
        JSON, nullable=True, comment="技能熟练度，JSON 对象，如 {\"Python\": 4}"
    )
    tags: Mapped[Optional[list]] = mapped_column(
        JSON, nullable=True, comment="人才标签列表（冗余自 employee_tags，便于检索展示）"
    )
    certificates: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="证书列表，JSON 数组")
    languages: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="语言能力，JSON 数组")
    project_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="参与项目数")
    achievement: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="主要业绩 / 项目成果")
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="人才画像摘要（AI 生成）")
    self_intro: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="自我评价 / 个人简介")

    # ------------------------------ 其他 ------------------------------
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="seed", server_default="seed",
        comment="数据来源：seed/import/resume_parse/manual",
    )
    resume_file_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("resume_files.id", ondelete="SET NULL"), nullable=True, comment="主简历文件 ID"
    )
    last_assess_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="最近一次测评时间")
    last_train_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="最近一次培训时间")
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    # ------------------------------ 关系 ------------------------------
    department: Mapped[Optional["Department"]] = relationship(
        "Department", foreign_keys=[dept_id], lazy="joined"
    )
    position: Mapped[Optional["Position"]] = relationship(
        "Position", foreign_keys=[position_id], back_populates="employees", lazy="joined"
    )
    user: Mapped[Optional["User"]] = relationship(
        "User", foreign_keys="User.employee_id", back_populates="employee", lazy="noload", uselist=False
    )
    resume_files: Mapped[List["ResumeFile"]] = relationship(
        "ResumeFile", back_populates="employee", foreign_keys="ResumeFile.employee_id", lazy="noload"
    )
    tag_links: Mapped[List["EmployeeTag"]] = relationship(
        "EmployeeTag", back_populates="employee", cascade="all, delete-orphan", lazy="noload"
    )
    profile: Mapped[Optional["TalentProfile"]] = relationship(
        "TalentProfile", back_populates="employee", uselist=False, cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Employee {self.id} {self.name}>"


class ResumeFile(Base, AuditMixin):
    """简历文件（支持多格式 + AI 解析结果留存）。"""

    __tablename__ = "resume_files"
    __table_args__ = (
        Index("ix_resume_files_employee_id", "employee_id"),
        Index("ix_resume_files_parse_status", "parse_status"),
        {"comment": "简历文件表（原始件 + 解析结果）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="简历文件 ID")
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, comment="关联人才档案 ID"
    )
    candidate_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="候选人姓名（解析/录入）")
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, comment="原始文件名")
    file_path: Mapped[str] = mapped_column(String(500), nullable=False, comment="存储路径（本地/对象存储 Key）")
    file_ext: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="扩展名：pdf/docx/png")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="文件大小（字节）")
    file_md5: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True, comment="文件 MD5（查重）")
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="upload", server_default="upload",
        comment="来源：upload/email/third_party/scan",
    )
    parse_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending",
        comment="解析状态：pending/parsing/success/failed",
    )
    parse_engine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="解析引擎：langchain/docx/pdf/ocr")
    parsed_content: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="解析后的纯文本正文")
    parsed_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="结构化解析结果（姓名/学历/技能等）")
    parse_error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="解析失败原因")
    parse_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="解析置信度（0-1）")
    is_duplicated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否疑似重复简历"
    )
    duplicate_of_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="重复指向的简历 ID")
    embedding_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="向量库主键（Milvus PK）")
    uploaded_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="上传人用户 ID")

    employee: Mapped[Optional["Employee"]] = relationship(
        "Employee", back_populates="resume_files", foreign_keys=[employee_id], lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ResumeFile {self.id} {self.file_name}>"


class TalentTag(Base, TimestampMixin):
    """人才标签字典（多级标签体系：专业技能/能力素质/性格特质/职业倾向）。"""

    __tablename__ = "talent_tags"
    __table_args__ = (
        UniqueConstraint("code", name="uq_talent_tags_code"),
        Index("ix_talent_tags_category", "category"),
        Index("ix_talent_tags_parent", "parent_id"),
        {"comment": "人才标签字典表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="标签 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="标签编码（唯一）")
    name: Mapped[str] = mapped_column(String(64), nullable=False, index=True, comment="标签名称")
    category: Mapped[str] = mapped_column(
        String(32), nullable=False, default="skill", server_default="skill",
        comment="标签分类：skill(专业技能)/competency(能力素质)/personality(性格特质)/career(职业倾向)/other",
    )
    parent_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("talent_tags.id", ondelete="SET NULL"), nullable=True, comment="父标签 ID"
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="标签层级")
    color: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="展示颜色，如 #1677ff")
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="标签说明")
    is_ai_generated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否 AI 自动生成标签"
    )
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="被引用次数")

    employee_links: Mapped[List["EmployeeTag"]] = relationship(
        "EmployeeTag", back_populates="tag", cascade="all, delete-orphan", lazy="noload"
    )
    children: Mapped[List["TalentTag"]] = relationship(
        "TalentTag", back_populates="parent", lazy="noload"
    )
    parent: Mapped[Optional["TalentTag"]] = relationship(
        "TalentTag", back_populates="children", remote_side=[id], lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TalentTag {self.id} {self.name}>"


class EmployeeTag(Base, TimestampMixin):
    """人才-标签关联（含权重与来源，支撑标签画像与语义检索）。"""

    __tablename__ = "employee_tags"
    __table_args__ = (
        UniqueConstraint("employee_id", "tag_id", name="uq_employee_tags_employee_tag"),
        Index("ix_employee_tags_tag_id", "tag_id"),
        {"comment": "人才-标签关联表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="关联 ID")
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, comment="人才档案 ID"
    )
    tag_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("talent_tags.id", ondelete="CASCADE"), nullable=False, comment="标签 ID"
    )
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0, server_default="1", comment="标签权重（0-1）")
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="seed", server_default="seed",
        comment="标签来源：seed/resume_parse/assessment/manual/ai",
    )
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="AI 标注置信度（0-1）")

    employee: Mapped["Employee"] = relationship("Employee", back_populates="tag_links", lazy="noload")
    tag: Mapped["TalentTag"] = relationship("TalentTag", back_populates="employee_links", lazy="joined")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<EmployeeTag emp={self.employee_id} tag={self.tag_id}>"


class TalentProfile(Base, TimestampMixin):
    """人才画像（多维度雷达分 + 向量摘要 + AI 研判结论）。"""

    __tablename__ = "talent_profiles"
    __table_args__ = (
        UniqueConstraint("employee_id", name="uq_talent_profiles_employee_id"),
        Index("ix_talent_profiles_updated", "updated_at"),
        {"comment": "人才画像表（多维能力画像）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="画像 ID")
    employee_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, comment="人才档案 ID"
    )
    # 九维能力雷达（0-100）
    professional_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="专业知识得分")
    skill_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="专业技能得分")
    management_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="管理能力得分")
    communication_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="沟通协作得分")
    innovation_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="创新思维得分")
    execution_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="执行落地得分")
    learning_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="学习成长得分")
    digital_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="数字化素养得分")
    ethics_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="职业素养得分")
    # 汇总
    overall_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="综合得分")
    dimension_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="完整维度分 JSON（含自定义维度）")
    strengths: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="优势项（AI 生成）JSON 数组")
    weaknesses: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="短板项（AI 生成）JSON 数组")
    fit_positions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="适配岗位建议 JSON 数组")
    develop_suggestion: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="发展建议（AI 生成）")
    summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="画像摘要")
    embedding_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="画像向量库主键")
    embedding_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="用于向量化的画像文本")
    model_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="画像生成模型版本")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="画像版本号")

    employee: Mapped["Employee"] = relationship("Employee", back_populates="profile", lazy="noload")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TalentProfile emp={self.employee_id} overall={self.overall_score}>"


__all__ = ["Employee", "ResumeFile", "TalentTag", "EmployeeTag", "TalentProfile"]

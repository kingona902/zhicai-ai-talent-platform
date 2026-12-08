# -*- coding: utf-8 -*-
"""ORM 公共基类、枚举常量与可复用 Mixin。

本模块是 models / db 层的公共底座，不依赖任何业务模型，避免循环导入。

枚举约定
--------
* 所有等级 / 状态字段统一使用 **字符串** 存储（VARCHAR），并在本模块集中定义常量，
  避免使用数据库原生 ENUM（便于 SQLite / MySQL / PgSQL 三库迁移）。
* 前端展示用中文，落库用英文码值，映射关系见 :data:`LABELS_CN`。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import Boolean, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

# ---------------------------------------------------------------------------
# 枚举常量（字符串码值）
# ---------------------------------------------------------------------------

#: 用户状态
class UserStatus:
    ACTIVE = "active"
    DISABLED = "disabled"
    LOCKED = "locked"
    PENDING = "pending"

    ALL = (ACTIVE, DISABLED, LOCKED, PENDING)


#: 通用启用/停用状态
class CommonStatus:
    ENABLED = "enabled"
    DISABLED = "disabled"
    DRAFT = "draft"
    ARCHIVED = "archived"

    ALL = (ENABLED, DISABLED, DRAFT, ARCHIVED)


#: 人才档案状态
class EmployeeStatus:
    ACTIVE = "active"  # 在职
    PROBATION = "probation"  # 试用期
    LEAVE = "leave"  # 休假/停薪留职
    RESIGNED = "resigned"  # 离职
    RETIRED = "retired"  # 退休
    TRANSFERRED = "transferred"  # 调出

    ALL = (ACTIVE, PROBATION, LEAVE, RESIGNED, RETIRED, TRANSFERRED)
    #: 计入「在册人才」的状态
    IN_SERVICE = (ACTIVE, PROBATION, LEAVE)


#: 学历
class Education:
    HIGH_SCHOOL = "high_school"
    COLLEGE = "college"  # 大专
    BACHELOR = "bachelor"  # 本科
    MASTER = "master"  # 硕士
    DOCTOR = "doctor"  # 博士
    OTHER = "other"

    ALL = (HIGH_SCHOOL, COLLEGE, BACHELOR, MASTER, DOCTOR, OTHER)
    #: 学历排序权重（用于统计本科及以上占比等）
    RANK = {HIGH_SCHOOL: 1, COLLEGE: 2, BACHELOR: 3, MASTER: 4, DOCTOR: 5, OTHER: 0}


#: 职级（P 序列专业 / M 序列管理）
class JobLevel:
    P4, P5, P6, P7, P8, P9 = "P4", "P5", "P6", "P7", "P8", "P9"
    M1, M2, M3 = "M1", "M2", "M3"

    PROFESSIONAL = (P4, P5, P6, P7, P8, P9)
    MANAGEMENT = (M1, M2, M3)
    ALL = PROFESSIONAL + MANAGEMENT


#: 绩效等级
class PerformanceLevel:
    S = "S"  # 卓越
    A = "A"  # 优秀
    B = "B"  # 良好
    C = "C"  # 待改进
    D = "D"  # 不合格

    ALL = (S, A, B, C, D)
    SCORE = {S: 5, A: 4, B: 3, C: 2, D: 1}


#: 潜力评级（九宫格纵轴）
class PotentialLevel:
    HIGH = "high"  # 高潜
    MEDIUM = "medium"  # 中潜
    LOW = "low"  # 稳定

    ALL = (HIGH, MEDIUM, LOW)


#: 九宫格人才分类（绩效 x 潜力）
class NineBoxType:
    STAR = "star"  # 超级明星（高绩效高潜力）
    FUTURE_STAR = "future_star"  # 未来之星
    CORE_TALENT = "core_talent"  # 核心骨干
    HIGH_PRO = "high_pro"  # 高绩效专家
    BACKBONE = "backbone"  # 中坚力量
    POTENTIAL = "potential"  # 潜力新人
    IMPROVE = "improve"  # 待提升
    OBSERVE = "observe"  # 需关注
    RISK = "risk"  # 待淘汰

    ALL = (STAR, FUTURE_STAR, CORE_TALENT, HIGH_PRO, BACKBONE, POTENTIAL, IMPROVE, OBSERVE, RISK)


#: 通用任务状态（测评任务 / 匹配任务 / 学习任务 / Agent 运行等）
class TaskStatus:
    PENDING = "pending"  # 待处理
    QUEUED = "queued"  # 已入队
    RUNNING = "running"  # 执行中
    SUCCESS = "success"  # 成功
    FAILED = "failed"  # 失败
    CANCELED = "canceled"  # 已取消
    TIMEOUT = "timeout"  # 超时
    PAUSED = "paused"  # 挂起（等待人工介入）
    ARCHIVED = "archived"  # 归档

    ALL = (PENDING, QUEUED, RUNNING, SUCCESS, FAILED, CANCELED, TIMEOUT, PAUSED, ARCHIVED)
    FINISHED = (SUCCESS, FAILED, CANCELED, TIMEOUT, ARCHIVED)


#: 测评试卷 / 题目类型
class QuestionType:
    SINGLE = "single"  # 单选
    MULTIPLE = "multiple"  # 多选
    JUDGE = "judge"  # 判断
    BLANK = "blank"  # 填空
    SUBJECTIVE = "subjective"  # 简答
    SCALE = "scale"  # 量表/情景
    CODE = "code"  # 编程题

    ALL = (SINGLE, MULTIPLE, JUDGE, BLANK, SUBJECTIVE, SCALE, CODE)
    OBJECTIVE = (SINGLE, MULTIPLE, JUDGE, BLANK)


#: 测评维度（能力项）
class CompetencyDimension:
    PROFESSIONAL = "professional"  # 专业知识
    SKILL = "skill"  # 专业技能
    MANAGEMENT = "management"  # 管理能力
    COMMUNICATION = "communication"  # 沟通协作
    INNOVATION = "innovation"  # 创新思维
    EXECUTION = "execution"  # 执行落地
    LEARNING = "learning"  # 学习成长
    DIGITAL = "digital"  # 数字化素养
    ETHICS = "ethics"  # 职业素养

    ALL = (PROFESSIONAL, SKILL, MANAGEMENT, COMMUNICATION, INNOVATION, EXECUTION, LEARNING, DIGITAL, ETHICS)


#: 测评任务状态（业务态）
class AssessmentTaskStatus:
    DRAFT = "draft"
    ASSIGNED = "assigned"  # 已下发
    IN_PROGRESS = "in_progress"  # 作答中
    SUBMITTED = "submitted"  # 已交卷
    GRADING = "grading"  # 阅卷中
    REPORTED = "reported"  # 报告已生成
    EXPIRED = "expired"  # 已超时
    CANCELED = "canceled"

    ALL = (DRAFT, ASSIGNED, IN_PROGRESS, SUBMITTED, GRADING, REPORTED, EXPIRED, CANCELED)


#: 岗位需求状态
class JobRequirementStatus:
    DRAFT = "draft"  # 草稿
    PUBLISHED = "published"  # 已发布（招聘中）
    MATCHING = "matching"  # 匹配中
    INTERVIEWING = "interviewing"  # 面试中
    OFFERED = "offered"  # 已发 Offer
    FILLED = "filled"  # 已完成
    CLOSED = "closed"  # 已关闭
    PAUSED = "paused"  # 暂停

    ALL = (DRAFT, PUBLISHED, MATCHING, INTERVIEWING, OFFERED, FILLED, CLOSED, PAUSED)
    OPEN = (PUBLISHED, MATCHING, INTERVIEWING, OFFERED)


#: 招聘紧急程度
class UrgencyLevel:
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"

    ALL = (LOW, NORMAL, HIGH, URGENT)


#: 匹配结果状态
class MatchStatus:
    RECOMMENDED = "recommended"  # 推荐
    CONTACTED = "contacted"  # 已联系
    INTERVIEW = "interview"  # 面试中
    OFFER = "offer"  # 已发 Offer
    REJECTED = "rejected"  # 已淘汰
    HIRED = "hired"  # 已录用
    WITHDRAWN = "withdrawn"  # 候选人放弃

    ALL = (RECOMMENDED, CONTACTED, INTERVIEW, OFFER, REJECTED, HIRED, WITHDRAWN)


#: 课程类型
class CourseType:
    VIDEO = "video"
    DOCUMENT = "document"
    LIVE = "live"
    MIXED = "mixed"
    MICRO = "micro"  # 微课
    PRACTICE = "practice"  # 实训

    ALL = (VIDEO, DOCUMENT, LIVE, MIXED, MICRO, PRACTICE)


#: 课程难度
class DifficultyLevel:
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    EXPERT = "expert"

    ALL = (BEGINNER, INTERMEDIATE, ADVANCED, EXPERT)


#: 学习进度状态
class LearningStatus:
    NOT_STARTED = "not_started"
    LEARNING = "learning"
    COMPLETED = "completed"
    FAILED = "failed"  # 考核未通过
    OVERDUE = "overdue"  # 逾期
    WAIVED = "waived"  # 免修

    ALL = (NOT_STARTED, LEARNING, COMPLETED, FAILED, OVERDUE, WAIVED)


#: 知识库类型与文档类型
class KnowledgeBaseType:
    POLICY = "policy"  # 制度
    POSITION = "position"  # 岗位说明书
    TRAINING = "training"  # 培训课件
    RESUME = "resume"  # 简历库
    PROJECT = "project"  # 项目案例
    STANDARD = "standard"  # 测评标准
    OTHER = "other"

    ALL = (POLICY, POSITION, TRAINING, RESUME, PROJECT, STANDARD, OTHER)


class DocType:
    PDF = "pdf"
    DOCX = "docx"
    XLSX = "xlsx"
    TXT = "txt"
    MD = "md"
    HTML = "html"
    IMAGE = "image"

    ALL = (PDF, DOCX, XLSX, TXT, MD, HTML, IMAGE)


#: 知识库可见范围（权限隔离）
class VisibilityScope:
    PUBLIC = "public"  # 全员
    HR = "hr"  # HR 与管理员
    MANAGER = "manager"  # 管理者及以上
    ADMIN = "admin"  # 仅管理员
    PRIVATE = "private"  # 仅创建者

    ALL = (PUBLIC, HR, MANAGER, ADMIN, PRIVATE)


#: 消息角色（对话）
class MessageRole:
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"

    ALL = (SYSTEM, USER, ASSISTANT, TOOL)


#: 会话状态
class SessionStatus:
    ACTIVE = "active"
    ARCHIVED = "archived"
    CLOSED = "closed"

    ALL = (ACTIVE, ARCHIVED, CLOSED)


#: Agent 类型（五大智能体）
class AgentType:
    RESUME_PARSE = "resume_parse"  # 人才档案解析
    ASSESSMENT = "assessment"  # 人才测评分析
    MATCHING = "matching"  # 岗位人才匹配
    TRAINING = "training"  # 智能培训赋能
    DECISION = "decision"  # 人才数据决策

    ALL = (RESUME_PARSE, ASSESSMENT, MATCHING, TRAINING, DECISION)
    NAMES_CN = {
        RESUME_PARSE: "人才档案解析 Agent",
        ASSESSMENT: "人才测评分析 Agent",
        MATCHING: "岗位人才匹配 Agent",
        TRAINING: "智能培训赋能 Agent",
        DECISION: "人才数据决策 Agent",
    }


#: Skill 触发方式
class TriggerType:
    MANUAL = "manual"  # 手动
    CRON = "cron"  # 定时
    EVENT = "event"  # 事件
    API = "api"  # 接口
    WEBHOOK = "webhook"

    ALL = (MANUAL, CRON, EVENT, API, WEBHOOK)


#: 通知类型与级别
class NotificationType:
    SYSTEM = "system"
    TASK = "task"  # 任务
    ASSESSMENT = "assessment"  # 测评
    TRAINING = "training"  # 培训
    MATCH = "match"  # 匹配
    APPROVAL = "approval"  # 审批
    ALERT = "alert"  # 预警

    ALL = (SYSTEM, TASK, ASSESSMENT, TRAINING, MATCH, APPROVAL, ALERT)


class NotificationLevel:
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"

    ALL = (INFO, SUCCESS, WARNING, ERROR)


#: 导出任务
class ExportType:
    EXCEL = "excel"
    CSV = "csv"
    PDF = "pdf"
    WORD = "word"
    JSON = "json"

    ALL = (EXCEL, CSV, PDF, WORD, JSON)


#: 人才流动类型（时序分析用）
class FlowType:
    IN = "in"  # 入职
    OUT = "out"  # 离职
    TRANSFER = "transfer"  # 内部调动
    PROMOTION = "promotion"  # 晋升
    DEMOTION = "demotion"  # 降级
    INTERNAL_MOVE = "internal_move"  # 换岗

    ALL = (IN, OUT, TRANSFER, PROMOTION, DEMOTION, INTERNAL_MOVE)


#: 中文标签映射（后端返回/报表/日志展示用）
LABELS_CN: Dict[str, str] = {
    # 学历
    Education.HIGH_SCHOOL: "高中",
    Education.COLLEGE: "大专",
    Education.BACHELOR: "本科",
    Education.MASTER: "硕士",
    Education.DOCTOR: "博士",
    Education.OTHER: "其他",
    # 绩效
    PerformanceLevel.S: "卓越",
    PerformanceLevel.A: "优秀",
    PerformanceLevel.B: "良好",
    PerformanceLevel.C: "待改进",
    PerformanceLevel.D: "不合格",
    # 潜力
    PotentialLevel.HIGH: "高潜力",
    PotentialLevel.MEDIUM: "中潜力",
    PotentialLevel.LOW: "稳定型",
    # 状态
    EmployeeStatus.ACTIVE: "在职",
    EmployeeStatus.PROBATION: "试用期",
    EmployeeStatus.LEAVE: "休假",
    EmployeeStatus.RESIGNED: "离职",
    EmployeeStatus.RETIRED: "退休",
    EmployeeStatus.TRANSFERRED: "调出",
    # 任务
    TaskStatus.PENDING: "待处理",
    TaskStatus.QUEUED: "已入队",
    TaskStatus.RUNNING: "执行中",
    TaskStatus.SUCCESS: "成功",
    TaskStatus.FAILED: "失败",
    TaskStatus.CANCELED: "已取消",
    TaskStatus.TIMEOUT: "超时",
    TaskStatus.PAUSED: "待人工介入",
    TaskStatus.ARCHIVED: "已归档",
    # 流动
    FlowType.IN: "入职",
    FlowType.OUT: "离职",
    FlowType.TRANSFER: "调动",
    FlowType.PROMOTION: "晋升",
    FlowType.DEMOTION: "降级",
    FlowType.INTERNAL_MOVE: "换岗",
}


def label_of(value: Optional[str], default: str = "") -> str:
    """取码值对应的中文标签。"""
    if value is None:
        return default
    return LABELS_CN.get(str(value), str(value))


# ---------------------------------------------------------------------------
# Mixin：审计字段
# ---------------------------------------------------------------------------
class TimestampMixin:
    """created_at / updated_at 审计字段（数据库服务端默认值）。"""

    @declared_attr
    def created_at(cls) -> Mapped[datetime]:  # noqa: N805
        return mapped_column(
            DateTime,
            nullable=False,
            server_default=func.now(),
            index=True,
            comment="创建时间",
        )

    @declared_attr
    def updated_at(cls) -> Mapped[datetime]:  # noqa: N805
        return mapped_column(
            DateTime,
            nullable=False,
            server_default=func.now(),
            onupdate=func.now(),
            comment="更新时间",
        )


class SoftDeleteMixin:
    """软删除标记（业务查询默认过滤 ``is_deleted == False``）。"""

    @declared_attr
    def is_deleted(cls) -> Mapped[bool]:  # noqa: N805
        return mapped_column(
            Boolean,
            nullable=False,
            default=False,
            server_default="0",
            index=True,
            comment="是否已删除（软删除标记）",
        )


class AuditMixin(TimestampMixin, SoftDeleteMixin):
    """时间戳 + 软删除 + 操作人（常用组合）。"""

    @declared_attr
    def created_by(cls) -> Mapped[Optional[int]]:  # noqa: N805
        return mapped_column(Integer, nullable=True, index=True, comment="创建人 ID")

    @declared_attr
    def updated_by(cls) -> Mapped[Optional[int]]:  # noqa: N805
        return mapped_column(Integer, nullable=True, comment="最后更新人 ID")


class RemarkMixin:
    """备注字段。"""

    @declared_attr
    def remark(cls) -> Mapped[Optional[str]]:  # noqa: N805
        return mapped_column(String(500), nullable=True, comment="备注说明")


# ---------------------------------------------------------------------------
# 通用常量
# ---------------------------------------------------------------------------
#: 业务编号前缀（种子数据与运行期生成业务单号时使用）
CODE_PREFIX: Dict[str, str] = {
    "employee": "EMP",
    "job_requirement": "JR",
    "assessment": "ASM",
    "paper": "PPR",
    "task": "TSK",
    "course": "CRS",
    "plan": "PLN",
    "knowledge": "KB",
    "doc": "DOC",
    "agent_run": "RUN",
    "match": "MTC",
    "export": "EXP",
}


def now() -> datetime:
    """当前本地时间（应用层默认值使用，数据库侧仍以 server_default 为准）。"""
    return datetime.now()


__all__ = [
    # 状态/枚举类
    "UserStatus",
    "CommonStatus",
    "EmployeeStatus",
    "Education",
    "JobLevel",
    "PerformanceLevel",
    "PotentialLevel",
    "NineBoxType",
    "TaskStatus",
    "QuestionType",
    "CompetencyDimension",
    "AssessmentTaskStatus",
    "JobRequirementStatus",
    "UrgencyLevel",
    "MatchStatus",
    "CourseType",
    "DifficultyLevel",
    "LearningStatus",
    "KnowledgeBaseType",
    "DocType",
    "VisibilityScope",
    "MessageRole",
    "SessionStatus",
    "AgentType",
    "TriggerType",
    "NotificationType",
    "NotificationLevel",
    "ExportType",
    "FlowType",
    # 映射与工具
    "LABELS_CN",
    "label_of",
    "CODE_PREFIX",
    "now",
    # Mixin
    "TimestampMixin",
    "SoftDeleteMixin",
    "AuditMixin",
    "RemarkMixin",
]

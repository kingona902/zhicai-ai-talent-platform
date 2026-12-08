# -*- coding: utf-8 -*-
"""ORM 模型统一导出。

其他模块（schemas / api / ai / seed）统一从本模块导入，避免依赖具体文件布局：

    from app.models import Employee, JobRequirement, ...
    from app.models import Base          # 建表用

表数量（共 50 张）：
    用户组织  user.py          7  (departments, positions, users, roles, permissions,
                                   user_roles, role_permissions, user_departments) -> 8 张
    人才      employee.py      5  (employees, resume_files, talent_tags, employee_tags, talent_profiles)
    测评      assessment.py    8  (assessments, questions, question_options, assessment_papers,
                                   paper_questions, assessment_tasks, answers, assessment_reports)
    匹配      match.py         5  (job_requirements, job_requirement_skills, match_tasks,
                                   match_results, match_feedbacks)
    培训      training.py      7  (courses, course_chapters, learning_plans, learning_tasks,
                                   learning_records, exams, exam_records)
    知识库    knowledge.py     6  (knowledge_bases, knowledge_docs, doc_chunks, chat_sessions,
                                   chat_messages, chat_citations)
    AI 中台   ai.py            11 (agent_runs, agent_steps, skill_defs, skill_flows, skill_flow_nodes,
                                   skill_flow_runs, prompt_templates, model_configs, ai_call_logs,
                                   dify_apps, dify_kb_bindings)
    运维      ops.py           7  (operation_logs, audit_logs, login_logs, notifications,
                                   export_jobs, system_configs, report_templates)
    分析      analytics.py     10 (dim_department, dim_position, dim_employee, dim_date,
                                   fact_talent_metric, fact_assessment_score, fact_learning_progress,
                                   fact_talent_flow, fact_recruit_funnel, agg_kpi_daily)
"""

from __future__ import annotations

# ------------------------------- 基类与枚举 -------------------------------
from app.models.base import Base, metadata_obj
from app.models.mixins import (
    AgentType,
    AssessmentTaskStatus,
    AuditMixin,
    CODE_PREFIX,
    CommonStatus,
    CompetencyDimension,
    CourseType,
    DifficultyLevel,
    DocType,
    Education,
    EmployeeStatus,
    ExportType,
    FlowType,
    JobLevel,
    JobRequirementStatus,
    KnowledgeBaseType,
    LABELS_CN,
    LearningStatus,
    MatchStatus,
    MessageRole,
    NineBoxType,
    NotificationLevel,
    NotificationType,
    PerformanceLevel,
    PotentialLevel,
    QuestionType,
    SessionStatus,
    SoftDeleteMixin,
    TaskStatus,
    TimestampMixin,
    TriggerType,
    UrgencyLevel,
    UserStatus,
    VisibilityScope,
    label_of,
)

# ------------------------------- 用户与组织 -------------------------------
from app.models.user import (
    Department,
    Permission,
    Position,
    Role,
    SmsCode,
    User,
    role_permissions,
    user_departments,
    user_roles,
)

# ------------------------------- 人才档案 -------------------------------
from app.models.employee import (
    Employee,
    EmployeeTag,
    ResumeFile,
    TalentProfile,
    TalentTag,
)

# ------------------------------- 测评 -------------------------------
from app.models.assessment import (
    Answer,
    Assessment,
    AssessmentPaper,
    AssessmentReport,
    AssessmentTask,
    PaperQuestion,
    Question,
    QuestionOption,
)

# ------------------------------- 岗位与匹配 -------------------------------
from app.models.match import (
    JobRequirement,
    JobRequirementSkill,
    MatchFeedback,
    MatchResult,
    MatchTask,
)

# ------------------------------- 培训 -------------------------------
from app.models.training import (
    Course,
    CourseChapter,
    Exam,
    ExamRecord,
    LearningPlan,
    LearningRecord,
    LearningTask,
)

# ------------------------------- 知识库 -------------------------------
from app.models.knowledge import (
    ChatCitation,
    ChatMessage,
    ChatSession,
    DocChunk,
    KnowledgeBase,
    KnowledgeDoc,
)

# ------------------------------- AI 中台 -------------------------------
from app.models.ai import (
    AgentRun,
    AgentStep,
    AiCallLog,
    DifyApp,
    DifyKbBinding,
    ModelConfig,
    PromptTemplate,
    SkillDef,
    SkillFlow,
    SkillFlowNode,
    SkillFlowRun,
)

# ------------------------------- 运维 -------------------------------
from app.models.ops import (
    AuditLog,
    ExportJob,
    LoginLog,
    Notification,
    OperationLog,
    ReportTemplate,
    SchedulerLock,
    SystemConfig,
)

# ------------------------------- 分析宽表 -------------------------------
from app.models.analytics import (
    AggKpiDaily,
    DimDate,
    DimDepartment,
    DimEmployee,
    DimPosition,
    FactAssessmentScore,
    FactLearningProgress,
    FactRecruitFunnel,
    FactTalentFlow,
    FactTalentMetric,
)

#: 主库（业务库）模型：SQLAlchemy 建表与元数据初始化用
MAIN_MODELS = [
    Department, Position, Permission, Role, User, SmsCode,
    Employee, ResumeFile, TalentTag, EmployeeTag, TalentProfile,
    Assessment, Question, QuestionOption, AssessmentPaper, PaperQuestion,
    AssessmentTask, Answer, AssessmentReport,
    JobRequirement, JobRequirementSkill, MatchTask, MatchResult, MatchFeedback,
    Course, CourseChapter, LearningPlan, LearningTask, LearningRecord, Exam, ExamRecord,
    KnowledgeBase, KnowledgeDoc, DocChunk, ChatSession, ChatMessage, ChatCitation,
    AgentRun, AgentStep, SkillDef, SkillFlow, SkillFlowNode, SkillFlowRun,
    PromptTemplate, ModelConfig, AiCallLog, DifyApp, DifyKbBinding,
    OperationLog, AuditLog, LoginLog, Notification, ExportJob, SystemConfig, ReportTemplate,
    SchedulerLock,
]

#: 分析库模型（PgSQL）
ANALYTICS_MODELS = [
    DimDepartment, DimPosition, DimEmployee, DimDate,
    FactTalentMetric, FactAssessmentScore, FactLearningProgress,
    FactTalentFlow, FactRecruitFunnel, AggKpiDaily,
]

#: 全部模型
ALL_MODELS = MAIN_MODELS + ANALYTICS_MODELS

__all__ = [
    # 基类
    "Base",
    "metadata_obj",
    # Mixin
    "TimestampMixin",
    "SoftDeleteMixin",
    "AuditMixin",
    # 用户组织
    "Department",
    "Position",
    "Permission",
    "Role",
    "User",
    "SmsCode",
    "user_roles",
    "role_permissions",
    "user_departments",
    # 人才
    "Employee",
    "ResumeFile",
    "TalentTag",
    "EmployeeTag",
    "TalentProfile",
    # 测评
    "Assessment",
    "Question",
    "QuestionOption",
    "AssessmentPaper",
    "PaperQuestion",
    "AssessmentTask",
    "Answer",
    "AssessmentReport",
    # 匹配
    "JobRequirement",
    "JobRequirementSkill",
    "MatchTask",
    "MatchResult",
    "MatchFeedback",
    # 培训
    "Course",
    "CourseChapter",
    "LearningPlan",
    "LearningTask",
    "LearningRecord",
    "Exam",
    "ExamRecord",
    # 知识库
    "KnowledgeBase",
    "KnowledgeDoc",
    "DocChunk",
    "ChatSession",
    "ChatMessage",
    "ChatCitation",
    # AI
    "AgentRun",
    "AgentStep",
    "SkillDef",
    "SkillFlow",
    "SkillFlowNode",
    "SkillFlowRun",
    "PromptTemplate",
    "ModelConfig",
    "AiCallLog",
    "DifyApp",
    "DifyKbBinding",
    # 运维
    "OperationLog",
    "AuditLog",
    "LoginLog",
    "Notification",
    "ExportJob",
    "SystemConfig",
    "ReportTemplate",
    "SchedulerLock",
    # 分析
    "DimDepartment",
    "DimPosition",
    "DimEmployee",
    "DimDate",
    "FactTalentMetric",
    "FactAssessmentScore",
    "FactLearningProgress",
    "FactTalentFlow",
    "FactRecruitFunnel",
    "AggKpiDaily",
    # 枚举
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
    "LABELS_CN",
    "label_of",
    "CODE_PREFIX",
    # 清单
    "MAIN_MODELS",
    "ANALYTICS_MODELS",
    "ALL_MODELS",
]

# -*- coding: utf-8 -*-
"""运维 / 审计 / 通知 / 导出 / 系统配置模型。

表清单
------
* ``operation_logs`` 操作日志（接口级留痕）
* ``audit_logs``     审计日志（敏感操作、数据变更前后快照）
* ``notifications``  站内通知（任务/预警/审批）
* ``export_jobs``    导出任务（Excel/PDF/Word 异步生成）
* ``system_configs`` 系统配置（键值对，分组管理）
* ``login_logs``     登录日志（安全审计）
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Optional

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
    ExportType,
    NotificationLevel,
    NotificationType,
    TaskStatus,
    TimestampMixin,
)

if TYPE_CHECKING:  # pragma: no cover
    from app.models.user import User


class OperationLog(Base, TimestampMixin):
    """操作日志（接口级留痕，供全链路追踪与审计）。"""

    __tablename__ = "operation_logs"
    __table_args__ = (
        Index("ix_operation_logs_user_id", "user_id"),
        Index("ix_operation_logs_module", "module"),
        Index("ix_operation_logs_action", "action"),        Index("ix_operation_logs_trace_id", "trace_id"),
        {"comment": "操作日志表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="日志 ID")
    trace_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="链路追踪 ID")
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="操作用户 ID")
    user_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="操作用户名（冗余）")
    real_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="操作人姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="操作人部门 ID")
    module: Mapped[str] = mapped_column(String(64), nullable=False, default="system", server_default="system", comment="业务模块")
    action: Mapped[str] = mapped_column(String(64), nullable=False, default="read", server_default="read", comment="操作动作")
    operation: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="操作描述（中文）")
    method: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="HTTP 方法")
    path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="请求路径")
    query_params: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="查询参数 JSON")
    request_body: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="请求体 JSON（脱敏）")
    response_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="业务响应码")
    http_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="HTTP 状态码")
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="客户端 IP")
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="User-Agent")
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="耗时（毫秒）")
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否成功")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="错误信息")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<OperationLog {self.module}.{self.action}>"


class AuditLog(Base, TimestampMixin):
    """审计日志（敏感操作 & 数据变更快照，满足等保/合规要求）。"""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_operator_id", "operator_id"),
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_action", "action"),        {"comment": "审计日志表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="审计 ID")
    audit_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="审计编号")
    operator_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="操作人用户 ID")
    operator_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="操作人姓名")
    action: Mapped[str] = mapped_column(
        String(32), nullable=False, default="update", server_default="update",
        comment="动作：create/update/delete/export/login/logout/grant/revoke",
    )
    entity_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="实体类型（表名/模型名）")
    entity_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="实体主键")
    entity_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="实体名称/标题")
    module: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="业务模块")
    before_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="变更前快照 JSON")
    after_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="变更后快照 JSON")
    diff_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="字段级差异 JSON")
    reason: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="操作原因/备注")
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="客户端 IP")
    risk_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default="low", server_default="low", comment="风险级别：low/medium/high"
    )
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否成功")
    trace_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="链路追踪 ID")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AuditLog {self.action} {self.entity_type}:{self.entity_id}>"


class LoginLog(Base, TimestampMixin):
    """登录日志（安全审计：成功/失败/锁定）。"""

    __tablename__ = "login_logs"
    __table_args__ = (
        Index("ix_login_logs_user_id", "user_id"),
        Index("ix_login_logs_username", "username"),
        Index("ix_login_logs_login_at", "login_at"),
        {"comment": "登录日志表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="日志 ID")
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="用户 ID")
    username: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="登录账号")
    login_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="password", server_default="password",
        comment="登录方式：password/sso/refresh",
    )
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否成功")
    fail_reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="失败原因")
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="登录 IP")
    ip_location: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="IP 归属地")
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="User-Agent")
    device: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="设备类型：pc/mobile")
    login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="登录时间（时序维度）")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<LoginLog {self.username} success={self.success}>"


class Notification(Base, AuditMixin):
    """站内通知 / 消息提醒。"""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_id", "user_id"),
        Index("ix_notifications_is_read", "is_read"),
        Index("ix_notifications_notify_type", "notify_type"),        {"comment": "站内通知表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="通知 ID")
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, comment="接收用户 ID"
    )
    receiver_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="接收人姓名（冗余）")
    dept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="接收人部门 ID")
    notify_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default=NotificationType.SYSTEM, server_default=NotificationType.SYSTEM,
        comment="类型：system/task/assessment/training/match/approval/alert",
    )
    level: Mapped[str] = mapped_column(
        String(16), nullable=False, default=NotificationLevel.INFO, server_default=NotificationLevel.INFO,
        comment="级别：info/success/warning/error",
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, comment="通知标题")
    content: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="通知正文")
    biz_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="关联业务类型")
    biz_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="关联业务主键")
    action_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="点击跳转路由")
    channel: Mapped[str] = mapped_column(
        String(32), nullable=False, default="internal", server_default="internal",
        comment="推送渠道：internal/email/sms/wechat 多个用逗号分隔",
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否已读")
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="阅读时间")
    is_sent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否已发送")
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="发送时间")
    sender_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="发送人用户 ID（系统为 NULL）")
    expire_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="过期时间")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Notification {self.title}>"


class ExportJob(Base, AuditMixin):
    """导出任务（Excel/CSV/PDF/Word 异步生成，含进度与产物地址）。"""

    __tablename__ = "export_jobs"
    __table_args__ = (
        UniqueConstraint("job_no", name="uq_export_jobs_job_no"),
        Index("ix_export_jobs_user_id", "user_id"),
        Index("ix_export_jobs_status", "status"),
        Index("ix_export_jobs_export_type", "export_type"),
        {"comment": "导出任务表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="任务 ID")
    job_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="任务编号（唯一，如 EXP20260101001）")
    name: Mapped[str] = mapped_column(String(255), nullable=False, comment="导出名称")
    export_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ExportType.EXCEL, server_default=ExportType.EXCEL,
        comment="导出格式：excel/csv/pdf/word/json",
    )
    biz_type: Mapped[str] = mapped_column(String(32), nullable=False, default="talent", server_default="talent", comment="业务类型")
    query_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="查询条件 JSON")
    columns_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="导出字段配置 JSON 数组")
    template_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="报告模板 ID")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TaskStatus.PENDING, server_default=TaskStatus.PENDING,
        comment="状态：pending/running/success/failed/canceled",
    )
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="进度百分比")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="导出行数")
    file_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="产物文件名")
    file_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="产物存储路径")
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="产物大小（字节）")
    download_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="下载地址")
    download_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="下载次数")
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="失败原因")
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="开始时间")
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="完成时间")
    expire_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="产物过期时间")
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="发起用户 ID")
    user_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="发起用户姓名（冗余）")
    ai_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="AI 数据解读摘要")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ExportJob {self.job_no}>"


class SystemConfig(Base, AuditMixin):
    """系统配置（键值对，分组管理，支持热更新）。"""

    __tablename__ = "system_configs"
    __table_args__ = (
        UniqueConstraint("config_key", name="uq_system_configs_config_key"),
        Index("ix_system_configs_group", "config_group"),
        {"comment": "系统配置表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="配置 ID")
    config_key: Mapped[str] = mapped_column(String(128), nullable=False, comment="配置键（唯一），如 ai.llm.model")
    config_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="配置值（字符串，JSON 需序列化）")
    value_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="string", server_default="string",
        comment="值类型：string/int/float/bool/json",
    )
    config_group: Mapped[str] = mapped_column(
        String(32), nullable=False, default="general", server_default="general",
        comment="配置分组：general/ai/security/notify/storage/feature",
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="配置名称（中文）")
    description: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="配置说明")
    default_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="默认值")
    options_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="可选值 JSON 数组（下拉配置）")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否内置配置")
    is_public: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否前端可见（非敏感）"
    )
    is_secret: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否敏感配置（需脱敏展示）"
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="排序序号")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SystemConfig {self.config_key}>"


class ReportTemplate(Base, AuditMixin):
    """报告模板（人才分析月报/测评报告/岗位研判报告）。"""

    __tablename__ = "report_templates"
    __table_args__ = (
        UniqueConstraint("code", name="uq_report_templates_code"),
        Index("ix_report_templates_template_type", "template_type"),
        {"comment": "报告模板表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="模板 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="模板编码（唯一）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="模板名称")
    template_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="talent_report", server_default="talent_report",
        comment="类型：talent_report(人才分析)/assess_report(测评)/match_report(匹配)/train_report(培训)/custom",
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="模板说明")
    sections_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="章节结构 JSON（含图表配置）")
    ai_prompt: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="AI 解读 Prompt")
    doc_template_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="Word/PDF 模板文件路径")
    output_format: Mapped[str] = mapped_column(
        String(16), nullable=False, default="docx", server_default="docx", comment="输出格式：docx/pdf/html"
    )
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="使用次数")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否内置")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED, comment="状态"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ReportTemplate {self.code}>"


class SchedulerLock(Base):
    """调度器租约。多 worker 里只有拿到这一行的进程跑规则。"""

    __tablename__ = "scheduler_lock"
    __table_args__ = ({"comment": "调度器租约（单行）"},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, comment="固定为 1")
    owner: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="", comment="持有者")
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, comment="租约到期时间")


__all__ = [
    "OperationLog",
    "AuditLog",
    "LoginLog",
    "Notification",
    "ExportJob",
    "SystemConfig",
    "ReportTemplate",
    "SchedulerLock",
]

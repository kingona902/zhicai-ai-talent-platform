# -*- coding: utf-8 -*-
"""运维契约 ``/ops``。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class OpsLogOut(BaseModel):
    """操作日志（前端 ``OpsLog``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user: str = Field(default="", description="操作人，对应 user_name/real_name")
    action: str = ""
    module: str = "system"
    ip: str = Field(default="", description="客户端 IP，对应 ip_address")
    status: str = Field(default="success", description="success/failed")
    created_at: Optional[datetime] = None
    detail: Optional[str] = None
    #: 扩展
    user_id: Optional[int] = None
    user_name: Optional[str] = None
    real_name: Optional[str] = None
    operation: Optional[str] = None
    method: Optional[str] = None
    path: Optional[str] = None
    duration_ms: Optional[int] = None
    success: bool = True
    trace_id: Optional[str] = None


class AuditLogOut(BaseModel):
    """审计日志。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    audit_no: Optional[str] = None
    action: str = "update"
    entity_type: Optional[str] = None
    entity_id: Optional[int] = None
    entity_name: Optional[str] = None
    module: Optional[str] = None
    operator_name: Optional[str] = None
    risk_level: str = "low"
    success: bool = True
    created_at: Optional[datetime] = None
    reason: Optional[str] = None


class NotificationOut(BaseModel):
    """站内通知（前端 ``Notification``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str = ""
    content: str = ""
    level: str = "info"
    is_read: bool = False
    created_at: Optional[datetime] = None
    #: 扩展
    notify_type: str = "system"
    biz_type: Optional[str] = None
    biz_id: Optional[int] = None
    action_url: Optional[str] = None
    read_at: Optional[datetime] = None
    sender_id: Optional[int] = None


class NotificationCreate(BaseModel):
    """新建通知。"""

    user_id: Optional[int] = None
    title: str = Field(min_length=1, max_length=255)
    content: Optional[str] = None
    level: str = "info"
    notify_type: str = "system"
    action_url: Optional[str] = None
    biz_type: Optional[str] = None
    biz_id: Optional[int] = None


class HealthStatus(BaseModel):
    """系统健康检查（契约 ``{db, vector, cache, llm, version, uptime_s}``）。"""

    model_config = ConfigDict(from_attributes=True)

    db: str = Field(default="unknown", description="ok/error/unknown")
    vector: str = Field(default="unknown", description="ok/error/unknown")
    cache: str = Field(default="unknown", description="ok/error/unknown")
    llm: str = Field(default="unknown", description="remote/local")
    version: str = "1.0.0"
    uptime_s: int = 0
    #: 扩展
    env: str = "dev"
    tables: int = 0
    vector_count: int = 0
    details: Dict[str, Any] = Field(default_factory=dict)
    checked_at: Optional[str] = None


class SystemConfigOut(BaseModel):
    """系统配置项。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    config_key: str = ""
    config_value: Optional[str] = None
    config_group: str = "general"
    name: str = ""
    description: Optional[str] = None
    value_type: str = "string"
    is_public: bool = False
    is_secret: bool = False
    status: str = "enabled"


class SystemConfigUpdate(BaseModel):
    """更新系统配置。"""

    config_value: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None


class ExportJobOut(BaseModel):
    """导出任务。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    job_no: str = ""
    name: str = ""
    export_type: str = "word"
    biz_type: str = "talent"
    status: str = "success"
    progress: int = 100
    row_count: int = 0
    file_name: Optional[str] = None
    file_path: Optional[str] = None
    file_size: int = 0
    download_url: Optional[str] = None
    created_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    expire_at: Optional[datetime] = None


__all__ = [
    "OpsLogOut",
    "AuditLogOut",
    "NotificationOut",
    "NotificationCreate",
    "HealthStatus",
    "SystemConfigOut",
    "SystemConfigUpdate",
    "ExportJobOut",
]

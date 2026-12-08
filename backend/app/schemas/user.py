# -*- coding: utf-8 -*-
"""用户 / 角色 / 权限契约 ``/users``。

``CurrentUser`` 定义在本模块，供 ``auth.py`` 单向引用（避免循环导入）。
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class CurrentUser(BaseModel):
    """当前登录用户（前端 ``CurrentUser``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    name: str = Field(default="", description="真实姓名")
    role: str = Field(default="employee", description="主角色编码")
    role_name: str = Field(default="普通员工", description="主角色名称")
    dept_id: Optional[int] = None
    dept_name: Optional[str] = None
    avatar: Optional[str] = None
    perms: List[str] = Field(default_factory=list, description="权限码列表")


class UserOut(BaseModel):
    """用户列表项。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    name: str = Field(default="", description="真实姓名（别名 real_name）")
    real_name: Optional[str] = None
    employee_no: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    avatar: Optional[str] = None
    role: Optional[str] = None
    role_name: Optional[str] = None
    roles: List[str] = Field(default_factory=list)
    dept_id: Optional[int] = None
    dept_name: Optional[str] = None
    title: Optional[str] = None
    status: str = "active"
    is_superuser: bool = False
    last_login_at: Optional[datetime] = None
    created_at: Optional[datetime] = None


class UserCreate(BaseModel):
    """新建用户。"""

    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    real_name: str = Field(min_length=1, max_length=64)
    email: Optional[str] = None
    phone: Optional[str] = None
    role: str = Field(default="employee", description="角色编码")
    dept_id: Optional[int] = None
    position_id: Optional[int] = None
    employee_id: Optional[int] = None
    title: Optional[str] = None


class UserUpdate(BaseModel):
    """更新用户（全部可选）。"""

    real_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = None
    dept_id: Optional[int] = None
    position_id: Optional[int] = None
    title: Optional[str] = None
    status: Optional[str] = None
    avatar: Optional[str] = None


class RoleOut(BaseModel):
    """角色项（契约 ``[{id,code,name,description,perm_count}]``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    description: Optional[str] = None
    perm_count: int = 0
    data_scope: str = "self"
    status: str = "enabled"


class PermissionOut(BaseModel):
    """权限点项（契约 ``[{id,code,name,module}]``）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    module: str = "system"
    resource: Optional[str] = None
    action: Optional[str] = None
    description: Optional[str] = None


class DepartmentOut(BaseModel):
    """部门项。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str = ""
    name: str
    parent_id: Optional[int] = None
    leader_name: Optional[str] = None
    headcount: int = 0
    staff_count: int = 0
    level: int = 1
    status: str = "enabled"


class PositionOut(BaseModel):
    """岗位项。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str = ""
    name: str
    dept_id: Optional[int] = None
    dept_name: Optional[str] = None
    job_family: str = "general"
    level_min: str = "P4"
    level_max: str = "P8"
    headcount: int = 1
    incumbent_count: int = 0
    status: str = "enabled"


__all__ = [
    "CurrentUser",
    "UserOut",
    "UserCreate",
    "UserUpdate",
    "RoleOut",
    "PermissionOut",
    "DepartmentOut",
    "PositionOut",
]

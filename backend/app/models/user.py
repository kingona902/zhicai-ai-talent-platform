# -*- coding: utf-8 -*-
"""用户 / 组织 / 权限模型（对应 MySQL 业务主库）。

表清单
------
* ``departments``      部门（组织架构树）
* ``positions``        岗位（职务序列 + 职级区间）
* ``users``            用户账号
* ``roles``            角色
* ``permissions``      权限点
* ``user_roles``       用户-角色关联（多对多）
* ``role_permissions`` 角色-权限关联（多对多）
* ``user_departments`` 用户-部门关联（支持一人多部门兼职）

字段命名约定（供 schemas / api 层对齐）：
    User: id, username, password_hash, real_name, employee_no, email, phone,
          avatar, status, is_superuser, last_login_at, last_login_ip, login_count,
          dept_id, position_id, employee_id
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
    Column,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.mixins import AuditMixin, CommonStatus, TimestampMixin, UserStatus
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.mixins import AuditMixin, CommonStatus, TimestampMixin, UserStatus


if TYPE_CHECKING:  # pragma: no cover
    from app.models.employee import Employee


# ------------------------------- 关联表 -------------------------------
#: 用户-角色 多对多
user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, comment="用户 ID"),
    Column("role_id", Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, comment="角色 ID"),
    comment="用户-角色关联表",
)

#: 角色-权限 多对多
role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, comment="角色 ID"),
    Column("permission_id", Integer, ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True, comment="权限 ID"),
    comment="角色-权限关联表",
)

#: 用户-部门 多对多（一人可兼多部门）
user_departments = Table(
    "user_departments",
    Base.metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, comment="用户 ID"),
    Column("dept_id", Integer, ForeignKey("departments.id", ondelete="CASCADE"), primary_key=True, comment="部门 ID"),
    Column("is_primary", Boolean, default=False, nullable=False, comment="是否主部门"),
    comment="用户-部门关联表（支持一人多部门）",
)


# ------------------------------- 部门 -------------------------------
class Department(Base, AuditMixin):
    """部门（组织架构，树形结构）。"""

    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("code", name="uq_departments_code"),
        Index("ix_departments_parent", "parent_id"),
        Index("ix_departments_dept_type", "dept_type"),
        {"comment": "部门表（组织架构）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="部门 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="部门编码（唯一）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="部门名称")
    short_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门简称")
    parent_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, comment="上级部门 ID"
    )
    dept_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="department", server_default="department",
        comment="部门类型：company/center/department/team",
    )
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="层级深度，从 1 开始")
    leader_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="部门负责人（用户 ID）")
    leader_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门负责人姓名（冗余便于展示）")
    manager_position_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="SET NULL"), nullable=True, comment="负责人岗位 ID"
    )
    cost_center: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="成本中心编码")
    location: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="办公地点")
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="编制人数")
    staff_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="在册人数（冗余统计）")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="部门职责描述")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="排序序号")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED,
        comment="状态：enabled/disabled",
    )

    # 关系
    positions: Mapped[List["Position"]] = relationship(
        "Position", back_populates="department", foreign_keys="Position.dept_id", lazy="selectin"
    )
    users: Mapped[List["User"]] = relationship(
        "User", secondary=user_departments, back_populates="departments", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Department {self.id} {self.name}>"


# ------------------------------- 岗位 -------------------------------
class Position(Base, AuditMixin):
    """岗位（职务），含职级区间与能力要求。"""

    __tablename__ = "positions"
    __table_args__ = (
        UniqueConstraint("code", name="uq_positions_code"),
        Index("ix_positions_dept", "dept_id"),
        Index("ix_positions_category", "job_category"),
        Index("ix_positions_level", "level_min", "level_max"),
        {"comment": "岗位表（职务序列）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="岗位 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="岗位编码（唯一）")
    name: Mapped[str] = mapped_column(String(128), nullable=False, comment="岗位名称")
    dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True, comment="所属部门 ID"
    )
    job_family: Mapped[str] = mapped_column(
        String(64), nullable=False, default="general", server_default="general",
        comment="职位族：tech/product/market/ops/finance/hr/legal/general",
    )
    job_category: Mapped[str] = mapped_column(
        String(64), nullable=False, default="professional", server_default="professional",
        comment="职位类别：management/professional/technical/operation",
    )
    level_min: Mapped[str] = mapped_column(String(8), nullable=False, default="P4", server_default="P4", comment="最低职级 P4-P9/M1-M3")
    level_max: Mapped[str] = mapped_column(String(8), nullable=False, default="P8", server_default="P8", comment="最高职级 P4-P9/M1-M3")
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="编制人数")
    incumbent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="在岗人数")
    responsibility: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="岗位职责")
    requirement: Mapped[Optional[str]] = mapped_column(Text, nullable=True, comment="任职要求")
    required_skills: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="必备技能，JSON 数组字符串，如 [\"Python\",\"SQL\"]"
    )
    competency_model: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True, comment="能力模型，JSON 对象字符串（维度: 权重）"
    )
    education_min: Mapped[str] = mapped_column(
        String(32), nullable=False, default="bachelor", server_default="bachelor", comment="最低学历要求"
    )
    experience_min: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="最低工作年限")
    salary_range: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="薪酬范围，如 25-40K·15薪")
    is_key_position: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否关键岗位"
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="排序序号")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED,
        comment="状态：enabled/disabled",
    )

    department: Mapped[Optional["Department"]] = relationship(
        "Department", back_populates="positions", foreign_keys=[dept_id], lazy="joined"
    )
    employees: Mapped[List["Employee"]] = relationship(
        "Employee", back_populates="position", foreign_keys="Employee.position_id", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Position {self.id} {self.name}>"


# ------------------------------- 权限 -------------------------------
class Permission(Base, TimestampMixin):
    """权限点（资源:动作）。"""

    __tablename__ = "permissions"
    __table_args__ = (
        UniqueConstraint("code", name="uq_permissions_code"),
        Index("ix_permissions_resource", "resource"),
        {"comment": "权限点表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="权限 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="权限码，如 talent:read（唯一）")
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="权限名称")
    resource: Mapped[str] = mapped_column(String(32), nullable=False, comment="资源标识，如 talent/assess/kb")
    action: Mapped[str] = mapped_column(String(32), nullable=False, comment="动作标识，如 read/write/manage")
    module: Mapped[str] = mapped_column(String(32), nullable=False, default="system", server_default="system", comment="所属模块")
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="权限说明")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否内置权限")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="排序序号")

    roles: Mapped[List["Role"]] = relationship(
        "Role", secondary=role_permissions, back_populates="permissions", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Permission {self.code}>"


# ------------------------------- 角色 -------------------------------
class Role(Base, AuditMixin):
    """角色（RBAC）。"""

    __tablename__ = "roles"
    __table_args__ = (
        UniqueConstraint("code", name="uq_roles_code"),
        {"comment": "角色表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="角色 ID")
    code: Mapped[str] = mapped_column(String(64), nullable=False, comment="角色编码，如 admin/hr/manager/employee（唯一）")
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="角色名称")
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="角色说明")
    is_builtin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否内置角色（不可删除）")
    data_scope: Mapped[str] = mapped_column(
        String(16), nullable=False, default="self", server_default="self",
        comment="数据范围：all/dept/self",
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="排序序号")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=CommonStatus.ENABLED, server_default=CommonStatus.ENABLED,
        comment="状态：enabled/disabled",
    )

    permissions: Mapped[List["Permission"]] = relationship(
        "Permission", secondary=role_permissions, back_populates="roles", lazy="selectin"
    )
    users: Mapped[List["User"]] = relationship(
        "User", secondary=user_roles, back_populates="roles", lazy="noload"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Role {self.code}>"


# ------------------------------- 用户 -------------------------------
class User(Base, AuditMixin):
    """用户账号。

    与 :class:`~app.models.employee.Employee` 一对一（``employee_id`` 可空，管理员账号可无人才档案）。
    """

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("username", name="uq_users_username"),
        Index("ix_users_dept_id", "dept_id"),
        Index("ix_users_status", "status"),
        Index("ix_users_email", "email"),
        {"comment": "用户账号表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="用户 ID")
    username: Mapped[str] = mapped_column(String(64), nullable=False, comment="登录用户名（唯一）")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False, comment="密码哈希（PBKDF2-SHA256）")
    real_name: Mapped[str] = mapped_column(String(64), nullable=False, comment="真实姓名")
    employee_no: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True, comment="工号")
    email: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="邮箱")
    phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="手机号")
    avatar: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="头像 URL")
    gender: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="性别：male/female/other")
    title: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="职务头衔")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=UserStatus.ACTIVE, server_default=UserStatus.ACTIVE,
        comment="账号状态：active/disabled/locked/pending",
    )
    is_superuser: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否超级管理员")
    dept_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, comment="主部门 ID"
    )
    position_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("positions.id", ondelete="SET NULL"), nullable=True, comment="主岗位 ID"
    )
    employee_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, comment="关联人才档案 ID"
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="最后登录时间")
    last_login_ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="最后登录 IP")
    login_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="累计登录次数")
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="连续登录失败次数")
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="锁定截止时间")
    password_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, comment="密码最后修改时间")
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0",
        comment="是否强制修改密码（管理员重置后标记）",
    )
    remark: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="备注")

    # 关系
    roles: Mapped[List["Role"]] = relationship(
        "Role", secondary=user_roles, back_populates="users", lazy="selectin"
    )
    departments: Mapped[List["Department"]] = relationship(
        "Department", secondary=user_departments, back_populates="users", lazy="noload"
    )
    department: Mapped[Optional["Department"]] = relationship(
        "Department", foreign_keys=[dept_id], lazy="joined"
    )
    position: Mapped[Optional["Position"]] = relationship(
        "Position", foreign_keys=[position_id], lazy="joined"
    )
    employee: Mapped[Optional["Employee"]] = relationship(
        "Employee", foreign_keys=[employee_id], back_populates="user", lazy="noload"
    )

    # ------------------------------ 便捷属性 ------------------------------
    @property
    def role_codes(self) -> List[str]:
        """角色编码列表。"""
        return [r.code for r in (self.roles or []) if r.code]

    @property
    def permission_codes(self) -> List[str]:
        """权限码去重列表（由角色聚合；超管返回 ``*``）。"""
        if self.is_superuser:
            return ["*"]
        codes: set[str] = set()
        for role in self.roles or []:
            for perm in role.permissions or []:
                if perm.code:
                    codes.add(perm.code)
        return sorted(codes)

    @property
    def is_active(self) -> bool:
        """账号是否可登录。"""
        return self.status == UserStatus.ACTIVE

    def __repr__(self) -> str:  # pragma: no cover
        return f"<User {self.id} {self.username}>"


# ------------------------------- 短信验证码 -------------------------------
class SmsCode(Base, TimestampMixin):
    """短信验证码（手机号注册/重置密码用）。

    开发环境下验证码会通过接口响应直接返回，便于联调；生产环境走真实短信网关。
    """

    __tablename__ = "sms_codes"
    __table_args__ = (
        Index("ix_sms_codes_phone", "phone"),
        Index("ix_sms_codes_expire", "expires_at"),
        {"comment": "短信验证码表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="ID")
    phone: Mapped[str] = mapped_column(String(32), nullable=False, comment="手机号")
    code: Mapped[str] = mapped_column(String(16), nullable=False, comment="验证码（明文，开发期可直返）")
    scene: Mapped[str] = mapped_column(
        String(32), nullable=False, default="register", server_default="register",
        comment="场景：register/reset_password",
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True, comment="过期时间")
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否已使用")
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="校验失败次数")
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="请求 IP")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SmsCode {self.id} {self.phone}>"


__all__ = [
    "Department",
    "Position",
    "Permission",
    "Role",
    "User",
    "SmsCode",
    "user_roles",
    "role_permissions",
    "user_departments",
]

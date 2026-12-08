# -*- coding: utf-8 -*-
"""行级数据范围（Row-Level Security）过滤器。

需求 §六（八）要求「精细化多级权限管控，支持角色自定义、**数据行级权限**、
字段级权限、操作权限隔离」。本模块把角色上的 ``data_scope`` 落成
SQLAlchemy 表达式，让各业务接口一行代码即可接入：

* ``all``   —— 不加条件（管理员 / HR，看全公司）
* ``dept``  —— 只看本部门（部门管理者）
* ``self``  —— 只看与自己关联的记录（普通员工）

用法::

    stmt = select(Employee).where(Employee.is_deleted.is_(False))
    stmt = apply_scope(stmt, user, Employee.dept_id, Employee.id)

也可只取条件用于计数/统计::

    cond = scope_condition(user, Employee.dept_id)
"""

from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import Select, and_, or_
from sqlalchemy.sql.elements import ColumnElement

from app.core.deps import user_data_scope


def scope_condition(
    user: Any,
    dept_column: Optional[ColumnElement] = None,
    employee_id_column: Optional[ColumnElement] = None,
    extra: Optional[ColumnElement] = None,
) -> Optional[ColumnElement]:
    """生成数据范围过滤条件；返回 ``None`` 表示不做限制。

    Args:
        user:               当前登录用户（ORM ``User``）
        dept_column:        部门字段（如 ``Employee.dept_id``）
        employee_id_column: **人才档案 ID 字段**（如 ``Employee.id``）。
                            ``data_scope=self`` 时与 ``User.employee_id`` 比较，
                            从而做到"员工只看自己"。
        extra:              额外的可见性条件
    """
    if user is None:
        return None

    scope = user_data_scope(user)
    if scope == "all":
        return extra

    clauses = []
    if scope == "dept":
        # manager 的管辖部门集合由 get_current_user 查询并缓存到 user._managed_dept_ids。
        # 这样所有调用 apply_scope 的接口无需改动签名即可支持多部门管辖。
        managed = getattr(user, "_managed_dept_ids", None)
        if managed is None:
            # 兜底：如果用户对象没有缓存（如非标准登录路径），退化回单部门 dept_id 逻辑
            managed = [user.dept_id] if getattr(user, "dept_id", None) else []
        if managed:
            if len(managed) == 1:
                clauses.append(dept_column == managed[0])
            else:
                clauses.append(dept_column.in_(managed))
        else:
            # manager 没被设为任何部门负责人 → 降级为 self（只看本人档案）
            if employee_id_column is not None and getattr(user, "employee_id", None):
                clauses.append(employee_id_column == user.employee_id)
            elif dept_column is not None:
                clauses.append(dept_column == -1)  # 什么都看不到
    if scope == "self":
        # self 范围：按 User.employee_id 精确匹配到本人档案
        if employee_id_column is not None and user.employee_id:
            clauses.append(employee_id_column == user.employee_id)
        elif dept_column is not None:
            # 未绑定档案的账号退化为本部门（比"什么都看不到"更可用）
            clauses.append(dept_column == (user.dept_id or -1))

    if extra is not None:
        clauses.append(extra)
    if not clauses:
        return None
    return and_(*clauses)


def apply_scope(
    stmt: Select,
    user: Any,
    dept_column: Optional[ColumnElement] = None,
    employee_id_column: Optional[ColumnElement] = None,
    extra: Optional[ColumnElement] = None,
) -> Select:
    """把数据范围条件应用到 select 语句。

    ``employee_id_column`` 传**人才表的主键列**（如 ``Employee.id``），
    内部与 ``User.employee_id`` 比较。
    """
    cond = scope_condition(user, dept_column, employee_id_column, extra)
    if cond is None:
        return stmt
    return stmt.where(cond)


def visible_dept_ids(user: Any, all_dept_ids: list[int]) -> list[int]:
    """给一组部门 ID，返回该用户可见的子集（用于内存过滤场景）。"""
    scope = user_data_scope(user) if user is not None else "all"
    if scope == "all":
        return list(all_dept_ids)
    if scope == "dept":
        managed = getattr(user, "_managed_dept_ids", None)
        if managed is None:
            managed = [getattr(user, "dept_id", None)]
        managed_set = {int(d) for d in managed if d is not None}
        return [d for d in all_dept_ids if int(d) in managed_set]
    return []


__all__ = ["scope_condition", "apply_scope", "visible_dept_ids"]
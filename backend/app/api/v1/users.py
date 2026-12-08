# -*- coding: utf-8 -*-
"""用户 / 角色 / 权限接口 ``/api/v1/users``（契约 §2）。"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import AdminCreateUserReq
from app.api.utils import (
    department_out,
    page_args,
    paged,
    permission_out,
    position_out,
    role_out,
    user_list_item,
    user_out,
    write_op_log,
)
from app.core.deps import get_current_user, get_db, require_perm
from app.core.exceptions import BizError, Forbidden, NotFound
from app.core.response import ok
from app.core.security import hash_password
from app.models import Department, Permission, Position, Role, User, user_roles
from app.models.mixins import CommonStatus, UserStatus

logger = logging.getLogger("app.api.users")

router = APIRouter(prefix="/users", tags=["用户与权限"])


async def _ensure_manager_role(db: AsyncSession, user_id: int) -> None:
    """给指定用户授予 manager 角色（如尚未拥有）。用于设置部门负责人时自动赋权。"""
    target = await db.get(User, user_id)
    if target is None:
        return
    role_codes = [r.code for r in (target.roles or [])]
    if "manager" not in role_codes:
        manager_role = (await db.execute(select(Role).where(Role.code == "manager"))).scalar_one_or_none()
        if manager_role is not None:
            target.roles.append(manager_role)


@router.get("", summary="用户列表")
async def list_users(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    keyword: Optional[str] = Query(default=None, description="用户名/姓名/工号 模糊检索"),
    role: Optional[str] = Query(default=None, description="角色编码过滤"),
    dept_id: Optional[int] = Query(default=None, description="部门过滤"),
    status: Optional[str] = Query(default=None, description="账号状态过滤"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """分页查询用户（账号管理属系统治理，限 ai:admin）。"""
    page, page_size, offset = page_args(page, page_size)
    stmt = select(User).where(User.is_deleted.is_(False))
    if keyword:
        like = f"%{keyword.strip()}%"
        stmt = stmt.where(
            or_(User.username.like(like), User.real_name.like(like), User.employee_no.like(like))
        )
    if dept_id:
        stmt = stmt.where(User.dept_id == int(dept_id))
    if status:
        stmt = stmt.where(User.status == status)
    if role:
        stmt = stmt.join(user_roles, user_roles.c.user_id == User.id).join(
            Role, Role.id == user_roles.c.role_id
        ).where(Role.code == role)

    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (
        await db.execute(stmt.order_by(User.id.asc()).offset(offset).limit(page_size))
    ).scalars().unique().all()

    # 批量补部门名（避免 N+1）
    dept_ids = {u.dept_id for u in rows if u.dept_id}
    dept_map: Dict[int, str] = {}
    if dept_ids:
        depts = (
            await db.execute(select(Department.id, Department.name).where(Department.id.in_(dept_ids)))
        ).all()
        dept_map = {int(r[0]): r[1] for r in depts}

    items = []
    for row in rows:
        item = user_list_item(row)
        item["dept_name"] = dept_map.get(int(row.dept_id or 0), "")
        items.append(item)
    return paged(items, total, page, page_size)


@router.get("/roles", summary="角色列表")
async def list_roles(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """角色列表（含权限点数量）。"""
    roles = (
        await db.execute(select(Role).where(Role.is_deleted.is_(False)).order_by(Role.sort_order, Role.id))
    ).scalars().unique().all()

    # 统计每个角色的权限数（一次聚合查询）
    from app.models import role_permissions

    counts = dict(
        (
            await db.execute(
                select(role_permissions.c.role_id, func.count()).group_by(role_permissions.c.role_id)
            )
        ).all()
    )
    items = [role_out(r, int(counts.get(r.id, 0))) for r in roles]
    return ok(items)


@router.get("/permissions", summary="权限点列表")
async def list_permissions(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """全部权限点（按模块/资源排序）。"""
    rows = (
        await db.execute(select(Permission).order_by(Permission.module, Permission.resource, Permission.action))
    ).scalars().all()
    return ok([permission_out(p) for p in rows])


@router.get("/departments", summary="部门列表")
async def list_departments(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("org:read")),
) -> Dict[str, Any]:
    """部门列表（组织架构树的基础数据，供筛选器使用）。

    需 ``org:read``：员工端（v3）已不开放组织架构查看。
    """
    rows = (
        await db.execute(
            select(Department).where(Department.is_deleted.is_(False)).order_by(Department.sort_order, Department.id)
        )
    ).scalars().all()
    return ok([department_out(d) for d in rows])


@router.get("/departments/tree", summary="部门树（组织架构）")
async def list_departments_tree(
    include_disabled: bool = Query(default=False, description="是否包含已禁用部门"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("org:read")),
) -> Dict[str, Any]:
    """返回部门树形结构（含子部门 children 字段），供组织架构页使用。"""
    stmt = select(Department).where(Department.is_deleted.is_(False))
    if not include_disabled:
        stmt = stmt.where(Department.status == CommonStatus.ENABLED)
    rows = (await db.execute(stmt.order_by(Department.sort_order, Department.id))).scalars().all()

    by_id: Dict[int, Dict[str, Any]] = {}
    roots: List[Dict[str, Any]] = []
    for d in rows:
        node = department_out(d)
        node["children"] = []
        by_id[d.id] = node
    for d in rows:
        node = by_id[d.id]
        if d.parent_id and d.parent_id in by_id:
            by_id[d.parent_id]["children"].append(node)
        else:
            roots.append(node)
    return ok(roots)


@router.post("/departments", summary="新增部门")
async def create_department(
    body: Dict[str, Any] = Body(...),
    request: Request = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("org:manage")),
) -> Dict[str, Any]:
    """新增部门。必填 code/name，可选 parent_id/dept_type/leader_id/cost_center/location/headcount/description。"""
    code = str(body.get("code") or "").strip()
    name = str(body.get("name") or "").strip()
    if not code or not name:
        raise BizError("部门编码和名称不能为空", code="BAD_REQUEST", http_status=400)
    if (await db.execute(select(Department).where(Department.code == code))).scalar_one_or_none():
        raise BizError(f"部门编码 {code} 已存在", code="CODE_EXISTS", http_status=400)

    parent_id = body.get("parent_id")
    leader_id = body.get("leader_id")
    leader_name = None
    if leader_id:
        leader = await db.get(User, int(leader_id))
        if leader:
            leader_name = leader.real_name

    dept = Department(
        code=code,
        name=name,
        short_name=body.get("short_name"),
        parent_id=int(parent_id) if parent_id else None,
        dept_type=body.get("dept_type") or "department",
        level=int(body.get("level") or 2),
        leader_id=int(leader_id) if leader_id else None,
        leader_name=leader_name,
        cost_center=body.get("cost_center"),
        location=body.get("location"),
        headcount=int(body.get("headcount") or 0),
        description=body.get("description"),
        sort_order=int(body.get("sort_order") or 0),
        status=CommonStatus.ENABLED,
    )
    db.add(dept)
    await db.flush()

    # 设为负责人的用户自动授予 manager 角色
    if leader_id:
        await _ensure_manager_role(db, int(leader_id))

    if request is not None:
        await write_op_log(db, module="org", action="create", user=user,
                           operation=f"新增部门 {name}（{code}）", path="/api/v1/users/departments", method="POST", request=request)
    await db.commit()
    return ok(department_out(dept), message="部门已创建")


@router.put("/departments/{dept_id}", summary="编辑部门")
async def update_department(
    dept_id: int,
    body: Dict[str, Any] = Body(...),
    request: Request = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("org:manage")),
) -> Dict[str, Any]:
    """编辑部门信息。leader_id 变更时自动给新负责人授 manager 角色。"""
    dept = await db.get(Department, dept_id)
    if dept is None or dept.is_deleted:
        raise NotFound("部门不存在")

    old_leader_id = dept.leader_id
    for field in ("name", "short_name", "parent_id", "dept_type", "level",
                  "leader_id", "cost_center", "location", "headcount",
                  "description", "sort_order", "status"):
        if field in body:
            setattr(dept, field, body[field])

    # leader_id 变化时同步 leader_name 并处理角色
    new_leader_id = body.get("leader_id")
    if "leader_id" in body:
        if new_leader_id:
            leader = await db.get(User, int(new_leader_id))
            dept.leader_name = leader.real_name if leader else None
            await _ensure_manager_role(db, int(new_leader_id))
        else:
            dept.leader_name = None
        # 注意：撤销负责人时不自动移除 manager 角色（可能还管其他部门或交接期）

    if "parent_id" in body and body.get("parent_id"):
        parent = await db.get(Department, int(body["parent_id"]))
        if parent:
            dept.level = parent.level + 1

    if request is not None:
        await write_op_log(db, module="org", action="update", user=user,
                           operation=f"编辑部门 {dept.name}", path=f"/api/v1/users/departments/{dept_id}", method="PUT", request=request)
    await db.commit()
    return ok(department_out(dept), message="部门已更新")


@router.delete("/departments/{dept_id}", summary="删除部门（软删除）")
async def delete_department(
    dept_id: int,
    request: Request = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("org:manage")),
) -> Dict[str, Any]:
    """软删除部门（status=disabled）。有启用的子部门时禁止删除。"""
    dept = await db.get(Department, dept_id)
    if dept is None or dept.is_deleted:
        raise NotFound("部门不存在")

    # 检查是否有启用的子部门
    child_count = await db.execute(
        select(func.count()).select_from(Department).where(
            Department.parent_id == dept_id,
            Department.is_deleted.is_(False),
            Department.status == CommonStatus.ENABLED,
        )
    )
    if child_count.scalar_one() > 0:
        raise BizError("该部门下存在子部门，请先处理子部门", code="HAS_CHILDREN", http_status=400)

    dept.status = CommonStatus.DISABLED
    if request is not None:
        await write_op_log(db, module="org", action="delete", user=user,
                           operation=f"禁用部门 {dept.name}", path=f"/api/v1/users/departments/{dept_id}", method="DELETE", request=request)
    await db.commit()
    return ok(None, message="部门已禁用")


@router.get("/positions", summary="岗位列表")
async def list_positions(
    dept_id: Optional[int] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("org:read")),
) -> Dict[str, Any]:
    """岗位列表。"""
    stmt = select(Position).where(Position.is_deleted.is_(False))
    if dept_id:
        stmt = stmt.where(Position.dept_id == int(dept_id))
    if keyword:
        stmt = stmt.where(Position.name.like(f"%{keyword.strip()}%"))
    rows = (await db.execute(stmt.order_by(Position.sort_order, Position.id))).scalars().unique().all()

    dept_ids = {p.dept_id for p in rows if p.dept_id}
    dept_map: Dict[int, str] = {}
    if dept_ids:
        pairs = (await db.execute(select(Department.id, Department.name).where(Department.id.in_(dept_ids)))).all()
        dept_map = {int(a): b for a, b in pairs}
    return ok([position_out(p, dept_map.get(int(p.dept_id or 0), "")) for p in rows])


@router.get("/{user_id}", summary="用户详情")
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """单个用户详情。"""
    row = await db.get(User, user_id)
    if row is None or row.is_deleted:
        from app.core.exceptions import NotFound

        raise NotFound("用户不存在")
    item = user_list_item(row)
    dept = await db.get(Department, row.dept_id) if row.dept_id else None
    item["dept_name"] = dept.name if dept else ""
    return ok(item)


@router.post("", summary="创建用户（管理员预创建）")
async def create_user(
    body: AdminCreateUserReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """管理员预创建用户账号（无密码）。

    员工后续通过手机号验证码注册/激活流程设置密码。
    仅允许创建非 admin 角色（admin 角色只能由超管创建）。
    """
    # 敏感角色限制
    sensitive_roles = {"admin"}
    if body.role in sensitive_roles and not user.is_superuser:
        raise BizError("仅超级管理员可创建 admin 角色账号", code="FORBIDDEN_ROLE", http_status=403)

    # 手机号 / 用户名唯一性
    existing_phone = (
        await db.execute(select(User).where(User.phone == body.phone))
    ).scalar_one_or_none()
    if existing_phone is not None:
        raise BizError("该手机号已存在", code="PHONE_EXISTS", http_status=400)
    existing_username = (
        await db.execute(select(User).where(User.username == body.phone))
    ).scalar_one_or_none()
    if existing_username is not None:
        raise BizError("该手机号已被用作用户名", code="USERNAME_EXISTS", http_status=400)

    role = (await db.execute(select(Role).where(Role.code == body.role))).scalar_one_or_none()
    if role is None:
        raise BizError(f"角色 {body.role} 不存在", code="ROLE_NOT_FOUND", http_status=400)

    new_user = User(
        username=body.phone,
        password_hash="",  # 无密码，等待激活
        real_name=body.real_name,
        phone=body.phone,
        employee_no=body.employee_no,
        email=body.email,
        dept_id=body.dept_id,
        position_id=body.position_id,
        status=UserStatus.PENDING,
        must_change_password=True,
        created_by=user.id,
    )
    new_user.roles.append(role)
    db.add(new_user)
    await db.flush()

    await write_op_log(
        db,
        module="users",
        action="create",
        user=user,
        operation=f"管理员 {user.username} 预创建用户 {new_user.username}（{body.real_name}）",
        path="/api/v1/users",
        method="POST",
        request=request,
    )
    await db.commit()
    return ok({"id": new_user.id, "username": new_user.username}, message="用户已创建，待激活")


@router.put("/{user_id}", summary="编辑用户")
async def update_user(
    user_id: int,
    body: Dict[str, Any] = Body(...),
    request: Request = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """编辑用户基础信息、角色、归属部门，以及 manager 的管辖部门。

    支持字段：real_name / email / employee_no / dept_id / position_id / role / manage_dept_ids。
    其中 ``manage_dept_ids`` 仅对 manager 角色有效：把传入的部门 leader_id 批量设为该用户，
    并清空原属该用户但不在新列表里的部门 leader_id。
    """
    target = await db.get(User, user_id)
    if target is None or target.is_deleted:
        raise NotFound("用户不存在")

    # 基础字段
    for field in ("real_name", "email", "employee_no", "dept_id", "position_id"):
        if field in body:
            setattr(target, field, body[field])

    # 角色变更
    if "role" in body and body["role"]:
        sensitive_roles = {"admin"}
        if body["role"] in sensitive_roles and not user.is_superuser:
            raise BizError("仅超级管理员可授予 admin 角色", code="FORBIDDEN_ROLE", http_status=403)
        new_role = (await db.execute(select(Role).where(Role.code == body["role"]))).scalar_one_or_none()
        if new_role is None:
            raise BizError(f"角色 {body['role']} 不存在", code="ROLE_NOT_FOUND", http_status=400)
        # 替换为新角色（保留已有角色中 code 相同的会被替换，这里简化为单角色）
        target.roles = [new_role]

    # manager 管辖部门分配
    if "manage_dept_ids" in body:
        new_ids = {int(x) for x in (body.get("manage_dept_ids") or []) if x}
        # 先把所有原属该用户的部门 leader_id 清空
        old_depts = (await db.execute(
            select(Department).where(Department.leader_id == target.id)
        )).scalars().all()
        for d in old_depts:
            if d.id not in new_ids:
                d.leader_id = None
                d.leader_name = None
        # 再设新的管辖部门
        for did in new_ids:
            d = await db.get(Department, did)
            if d is not None:
                d.leader_id = target.id
                d.leader_name = target.real_name
        # 确保有管辖部门时拥有 manager 角色
        if new_ids:
            await _ensure_manager_role(db, target.id)

    await write_op_log(
        db, module="users", action="update", user=user,
        operation=f"管理员 {user.username} 编辑用户 {target.username}",
        path=f"/api/v1/users/{user_id}", method="PUT", request=request,
    )
    await db.commit()
    return ok({"id": target.id}, message="用户已更新")


@router.post("/{user_id}/disable", summary="禁用用户")
async def disable_user(
    user_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """禁用用户账号（离职收回）。被禁用账号无法登录，数据保留。"""
    target = await db.get(User, user_id)
    if target is None or target.is_deleted:
        from app.core.exceptions import NotFound

        raise NotFound("用户不存在")
    if target.is_superuser and not user.is_superuser:
        raise Forbidden("不能禁用超级管理员")
    target.status = UserStatus.DISABLED
    await write_op_log(
        db,
        module="users",
        action="disable",
        user=user,
        operation=f"管理员 {user.username} 禁用用户 {target.username}",
        path=f"/api/v1/users/{user_id}/disable",
        method="POST",
        request=request,
    )
    await db.commit()
    return ok(None, message="账号已禁用")


@router.post("/{user_id}/enable", summary="启用用户")
async def enable_user(
    user_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """启用被禁用的用户账号。"""
    target = await db.get(User, user_id)
    if target is None or target.is_deleted:
        from app.core.exceptions import NotFound

        raise NotFound("用户不存在")
    target.status = UserStatus.ACTIVE
    await write_op_log(
        db,
        module="users",
        action="enable",
        user=user,
        operation=f"管理员 {user.username} 启用用户 {target.username}",
        path=f"/api/v1/users/{user_id}/enable",
        method="POST",
        request=request,
    )
    await db.commit()
    return ok(None, message="账号已启用")


@router.post("/{user_id}/unlock", summary="解锁用户")
async def unlock_user(
    user_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_perm("ai:admin")),
) -> Dict[str, Any]:
    """手动解锁因登录失败次数过多而被锁定的账号。"""
    target = await db.get(User, user_id)
    if target is None or target.is_deleted:
        from app.core.exceptions import NotFound

        raise NotFound("用户不存在")
    target.status = UserStatus.ACTIVE
    target.fail_count = 0
    target.locked_until = None
    await write_op_log(
        db,
        module="users",
        action="unlock",
        user=user,
        operation=f"管理员 {user.username} 解锁用户 {target.username}",
        path=f"/api/v1/users/{user_id}/unlock",
        method="POST",
        request=request,
    )
    await db.commit()
    return ok(None, message="账号已解锁")


__all__ = ["router"]

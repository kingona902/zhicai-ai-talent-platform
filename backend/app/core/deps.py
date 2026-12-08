# -*- coding: utf-8 -*-
"""FastAPI 依赖注入：数据库会话、当前登录用户、权限/角色校验。

对上层（app/api/**）暴露的稳定契约：

    from app.core.deps import get_db, get_current_user, require_perm, require_roles

    @router.get("/x")
    async def handler(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
        ...

    @router.post("/y", dependencies=[Depends(require_perm("talent:write"))])
    async def write_handler(...):
        ...

设计要点
--------
1. **会话生命周期**：``get_db`` 采用 yield 依赖，正常结束 commit，异常 rollback。
2. **令牌来源**：优先 ``Authorization: Bearer <jwt>``；为兼容浏览器 EventSource（无法设置请求头），
   同时支持 ``?token=<jwt>`` 查询参数。
3. **权限判定**：走 :func:`app.core.security.has_perm`，支持 ``*`` 与 ``resource:*`` 通配；
   超级管理员 ``is_superuser=True`` 等价于拥有 ``*``。
4. 用户对象上挂 ``_perm_codes`` / ``_role_codes`` 缓存，避免同一请求内重复聚合。
"""

from __future__ import annotations

import logging
from typing import Any, AsyncIterator, Dict, Iterable, List, Optional, Sequence

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Forbidden, Unauthorized
from app.core.security import (
    decode_token,
    has_any_role,
    has_perm,
    parse_bearer_token,
)
from app.db.base import AsyncSessionLocal
from app.models import Department, User
from app.models.mixins import UserStatus

logger = logging.getLogger("app.deps")


# ---------------------------------------------------------------------------
# 数据库会话
# ---------------------------------------------------------------------------
async def get_db() -> AsyncIterator[AsyncSession]:
    """业务主库会话（自动 commit / rollback / close）。"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_optional_db() -> AsyncIterator[Optional[AsyncSession]]:
    """可空会话（用于不强制依赖数据库的探活/降级接口）。"""
    try:
        async with AsyncSessionLocal() as session:
            yield session
    except Exception:  # noqa: BLE001 - 数据库不可用时仍允许接口返回降级信息
        logger.warning("数据库会话不可用，返回空会话")
        yield None


# ---------------------------------------------------------------------------
# 客户端信息
# ---------------------------------------------------------------------------
def get_client_ip(request: Optional[Request]) -> str:
    """获取客户端真实 IP（兼容反向代理）。"""
    if request is None:
        return ""
    forwarded = request.headers.get("x-forwarded-for") or ""
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip") or ""
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else ""


def get_user_agent(request: Optional[Request]) -> str:
    """获取 User-Agent。"""
    if request is None:
        return ""
    return (request.headers.get("user-agent") or "")[:255]


# ---------------------------------------------------------------------------
# 用户缓存辅助
# ---------------------------------------------------------------------------
def _attach_caches(user: User) -> User:
    """给用户对象挂上权限/角色缓存属性（仅本请求内有效）。"""
    try:
        perms = list(user.permission_codes)
        roles = list(user.role_codes)
    except Exception:  # noqa: BLE001 - 关系未加载时兜底
        perms, roles = [], []
    # 超级管理员等价于拥有全部权限 —— 文档这么写，但代码之前没落实：
    # `require_perm` 只看角色权限码，is_superuser=True 仍然会被业务权限挡在门外。
    if getattr(user, "is_superuser", False):
        perms = ["*"]
    # 直接写入实例 __dict__，避免 SQLAlchemy 属性拦截
    user.__dict__["_perm_codes"] = perms
    user.__dict__["_role_codes"] = roles
    return user


def user_perms(user: User) -> List[str]:
    """取用户权限码（带请求级缓存）。"""
    cached = user.__dict__.get("_perm_codes")
    if cached is None:
        _attach_caches(user)
        cached = user.__dict__.get("_perm_codes", [])
    return list(cached)


def user_roles(user: User) -> List[str]:
    """取用户角色码（带请求级缓存）。"""
    cached = user.__dict__.get("_role_codes")
    if cached is None:
        _attach_caches(user)
        cached = user.__dict__.get("_role_codes", [])
    return list(cached)


def user_context(user: User) -> Dict[str, Any]:
    """构造 AI 层/审计层使用的用户上下文字典。"""
    dept_name = ""
    try:
        dept_name = user.department.name if user.department else ""
    except Exception:  # noqa: BLE001
        dept_name = ""
    return {
        "id": user.id,
        "username": user.username,
        "name": user.real_name,
        "real_name": user.real_name,
        "roles": user_roles(user),
        "role": (user_roles(user) or [""])[0],
        "perms": user_perms(user),
        "dept_id": user.dept_id,
        "dept_name": dept_name,
        "employee_id": user.employee_id,
        "is_superuser": bool(user.is_superuser),
    }


# ---------------------------------------------------------------------------
# 当前登录用户
# ---------------------------------------------------------------------------
async def get_current_user(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> User:
    """解析并校验 JWT，返回当前登录用户。

    令牌来源顺序：``Authorization: Bearer`` > ``?token=``（SSE 兼容）。
    """
    token = parse_bearer_token(request.headers.get("authorization"))
    if not token:
        token = request.query_params.get("token") or request.query_params.get("access_token")
        if token and not str(token).strip():
            token = None
    if not token:
        raise Unauthorized("未提供登录凭证，请先登录")

    try:
        payload = decode_token(str(token))
    except ValueError as exc:
        raise Unauthorized(str(exc) or "登录状态已失效，请重新登录")

    sub = payload.get("sub")
    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        raise Unauthorized("登录凭证格式非法")

    user = await db.get(User, user_id)
    if user is None:
        raise Unauthorized("用户不存在或已被删除")
    if user.is_deleted:
        raise Unauthorized("账号已被删除")
    if user.status != UserStatus.ACTIVE:
        raise Forbidden(f"账号状态异常（{user.status}），请联系管理员")
    user = _attach_caches(user)

    # 查询该用户作为部门负责人（leader）管辖的部门 ID 集合，缓存到实例上。
    # 供 scope_condition / can_access_dept 等行级权限函数直接读取，
    # 避免每次过滤都查库，也无需改动各接口的 apply_scope 调用签名。
    managed_dept_ids: list[int] = []
    try:
        role_codes = getattr(user, "_role_codes", []) or []
        if "manager" in role_codes or any(str(getattr(r, "code", "")) == "manager" for r in (getattr(user, "roles", None) or [])):
            rows = await db.execute(
                select(Department.id).where(
                    Department.leader_id == user.id,
                    Department.is_deleted.is_(False),
                )
            )
            managed_dept_ids = sorted({int(r[0]) for r in rows.all() if r[0] is not None})
    except Exception:  # noqa: BLE001 - 关系或字段异常时降级为空
        managed_dept_ids = []
    user.__dict__["_managed_dept_ids"] = managed_dept_ids
    return user


async def get_current_user_optional(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Optional[User]:
    """可选登录（未登录返回 None，不抛异常）。"""
    try:
        return await get_current_user(request, db)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# 权限 / 角色依赖
# ---------------------------------------------------------------------------
def require_perm(*perms: str) -> Any:
    """生成「需要指定权限码」的依赖（多权限为 **与** 关系，全部满足才通过）。

    Args:
        *perms: 权限码，如 ``talent:write``、``ai:admin``。

    Returns:
        可被 ``Depends(...)`` 使用的异步校验函数，返回当前用户。
    """

    required: Sequence[str] = tuple(p for p in perms if p)

    async def _checker(user: User = Depends(get_current_user)) -> User:
        if not required:
            return user
        codes = user_perms(user)
        missing = [p for p in required if not has_perm(codes, p)]
        if missing:
            raise Forbidden(f"缺少权限：{', '.join(missing)}")
        return user

    _checker.__name__ = f"require_perm_{'_'.join(required)}" if required else "require_perm"
    return _checker


def require_any_perm(*perms: str) -> Any:
    """生成「满足任意一个权限码即可」的依赖。"""

    required: Sequence[str] = tuple(p for p in perms if p)

    async def _checker(user: User = Depends(get_current_user)) -> User:
        if not required:
            return user
        codes = user_perms(user)
        if not any(has_perm(codes, p) for p in required):
            raise Forbidden(f"缺少权限：{' 或 '.join(required)}")
        return user

    _checker.__name__ = "require_any_perm"
    return _checker


def require_roles(*roles: str) -> Any:
    """生成「需要指定角色」的依赖（任一角色命中即通过，admin 直通）。"""

    required: Sequence[str] = tuple(r for r in roles if r)

    async def _checker(user: User = Depends(get_current_user)) -> User:
        if not required:
            return user
        if not has_any_role(user_roles(user), required):
            raise Forbidden(f"仅限角色：{', '.join(required)}")
        return user

    _checker.__name__ = "require_roles"
    return _checker


def require_superuser() -> Any:
    """生成「仅超级管理员」的依赖。"""

    async def _checker(user: User = Depends(get_current_user)) -> User:
        if not user.is_superuser and "admin" not in user_roles(user):
            raise Forbidden("仅超级管理员可操作")
        return user

    _checker.__name__ = "require_superuser"
    return _checker


def require_all_perms(*perms: str) -> Any:
    """``require_perm`` 的显式别名（语义：必须同时满足全部权限码）。"""
    return require_perm(*perms)


# ---------------------------------------------------------------------------
# 契约别名（与平台工程约定保持一致，便于各队友按任一名称导入）
# ---------------------------------------------------------------------------
#: ``get_optional_user`` —— 可选登录用户（未登录返回 None）
get_optional_user = get_current_user_optional
#: ``get_session`` —— ``get_db`` 的别名
get_session = get_db
#: ``get_current_superuser`` —— 仅超管
get_current_superuser = require_superuser()


def get_pagination(page: int = 1, page_size: Optional[int] = None) -> tuple[int, int]:
    """统一分页参数解析（含上下限校正），返回 ``(page, page_size)``。"""
    from app.core.config import settings as _settings

    page = max(1, int(page or 1))
    size = int(page_size or _settings.DEFAULT_PAGE_SIZE)
    size = max(1, min(size, int(_settings.MAX_PAGE_SIZE)))
    return page, size


def ensure_owner_or_admin(
    user: User,
    owner_user_id: Optional[int],
    message: str = "只能操作本人的数据",
) -> None:
    """数据归属校验（本人或管理员可操作），否则抛 403。"""
    if user.is_superuser or "admin" in user_roles(user):
        return
    if owner_user_id is None or int(owner_user_id) != int(user.id):
        raise Forbidden(message)


def check_data_scope(user: User, owner_dept_id: Optional[int]) -> bool:
    """按角色数据范围判断是否可访问某部门数据（all / dept / self）。"""
    return can_access_dept(user, owner_dept_id)


# ---------------------------------------------------------------------------
# 用户数据范围（行级权限：all / dept / self）
# ---------------------------------------------------------------------------
def user_data_scope(user: User) -> str:
    """用户的最高数据范围：all > dept > self。"""
    if user.is_superuser:
        return "all"
    scopes = []
    for role in getattr(user, "roles", None) or []:
        scopes.append(str(getattr(role, "data_scope", "") or "self"))
    if "all" in scopes:
        return "all"
    if "dept" in scopes:
        return "dept"
    return "self"


def can_access_dept(user: User, dept_id: Optional[int]) -> bool:
    """判断用户是否可以访问指定部门的数据。

    manager 的管辖范围由 ``user._managed_dept_ids``（get_current_user 缓存）决定。
    """
    scope = user_data_scope(user)
    if scope == "all":
        return True
    if dept_id is None:
        return True
    if scope == "dept":
        managed = getattr(user, "_managed_dept_ids", None)
        if managed is None:
            managed = [getattr(user, "dept_id", None)]
        return int(dept_id) in [int(d) for d in managed if d is not None]
    # self 范围：只能访问自己的数据，部门维度不适用
    return False


__all__ = [
    "get_db",
    "get_optional_db",
    "get_session",
    "get_current_user",
    "get_current_user_optional",
    "get_optional_user",
    "get_current_superuser",
    "require_perm",
    "require_any_perm",
    "require_all_perms",
    "require_roles",
    "require_superuser",
    "user_perms",
    "user_roles",
    "user_context",
    "user_data_scope",
    "can_access_dept",
    "check_data_scope",
    "ensure_owner_or_admin",
    "get_pagination",
    "get_client_ip",
    "get_user_agent",
]

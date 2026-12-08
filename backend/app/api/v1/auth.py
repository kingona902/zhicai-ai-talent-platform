# -*- coding: utf-8 -*-
"""认证接口 ``/api/v1/auth``。

契约（docs/CONTRACT.md §2）
--------------------------
| 方法 | 路径                       | 说明                   | 返回 data |
|------|----------------------------|------------------------|-----------|
| POST | /auth/login                | 登录                   | {access_token,token_type,expires_in,user{...}} |
| POST | /auth/logout               | 登出                   | null |
| GET  | /auth/me                   | 当前用户               | user{...} |
| POST | /auth/sms/send             | 发送短信验证码         | {sent, code?, message} |
| POST | /auth/register             | 注册/激活并设置密码    | {access_token,...,user{...}} |
| POST | /auth/change-password      | 修改本人密码           | null |
| POST | /auth/reset-password       | 管理员重置用户密码     | {temp_password} |

实现要点
--------
* 密码校验走 ``app.core.security.verify_password``（PBKDF2-HMAC-SHA256）。
* 连续失败计数落 ``User.fail_count``，超过阈值锁定 ``User.locked_until``。
* 登录成功写 ``LoginLog`` + ``OperationLog`` 审计，刷新 ``last_login_at/login_count``。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Dict

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    ChangePasswordReq,
    ForgotPasswordReq,
    LoginReq,
    RegisterReq,
    ResetPasswordReq,
    SendSmsCodeReq,
)
from app.api.utils import iso, user_out, write_op_log
from app.core.config import settings
from app.core.deps import get_current_user, get_db, require_perm, get_client_ip, get_user_agent
from app.core.exceptions import BizError, Forbidden, Unauthorized
from app.core.response import ok
from app.core.security import create_access_token, hash_password, verify_password
from app.models import LoginLog, Role, SmsCode, User, user_roles
from app.models.mixins import UserStatus
from app.services.sms import generate_code, generate_temp_password, send_code as sms_send_code

logger = logging.getLogger("app.api.auth")

router = APIRouter(prefix="/auth", tags=["认证"])


def _dept_name(user: User) -> str:
    """安全取部门名（关系可能未加载）。"""
    try:
        return user.department.name if user.department else ""
    except Exception:  # noqa: BLE001
        return ""


async def _write_login_log(
    db: AsyncSession,
    request: Request,
    username: str,
    success: bool,
    user_id: int | None = None,
    fail_reason: str | None = None,
) -> None:
    """写登录日志（不阻断主流程）。"""
    from app.core.deps import get_client_ip, get_user_agent

    try:
        db.add(
            LoginLog(
                user_id=user_id,
                username=username,
                login_type="password",
                success=bool(success),
                fail_reason=(fail_reason or "")[:255] or None,
                ip_address=get_client_ip(request),
                user_agent=get_user_agent(request),
                device=(get_user_agent(request) or "")[:64] or None,
                login_at=datetime.now(),
            )
        )
        await db.flush()
    except Exception as exc:  # noqa: BLE001
        logger.warning("写登录日志失败：%s", exc)


@router.post("/login", summary="登录")
async def login(
    body: LoginReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """账号密码登录，返回 JWT 与用户信息。

    ``username`` 字段同时支持用户名与手机号。
    """
    username = body.username.strip()
    # 同时支持用户名 / 手机号登录
    stmt = select(User).where(
        or_(User.username == username, User.phone == username)
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if user is None or user.is_deleted:
        await _write_login_log(db, request, username, False, None, "用户不存在")
        raise BizError("用户名或密码错误", code="LOGIN_FAILED", http_status=401)

    now = datetime.now()
    if user.locked_until and user.locked_until > now:
        remain = int((user.locked_until - now).total_seconds() // 60) + 1
        raise BizError(
            f"账号已锁定，请 {remain} 分钟后再试",
            code="ACCOUNT_LOCKED",
            http_status=423,
        )
    if user.status == UserStatus.DISABLED:
        raise BizError("账号已被停用，请联系管理员", code="ACCOUNT_DISABLED", http_status=403)
    if user.status == UserStatus.PENDING:
        raise BizError("账号待审核，请联系管理员", code="ACCOUNT_PENDING", http_status=403)

    # PBKDF2 260k 迭代是同步 CPU 耗时（本机 ~400ms）：放线程池跑，
    # 冷登录期间事件循环不被堵住，其他人请求/健康检查照常响应。
    # 重复登录走 security 里的短 TTL 成功缓存，账号切换 ~20ms。
    from starlette.concurrency import run_in_threadpool

    if not await run_in_threadpool(verify_password, body.password, user.password_hash or ""):
        user.fail_count = int(user.fail_count or 0) + 1
        if user.fail_count >= int(settings.LOGIN_MAX_FAIL_TIMES):
            user.locked_until = now + timedelta(minutes=int(settings.LOGIN_LOCK_MINUTES))
            user.status = UserStatus.LOCKED
            user.fail_count = 0
            await _write_login_log(db, request, username, False, user.id, "连续失败触发锁定")
            # 失败计数与日志必须先提交，否则 get_db 在异常时 rollback 会把它们一起抹掉，
            # 导致锁定机制完全失效。提交后再抛 BizError。
            await db.commit()
            raise BizError(
                f"连续登录失败 {settings.LOGIN_MAX_FAIL_TIMES} 次，账号已锁定 {settings.LOGIN_LOCK_MINUTES} 分钟",
                code="ACCOUNT_LOCKED",
                http_status=423,
            )
        await _write_login_log(db, request, username, False, user.id, "密码错误")
        await db.commit()
        raise BizError("用户名或密码错误", code="LOGIN_FAILED", http_status=401)

    # ---------------- 登录成功 ----------------
    from app.core.deps import get_client_ip

    user.fail_count = 0
    user.locked_until = None
    if user.status == UserStatus.LOCKED:
        user.status = UserStatus.ACTIVE
    user.last_login_at = now
    user.last_login_ip = get_client_ip(request)
    user.login_count = int(user.login_count or 0) + 1

    # 触发角色/权限关系加载，供 JWT 附加声明使用
    try:
        _ = [r.code for r in (user.roles or [])]
        _ = [p for r in (user.roles or []) for p in (r.permissions or [])]
    except Exception:  # noqa: BLE001
        pass

    token = create_access_token(
        user.id,
        extra={
            "username": user.username,
            "name": user.real_name,
            "roles": user.role_codes,
        },
        expires_minutes=int(settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )

    await _write_login_log(db, request, username, True, user.id, None)
    await write_op_log(
        db,
        module="auth",
        action="login",
        user=user,
        operation=f"用户 {username} 登录成功",
        path="/api/v1/auth/login",
        method="POST",
        request=request,
    )
    await db.commit()

    payload = {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": int(settings.jwt_expire_seconds),
        "user": user_out(user, _dept_name(user)),
    }
    return ok(payload)


@router.post("/logout", summary="登出")
async def logout(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """登出（JWT 无状态，服务端仅记录审计；前端负责清 token）。"""
    await write_op_log(
        db,
        module="auth",
        action="logout",
        user=user,
        operation=f"用户 {user.username} 登出",
        path="/api/v1/auth/logout",
        method="POST",
        request=request,
    )
    return ok(None, message="已退出登录")


@router.get("/me", summary="当前登录用户")
async def me(user: User = Depends(get_current_user)) -> Dict[str, Any]:
    """返回当前登录用户信息（契约 §2）。"""
    if user is None:  # pragma: no cover - 依赖已保证
        raise Unauthorized()
    payload = user_out(user, _dept_name(user))
    payload["created_at"] = iso(user.created_at)
    return ok(payload)


# ---------------------------------------------------------------------------
# 短信验证码 / 注册
# ---------------------------------------------------------------------------
_PHONE_RE = __import__("re").compile(r"^1[3-9]\d{9}$")


def _validate_phone(phone: str) -> None:
    if not _PHONE_RE.match(phone):
        raise BizError("手机号格式不正确", code="INVALID_PHONE", http_status=400)


async def _check_send_rate_limit(db: AsyncSession, phone: str) -> None:
    """校验同一手机号的发送频率与每日上限。"""
    now = datetime.now()
    # 发送间隔
    recent = (
        await db.execute(
            select(SmsCode)
            .where(SmsCode.phone == phone, SmsCode.created_at > now - timedelta(seconds=int(settings.SMS_SEND_INTERVAL)))
            .order_by(SmsCode.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if recent is not None:
        raise BizError("验证码发送过于频繁，请稍后再试", code="SMS_TOO_FREQUENT", http_status=429)
    # 每日上限
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cnt = (
        await db.execute(
            select(func.count()).select_from(SmsCode).where(SmsCode.phone == phone, SmsCode.created_at >= day_start)
        )
    ).scalar_one() or 0
    if cnt >= int(settings.SMS_DAILY_LIMIT):
        raise BizError("今日验证码发送次数已达上限", code="SMS_DAILY_LIMIT", http_status=429)


@router.post("/sms/send", summary="发送短信验证码")
async def send_sms_code(
    body: SendSmsCodeReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """发送短信验证码（开发环境响应中会带回 code 字段，便于联调）。"""
    phone = body.phone
    scene = (body.scene or "register").strip() or "register"
    if scene not in ("register", "reset_password"):
        raise BizError("验证码场景不合法", code="INVALID_SCENE", http_status=400)
    _validate_phone(phone)

    await _check_send_rate_limit(db, phone)

    code = generate_code()
    expires_at = datetime.now() + timedelta(seconds=int(settings.SMS_CODE_TTL))
    record = SmsCode(
        phone=phone,
        code=code,
        scene=scene,
        expires_at=expires_at,
        ip_address=get_client_ip(request),
    )
    db.add(record)
    await db.flush()

    result = await sms_send_code(phone, code, scene)
    await db.commit()

    data: Dict[str, Any] = {"sent": bool(result.get("sent")), "message": result.get("message", "")}
    # 仅开发环境（mock）返回验证码明文
    if result.get("code"):
        data["code"] = result["code"]
    return ok(data)


async def _verify_sms_code(db: AsyncSession, phone: str, code: str, scene: str) -> SmsCode:
    """校验短信验证码，成功后标记已使用。失败超过阈值则锁定该条验证码。"""
    now = datetime.now()
    record = (
        await db.execute(
            select(SmsCode)
            .where(
                SmsCode.phone == phone,
                SmsCode.scene == scene,
                SmsCode.used.is_(False),
                SmsCode.expires_at > now,
            )
            .order_by(SmsCode.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if record is None:
        raise BizError("验证码已过期或不存在，请重新获取", code="SMS_CODE_INVALID", http_status=400)
    if int(record.fail_count or 0) >= int(settings.SMS_VERIFY_MAX_FAIL):
        record.used = True
        await db.commit()
        raise BizError("验证码错误次数过多，请重新获取", code="SMS_CODE_LOCKED", http_status=400)
    if record.code != code.strip():
        record.fail_count = int(record.fail_count or 0) + 1
        await db.commit()
        raise BizError("验证码不正确", code="SMS_CODE_WRONG", http_status=400)
    record.used = True
    return record


@router.post("/register", summary="注册/激活账号并设置密码")
async def register(
    body: RegisterReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """手机号验证码注册。

    * 仅激活管理员已预创建的账号（``status=PENDING``、无密码）。
    * 手机号未在系统中预创建时，拒绝注册（内部平台账号由管理员统一创建）。
    """
    phone = body.phone
    _validate_phone(phone)
    await _verify_sms_code(db, phone, body.code, "register")

    # 查找已存在用户
    user = (
        await db.execute(select(User).where(User.phone == phone))
    ).scalar_one_or_none()

    if user is None:
        # 内部平台：账号必须由管理员预创建，不允许陌生手机号自助注册
        raise BizError("该手机号未开通账号，请联系管理员创建", code="USER_NOT_FOUND", http_status=400)

    if user.is_deleted:
        raise BizError("账号已被删除，请联系管理员", code="USER_DELETED", http_status=400)
    if user.status == UserStatus.DISABLED:
        raise BizError("账号已被禁用，请联系管理员", code="USER_DISABLED", http_status=403)
    if user.status == UserStatus.LOCKED:
        raise BizError("账号已锁定，请稍后再试或联系管理员", code="USER_LOCKED", http_status=403)
    if user.password_hash and not getattr(user, "must_change_password", False):
        # 已有密码且非强制改密，不允许重复注册
        raise BizError("该手机号已注册，请直接登录", code="ALREADY_REGISTERED", http_status=400)

    # 激活账号：设置密码，PENDING→ACTIVE
    user.password_hash = hash_password(body.password)
    user.must_change_password = False
    user.password_updated_at = datetime.now()
    if user.status == UserStatus.PENDING:
        user.status = UserStatus.ACTIVE

    # 触发角色加载
    try:
        _ = [r.code for r in (user.roles or [])]
        _ = [p for r in (user.roles or []) for p in (r.permissions or [])]
    except Exception:  # noqa: BLE001
        pass

    token = create_access_token(
        user.id,
        extra={
            "username": user.username,
            "name": user.real_name,
            "roles": user.role_codes,
        },
        expires_minutes=int(settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )

    await _write_login_log(db, request, phone, True, user.id, None)
    await write_op_log(
        db,
        module="auth",
        action="register",
        user=user,
        operation=f"用户 {user.username} 注册/激活成功",
        path="/api/v1/auth/register",
        method="POST",
        request=request,
    )
    await db.commit()

    payload = {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": int(settings.jwt_expire_seconds),
        "user": user_out(user, _dept_name(user)),
    }
    return ok(payload)


# ---------------------------------------------------------------------------
# 密码修改 / 重置
# ---------------------------------------------------------------------------
@router.post("/change-password", summary="修改密码")
async def change_password(
    body: ChangePasswordReq,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """已登录用户修改密码。需校验原密码。"""
    from starlette.concurrency import run_in_threadpool

    if not await run_in_threadpool(verify_password, body.old_password, user.password_hash or ""):
        raise BizError("原密码不正确", code="OLD_PASSWORD_WRONG", http_status=400)
    # 新密码强度
    new_pwd = body.new_password
    if len(new_pwd) < 8 or not any(c.islower() for c in new_pwd) or not any(c.isupper() for c in new_pwd) or not any(c.isdigit() for c in new_pwd):
        raise BizError("新密码至少 8 位，且需包含大小写字母和数字", code="PASSWORD_WEAK", http_status=400)
    user.password_hash = hash_password(new_pwd)
    user.must_change_password = False
    user.password_updated_at = datetime.now()
    await db.commit()
    return ok(None, message="密码修改成功")


@router.post("/reset-password", summary="管理员重置用户密码")
async def reset_password(
    body: ResetPasswordReq,
    request: Request,
    admin: User = Depends(require_perm("ai:admin")),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """管理员重置指定用户密码为随机临时密码，并标记强制改密。"""
    target = await db.get(User, body.user_id)
    if target is None or target.is_deleted:
        from app.core.exceptions import NotFound

        raise NotFound("用户不存在")
    # 不允许重置超级管理员（除非操作者本人是超管）
    if target.is_superuser and not admin.is_superuser:
        raise Forbidden("不能重置超级管理员密码")

    temp_pwd = generate_temp_password()
    target.password_hash = hash_password(temp_pwd)
    target.must_change_password = True
    target.password_updated_at = datetime.now()
    target.fail_count = 0
    target.locked_until = None
    # LOCKED 或 PENDING 重置时都转 ACTIVE（已给临时密码，账号应可登录）；
    # DISABLED 账号保持禁用（密码重置与启用是独立操作）。
    if target.status in (UserStatus.LOCKED, UserStatus.PENDING):
        target.status = UserStatus.ACTIVE

    await write_op_log(
        db,
        module="auth",
        action="reset_password",
        user=admin,
        operation=f"管理员 {admin.username} 重置用户 {target.username} 的密码",
        path="/api/v1/auth/reset-password",
        method="POST",
        request=request,
    )
    await db.commit()
    return ok({"temp_password": temp_pwd}, message="密码已重置为临时密码，请通知用户登录后修改")


@router.post("/forgot-password", summary="自助找回密码")
async def forgot_password(
    body: ForgotPasswordReq,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """用户通过手机号验证码自助重置密码（无需管理员介入）。

    仅限已存在的 ACTIVE 账号使用；PENDING/DISABLED/LOCKED 账号不允许自助找回。
    """
    phone = body.phone
    _validate_phone(phone)
    await _verify_sms_code(db, phone, body.code, "reset_password")

    user = (
        await db.execute(select(User).where(User.phone == phone))
    ).scalar_one_or_none()
    if user is None or user.is_deleted:
        raise BizError("该手机号未开通账号，请联系管理员", code="USER_NOT_FOUND", http_status=400)
    if user.status == UserStatus.DISABLED:
        raise BizError("账号已被禁用，请联系管理员", code="USER_DISABLED", http_status=403)
    if user.status == UserStatus.LOCKED:
        raise BizError("账号已锁定，请稍后再试或联系管理员", code="USER_LOCKED", http_status=403)
    if user.status == UserStatus.PENDING:
        raise BizError("账号尚未激活，请先注册激活", code="USER_PENDING", http_status=400)

    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.password_updated_at = datetime.now()
    user.fail_count = 0
    user.locked_until = None

    await write_op_log(
        db,
        module="auth",
        action="forgot_password",
        user=user,
        operation=f"用户 {user.username} 通过手机号验证码自助重置密码",
        path="/api/v1/auth/forgot-password",
        method="POST",
        request=request,
    )
    await db.commit()
    return ok(None, message="密码已重置，请使用新密码登录")

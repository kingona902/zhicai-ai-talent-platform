# -*- coding: utf-8 -*-
"""安全组件：JWT 签发/校验、密码哈希（PBKDF2-HMAC-SHA256）、RBAC 权限码工具。

说明
----
* 密码哈希使用 **标准库** ``hashlib.pbkdf2_hmac`` 实现，不引入 bcrypt/passlib 等重量依赖，
  哈希串格式：``pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>``，便于跨语言校验与后续升级。
* JWT 使用 ``python-jose``；若运行环境缺失该库，退化为 HS256 的 **标准库实现**
  （hmac + base64url），保证零依赖下鉴权链路可用。
* 权限码采用 ``资源:动作`` 形式，如 ``talent:read``、``assess:manage``。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from app.core.config import settings

# ---------------------------------------------------------------------------
# JWT 后端选择：优先 python-jose，缺失则用标准库降级
# ---------------------------------------------------------------------------
try:  # pragma: no cover - 环境相关
    from jose import JWTError, jwt as jose_jwt

    _HAS_JOSE = True
except Exception:  # noqa: BLE001
    JWTError = Exception  # type: ignore[assignment,misc]
    jose_jwt = None  # type: ignore[assignment]
    _HAS_JOSE = False


# ------------------------------- 密码哈希 -------------------------------
_HASH_ALGO = "pbkdf2_sha256"

#: 成功校验的短缓存（账号切换加速）。失败不进缓存——爆破该多慢就多慢。
_VERIFY_CACHE_TTL = 120.0
_VERIFY_CACHE_MAX = 1024
_VERIFY_CACHE: "OrderedDict[tuple[str, str], tuple[float, bool]]" = OrderedDict()


def hash_password(password: str, iterations: Optional[int] = None) -> str:
    """生成 PBKDF2-HMAC-SHA256 密码哈希。

    Args:
        password: 明文密码。
        iterations: 迭代次数，默认取配置 ``PASSWORD_HASH_ITERATIONS``。

    Returns:
        形如 ``pbkdf2_sha256$260000$<salt_hex>$<dk_hex>`` 的哈希串。
    """
    if not isinstance(password, str) or not password:
        raise ValueError("密码不能为空")
    rounds = int(iterations or settings.PASSWORD_HASH_ITERATIONS)
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return f"{_HASH_ALGO}${rounds}${salt.hex()}${dk.hex()}"


def verify_password(password: str, hashed: str) -> bool:
    """校验明文密码与哈希串是否匹配（恒定时间比较，防时序攻击）。

    **短 TTL 成功缓存**（账号切换加速，2026-10-24）：PBKDF2 260k 迭代在这台机器上
    纯 CPU 要 ~400ms，「登录页换演示账号重新登录」每次都得付一遍。缓存只记**成功**
    （失败保持慢速，爆破抵抗力不变），key 含 ``hashed``——改密码后哈希即变，
    旧 key 自然失效，不需要手动清理。TTL 120s 兜底内存驻留时间。
    """
    if not password or not hashed:
        return False
    key = (password, hashed)
    now = time.monotonic()
    hit = _VERIFY_CACHE.get(key)
    if hit is not None:
        expire, ok = hit
        if now < expire:
            # 滑动续期：保活线程每 60s 验一次，条目就永远不过期、不留冷窗口
            _VERIFY_CACHE[key] = (now + _VERIFY_CACHE_TTL, ok)
            _VERIFY_CACHE.move_to_end(key)
            return ok
        _VERIFY_CACHE.pop(key, None)
    ok = _verify_password_raw(password, hashed)
    if ok:
        _VERIFY_CACHE[key] = (now + _VERIFY_CACHE_TTL, True)
        while len(_VERIFY_CACHE) > _VERIFY_CACHE_MAX:
            _VERIFY_CACHE.popitem(last=False)
    return ok


def _verify_password_raw(password: str, hashed: str) -> bool:
    """PBKDF2 实算（无缓存）。"""
    try:
        algo, rounds_s, salt_hex, dk_hex = hashed.split("$", 3)
        if algo != _HASH_ALGO:
            return False
        rounds = int(rounds_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(actual, expected)


def need_rehash(hashed: str) -> bool:
    """判断哈希串是否需要用当前配置的迭代次数重算（密码升级）。"""
    try:
        algo, rounds_s, _, _ = hashed.split("$", 3)
        return algo != _HASH_ALGO or int(rounds_s) < int(settings.PASSWORD_HASH_ITERATIONS)
    except (ValueError, TypeError):
        return True


# ------------------------------- 标准库 JWT 降级实现 -------------------------------
def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _jwt_encode_fallback(payload: Dict[str, Any], secret: str, algorithm: str = "HS256") -> str:
    """HS256 JWT 签发（标准库实现）。"""
    if algorithm != "HS256":
        raise ValueError("降级 JWT 实现仅支持 HS256")
    header = {"alg": "HS256", "typ": "JWT"}
    segs = [
        _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8")),
        _b64url_encode(json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")),
    ]
    signing_input = ".".join(segs).encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    segs.append(_b64url_encode(sig))
    return ".".join(segs)


def _jwt_decode_fallback(token: str, secret: str, algorithm: str = "HS256") -> Dict[str, Any]:
    """HS256 JWT 校验并解码（标准库实现）。"""
    parts = token.split(".")
    if len(parts) != 3:
        raise JWTError("令牌格式非法")
    head_b64, body_b64, sig_b64 = parts
    signing_input = f"{head_b64}.{body_b64}".encode("ascii")
    expected = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64url_decode(sig_b64)):
        raise JWTError("令牌签名校验失败")
    payload = json.loads(_b64url_decode(body_b64).decode("utf-8"))
    exp = payload.get("exp")
    if exp is not None and float(exp) < time.time():
        raise JWTError("令牌已过期")
    return payload


# ------------------------------- JWT 对外 API -------------------------------
def create_access_token(
    subject: str | int,
    extra: Optional[Dict[str, Any]] = None,
    expires_minutes: Optional[int] = None,
) -> str:
    """签发访问令牌。

    Args:
        subject: 令牌主体（通常是用户 ID）。
        extra: 附加声明，如 ``{"username": "admin", "roles": ["admin"], "perms": [...]}``。
        expires_minutes: 自定义有效期（分钟）。

    Returns:
        编码后的 JWT 字符串。
    """
    minutes = int(expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes)).timestamp()),
        "typ": "access",
        "jti": secrets.token_hex(8),
    }
    if extra:
        payload.update({k: v for k, v in extra.items() if k not in {"sub", "iat", "exp"}})
    return _encode_jwt(payload)


def create_refresh_token(subject: str | int, extra: Optional[Dict[str, Any]] = None) -> str:
    """签发刷新令牌（有效期更长、typ=refresh）。"""
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": str(subject),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=int(settings.REFRESH_TOKEN_EXPIRE_DAYS))).timestamp()),
        "typ": "refresh",
        "jti": secrets.token_hex(8),
    }
    if extra:
        payload.update({k: v for k, v in extra.items() if k not in {"sub", "iat", "exp"}})
    return _encode_jwt(payload)


def _encode_jwt(payload: Dict[str, Any]) -> str:
    if _HAS_JOSE and jose_jwt is not None:
        return jose_jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return _jwt_encode_fallback(payload, settings.SECRET_KEY, settings.JWT_ALGORITHM)


def decode_token(token: str) -> Dict[str, Any]:
    """解码并校验 JWT；失败抛 ``ValueError``（便于上层统一转换为 401）。"""
    if not token:
        raise ValueError("令牌为空")
    token = token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    try:
        if _HAS_JOSE and jose_jwt is not None:
            payload = jose_jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        else:
            payload = _jwt_decode_fallback(token, settings.SECRET_KEY, settings.JWT_ALGORITHM)
    except Exception as exc:  # noqa: BLE001 - 统一转换为 ValueError
        raise ValueError(f"令牌无效或已过期：{exc}") from exc
    if not isinstance(payload, dict) or not payload.get("sub"):
        raise ValueError("令牌缺少主体信息")
    return payload


def parse_bearer_token(authorization: Optional[str]) -> Optional[str]:
    """从 ``Authorization: Bearer <token>`` 头中提取令牌原文。"""
    if not authorization:
        return None
    parts = authorization.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    # 兼容直接传 token 的场景（如 SSE/EventSource 无法设置 header）
    if len(parts) == 1 and parts[0].count(".") == 2:
        return parts[0].strip()
    return None


def jwt_expire_seconds(exp: int | float | None) -> int:
    """计算令牌剩余有效秒数（用于前端续期提示）。"""
    if not exp:
        return 0
    return max(0, int(float(exp) - time.time()))


# ------------------------------- RBAC 工具 -------------------------------
def normalize_perms(perms: Iterable[str] | None) -> List[str]:
    """权限码去重、排序、去空。"""
    if not perms:
        return []
    return sorted({str(p).strip() for p in perms if str(p).strip()})


def has_perm(user_perms: Sequence[str] | None, perm: str) -> bool:
    """判断权限集合是否命中所需权限码（支持 ``*`` 超管通配与 ``talent:*`` 资源通配）。"""
    if not perm:
        return True
    perms = set(user_perms or [])
    if "*" in perms or "*:*" in perms:
        return True
    if perm in perms:
        return True
    if ":" in perm:
        resource = perm.split(":", 1)[0]
        if f"{resource}:*" in perms:
            return True
    return False


def has_any_perm(user_perms: Sequence[str] | None, required: Sequence[str] | None) -> bool:
    """满足任意一个权限码即通过。"""
    if not required:
        return True
    return any(has_perm(user_perms, p) for p in required)


def has_all_perms(user_perms: Sequence[str] | None, required: Sequence[str] | None) -> bool:
    """必须满足全部权限码。"""
    if not required:
        return True
    return all(has_perm(user_perms, p) for p in required)


def has_role(user_roles: Sequence[str] | None, role: str) -> bool:
    """判断是否拥有指定角色（``admin`` 视为超级角色，直接通过）。"""
    roles = set(user_roles or [])
    if "admin" in roles:
        return True
    return role in roles


def has_any_role(user_roles: Sequence[str] | None, required: Sequence[str] | None) -> bool:
    """满足任意一个角色即通过。"""
    if not required:
        return True
    roles = set(user_roles or [])
    if "admin" in roles:
        return True
    return bool(roles & set(required))


def expand_perm_patterns(perms: Iterable[str] | None) -> List[str]:
    """展开 ``resource:*`` 形式的通配权限为「资源下所有已知动作」。

    仅用于前端菜单/按钮渲染的便利函数，服务端鉴权仍以 ``has_perm`` 为准。
    """
    result: set[str] = set()
    for perm in normalize_perms(perms):
        if perm.endswith(":*"):
            resource = perm.split(":", 1)[0]
            for action in PERM_ACTIONS:
                result.add(f"{resource}:{action}")
        elif perm == "*" or perm == "*:*":
            for resource in PERM_RESOURCES:
                for action in PERM_ACTIONS:
                    result.add(f"{resource}:{action}")
        else:
            result.add(perm)
    return sorted(result)


#: 平台标准动作集合
PERM_ACTIONS: tuple[str, ...] = ("read", "write", "manage", "export", "admin")
#: 平台标准资源集合
PERM_RESOURCES: tuple[str, ...] = (
    "talent",
    "assess",
    "match",
    "train",
    "kb",
    "ai",
    "data",
    "report",
    "org",
    "system",
)


def mask_secret(value: Optional[str], keep: int = 4) -> str:
    """敏感配置脱敏展示（如 API Key -> ``sk-1****abcd``）。"""
    if not value:
        return ""
    text = str(value)
    if len(text) <= keep * 2:
        return "*" * len(text)
    return f"{text[:keep]}{'*' * 4}{text[-keep:]}"


__all__ = [
    "hash_password",
    "verify_password",
    "need_rehash",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "parse_bearer_token",
    "jwt_expire_seconds",
    "normalize_perms",
    "has_perm",
    "has_any_perm",
    "has_all_perms",
    "has_role",
    "has_any_role",
    "expand_perm_patterns",
    "mask_secret",
    "PERM_ACTIONS",
    "PERM_RESOURCES",
]

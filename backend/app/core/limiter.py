# -*- coding: utf-8 -*-
"""接口限流与熔断降级。

设计
----
* :class:`RateLimiter` —— 抽象限流器；默认 :class:`MemoryRateLimiter`
  实现「滑动窗口 + 令牌桶」混合策略，按 ``IP + 用户 + 路径`` 维度计数；
  ``RATE_LIMIT_DRIVER=redis`` 时可切换到 :class:`RedisRateLimiter`（需 redis 依赖，
  未安装时自动回退内存实现，保证零依赖可运行）。
* :class:`RateLimitMiddleware` —— ASGI 中间件，超限返回 429 统一响应体。
* :class:`CircuitBreaker` —— 简单熔断器（失败阈值 / 静默恢复 / 慢请求判定），
  用于外部依赖（LLM / Milvus / Dify / 第三方接口）的快速失败与降级。
* :class:`CircuitBreakerRegistry` —— 按资源名管理多个熔断器。
"""

from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, Optional, Tuple

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp

from app.core.config import settings
from app.core.response import fail, get_trace_id

logger = logging.getLogger("app.limiter")


# ---------------------------------------------------------------------------
# 限流结果
# ---------------------------------------------------------------------------
@dataclass
class RateLimitResult:
    """限流判定结果。"""

    allowed: bool
    limit: int
    remaining: int
    reset_after: float
    retry_after: int = 0

    def headers(self) -> Dict[str, str]:
        """转换为响应头（标准 RateLimit-* 语义）。"""
        return {
            "X-RateLimit-Limit": str(self.limit),
            "X-RateLimit-Remaining": str(max(0, self.remaining)),
            "X-RateLimit-Reset": str(int(self.reset_after)),
            **({"Retry-After": str(self.retry_after)} if not self.allowed else {}),
        }


# ---------------------------------------------------------------------------
# 内存限流器（滑动窗口 + 令牌桶）
# ---------------------------------------------------------------------------
class MemoryRateLimiter:
    """进程内滑动窗口限流器（线程安全，适合单实例/开发环境）。

    策略：在 ``window`` 秒窗口内最多允许 ``limit`` 次请求；
    超出后进入「惩罚桶」，按缺口返回 ``Retry-After``。
    """

    def __init__(self, limit: int = 300, window: int = 60, max_keys: int = 20000) -> None:
        self.limit = max(1, int(limit))
        self.window = max(1, int(window))
        self.max_keys = max(1000, int(max_keys))
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()
        self._last_cleanup = time.time()

    def _cleanup(self, now: float) -> None:
        """定期清理过期 key，防止内存膨胀。"""
        if now - self._last_cleanup < self.window and len(self._hits) < self.max_keys:
            return
        self._last_cleanup = now
        deadline = now - self.window
        stale = [k for k, dq in self._hits.items() if not dq or dq[-1] < deadline]
        for key in stale[: self.max_keys // 2]:
            self._hits.pop(key, None)

    def check(self, key: str, cost: int = 1) -> RateLimitResult:
        """判定一次请求是否放行。"""
        now = time.time()
        with self._lock:
            self._cleanup(now)
            dq = self._hits.get(key)
            if dq is None:
                dq = deque()
                self._hits[key] = dq
            # 滑出窗口
            deadline = now - self.window
            while dq and dq[0] < deadline:
                dq.popleft()

            if len(dq) + cost <= self.limit:
                for _ in range(cost):
                    dq.append(now)
                remaining = self.limit - len(dq)
                reset_after = self.window - (now - dq[0]) if dq else self.window
                return RateLimitResult(True, self.limit, remaining, reset_after)

            # 超限：按最早一次请求计算重试时间
            oldest = dq[0] if dq else now
            retry_after = max(1, int(self.window - (now - oldest)))
            return RateLimitResult(False, self.limit, 0, retry_after, retry_after)

    def reset(self, key: Optional[str] = None) -> None:
        """清空计数（测试或管理接口用）。"""
        with self._lock:
            if key is None:
                self._hits.clear()
            else:
                self._hits.pop(key, None)

    def stats(self) -> Dict[str, Any]:
        """当前限流器统计。"""
        with self._lock:
            return {"keys": len(self._hits), "limit": self.limit, "window": self.window}


class RedisRateLimiter:
    """Redis 限流器（生产环境；缺少 redis 依赖时自动降级为内存实现）。

    Redis 侧使用 INCR + EXPIRE 的固定窗口，等价语义且可横向扩展。
    """

    def __init__(self, url: str, limit: int = 300, window: int = 60) -> None:
        self.url = url
        self.limit = max(1, int(limit))
        self.window = max(1, int(window))
        self._fallback = MemoryRateLimiter(limit=limit, window=window)
        self._client: Any = None
        try:  # pragma: no cover - 取决于运行环境是否安装 redis
            import redis.asyncio as aioredis  # type: ignore

            self._client = aioredis.from_url(url, decode_responses=True)
        except Exception:  # noqa: BLE001
            logger.warning("redis 不可用（%s），限流降级为内存实现", url)
            self._client = None

    async def check_async(self, key: str, cost: int = 1) -> RateLimitResult:
        """异步判定（Redis INCR + EXPIRE）。"""
        if self._client is None:
            return self._fallback.check(key, cost)
        try:  # pragma: no cover
            bucket = f"rl:{key}:{int(time.time()) // self.window}"
            count = await self._client.incrby(bucket, cost)
            if count == cost:
                await self._client.expire(bucket, self.window * 2)
            remaining = self.limit - int(count)
            if remaining >= 0:
                return RateLimitResult(True, self.limit, remaining, float(self.window))
            return RateLimitResult(False, self.limit, 0, float(self.window), self.window)
        except Exception:  # noqa: BLE001 - Redis 故障时降级，保证业务可用
            return self._fallback.check(key, cost)

    def check(self, key: str, cost: int = 1) -> RateLimitResult:
        """同步兼容入口（内部走内存实现）。"""
        return self._fallback.check(key, cost)


#: 全局限流器单例
_limiter: Optional[Any] = None


def get_limiter() -> Any:
    """获取全局限流器（按配置选择 redis / memory 驱动）。"""
    global _limiter
    if _limiter is None:
        if (settings.RATE_LIMIT_DRIVER or "memory").lower() == "redis" and settings.REDIS_URL:
            _limiter = RedisRateLimiter(
                settings.REDIS_URL,
                limit=settings.RATE_LIMIT_REQUESTS,
                window=settings.RATE_LIMIT_WINDOW_SECONDS,
            )
        else:
            _limiter = MemoryRateLimiter(
                limit=settings.RATE_LIMIT_REQUESTS,
                window=settings.RATE_LIMIT_WINDOW_SECONDS,
            )
    return _limiter


def reset_limiter() -> None:
    """重置全局限流器（测试用）。"""
    global _limiter
    _limiter = None


def _client_key(request: Request) -> str:
    """构造限流维度 key：优先用户 ID，其次 IP，并区分路径前缀。"""
    user_id = getattr(request.state, "user_id", None)
    if user_id:
        ident = f"u{user_id}"
    else:
        forwarded = request.headers.get("x-forwarded-for")
        ip = forwarded.split(",")[0].strip() if forwarded else (
            request.client.host if request.client else "unknown"
        )
        ident = f"ip{ip}"
    # 按一级资源前缀限流（/api/v1/talent/... -> /api/v1/talent）
    parts = [p for p in request.url.path.split("/") if p]
    scope = "/".join(parts[:3]) if len(parts) >= 3 else request.url.path
    return f"{ident}:{request.method}:{scope}"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """限流中间件：超限返回统一 429 响应体。"""

    def __init__(
        self,
        app: ASGIApp,
        enabled: Optional[bool] = None,
        whitelist: Optional[list[str]] = None,
    ) -> None:
        super().__init__(app)
        self.enabled = settings.RATE_LIMIT_ENABLED if enabled is None else enabled
        self.whitelist = whitelist if whitelist is not None else settings.rate_limit_whitelist

    async def dispatch(self, request: Request, call_next):
        if not self.enabled or self._is_whitelisted(request.url.path):
            return await call_next(request)

        limiter = get_limiter()
        key = _client_key(request)
        try:
            if hasattr(limiter, "check_async"):
                result: RateLimitResult = await limiter.check_async(key)
            else:
                result = limiter.check(key)
        except Exception as exc:  # noqa: BLE001 - 限流器故障不阻断业务
            logger.warning("限流器异常，放行请求：%s", exc)
            return await call_next(request)

        if not result.allowed:
            body = fail(
                message=f"请求过于频繁，请 {result.retry_after} 秒后重试",
                code="RATE_LIMITED",
            )
            body["traceId"] = get_trace_id()
            headers = result.headers()
            headers["X-Trace-Id"] = body["traceId"]
            logger.warning("触发限流 key=%s retry_after=%ss", key, result.retry_after)
            return JSONResponse(status_code=429, content=body, headers=headers)

        response = await call_next(request)
        for name, value in result.headers().items():
            response.headers.setdefault(name, value)
        return response

    def _is_whitelisted(self, path: str) -> bool:
        """白名单路径放行（健康检查、登录、文档）。"""
        return any(path.startswith(prefix) for prefix in self.whitelist if prefix)


# ---------------------------------------------------------------------------
# 熔断器
# ---------------------------------------------------------------------------
class CircuitState:
    """熔断器状态常量。"""

    CLOSED = "closed"  # 正常
    OPEN = "open"  # 熔断（快速失败）
    HALF_OPEN = "half_open"  # 半开（试探恢复）


@dataclass
class CircuitBreaker:
    """简单熔断器。

    规则：
        * 连续失败达到 ``fail_threshold`` -> 打开（OPEN），期间调用直接抛出降级异常；
        * 打开 ``reset_seconds`` 后进入 HALF_OPEN，允许一次试探；
        * 试探成功 -> 关闭（CLOSED），失败 -> 重新打开。
    """

    name: str = "default"
    fail_threshold: int = 10
    reset_seconds: int = 30
    slow_ms: int = 3000

    state: str = CircuitState.CLOSED
    fail_count: int = 0
    success_count: int = 0
    opened_at: float = 0.0
    last_error: Optional[str] = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def allow(self) -> bool:
        """判断当前是否允许调用。"""
        with self._lock:
            if self.state == CircuitState.CLOSED:
                return True
            if self.state == CircuitState.OPEN:
                if time.time() - self.opened_at >= self.reset_seconds:
                    self.state = CircuitState.HALF_OPEN
                    logger.info("熔断器 %s 进入半开状态，开始试探", self.name)
                    return True
                return False
            # HALF_OPEN：允许试探
            return True

    def record_success(self, elapsed_ms: Optional[float] = None) -> None:
        """记录一次成功调用。"""
        with self._lock:
            self.success_count += 1
            self.fail_count = 0
            if self.state in (CircuitState.HALF_OPEN, CircuitState.OPEN):
                self.state = CircuitState.CLOSED
                logger.info("熔断器 %s 恢复为关闭状态", self.name)
            if elapsed_ms is not None and elapsed_ms > self.slow_ms:
                logger.warning("熔断器 %s 检测到慢调用 %.0fms", self.name, elapsed_ms)

    def record_failure(self, error: Optional[str] = None) -> None:
        """记录一次失败调用，达到阈值则熔断。"""
        with self._lock:
            self.fail_count += 1
            self.last_error = error
            if self.state == CircuitState.HALF_OPEN or self.fail_count >= self.fail_threshold:
                self.state = CircuitState.OPEN
                self.opened_at = time.time()
                logger.error(
                    "熔断器 %s 打开（连续失败 %d 次，最近错误：%s）",
                    self.name,
                    self.fail_count,
                    error,
                )

    def reset(self) -> None:
        """重置熔断器。"""
        with self._lock:
            self.state = CircuitState.CLOSED
            self.fail_count = 0
            self.opened_at = 0.0
            self.last_error = None

    def snapshot(self) -> Dict[str, Any]:
        """熔断器快照（监控接口用）。"""
        return {
            "name": self.name,
            "state": self.state,
            "fail_count": self.fail_count,
            "success_count": self.success_count,
            "reset_seconds": self.reset_seconds,
            "last_error": self.last_error,
        }


class CircuitBreakerRegistry:
    """按资源名管理熔断器（LLM / Milvus / Dify / 第三方 API 等）。"""

    def __init__(self) -> None:
        self._breakers: Dict[str, CircuitBreaker] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> CircuitBreaker:
        """获取（或创建）指定资源的熔断器。"""
        breaker = self._breakers.get(name)
        if breaker is not None:
            return breaker
        with self._lock:
            breaker = self._breakers.get(name)
            if breaker is None:
                breaker = CircuitBreaker(
                    name=name,
                    fail_threshold=settings.CIRCUIT_BREAKER_FAIL_THRESHOLD,
                    reset_seconds=settings.CIRCUIT_BREAKER_RESET_SECONDS,
                    slow_ms=settings.CIRCUIT_BREAKER_SLOW_MS,
                )
                self._breakers[name] = breaker
            return breaker

    async def call(self, name: str, func: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """通过熔断器调用异步函数（熔断打开时抛出 ``CircuitOpenError``）。"""
        if not settings.CIRCUIT_BREAKER_ENABLED:
            return await func(*args, **kwargs)

        breaker = self.get(name)
        if not breaker.allow():
            raise CircuitOpenError(f"依赖服务 {name} 处于熔断状态，已快速失败")

        started = time.perf_counter()
        try:
            result = await func(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - 统一记录后抛出
            breaker.record_failure(str(exc))
            raise
        breaker.record_success((time.perf_counter() - started) * 1000)
        return result

    def snapshot(self) -> list[Dict[str, Any]]:
        """全部熔断器快照。"""
        return [b.snapshot() for b in self._breakers.values()]

    def reset_all(self) -> None:
        """重置全部熔断器。"""
        for breaker in self._breakers.values():
            breaker.reset()


class CircuitOpenError(RuntimeError):
    """熔断打开或依赖不可用时的降级异常。"""


#: 全局熔断器注册表
circuit_registry = CircuitBreakerRegistry()


def circuit_breaker(name: str) -> CircuitBreaker:
    """快捷获取熔断器。"""
    return circuit_registry.get(name)


# ---------------------------------------------------------------------------
# 重试：错误分类 + 指数退避 + 随机抖动
# ---------------------------------------------------------------------------
#: 可重试的 HTTP 状态码（限流 / 网关抖动 / 服务端临时故障）
_RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})


def is_retryable_error(exc: BaseException) -> bool:
    """区分可重试与不可重试错误。

    * 熔断打开 → 不可重试（应立刻降级到下一档 / 本地）
    * 超时 / 连接失败 / 网络错误 → 可重试
    * HTTP 408/429/5xx → 可重试；其余 4xx（鉴权/参数/不存在）→ 不可重试
    * 其它未知异常 → 可重试一次（网络层偶发）
    """
    if isinstance(exc, CircuitOpenError):
        return False

    # httpx 系列（延迟判定，避免硬依赖）
    name = type(exc).__name__
    module = type(exc).__module__ or ""
    if "httpx" in module or name.startswith("HTTPStatus"):
        status = getattr(exc, "response", None)
        code = getattr(status, "status_code", None) if status is not None else None
        if code is not None:
            return int(code) in _RETRYABLE_STATUS
        # TimeoutException / ConnectError / NetworkError / RemoteProtocolError
        if any(k in name for k in ("Timeout", "Connect", "Network", "RemoteProtocol", "ReadError", "WriteError")):
            return True
        return True

    if any(k in name for k in ("Timeout", "Connection", "BrokenPipe", "Reset")):
        return True
    return True


def is_circuit_open_error(exc: BaseException) -> bool:
    """是否为熔断打开异常（调用方应跳过本档重试）。"""
    return isinstance(exc, CircuitOpenError)


async def retry_backoff(attempt: int, *, base: float = 0.3, cap: float = 2.0, jitter: float = 0.3) -> None:
    """指数退避 + 均匀随机抖动：``min(cap, base * 2^attempt) + U(0, jitter)``。

    抖动避免多实例同时重试造成「惊群」打爆上游。
    """
    delay = min(cap, base * (2 ** max(0, attempt))) + random.uniform(0.0, max(0.0, jitter))
    await asyncio.sleep(delay)


# ---------------------------------------------------------------------------
# 简易缓存（Redis 可切换，默认内存；供热点数据/权限缓存使用）
# ---------------------------------------------------------------------------
class MemoryCache:
    """进程内 TTL 缓存（线程安全）。"""

    def __init__(self, default_ttl: int = 300) -> None:
        self.default_ttl = default_ttl
        self._store: Dict[str, Tuple[Any, float]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[Any]:
        """读取缓存（过期返回 None）。"""
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return None
            value, expire_at = item
            if expire_at and expire_at < time.time():
                self._store.pop(key, None)
                return None
            return value

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        """写入缓存。"""
        expire_at = time.time() + (ttl if ttl is not None else self.default_ttl)
        with self._lock:
            self._store[key] = (value, expire_at)

    def delete(self, key: str) -> None:
        """删除缓存项。"""
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        """清空缓存。"""
        with self._lock:
            self._store.clear()

    def stats(self) -> Dict[str, Any]:
        """缓存统计。"""
        with self._lock:
            now = time.time()
            alive = sum(1 for _, exp in self._store.values() if not exp or exp >= now)
            return {"size": len(self._store), "alive": alive, "default_ttl": self.default_ttl}


_cache: Optional[MemoryCache] = None


def get_cache() -> MemoryCache:
    """获取全局缓存实例。"""
    global _cache
    if _cache is None:
        _cache = MemoryCache(default_ttl=settings.CACHE_DEFAULT_TTL)
    return _cache


__all__ = [
    "RateLimitResult",
    "MemoryRateLimiter",
    "RedisRateLimiter",
    "RateLimitMiddleware",
    "get_limiter",
    "reset_limiter",
    "CircuitState",
    "CircuitBreaker",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "circuit_registry",
    "circuit_breaker",
    "is_retryable_error",
    "is_circuit_open_error",
    "retry_backoff",
    "MemoryCache",
    "get_cache",
]

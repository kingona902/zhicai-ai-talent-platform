# -*- coding: utf-8 -*-
"""统一日志与链路追踪（traceId）。

能力
----
1. :func:`configure_logging` —— 统一日志格式（文件 + 控制台），按大小滚动。
2. :class:`TraceIdMiddleware` —— 为每个请求生成/透传 ``X-Trace-Id``，写入
   :mod:`app.core.response` 的上下文变量，贯穿响应体、异常处理与业务日志。
3. :class:`AccessLogMiddleware` —— 记录访问日志（方法/路径/状态码/耗时/IP）。
4. :func:`write_operation_log` / :func:`write_audit_log` —— 操作/审计日志落库工具，
   供 api 层中间件与业务代码调用（全部走 ORM，无裸 SQL）。
"""

from __future__ import annotations

import logging
import logging.handlers
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

from app.core.config import settings
from app.core.response import get_trace_id, new_trace_id, set_trace_id

#: 日志格式（含 traceId，便于全链路检索）
LOG_FORMAT = (
    "%(asctime)s | %(levelname)-7s | %(name)s:%(lineno)d | trace=%(trace_id)s | %(message)s"
)
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class TraceIdFilter(logging.Filter):
    """把当前请求的 traceId 注入日志记录（无请求上下文时输出 ``-``）。"""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            record.trace_id = get_trace_id()
        except Exception:  # noqa: BLE001 - 日志永不因上下文异常而失败
            record.trace_id = "-"
        return True


_CONFIGURED = False


def configure_logging(level: Optional[str] = None, log_dir: Optional[str] = None) -> logging.Logger:
    """初始化全局日志（幂等，可重复调用）。

    Args:
        level: 日志级别，默认取配置 ``LOG_LEVEL``。
        log_dir: 日志目录，默认取配置 ``LOG_DIR_PATH``。

    Returns:
        应用根 logger。
    """
    global _CONFIGURED
    root = logging.getLogger("app")
    if _CONFIGURED:
        return root

    log_level = getattr(logging, (level or settings.LOG_LEVEL or "INFO").upper(), logging.INFO)
    root.setLevel(log_level)
    root.propagate = False

    formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)
    trace_filter = TraceIdFilter()

    # 控制台
    console = logging.StreamHandler()
    console.setLevel(log_level)
    console.setFormatter(formatter)
    console.addFilter(trace_filter)
    root.addHandler(console)

    # 文件（按大小滚动）
    try:
        directory = Path(log_dir or settings.LOG_DIR_PATH)
        directory.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            filename=str(directory / "app.log"),
            maxBytes=int(settings.LOG_MAX_BYTES),
            backupCount=int(settings.LOG_BACKUP_COUNT),
            encoding="utf-8",
        )
        file_handler.setLevel(log_level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(trace_filter)
        root.addHandler(file_handler)
    except Exception as exc:  # noqa: BLE001 - 文件不可写时降级为仅控制台
        root.warning("日志文件初始化失败，仅使用控制台输出：%s", exc)

    # 降低第三方库噪音
    for noisy in ("sqlalchemy.engine", "aiosqlite", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, log_level))

    _CONFIGURED = True
    root.info("日志系统初始化完成 level=%s", logging.getLevelName(log_level))
    return root


def get_logger(name: str = "app") -> logging.Logger:
    """获取业务 logger（自动挂载 traceId 过滤器）。"""
    logger = logging.getLogger(name if name.startswith("app") else f"app.{name}")
    if not any(isinstance(f, TraceIdFilter) for f in logger.filters):
        logger.addFilter(TraceIdFilter())
    return logger


#: 请求级 logger
access_logger = get_logger("app.access")


class TraceIdMiddleware(BaseHTTPMiddleware):
    """为每个请求建立 traceId 上下文，并在响应头回传 ``X-Trace-Id``。"""

    HEADER = "X-Trace-Id"

    def __init__(self, app: ASGIApp, header_name: str = "X-Trace-Id") -> None:
        super().__init__(app)
        self.header_name = header_name

    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get(self.header_name) or request.headers.get("X-Request-Id")
        trace_id = (incoming or "").strip()[:64] or new_trace_id()
        set_trace_id(trace_id)
        request.state.trace_id = trace_id
        try:
            response: Response = await call_next(request)
        finally:
            pass
        response.headers[self.header_name] = trace_id
        return response


class AccessLogMiddleware(BaseHTTPMiddleware):
    """访问日志中间件（方法 / 路径 / 状态码 / 耗时 / 客户端 IP / traceId）。"""

    def __init__(self, app: ASGIApp, skip_paths: Optional[set[str]] = None) -> None:
        super().__init__(app)
        self.skip_paths = skip_paths or {"/health", "/metrics", "/favicon.ico", "/openapi.json"}

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in self.skip_paths:
            return await call_next(request)

        started = time.perf_counter()
        status_code = 500
        try:
            response: Response = await call_next(request)
            status_code = response.status_code
            return response
        except Exception:
            raise
        finally:
            cost_ms = int((time.perf_counter() - started) * 1000)
            client = request.client.host if request.client else "-"
            access_logger.info(
                "%s %s -> %s | %dms | ip=%s | ua=%s",
                request.method,
                path,
                status_code,
                cost_ms,
                client,
                (request.headers.get("user-agent") or "-")[:80],
            )


# ---------------------------------------------------------------------------
# 操作日志 / 审计日志落库（ORM）
# ---------------------------------------------------------------------------
async def write_operation_log(
    db,
    *,
    module: str,
    action: str,
    operation: Optional[str] = None,
    user_id: Optional[int] = None,
    user_name: Optional[str] = None,
    real_name: Optional[str] = None,
    dept_id: Optional[int] = None,
    method: Optional[str] = None,
    path: Optional[str] = None,
    query_params: Optional[Dict[str, Any]] = None,
    request_body: Optional[Dict[str, Any]] = None,
    response_code: Optional[int] = None,
    http_status: Optional[int] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    duration_ms: Optional[int] = None,
    success: bool = True,
    error_message: Optional[str] = None,
) -> Any:
    """写入操作日志（接受 AsyncSession，由调用方决定事务边界）。"""
    from app.models.ops import OperationLog  # 延迟导入，避免与 models 循环

    if not settings.AUDIT_LOG_ENABLED:
        return None
    log = OperationLog(
        trace_id=get_trace_id(),
        user_id=user_id,
        user_name=user_name,
        real_name=real_name,
        dept_id=dept_id,
        module=module,
        action=action,
        operation=operation,
        method=method,
        path=path,
        query_params=query_params,
        request_body=request_body,
        response_code=response_code,
        http_status=http_status,
        ip_address=ip_address,
        user_agent=(user_agent or "")[:255] or None,
        duration_ms=duration_ms,
        success=success,
        error_message=error_message,
    )
    db.add(log)
    return log


async def write_audit_log(
    db,
    *,
    action: str,
    entity_type: str,
    entity_id: Optional[int] = None,
    entity_name: Optional[str] = None,
    module: Optional[str] = None,
    operator_id: Optional[int] = None,
    operator_name: Optional[str] = None,
    before_json: Optional[Dict[str, Any]] = None,
    after_json: Optional[Dict[str, Any]] = None,
    diff_json: Optional[Dict[str, Any]] = None,
    reason: Optional[str] = None,
    ip_address: Optional[str] = None,
    risk_level: str = "low",
    success: bool = True,
) -> Any:
    """写入审计日志（记录数据变更前后快照）。"""
    from app.models.ops import AuditLog

    log = AuditLog(
        audit_no=f"AUD{int(time.time())}{uuid.uuid4().hex[:6].upper()}",
        operator_id=operator_id,
        operator_name=operator_name,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        entity_name=entity_name,
        module=module,
        before_json=before_json,
        after_json=after_json,
        diff_json=diff_json,
        reason=reason,
        ip_address=ip_address,
        risk_level=risk_level,
        success=success,
        trace_id=get_trace_id(),
    )
    db.add(log)
    return log


def diff_snapshots(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """比较变更前后快照，返回字段级差异（审计用）。"""
    before = before or {}
    after = after or {}
    changed: Dict[str, Any] = {}
    for key in set(before) | set(after):
        old, new = before.get(key), after.get(key)
        if old != new:
            changed[key] = {"before": old, "after": new}
    return changed


def client_ip(request: Request) -> str:
    """从请求中解析真实客户端 IP（兼容反向代理）。"""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


__all__ = [
    "configure_logging",
    "get_logger",
    "get_trace_id",
    "set_trace_id",
    "new_trace_id",
    "TraceIdMiddleware",
    "AccessLogMiddleware",
    "TraceIdFilter",
    "write_operation_log",
    "write_audit_log",
    "diff_snapshots",
    "client_ip",
    "LOG_FORMAT",
]

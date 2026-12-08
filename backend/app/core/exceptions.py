# -*- coding: utf-8 -*-
"""统一业务异常与全局异常处理器。

用法::

    from app.core.exceptions import BizError
    raise BizError("人才档案不存在", code="TALENT_NOT_FOUND", http_status=404)

错误码约定
----------
* ``BIZ_ERROR``       通用业务错误（400）
* ``UNAUTHORIZED``    未登录/令牌失效（401）
* ``FORBIDDEN``       权限不足（403）
* ``NOT_FOUND``       资源不存在（404）
* ``VALIDATION_ERROR``参数校验失败（422）
* ``RATE_LIMITED``    触发限流（429）
* ``INTERNAL_ERROR``  服务内部错误（500）
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.response import fail, get_trace_id, new_trace_id, set_trace_id

logger = logging.getLogger("app.exception")


# ------------------------------- 业务异常 -------------------------------
class BizError(Exception):
    """统一业务异常。

    Args:
        message: 面向用户的错误提示（中文，可直接展示）。
        code: 业务错误码（字符串，便于前端分支判断）。
        http_status: HTTP 状态码，默认 400。
        data: 附加错误数据（如字段级校验明细）。
    """

    def __init__(
        self,
        message: str = "业务处理失败",
        code: str = "BIZ_ERROR",
        http_status: int = 400,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.message: str = message
        self.code: str = code
        self.http_status: int = int(http_status)
        self.data: Any = data

    def to_body(self) -> Dict[str, Any]:
        """转换为统一失败响应体。"""
        return fail(message=self.message, code=self.code, data=self.data, http_status=self.http_status)

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"BizError(code={self.code!r}, message={self.message!r}, http_status={self.http_status})"


# ------------------------------- 常用快捷异常 -------------------------------
def Unauthorized(message: str = "登录状态已失效，请重新登录", code: str = "UNAUTHORIZED") -> BizError:
    """401 未认证。"""
    return BizError(message, code=code, http_status=401)


def Forbidden(message: str = "无权访问该资源", code: str = "FORBIDDEN") -> BizError:
    """403 无权限。"""
    return BizError(message, code=code, http_status=403)


def NotFound(message: str = "资源不存在", code: str = "NOT_FOUND") -> BizError:
    """404 资源不存在。"""
    return BizError(message, code=code, http_status=404)


def ValidationFailed(message: str = "参数校验失败", data: Any = None) -> BizError:
    """422 参数校验失败。"""
    return BizError(message, code="VALIDATION_ERROR", http_status=422, data=data)


def RateLimited(message: str = "请求过于频繁，请稍后重试") -> BizError:
    """429 触发限流。"""
    return BizError(message, code="RATE_LIMITED", http_status=429)


# ------------------------------- 异常处理器 -------------------------------
def _json(status_code: int, body: Dict[str, Any]) -> JSONResponse:
    """构造 JSONResponse（自动带上 traceId 响应头，便于前端排障）。"""
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers={"X-Trace-Id": body.get("traceId") or get_trace_id()},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """在 FastAPI 应用上注册全局异常处理器。

    覆盖范围：
        1. :class:`BizError`            —— 业务异常
        2. ``RequestValidationError``   —— 请求参数校验
        3. ``StarletteHTTPException``   —— 框架 HTTP 异常（404/405 等）
        4. ``Exception``                —— 兜底未知异常（记录完整堆栈）
    """

    @app.exception_handler(BizError)
    async def _biz_error_handler(request: Request, exc: BizError) -> JSONResponse:
        logger.warning(
            "业务异常 | %s %s | code=%s | msg=%s",
            request.method,
            request.url.path,
            exc.code,
            exc.message,
        )
        body = exc.to_body()
        body.pop("_http_status", None)
        return _json(exc.http_status, body)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = []
        for err in exc.errors():
            loc = ".".join(str(x) for x in err.get("loc", []) if x not in ("body", "query", "path"))
            details.append({"field": loc or "request", "message": err.get("msg", "参数非法")})
        first = details[0]["message"] if details else "参数校验失败"
        logger.warning("参数校验失败 | %s %s | %s", request.method, request.url.path, details)
        body = fail(message=f"参数校验失败：{first}", code="VALIDATION_ERROR", data=details)
        body.pop("_http_status", None)
        return _json(422, body)

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
        mapping = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
            429: "RATE_LIMITED",
        }
        code = mapping.get(exc.status_code, f"HTTP_{exc.status_code}")
        if exc.status_code == 404:
            message = f"接口不存在：{request.url.path}"
        body = fail(message=message, code=code, data=None)
        body.pop("_http_status", None)
        return _json(exc.status_code, body)

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        tid = get_trace_id() or new_trace_id()
        set_trace_id(tid)
        logger.exception(
            "未捕获异常 | %s %s | traceId=%s | %r",
            request.method,
            request.url.path,
            tid,
            exc,
        )
        detail = str(exc) if getattr(app, "debug", False) else "服务内部错误，请稍后重试或联系管理员"
        body = fail(message=detail, code="INTERNAL_ERROR", data={"traceId": tid})
        body.pop("_http_status", None)
        return _json(500, body)


__all__ = [
    "BizError",
    "Unauthorized",
    "Forbidden",
    "NotFound",
    "ValidationFailed",
    "RateLimited",
    "register_exception_handlers",
]

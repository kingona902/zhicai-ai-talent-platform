# -*- coding: utf-8 -*-
"""统一响应契约。

返回体结构（全平台唯一标准）::

    {
      "code": 0,                     # 0=成功；非 0 为业务错误码
      "message": "success",
      "data": {...} | [...] | null,
      "traceId": "a1b2c3d4e5f6",
      "timestamp": "2026-10-19T12:00:00.123456+08:00"
    }

约定
----
* 成功：``code == 0``，业务数据放 ``data``。
* 失败：``code != 0``，``message`` 为可直接展示的中文提示。
* 分页：``data`` 形如 ``{"items": [...], "total": 123, "page": 1, "page_size": 20}``，
  由 :class:`PageData` 承载；也可直接用 :func:`ok_page`。
"""

from __future__ import annotations

import uuid
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Dict, Generic, List, Optional, Sequence, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")

#: 请求级 traceId（由 app.core.logging 的中间件写入，贯穿一次请求的全部日志/响应）
_trace_id_ctx: ContextVar[str] = ContextVar("trace_id", default="")


def new_trace_id() -> str:
    """生成新的 traceId（12 位十六进制，足够日志检索且不泄露信息）。"""
    return uuid.uuid4().hex[:12]


def set_trace_id(trace_id: str) -> None:
    """设置当前请求上下文的 traceId。"""
    _trace_id_ctx.set(trace_id or new_trace_id())


def get_trace_id() -> str:
    """读取当前请求上下文的 traceId；不存在时即时生成，保证响应字段始终有值。"""
    tid = _trace_id_ctx.get()
    if not tid:
        tid = new_trace_id()
        _trace_id_ctx.set(tid)
    return tid


def now_iso() -> str:
    """当前时间 ISO8601 字符串（带本地时区偏移）。"""
    return datetime.now().astimezone().isoformat()


# ------------------------------- 分页模型 -------------------------------
class PageData(BaseModel, Generic[T]):
    """统一分页数据结构。"""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    items: List[T] = Field(default_factory=list, description="当前页数据列表")
    total: int = Field(default=0, description="满足条件的总记录数")
    page: int = Field(default=1, description="当前页码，从 1 开始")
    page_size: int = Field(default=20, description="每页条数")

    @property
    def pages(self) -> int:
        """总页数。"""
        if self.page_size <= 0:
            return 0
        return (int(self.total) + int(self.page_size) - 1) // int(self.page_size)

    @property
    def has_next(self) -> bool:
        """是否存在下一页。"""
        return self.page < self.pages

    @property
    def has_prev(self) -> bool:
        """是否存在上一页。"""
        return self.page > 1

    @classmethod
    def create(
        cls,
        items: Sequence[Any],
        total: int,
        page: int = 1,
        page_size: int = 20,
    ) -> "PageData":
        """构造分页对象。"""
        return cls(items=list(items or []), total=int(total or 0), page=int(page or 1), page_size=int(page_size or 20))


# ------------------------------- 响应 helper -------------------------------
def ok(data: Any = None, message: str = "success", code: int = 0) -> Dict[str, Any]:
    """成功响应。

    Args:
        data: 业务数据（dict/list/标量均可）。
        message: 提示信息，默认 ``success``。
        code: 成功码，默认 0。

    Returns:
        可直接被 FastAPI 序列化为 JSON 的 dict。
    """
    return {
        "code": code,
        "message": message,
        "data": data,
        "traceId": get_trace_id(),
        "timestamp": now_iso(),
    }


def ok_page(
    items: Sequence[Any],
    total: int,
    page: int = 1,
    page_size: int = 20,
    message: str = "success",
) -> Dict[str, Any]:
    """分页成功响应（data 为 PageData 的字典形式）。"""
    page_data = PageData(items=list(items or []), total=int(total or 0), page=int(page or 1), page_size=int(page_size or 20))
    return ok(page_data.model_dump(), message=message)


def ok_list(items: Sequence[Any], message: str = "success") -> Dict[str, Any]:
    """列表成功响应（无分页）。"""
    return ok(list(items or []), message=message)


def fail(
    message: str = "操作失败",
    code: int | str = 1,
    data: Any = None,
    http_status: int = 200,
) -> Dict[str, Any]:
    """失败响应体构造（不抛异常场景可手工返回）。

    注意：业务代码优先使用 ``raise BizError(...)``，由全局异常处理器统一转换为本结构。
    """
    body: Dict[str, Any] = {
        "code": code,
        "message": message,
        "data": data,
        "traceId": get_trace_id(),
        "timestamp": now_iso(),
    }
    # http_status 仅供调用方决定 status_code，不写入 body（保持契约稳定）
    body["_http_status"] = http_status
    return body


def wrap(data: Any = None, message: str = "success") -> Dict[str, Any]:
    """``ok`` 的别名，便于旧代码/第三方习惯。"""
    return ok(data, message)


def clean_fail_body(body: Dict[str, Any]) -> Dict[str, Any]:
    """移除 ``_http_status`` 等内部字段，用于最终返回。"""
    return {k: v for k, v in body.items() if not k.startswith("_")}


class ResponseModel(BaseModel):
    """响应 OpenAPI 契约模型（供 schemas 层/自动文档复用）。"""

    model_config = ConfigDict(from_attributes=True)

    code: int = Field(default=0, description="业务码，0 表示成功")
    message: str = Field(default="success", description="提示信息")
    data: Optional[Any] = Field(default=None, description="业务数据")
    traceId: str = Field(default="", description="链路追踪 ID")
    timestamp: str = Field(default="", description="服务端响应时间 ISO8601")


__all__ = [
    "PageData",
    "ResponseModel",
    "ok",
    "ok_page",
    "ok_list",
    "fail",
    "wrap",
    "clean_fail_body",
    "new_trace_id",
    "set_trace_id",
    "get_trace_id",
    "now_iso",
]

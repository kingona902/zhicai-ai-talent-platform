# -*- coding: utf-8 -*-
"""通用 Pydantic V2 契约：分页、响应包、雷达维度、简易应答。

约定
----
* 所有 schema 字段名与 ``docs/CONTRACT.md``、``frontend/src/types/index.ts`` 严格对齐。
* 出参一律 ``model_config = ConfigDict(from_attributes=True)``，可直接从 ORM 对象
  ``model_validate`` 构造。
"""

from __future__ import annotations

from typing import Any, Generic, List, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Pagination(BaseModel):
    """分页入参（page 从 1 开始）。"""

    model_config = ConfigDict(from_attributes=True)

    page: int = Field(default=1, ge=1, description="页码，从 1 开始")
    page_size: int = Field(default=20, ge=1, le=200, description="每页条数")


class PageResult(BaseModel, Generic[T]):
    """统一分页出参 ``data = {items,total,page,page_size}``。"""

    model_config = ConfigDict(from_attributes=True)

    items: List[T] = Field(default_factory=list, description="当前页数据")
    total: int = Field(default=0, description="总记录数")
    page: int = Field(default=1, description="当前页")
    page_size: int = Field(default=20, description="每页条数")


class IdResp(BaseModel):
    """仅返回主键的应答。"""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="主键 ID")


class MsgResp(BaseModel):
    """仅返回提示的应答。"""

    message: str = Field(default="success", description="提示信息")


class OkResp(BaseModel):
    """布尔应答。"""

    success: bool = True


class IdsReq(BaseModel):
    """批量 ID 入参。"""

    ids: List[int] = Field(default_factory=list, description="主键 ID 列表")


class ApiResponse(BaseModel):
    """统一响应包（与 ``app.core.response.ok`` 结构一致）。"""

    model_config = ConfigDict(from_attributes=True)

    code: int = 0
    message: str = "success"
    data: Optional[Any] = None
    traceId: str = ""
    timestamp: str = ""


class RadarDimension(BaseModel):
    """雷达图维度（前端 ``ProfileDimension``）。"""

    model_config = ConfigDict(from_attributes=True)

    key: str = Field(description="维度编码，如 professional")
    label: str = Field(description="维度中文名，如 专业知识")
    score: float = Field(default=0.0, description="本维度得分 0-100")
    benchmark: float = Field(default=0.0, description="对标基准分 0-100")


class NameValue(BaseModel):
    """通用名称-数值对（饼图/柱图数据点）。"""

    model_config = ConfigDict(from_attributes=True)

    name: str = Field(description="名称")
    value: float = Field(default=0.0, description="数值")


class IdName(BaseModel):
    """通用 ID-名称对（下拉框选项）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="主键")
    name: str = Field(default="", description="名称")


class SortParam(BaseModel):
    """排序入参。"""

    sort_by: Optional[str] = Field(default=None, description="排序字段")
    order: str = Field(default="desc", description="asc / desc")


class DateRange(BaseModel):
    """时间范围入参。"""

    start_date: Optional[str] = Field(default=None, description="开始日期 YYYY-MM-DD")
    end_date: Optional[str] = Field(default=None, description="结束日期 YYYY-MM-DD")


class OcrPlaceholder(BaseModel):
    """OCR / 解析降级占位信息。"""

    mode: str = Field(default="local", description="解析模式：local/remote/ocr_placeholder")
    message: str = Field(default="", description="降级说明")
    confidence: float = Field(default=0.0, description="置信度 0-1")


__all__ = [
    "Pagination",
    "PageResult",
    "IdResp",
    "MsgResp",
    "OkResp",
    "IdsReq",
    "ApiResponse",
    "RadarDimension",
    "NameValue",
    "IdName",
    "SortParam",
    "DateRange",
    "OcrPlaceholder",
]

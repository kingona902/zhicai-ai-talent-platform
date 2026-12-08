# -*- coding: utf-8 -*-
"""NL2SQL / 数据分析契约 ``/analytics``。

前端类型：``ChartSpec`` / ``NLQueryResult`` / ``OverviewData``。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ChartType = Literal["bar", "line", "pie", "radar", "heatmap"]


class ChartSpec(BaseModel):
    """图表规格（前端 ``ChartSpec``）。"""

    model_config = ConfigDict(from_attributes=True)

    type: ChartType = Field(default="bar", description="bar/line/pie/radar/heatmap")
    x: Optional[str] = Field(default=None, description="X 轴字段名")
    y: Optional[str] = Field(default=None, description="Y 轴字段名")
    series: Optional[str] = Field(default=None, description="分组系列字段名")
    title: Optional[str] = None
    unit: Optional[str] = None
    categories: Optional[List[str]] = Field(default=None, description="热力图/多系列分类轴")


class ColumnSpec(BaseModel):
    """结果列定义。"""

    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str = ""
    type: str = Field(default="string", description="string/number/percent/date")


class NLQueryReq(BaseModel):
    """自然语言问数入参。"""

    question: str = Field(min_length=1, max_length=500, description="自然语言问题")
    session_id: Optional[str] = None
    top_k: Optional[int] = Field(default=None, ge=1, le=500, description="返回行数上限")


class NLQueryResult(BaseModel):
    """问数结果（前端 ``NLQueryResult``）。"""

    model_config = ConfigDict(from_attributes=True)

    question: str = ""
    data: List[Dict[str, Any]] = Field(default_factory=list)
    columns: List[ColumnSpec] = Field(default_factory=list)
    chart: ChartSpec = Field(default_factory=ChartSpec)
    sql_preview: str = Field(default="", description="ORM 编译出的 SQL 预览（零裸 SQL）")
    insight: str = ""
    suggestions: List[str] = Field(default_factory=list)
    latency_ms: int = 0
    mode: str = Field(default="rule", description="rule/llm/template")
    #: 扩展
    intent: Dict[str, Any] = Field(default_factory=dict, description="解析出的查询意图")
    row_count: int = 0
    permission_scope: str = Field(default="all", description="all/dept/self")
    masked_fields: List[str] = Field(default_factory=list, description="被脱敏的字段")
    run_id: Optional[int] = None
    error: Optional[str] = None


#: 契约别名
AnalysisResp = NLQueryResult


class KpiItem(BaseModel):
    """首页 KPI 项。"""

    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    value: float = 0.0
    unit: Optional[str] = None
    delta: Optional[float] = None
    delta_label: Optional[str] = None


class NameValue(BaseModel):
    """名称-数值对。"""

    model_config = ConfigDict(from_attributes=True)

    name: str
    value: float = 0.0


class TrendPoint(BaseModel):
    """趋势点（前端 ``trend``）。"""

    model_config = ConfigDict(from_attributes=True)

    period: str
    assessment: float = 0.0
    training: float = 0.0
    flow: float = 0.0


class AlertItem(BaseModel):
    """预警项。"""

    model_config = ConfigDict(from_attributes=True)

    level: str = Field(default="info", description="info/warning/error/critical")
    title: str = ""
    detail: str = ""


class OverviewData(BaseModel):
    """首页总览（前端 ``OverviewData``）。"""

    model_config = ConfigDict(from_attributes=True)

    kpis: List[KpiItem] = Field(default_factory=list)
    talent_by_dept: List[NameValue] = Field(default_factory=list)
    level_distribution: List[NameValue] = Field(default_factory=list)
    trend: List[TrendPoint] = Field(default_factory=list)
    radar: List[NameValue] = Field(default_factory=list)
    alerts: List[AlertItem] = Field(default_factory=list)
    #: 扩展
    generated_at: Optional[str] = None
    data_mode: str = Field(default="db", description="db/empty")


class ReportReq(BaseModel):
    """生成报告入参。"""

    question: Optional[str] = Field(default=None, description="基于某个问数问题生成报告")
    report_type: str = Field(default="talent_analysis", description="talent_analysis/assess/train/match/custom")
    title: Optional[str] = None
    format: str = Field(default="docx", description="docx/pdf")
    include_sections: List[str] = Field(
        default_factory=lambda: ["摘要", "统计表", "图表数据", "数据解读", "决策建议"]
    )
    talent_ids: List[int] = Field(default_factory=list)
    dept_ids: List[int] = Field(default_factory=list)


class ReportResp(BaseModel):
    """报告产物应答（契约 ``{file_id, filename, download_url}``）。"""

    model_config = ConfigDict(from_attributes=True)

    file_id: str = Field(description="文件业务 ID（用于 /analytics/download/{file_id}）")
    filename: str = Field(description="文件名")
    download_url: str = Field(description="下载地址")
    #: 扩展
    format: str = "docx"
    size: int = 0
    path: str = ""
    title: str = ""
    sections: List[str] = Field(default_factory=list)
    note: Optional[str] = Field(default=None, description="降级说明（如 pdf 降级为 docx）")
    export_job_id: Optional[int] = None


class ExportJobOut(BaseModel):
    """导出任务（报告列表）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    job_no: str = ""
    name: str = ""
    export_type: str = "word"
    status: str = "success"
    file_name: Optional[str] = None
    file_path: Optional[str] = None
    file_size: int = 0
    download_url: Optional[str] = None
    row_count: int = 0
    created_at: Optional[datetime] = None
    ai_summary: Optional[str] = None


class QueryExample(BaseModel):
    """示例问句。"""

    question: str
    category: str = "general"
    chart_hint: Optional[str] = None


class DataQueryResult(BaseModel):
    """Skills 中 data_query 技能的输出。"""

    question: str = ""
    data: List[Dict[str, Any]] = Field(default_factory=list)
    columns: List[ColumnSpec] = Field(default_factory=list)
    chart: ChartSpec = Field(default_factory=ChartSpec)
    insight: str = ""
    sql_preview: str = ""
    latency_ms: int = 0


__all__ = [
    "ChartType",
    "ChartSpec",
    "ColumnSpec",
    "NLQueryReq",
    "NLQueryResult",
    "AnalysisResp",
    "KpiItem",
    "NameValue",
    "TrendPoint",
    "AlertItem",
    "OverviewData",
    "ReportReq",
    "ReportResp",
    "ExportJobOut",
    "QueryExample",
    "DataQueryResult",
]

# -*- coding: utf-8 -*-
"""core 包初始化：统一暴露基础设施组件。

    from app.core import settings, ok, PageData, BizError, get_db, ...
"""

from __future__ import annotations

from app.core.config import DATA_DIR, LOG_DIR, Settings, settings
from app.core.response import PageData, ResponseModel, fail, get_trace_id, new_trace_id, ok, ok_page, set_trace_id

__all__ = [
    "settings",
    "Settings",
    "DATA_DIR",
    "LOG_DIR",
    "ok",
    "ok_page",
    "fail",
    "PageData",
    "ResponseModel",
    "get_trace_id",
    "set_trace_id",
    "new_trace_id",
]

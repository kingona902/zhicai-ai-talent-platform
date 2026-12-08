# -*- coding: utf-8 -*-
"""API 层（HTTP 接口）。

本包只负责：请求校验 → 权限校验 → 调用业务/ORM/AI 能力 → 统一响应封装。
不做数据库模型定义、不做 AI 算法实现。
"""

from __future__ import annotations

__all__ = ["v1"]

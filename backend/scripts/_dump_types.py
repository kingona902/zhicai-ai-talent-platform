# -*- coding: utf-8 -*-
"""开发辅助：导出全部 ORM 表字段 + 类型 + 是否 JSON（供 api 层对照）。"""
from __future__ import annotations

import importlib
import sys

MODS = [
    "app.models.user", "app.models.employee", "app.models.assessment",
    "app.models.match", "app.models.training", "app.models.knowledge",
    "app.models.ai", "app.models.ops", "app.models.analytics",
]
for m in MODS:
    importlib.import_module(m)

from app.models.base import Base  # noqa: E402


def tname(col) -> str:
    t = col.type
    cls = type(t).__name__
    if cls in ("JSON",):
        return "JSON"
    if cls in ("String", "Text"):
        return f"str{getattr(t, 'length', '') or ''}"
    if cls == "Integer":
        return "int"
    if cls == "Float":
        return "float"
    if cls == "Boolean":
        return "bool"
    if cls == "DateTime":
        return "dt"
    if cls == "Date":
        return "date"
    return cls


lines = []
for name, t in Base.metadata.tables.items():
    lines.append(f"### {name}")
    for c in t.columns:
        if c.name in ("created_at", "updated_at", "is_deleted", "created_by", "updated_by"):
            continue
        lines.append(f"  {c.name}: {tname(c)}" + ("" if c.nullable else " (req)"))
sys.stdout.write("\n".join(lines))

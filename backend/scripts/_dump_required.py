# -*- coding: utf-8 -*-
"""开发辅助：列出每张表中「必填且无默认值」的字段（api 层插入时必须显式赋值）。"""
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

lines = []
for tname, t in Base.metadata.tables.items():
    req = []
    for c in t.columns:
        if c.primary_key:
            continue
        if c.nullable:
            continue
        if c.default is not None or c.server_default is not None:
            continue
        req.append(c.name)
    if req:
        lines.append(f"{tname}: {', '.join(req)}")
sys.stdout.write("\n".join(lines))

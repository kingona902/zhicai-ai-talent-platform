# -*- coding: utf-8 -*-
"""开发辅助：导出全部 ORM 表 -> 字段清单（供 api 层对照字段名使用）。"""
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
    cols = []
    for c in t.columns:
        mark = "" if c.nullable else "*"
        fk = ""
        try:
            fks = list(c.foreign_keys)
            if fks:
                fk = "->" + fks[0].target_fullname
        except Exception:
            pass
        cols.append(f"{c.name}{mark}{fk}")
    lines.append(f"## {tname}\n" + ", ".join(cols))

out = "\n".join(lines)
sys.stdout.write(out)

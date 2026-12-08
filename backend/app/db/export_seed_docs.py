# -*- coding: utf-8 -*-
"""一次性迁移脚本：把语料从代码外置到 data/seed_docs/。

背景
----
制度正文 / 岗位说明书 / 培训讲义 / 测评题目原先硬编码在
``app/db/seed_texts.py``、``app/db/seed_jd.py``、``app/db/seed_data.py``，
改一个字要改代码、提 PR、重新部署，且与需求「知识库应由管理员上传运维」
的定位冲突。

本脚本把它们导出为**纯数据文件**（Markdown + front-matter），
``app/db/seed_docs.py`` 之后改为读这些文件入库。

用法::

    python -m app.db.export_seed_docs       # 在项目根目录执行一次
"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]          # backend/
OUT = ROOT / "data" / "seed_docs"

sys.path.insert(0, str(ROOT))

from app.db.seed_data import ASSESSMENTS  # noqa: E402
from app.db.seed_jd import JD_ITEMS  # noqa: E402
from app.db.seed_texts import POLICY_DOCS  # noqa: E402


def fm(meta: dict) -> str:
    """生成 front-matter（JSON 形式，避免 YAML 依赖）。"""
    lines = ["---"]
    lines.append("meta: " + json.dumps(meta, ensure_ascii=False))
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def write(name: str, meta: dict, body: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(fm(meta) + body.rstrip() + "\n", encoding="utf-8")


def main() -> int:
    print(f"导出目录：{OUT}\n")

    # ---- 1. 制度文档 ----
    (OUT / "policy").mkdir(parents=True, exist_ok=True)
    for d in POLICY_DOCS:
        meta = {
            "doc_no": d["doc_no"],
            "title": d["title"],
            "category": d.get("category", ""),
            "doc_code": d.get("doc_code", ""),
            "author": d.get("author", ""),
            "keywords": d.get("keywords", []),
            "kb": "KB001",
        }
        write(f"policy/{d['doc_no']}.md", meta, d["content"])
    print(f"  制度文档：{len(POLICY_DOCS)} 篇 -> data/seed_docs/policy/")

    # ---- 2. 岗位说明书 ----
    (OUT / "position").mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(JD_ITEMS, 1):
        meta = {
            "doc_no": f"DOC1{i:02d}",
            "title": f"{d['title']}岗位说明书",
            "category": "岗位说明书",
            "doc_code": d.get("code", ""),
            "author": "人力资源部",
            "keywords": d.get("required_skills", []),
            "kb": "KB002",
            "position_code": d.get("code", ""),
            "source_index": i - 1,
        }
        write(f"position/DOC1{i:02d}.md", meta, d["description"])
    print(f"  岗位说明书：{len(JD_ITEMS)} 篇 -> data/seed_docs/position/")

    # ---- 3. 测评题目 ----
    (OUT / "assessment").mkdir(parents=True, exist_ok=True)
    total_q = 0
    for a in ASSESSMENTS:
        qs = []
        for q in a.get("questions", []):
            qs.append(q)
            total_q += 1
        meta = {
            "assessment_code": a.get("code", ""),
            "name": a.get("name", ""),
            "category": a.get("category", ""),
            "description": a.get("description", ""),
            "target_levels": a.get("target_levels", []),
            "paper": a.get("paper", {}),
            "dimensions": a.get("dimensions", []),
        }
        body = json.dumps(qs, ensure_ascii=False, indent=2)
        write(f"assessment/{a.get('code','ASMT')}.json", meta, body)
    print(f"  测评题目：{len(ASSESSMENTS)} 卷 / {total_q} 题 -> data/seed_docs/assessment/")

    # ---- 4. 培训讲义（由课程数据拼装，逻辑一并外置）----
    from app.db.seed_data import COURSES

    (OUT / "training").mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(COURSES[:4], 1):
        content = (
            f"{c['title']}\n\n【课程简介】\n{c['description']}\n\n"
            f"【学习目标】\n{c['objective']}\n\n"
            f"【课程大纲】\n" + "\n".join(f"{j + 1}. {x}" for j, x in enumerate(c["outline"]))
            + f"\n\n【讲师】\n{c['lecturer']}（{c['lecturer_title']}）\n\n"
            f"【适用对象】\n职级 {'、'.join(c['target_levels'])}；总时长 {c['duration_minutes']} 分钟；学分 {c['credit']}。"
        )
        meta = {
            "doc_no": f"DOC2{i:02d}",
            "title": f"{c['title']}（课程讲义）",
            "category": "培训课件",
            "doc_code": c.get("code", ""),
            "author": c.get("lecturer", ""),
            "keywords": c.get("related_skills", []),
            "kb": "KB003",
        }
        write(f"training/DOC2{i:02d}.md", meta, content)
    print(f"  培训讲义：4 篇 -> data/seed_docs/training/")

    print("\n完成。接下来需要把 seed.py 的数据来源切到这些文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
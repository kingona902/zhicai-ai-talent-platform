# -*- coding: utf-8 -*-
"""从 ``data/seed_docs/`` 读取语料（替代硬编码在代码里的做法）。

为什么外置
----------
制度正文、岗位说明书、培训讲义、测评题目属于**业务语料**，
它们的维护者应该是 HR/管理员，而不是开发工程师。原先它们写死在
``seed_texts.py`` / ``seed_jd.py`` / ``seed_data.py`` 里，改一个字要改代码、
提 PR、重新部署，也与需求「知识库可视化运维」的定位冲突。

现在改为读 ``data/seed_docs/`` 下的数据文件：

* ``data/seed_docs/policy/*.md``      —— 制度文档（KB001）
* ``data/seed_docs/position/*.md``    —— 岗位说明书（KB002）
* ``data/seed_docs/training/*.md``    —— 培训讲义（KB003）
* ``data/seed_docs/assessment/*.json`` —— 测评题库

文件格式：Markdown + front-matter（元数据用 JSON 承载，避免引入 YAML 依赖）。

    ---
    meta: {"doc_no": "DOC001", "title": "...", "keywords": [...]}
    ---

    正文……

运维人员可直接编辑/新增这些文件，重新灌库即可生效，**无需改代码**。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

#: 语料根目录（backend/data/seed_docs）
SEED_DOCS_DIR = Path(__file__).resolve().parents[2] / "data" / "seed_docs"

_FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def _parse(path: Path) -> Dict[str, Any]:
    """解析单个语料文件，返回 ``{"meta": {...}, "body": "..."}``。"""
    text = path.read_text(encoding="utf-8")
    m = _FM_RE.match(text)
    if not m:
        return {"meta": {}, "body": text.strip()}

    meta: Dict[str, Any] = {}
    for line in m.group(1).splitlines():
        line = line.strip()
        if line.startswith("meta:"):
            raw = line[len("meta:"):].strip()
            try:
                meta = json.loads(raw)
            except json.JSONDecodeError:
                meta = {}
    return {"meta": meta, "body": text[m.end():].strip()}


def _load_dir(sub: str, ext: str = ".md") -> List[Dict[str, Any]]:
    d = SEED_DOCS_DIR / sub
    if not d.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    for p in sorted(d.glob(f"*{ext}")):
        item = _parse(p)
        item["meta"]["_file"] = str(p.relative_to(SEED_DOCS_DIR))
        out.append(item)
    return out


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------
def policy_docs() -> List[Dict[str, Any]]:
    """制度文档（KB001 用）。返回结构兼容原 ``POLICY_DOCS``。"""
    return [
        {
            "doc_no": m["meta"].get("doc_no", ""),
            "title": m["meta"].get("title", ""),
            "category": m["meta"].get("category", ""),
            "doc_code": m["meta"].get("doc_code", ""),
            "author": m["meta"].get("author", ""),
            "keywords": m["meta"].get("keywords", []),
            "content": m["body"],
        }
        for m in _load_dir("policy")
    ]


def position_docs() -> List[Dict[str, Any]]:
    """岗位说明书（KB002 用）。"""
    return [
        {
            "doc_no": m["meta"].get("doc_no", ""),
            "title": m["meta"].get("title", ""),
            "doc_code": m["meta"].get("doc_code", ""),
            "author": m["meta"].get("author", ""),
            "keywords": m["meta"].get("keywords", []),
            "position_code": m["meta"].get("position_code", ""),
            "description": m["body"],
        }
        for m in _load_dir("position")
    ]


def training_docs() -> List[Dict[str, Any]]:
    """培训讲义（KB003 用）。"""
    return [
        {
            "doc_no": m["meta"].get("doc_no", ""),
            "title": m["meta"].get("title", ""),
            "doc_code": m["meta"].get("doc_code", ""),
            "author": m["meta"].get("author", ""),
            "keywords": m["meta"].get("keywords", []),
            "content": m["body"],
        }
        for m in _load_dir("training")
    ]


def assessment_papers() -> List[Dict[str, Any]]:
    """测评题库。返回 ``[{meta…, questions: [...]}, ...]``。"""
    out: List[Dict[str, Any]] = []
    for m in _load_dir("assessment", ".json"):
        meta = m["meta"]
        try:
            questions = json.loads(m["body"])
        except json.JSONDecodeError:
            questions = []
        out.append(
            {
                "code": meta.get("assessment_code", ""),
                "name": meta.get("name", ""),
                "category": meta.get("category", ""),
                "description": meta.get("description", ""),
                "target_levels": meta.get("target_levels", []),
                "paper": meta.get("paper", {}),
                "dimensions": meta.get("dimensions", []),
                "questions": questions,
            }
        )
    return out


def stats() -> Dict[str, int]:
    """语料统计（供健康检查/运维查看）。"""
    return {
        "policy": len(policy_docs()),
        "position": len(position_docs()),
        "training": len(training_docs()),
        "assessment_papers": len(assessment_papers()),
        "assessment_questions": sum(len(a["questions"]) for a in assessment_papers()),
    }


def is_populated() -> bool:
    """语料目录是否有内容（为空时 seed 应回退到代码内置数据）。"""
    return SEED_DOCS_DIR.is_dir() and bool(policy_docs())


__all__ = [
    "SEED_DOCS_DIR",
    "policy_docs",
    "position_docs",
    "training_docs",
    "assessment_papers",
    "stats",
    "is_populated",
]
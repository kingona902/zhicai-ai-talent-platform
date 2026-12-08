# -*- coding: utf-8 -*-
"""岗位匹配规则（B 方案：文档驱动，单一事实来源）。

背景：权重曾经写死在两处（Agent 的 ``WEIGHTS`` 与本地降级 ``_local_match`` 的默认档），
同一批人在 Agent 在不在时分数会漂；库里另有两个权重字段（技能明细权重、素质模型权重）
存了却没人读。本模块把「这个岗位在乎什么」收敛成每个岗位一份 ``match_rules``：

- 文档明说「侧重 XX」→ 按文档调整，``weight_source=doc``；
- 文档没说 → 按岗位族默认档，``weight_source=family_default``；
- HR 保存前人工改过 → ``weight_source=manual``。

打分侧（``match_agent`` 与 ``_local_match``）只认 ``resolve_dim_weights`` 的出口，
不再有第二套写死值。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

#: 五个评分维度（顺序即展示顺序）
DIMENSIONS: Tuple[str, ...] = ("skill", "experience", "education", "potential", "performance")

DIM_CN: Dict[str, str] = {
    "skill": "技能匹配",
    "experience": "经验匹配",
    "education": "学历匹配",
    "potential": "潜力匹配",
    "performance": "绩效匹配",
}

#: 兜底默认档（与原 Agent 写死值一致：老岗位没有 rules 时行为不回退）
DEFAULT_WEIGHTS: Dict[str, float] = {
    "skill": 0.40, "experience": 0.25, "education": 0.15, "potential": 0.10, "performance": 0.10,
}

#: 岗位族默认档：技术族重技能，管理族重经验与绩效，通用族居中
FAMILY_WEIGHTS: Dict[str, Dict[str, float]] = {
    "tech": {
        "skill": 0.45, "experience": 0.25, "education": 0.10, "potential": 0.12, "performance": 0.08,
    },
    "management": {
        "skill": 0.22, "experience": 0.30, "education": 0.10, "potential": 0.13, "performance": 0.25,
    },
    "general": {
        "skill": 0.35, "experience": 0.25, "education": 0.15, "potential": 0.10, "performance": 0.15,
    },
}

_MGMT_KW = ("经理", "总监", "主管", "负责人", "总裁", "CEO", "馆长")
_TECH_KW = ("研发", "开发", "数据", "算法", "架构", "工程师", "测试", "运维", "前端", "后端")

#: 文档「侧重」表述 → 维度。两类句式：侧重词在前（侧重项目经验）与维度词在前（经验丰富者优先）
_EMPHASIS_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"(?:侧重|重点|优先|看重|核心|主要|讲究)[^。；;，,\n]{0,12}?(技能|技术|专业能力|专业)", "skill"),
    (r"(?:侧重|重点|优先|看重|核心|主要)[^。；;，,\n]{0,12}?(经验|年限|资历|履历|实战)", "experience"),
    (r"(?:侧重|重点|优先|看重|核心|主要)[^。；;，,\n]{0,12}?(学历|学位|教育背景|名校)", "education"),
    (r"(?:侧重|重点|优先|看重|核心|主要)[^。；;，,\n]{0,12}?(潜力|成长|学习能力|可塑性)", "potential"),
    (r"(?:侧重|重点|优先|看重|核心|主要)[^。；;，,\n]{0,12}?(绩效|业绩|成果|交付|打仗)", "performance"),
    (r"(?:经验|资历)[^。；;，,\n]{0,6}?(?:优先|丰富者优先|深厚者优先)", "experience"),
    (r"(?:绩效|业绩)[^。；;，,\n]{0,6}?(?:优先|突出者优先)", "performance"),
    (r"(?:名校|硕士以上|博士)[^。；;，,\n]{0,6}?优先", "education"),
)

#: 必须 / 加分技能的措辞
_MUST_KW = ("必须", "精通", "熟练掌握", "必备", "硬性")
_PREF_KW = ("熟悉", "了解", "优先", "加分", "佳", "尤佳")


def detect_family(title: str, jd_text: str = "") -> str:
    """按岗位标题（兼看正文）判断岗位族：tech / management / general。"""
    text = f"{title or ''} {jd_text or ''}"
    if any(k in text for k in _MGMT_KW):
        return "management"
    if any(k in text for k in _TECH_KW):
        return "tech"
    return "general"


def _emphasized_dims(jd_text: str) -> List[str]:
    """文档里被「侧重」的维度（去重、保序）。"""
    found: List[str] = []
    for pattern, dim in _EMPHASIS_PATTERNS:
        if dim not in found and re.search(pattern, jd_text or ""):
            found.append(dim)
    return found


def normalize(weights: Dict[str, float]) -> Dict[str, float]:
    """归一化到五维、总和 1；缺维补 0；非法值当 0。"""
    clean: Dict[str, float] = {}
    for k in DIMENSIONS:
        try:
            v = float(weights.get(k, 0.0) or 0.0)
        except (TypeError, ValueError):
            v = 0.0
        clean[k] = max(0.0, v)
    total = sum(clean.values())
    if total <= 0:
        return dict(DEFAULT_WEIGHTS)
    return {k: round(v / total, 3) for k, v in clean.items()}


def _apply_emphasis(base: Dict[str, float], dims: Sequence[str]) -> Dict[str, float]:
    """被侧重的维度各 +0.08（封顶 0.55），差额从未被侧重的维度按比例扣。"""
    if not dims:
        return dict(base)
    out = dict(base)
    for d in dims:
        out[d] = min(0.55, out.get(d, 0.0) + 0.08)
    need = sum(out.values()) - 1.0
    if need > 0:
        others = [k for k in out if k not in dims and out[k] > 0.05]
        pool = sum(out[k] for k in others) or 1.0
        for k in others:
            out[k] = max(0.05, out[k] - need * out[k] / pool)
    return normalize(out)


def _skill_contexts(text: str, skill: str, span: int = 24) -> List[str]:
    """技能每一次出现的前后上下文窗口（判断「必须/熟悉」措辞用）。

    不能整行判断：一行里经常同时有「必须精通 A；熟悉 B 优先」，
    整行含「必须」会把 B 也误判成必须。
    """
    low = (text or "").lower()
    kw = skill.lower()
    out: List[str] = []
    start = 0
    while True:
        idx = low.find(kw, start)
        if idx < 0:
            break
        out.append((text or "")[max(0, idx - span): idx + len(skill) + 12])
        start = idx + len(kw)
    return out


def _split_skills_by_wording(skills: Sequence[str], jd_text: str) -> Tuple[List[str], List[str]]:
    """按文档措辞分必须/加分：任一处提到必须措辞→必须；只提加分措辞→加分；没提→必须。"""
    must: List[str] = []
    preferred: List[str] = []
    for s in skills:
        s = str(s)
        ctxs = _skill_contexts(jd_text, s)
        if any(any(k in c for k in _MUST_KW) for c in ctxs):
            must.append(s)
        elif ctxs and any(any(k in c for k in _PREF_KW) for c in ctxs):
            preferred.append(s)
        else:
            must.append(s)
    return must, preferred


def build_match_rules(
    jd_text: str = "",
    title: str = "",
    family: Optional[str] = None,
    required_skills: Optional[Sequence[str]] = None,
    preferred_skills: Optional[Sequence[str]] = None,
    education_min: Optional[str] = None,
    experience_min: Optional[int] = None,
    level: Optional[str] = None,
) -> Dict[str, Any]:
    """从 JD 文档派生匹配规则。文档没提权重时按岗位族默认档，不装懂。"""
    fam = family or detect_family(title, jd_text)
    required = [str(s) for s in (required_skills or [])]
    preferred = [str(s) for s in (preferred_skills or [])]

    must: List[str] = []
    pref: List[str] = []
    if required:
        must, pref = _split_skills_by_wording(required, jd_text)
        # 调用方显式给的加分技能优先保留（除非措辞判定它是必须）
        for s in preferred:
            if s not in pref and s not in must:
                pref.append(s)
    else:
        pref = preferred

    emphasized = _emphasized_dims(jd_text)
    if emphasized:
        weights = _apply_emphasis(FAMILY_WEIGHTS.get(fam, FAMILY_WEIGHTS["general"]), emphasized)
        source = "doc"
    else:
        weights = dict(FAMILY_WEIGHTS.get(fam, FAMILY_WEIGHTS["general"]))
        source = "family_default"

    return {
        "hard": {
            "education_min": education_min or "",
            "experience_min": int(experience_min or 0),
            "level": level or "",
        },
        "must_skills": must,
        "preferred_skills": pref,
        "dimension_weights": weights,
        "weight_source": source,
        "family": fam,
        "emphasized_dims": emphasized,
    }


def resolve_dim_weights(
    rules: Optional[Dict[str, Any]], family: Optional[str] = None
) -> Tuple[Dict[str, float], str]:
    """打分入口：取岗位维度权重与来源。rules 缺失/不完整 → 岗位族默认档兜底。"""
    rules = rules or {}
    raw = rules.get("dimension_weights") if isinstance(rules, dict) else None
    if isinstance(raw, dict) and any(float(v or 0) > 0 for v in raw.values()):
        return normalize(raw), str(rules.get("weight_source") or "manual")
    fam = family or str(rules.get("family") or "general")
    return dict(FAMILY_WEIGHTS.get(fam, FAMILY_WEIGHTS["general"])), "family_default"


def resolve_skills(
    rules: Optional[Dict[str, Any]], required_skills: Optional[Sequence[str]] = None
) -> Tuple[List[str], List[str]]:
    """取必须/加分技能；老岗位没有 rules 时 required_skills 全算必须。"""
    rules = rules or {}
    must = [str(s) for s in (rules.get("must_skills") or [])]
    pref = [str(s) for s in (rules.get("preferred_skills") or [])]
    if not must and not pref:
        must = [str(s) for s in (required_skills or [])]
    return must, pref


def skill_score(
    emp_skills: Sequence[str], must: Sequence[str], preferred: Sequence[str]
) -> Tuple[float, List[str], List[str]]:
    """技能分：必须项覆盖率为主，加分项给小额加成（封顶 10）。"""
    emp_lower = {str(s).lower() for s in (emp_skills or [])}
    must_list = [str(s) for s in (must or [])]
    pref_list = [str(s) for s in (preferred or [])]
    if not must_list and not pref_list:
        return 60.0, [], []
    matched = [s for s in must_list if s.lower() in emp_lower]
    missing = [s for s in must_list if s.lower() not in emp_lower]
    pref_matched = [s for s in pref_list if s.lower() in emp_lower]
    base = (len(matched) / len(must_list) * 100) if must_list else 60.0
    bonus = min(10.0, len(pref_matched) * 3.0)
    return round(min(100.0, base + bonus), 1), matched, missing


__all__ = [
    "DIMENSIONS", "DIM_CN", "DEFAULT_WEIGHTS", "FAMILY_WEIGHTS",
    "detect_family", "build_match_rules", "resolve_dim_weights", "resolve_skills",
    "skill_score", "normalize",
]

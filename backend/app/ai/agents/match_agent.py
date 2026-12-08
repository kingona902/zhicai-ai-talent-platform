# -*- coding: utf-8 -*-
"""Agent 3：岗位人才匹配（岗位解析 → 硬性过滤 → 向量召回 → 加权打分 → 解释）。

节点流水线（对应需求 §六（三））
--------------------------------
``parse_jd`` 岗位结构化解析 → ``vectorize`` 岗位向量化 →
``filter`` 硬性条件过滤（分支）→ ``recall`` 高维向量召回 →
``rank`` 软性加权打分 → ``explain`` 匹配解释与补位建议

打分模型（可解释）：技能/经验/学历/潜力/绩效五维加权，语义相似度再占 10% 微调，
每一项都返回得分与权重，满足「匹配结果可解释、可追溯」的强制要求。
**权重不再写死在本文件**：每个岗位一份 ``match_rules``（B 方案，文档驱动），
本 Agent 与本地降级打分走同一出口 ``resolve_dim_weights``，
「Agent 在/不在」不再影响分数口径。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.ai.agents.graph import StateGraph, new_state, note
from app.ai.agents.runner import AgentSpec
from app.ai.match_rules import (
    DIM_CN,
    build_match_rules,
    resolve_dim_weights,
    resolve_skills,
    skill_score,
)

_EDU_ORDER = {"博士": 5, "硕士": 4, "研究生": 4, "本科": 3, "大专": 2, "专科": 2, "高中": 1}
_LEVEL_ORDER = {"P4": 1, "P5": 2, "P6": 3, "P7": 4, "P8": 5, "P9": 6,
                "M1": 3, "M2": 4, "M3": 5}

#: JD 文本里出现这些词就算「有相关经验年限要求」
_EXP_RE = None


def build_match_rules_payload(jd_text: str, title: str) -> Dict[str, Any]:
    """从**未落库**的 JD 文本直接产出结构化解析结果（供 ``parse_only`` 模式用）。

    与 :func:`_parse_jd` 的区别：后者吃的是 ORM 对象（岗位已入库），
    这里吃纯文本。字段口径与 ``matches._local_parse_jd`` 保持一致，
    这样 Agent 路径与本地降级路径产出的结构可以直接互换。

    ``matches.py`` 的「上传 JD → 保存前确认规则」是**在落库前**做的，
    原先那条路径上也去调 ``parse_jd`` 节点、节点又要求 ``job_id``，
    于是必然抛错 → 被 except 吞掉 → 永远走本地规则。这里补的正是这条缺口。
    """
    import re

    global _EXP_RE
    if _EXP_RE is None:
        _EXP_RE = re.compile(r"(\d{1,2})\s*年(?:以上)?(?:相关)?(?:工作|从业|岗位)?经验")

    text = str(jd_text or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    responsibilities: List[str] = []
    requirements: List[str] = []
    section = ""
    for line in lines:
        head = line.rstrip("：:")
        if any(k in head for k in ("岗位职责", "工作职责", "职责描述", "主要职责", "工作内容")):
            section = "resp"
            continue
        if any(k in head for k in ("任职要求", "任职资格", "岗位要求", "专业要求", "能力要求")):
            section = "req"
            continue
        body = re.sub(r"^[•·\-\*\d]+[\.、)]?\s*", "", line).strip()
        if not body or len(body) < 4:
            continue
        if section == "resp":
            responsibilities.append(body[:160])
        elif section == "req":
            requirements.append(body[:160])
    if not responsibilities or not requirements:
        bullets = [re.sub(r"^[•·\-\*\d]+[\.、)]?\s*", "", ln) for ln in lines if len(ln) > 12]
        bullets = [b for b in bullets if b]
        if not responsibilities:
            responsibilities = bullets[:5]
        if not requirements:
            requirements = bullets[5:10] or bullets[:3]

    skill_pool = [
        "Python", "Java", "Go", "SQL", "MySQL", "Redis", "Kafka", "Spark", "Hadoop",
        "机器学习", "深度学习", "数据分析", "数据建模", "数据治理", "项目管理", "产品设计",
        "敏捷开发", "微服务", "云计算", "Kubernetes", "Docker", "LLM", "RAG", "ECharts",
        "Vue", "React", "Spring", "数字化", "人力资源", "招聘", "绩效管理", "薪酬",
        "组织发展", "财务分析", "法务合规", "供应链", "市场营销", "品牌运营", "商务谈判",
    ]
    text_lower = text.lower()
    hits = [s for s in skill_pool if s.lower() in text_lower]
    required_skills = hits[:10] or ["综合业务能力", "沟通协调"]
    preferred_skills = hits[10:14]

    education_min = "bachelor"
    for code, keys in (
        ("doctor", ("博士",)),
        ("master", ("硕士", "研究生")),
        ("bachelor", ("本科", "学士")),
        ("college", ("大专", "专科")),
    ):
        if any(k in text for k in keys):
            education_min = code
            break

    m = _EXP_RE.search(text)
    experience_min = int(m.group(1)) if m else 3
    m2 = re.search(r"\b(P[4-9]|M[1-3])\b", text)
    level = m2.group(1) if m2 else "P6"

    match_rules = build_match_rules(
        jd_text=text,
        title=title,
        required_skills=required_skills,
        preferred_skills=preferred_skills,
        education_min=education_min,
        experience_min=experience_min,
        level=level,
    )
    return {
        "title": title,
        "level": level,
        "responsibilities": responsibilities[:8],
        "requirements": requirements[:8],
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "must_skills": match_rules["must_skills"],
        "education_min": education_min,
        "experience_min": experience_min,
        "match_rules": match_rules,
        "job_family": match_rules["family"],
        "keywords": required_skills[:6],
        "mode": "agent",
    }


def _parse_jd(jd: Any) -> Dict[str, Any]:
    """结构化解析岗位说明书（含匹配规则，B 方案）。

    岗位上有 ``match_rules``（文档驱动或人工确认过的）就直接用；
    没有就按正文现派生一份——老岗位第一次跑匹配也能落到规则档，
    不会掉回写死的默认权重。
    """
    text = (getattr(jd, "description", None) or "") + "\n" + (getattr(jd, "requirement", None) or "")
    skills = [str(s) for s in (getattr(jd, "required_skills", None) or [])]
    preferred = [str(s) for s in (getattr(jd, "preferred_skills", None) or [])]

    competencies = dict(getattr(jd, "competency_model", None) or {})
    rules = dict(getattr(jd, "match_rules", None) or {})
    if not rules.get("dimension_weights"):
        rules = build_match_rules(
            jd_text=text,
            title=str(getattr(jd, "title", "") or ""),
            required_skills=skills,
            preferred_skills=preferred,
            education_min=str(getattr(jd, "education_min", "") or ""),
            experience_min=int(getattr(jd, "experience_min", 0) or 0),
            level=str(getattr(jd, "level", "") or ""),
        )
    hard = rules.get("hard") or {}
    must, pref = resolve_skills(rules, skills)
    weights, weight_source = resolve_dim_weights(
        rules, str(getattr(jd, "job_family", "") or rules.get("family") or "")
    )
    exp_raw = hard.get("experience_min")
    experience_min = (
        int(exp_raw) if exp_raw not in (None, "") else int(getattr(jd, "experience_min", 3) or 3)
    )
    return {
        "title": getattr(jd, "title", ""),
        "dept_name": getattr(jd, "dept_name", ""),
        "level": str(hard.get("level") or getattr(jd, "level", "") or ""),
        "headcount": int(getattr(jd, "headcount", 1) or 1),
        "required_skills": must,
        "preferred_skills": pref,
        "must_skills": must,
        "competency_model": competencies,
        "match_rules": {**rules, "dimension_weights": weights, "weight_source": weight_source},
        "education_min": str(hard.get("education_min") or getattr(jd, "education_min", "") or ""),
        "experience_min": experience_min,
        "family": rules.get("family") or "",
    }


def _exp_score(work_years: float, need: int) -> float:
    if need <= 0:
        return 70.0
    ratio = float(work_years or 0) / need
    if ratio >= 1.5:
        return 100.0
    if ratio >= 1.0:
        return round(85 + (ratio - 1.0) * 30, 1)
    return round(max(0.0, ratio * 85), 1)


def _edu_score(emp_edu: str, min_edu: str) -> float:
    a = _EDU_ORDER.get(emp_edu or "", 0)
    b = _EDU_ORDER.get(min_edu or "", 0)
    if a >= b and b > 0:
        return 100.0 if a == b else min(100.0, 85 + (a - b) * 7)
    if b == 0:
        return 75.0
    return round(max(0.0, a / b * 70), 1)


def _potential_score(potential: str, potential_score: Optional[float]) -> float:
    if potential_score:
        return round(min(100.0, float(potential_score)), 1)
    return {"high": 90.0, "medium": 65.0, "low": 40.0}.get((potential or "").lower(), 60.0)


def _perf_score(performance: str, performance_score: Optional[float]) -> float:
    if performance_score:
        return round(min(100.0, float(performance_score)), 1)
    return {"S": 95.0, "A": 88.0, "B": 75.0, "C": 60.0, "D": 45.0}.get((performance or "").upper(), 70.0)


def _hard_filter(emp: Any, job: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """硬性条件：学历、经验、职级。返回 (是否通过, 未通过原因)。"""
    reasons: List[str] = []
    edu_min = job.get("education_min") or ""
    if edu_min and _EDU_ORDER.get(emp.education or "", 0) < _EDU_ORDER.get(edu_min, 0):
        reasons.append(f"学历不满足（要求 {edu_min}，实际 {emp.education}）")
    exp_min = int(job.get("experience_min") or 0)
    if exp_min and float(emp.work_years or 0) < exp_min:
        reasons.append(f"工作年限不足（要求 {exp_min} 年，实际 {emp.work_years} 年）")
    return (not reasons), reasons


def _explain(
    dims: Dict[str, float], weights: Dict[str, float], matched: List[str], missing: List[str]
) -> Tuple[List[str], List[str], str]:
    strengths: List[str] = []
    if matched:
        strengths.append(f"具备岗位核心技能：{'、'.join(matched[:5])}")
    if dims["experience"] >= 85:
        strengths.append(f"经验充足（{dims['experience']} 分），可快速上手")
    if dims["potential"] >= 80:
        strengths.append(f"潜力评级突出（{dims['potential']} 分），成长空间大")
    if dims["performance"] >= 85:
        strengths.append(f"历史绩效优秀（{dims['performance']} 分）")

    gaps: List[str] = []
    if missing:
        gaps.append(f"缺少技能：{'、'.join(missing[:5])}")
    if dims["experience"] < 70:
        gaps.append(f"相关经验偏薄（{dims['experience']} 分）")
    if dims["education"] < 80:
        gaps.append(f"学历与岗位要求有差距（{dims['education']} 分）")

    reason = (
        f"综合得分由五个维度加权计算："
        + "、".join(f"{DIM_CN[k]} {v}×{int(round(weights.get(k, 0.0) * 100))}%" for k, v in dims.items())
        + "。"
    )
    return strengths, gaps, reason


def build_graph():
    g = StateGraph("match", max_iterations=12)

    async def node_parse_jd(state: Dict[str, Any], ctx: Any) -> None:
        payload = state.get("payload") or {}
        jd_text = str(payload.get("jd_text") or "").strip()

        # 模式一：只解析未落库的 JD 文本（「上传 JD → 保存前确认规则」走这条）。
        # 这时候库里还没有 JobRequirement，不能去 get(job_id)，否则必然抛
        # 「缺少数据库会话/岗位需求不存在」，然后被调用方当成 Agent 不可用降级。
        if jd_text:
            state["job_parsed"] = build_match_rules_payload(
                jd_text=jd_text, title=str(payload.get("title") or "")
            )
            state["parse_only"] = True
            # 调用方（matches._parse_jd）读的是 output["job"]，这里必须显式写。
            # 不写的话 run() 出来的 output 是空 dict，调用方只能降级——
            # 就是「Agent 明明 success、结果却 mode=local」的成因。
            state["output"] = {
                "job": state["job_parsed"],
                "summary": (
                    f"JD 解析完成：核心技能 {len(state['job_parsed']['required_skills'])} 项，"
                    f"目标职级 {state['job_parsed'].get('level') or '未指定'}"
                ),
                "parse_only": True,
            }
            note(
                state, "parse_jd",
                f"JD 文本解析完成，核心技能 {len(state['job_parsed']['required_skills'])} 项",
            )
            return

        jd = state.get("job")
        if jd is None:
            from sqlalchemy import select

            from app.models import JobRequirement

            session = getattr(ctx, "session", None)
            if session is None:
                raise RuntimeError("缺少数据库会话，无法解析岗位")
            jd = await session.get(JobRequirement, int(payload["job_id"]))
            if jd is None:
                raise RuntimeError("岗位需求不存在")
        # state 会被 LangGraph 的 checkpoint 序列化（msgpack），**不能放 ORM 对象**：
        # 之前把 JobRequirement 整个塞进 state，一到写 checkpoint 就抛
        # "Type is not msgpack serializable: JobRequirement"，整个 Agent 白跑、
        # 静默回落到本地打分。只留 id 和标题。
        state["job"] = {"id": getattr(jd, "id", None), "title": str(getattr(jd, "title", "") or "")}
        state["job_parsed"] = _parse_jd(jd)
        note(state, "parse_jd", f"岗位「{getattr(jd, 'title', '')}」结构化完成，"
                                f"核心技能 {len(state['job_parsed']['required_skills'])} 项")

    async def node_vectorize(state: Dict[str, Any], ctx: Any) -> None:
        from app.ai.embeddings import embed_texts
        from app.ai.vectorstore import get_vector_store

        # state["job"] 现在是纯 dict（见 parse_jd 的注释：ORM 对象不能进 checkpoint），
        # 岗位正文要用的时候重新取一次，不要试图把 ORM 塞回 state。
        job_meta = state["job"]
        session = getattr(ctx, "session", None)
        jd = None
        if session is not None:
            from app.models import JobRequirement

            jd = await session.get(JobRequirement, int(job_meta.get("id") or 0))
        title = str(getattr(jd, "title", "") or job_meta.get("title") or "")
        desc = str(getattr(jd, "description", "") or "")
        dept = str(getattr(jd, "dept_name", "") or "")
        job_id = int(getattr(jd, "id", None) or job_meta.get("id") or 0)
        text = " ".join([title, desc] + [str(s) for s in (state["job_parsed"]["required_skills"] or [])])
        vecs = await embed_texts([text])
        store = get_vector_store()
        await store.upsert(
            "job_requirement",
            [f"job_{job_id}"],
            vecs,
            metadatas=[{"job_id": job_id, "title": title, "dept_name": dept}],
            texts=[text],
        )
        state["job_vector"] = vecs[0]
        note(state, "vectorize", f"岗位向量化完成（{len(vecs[0])} 维）")

    async def node_filter(state: Dict[str, Any], ctx: Any) -> None:
        from sqlalchemy import select

        from app.models import Employee
        from app.models.mixins import EmployeeStatus

        session = getattr(ctx, "session", None)
        if session is None:
            raise RuntimeError("缺少数据库会话")
        rows = (
            await session.execute(
                select(Employee).where(
                    Employee.is_deleted.is_(False),
                    Employee.status.in_(EmployeeStatus.IN_SERVICE),
                )
            )
        ).scalars().all()

        passed: List[Any] = []
        rejected: List[Dict[str, Any]] = []
        for emp in rows:
            ok, reasons = _hard_filter(emp, state["job_parsed"])
            if ok:
                passed.append(emp)
            else:
                rejected.append({"employee_id": emp.id, "name": emp.name, "reasons": reasons})
        # state 会被 checkpoint 序列化，只存 id，Employee 对象在 rank 节点现取。
        state["candidates_pool"] = [int(e.id) for e in passed]
        state["rejected"] = rejected
        if not passed and rows:
            # 硬条件一个都不满足时不让结果空掉：退回全员，并在提示里标清楚
            # 「这是放宽后的参考名单」。空结果对 HR 没有任何信息量，
            # 而「谁最接近」即使都不达标也仍然可读。
            state["candidates_pool"] = [int(e.id) for e in rows]
            note(
                state,
                "filter",
                f"硬性条件无匹配，已放宽到全部 {len(rows)} 名在册人才（结果仅供参考）",
            )
            return
        note(state, "filter", f"硬性条件过滤：{len(passed)} 人通过 / {len(rejected)} 人未通过")

    async def node_recall(state: Dict[str, Any], ctx: Any) -> None:
        from app.ai.vectorstore import get_vector_store

        store = get_vector_store()
        # 人才画像向量写在 talent_profile（档案入库与查重都用这个集合），
        # talent_resume 是早期命名的遗留集合，按顺序兜底，避免索引换集合后召回全空。
        hits: List[Any] = []
        used = ""
        for collection in ("talent_profile", "talent_resume"):
            hits = await store.search(collection, state["job_vector"], top_k=30) or []
            if hits:
                used = collection
                break
        pool_ids = {int(i) for i in (state.get("candidates_pool") or [])}
        recalled = [h for h in hits if int(h.metadata.get("employee_id", -1)) in pool_ids]
        state["recalled"] = recalled
        state["recall_engine"] = f"{getattr(store, 'engine', '') or '向量库'}/{used or '空'}"
        note(
            state,
            "recall",
            f"向量召回 {len(recalled)} 人（{state['recall_engine']}，原始命中 {len(hits)} 条）",
        )

    async def node_rank(state: Dict[str, Any], ctx: Any) -> None:
        from sqlalchemy import select as _select

        from app.models import Employee as _Employee

        pool_ids = [int(i) for i in (state.get("candidates_pool") or [])]
        session = getattr(ctx, "session", None)
        pool = (
            list(
                (
                    await session.execute(
                        _select(_Employee).where(_Employee.id.in_(pool_ids))
                    )
                ).scalars().unique().all()
            )
            if session is not None and pool_ids
            else []
        )
        recalled = state.get("recalled") or []
        boost = {int(h.metadata.get("employee_id", -1)): float(h.score) for h in recalled}

        results: List[Dict[str, Any]] = []
        for emp in pool:
            job = state["job_parsed"]
            emp_skills = [str(s) for s in (emp.skills or [])]
            s_skill, matched, missing = skill_score(
                emp_skills, job["required_skills"], job["preferred_skills"]
            )
            s_exp = _exp_score(float(emp.work_years or 0), int(job["experience_min"]))
            s_edu = _edu_score(str(emp.education or ""), str(job["education_min"] or ""))
            s_pot = _potential_score(str(emp.potential or ""), emp.potential_score)
            s_perf = _perf_score(str(emp.performance or ""), emp.performance_score)

            dims = {
                "skill": s_skill, "experience": s_exp, "education": s_edu,
                "potential": s_pot, "performance": s_perf,
            }
            # 维度权重取岗位 match_rules（文档驱动/人工确认），缺失才回落默认档——
            # 与本地降级打分同一出口，两条路径分数口径一致
            weights, _wsrc = resolve_dim_weights(job.get("match_rules"), job.get("family"))
            total = sum(dims[k] * weights.get(k, 0.0) for k in dims)
            # 向量语义相似度作 10% 微调
            sim = boost.get(emp.id, 0.0)
            total = round(min(100.0, max(0.0, total * 0.9 + sim * 10)), 1)

            strengths, gaps, reason = _explain(dims, weights, matched, missing)
            results.append(
                {
                    "employee_id": emp.id,
                    "name": emp.name,
                    "dept_name": emp.dept_name or "",
                    "position_name": emp.position_name or "",
                    "level": emp.level or "",
                    "score": total,
                    "dimensions": [
                        {"key": k, "label": DIM_CN[k], "score": round(v, 1),
                         "weight": weights.get(k, 0.0), "reason": _dim_reason(k, v)}
                        for k, v in dims.items()
                    ]
                    + [
                        {
                            "key": "semantic",
                            "label": "语义相似",
                            "score": round(min(100.0, max(0.0, sim * 100)), 1),
                            "weight": 0.10,
                            "reason": (
                                f"{state.get('recall_engine') or '向量库'} 岗位画像 ↔ 人才画像"
                                f"相似度 {sim:.2f}"
                                if sim
                                else "未进入向量召回集，语义维度记 0"
                            ),
                        }
                    ],
                    "reasons": strengths,
                    "gaps": gaps,
                    "matched_skills": matched,
                    "missing_skills": missing,
                    "similarity": round(sim, 4),
                    "reason": reason,
                }
            )
        results.sort(key=lambda x: x["score"], reverse=True)
        for i, r in enumerate(results, 1):
            r["rank"] = i
        state["ranked"] = results
        top = results[0] if results else None
        note(state, "rank", f"加权打分完成，最高分 {top['score'] if top else 0}（{top['name'] if top else '—'}）")

    async def node_explain(state: Dict[str, Any], _ctx: Any) -> None:
        ranked = state.get("ranked") or []
        top = ranked[:5]
        recalled_n = len(state.get("recalled") or [])
        engine = state.get("recall_engine") or "向量库"
        summary = (
            f"先用 {engine} 对岗位与人才画像做语义召回（命中 {recalled_n} 人），"
            f"再过硬性条件筛选得到 {len(ranked)} 人，按五维加权 + 语义相似度排序，"
            + (f"推荐人选 {top[0]['name']}（{top[0]['score']} 分）为首选。" if top else "暂无符合条件的人选。")
        )
        state["output"] = {
            "job": state["job_parsed"],
            "total": len(ranked),
            "candidates": top,
            "rejected": state.get("rejected") or [],
            "summary": summary,
        }
        note(state, "explain", "匹配结果解释与补位建议生成完成")

    g.add_node("parse_jd", node_parse_jd, "llm", description="岗位说明书结构化解析")
    g.add_node("vectorize", node_vectorize, "tool", description="岗位向量化")
    g.add_node("filter", node_filter, "branch", description="硬性条件过滤")
    g.add_node("recall", node_recall, "retrieval", description="高维向量召回")
    g.add_node("rank", node_rank, "llm", description="软性加权打分")
    g.add_node("explain", node_explain, "llm", description="匹配解释与建议")

    def _after_parse(state: Dict[str, Any]) -> str:
        """``parse_only`` 模式解析完就收尾——后面的召回/打分需要岗位已入库。

        「上传 JD → 保存前确认规则」只需解析结果，不该继续跑匹配；
        若继续跑，``recall`` 会因为拿不到 job_id 而报错，把整次运行标成 failed。
        """
        return "__end__" if state.get("parse_only") else "vectorize"

    g.add_conditional_edge("parse_jd", _after_parse)
    g.add_edge("vectorize", "filter")
    g.add_edge("filter", "recall")
    g.add_edge("recall", "rank")
    g.add_edge("rank", "explain")
    g.set_entry("parse_jd")
    g.set_finish()
    return g


def _dim_reason(key: str, value: float) -> str:
    if value >= 85:
        return "显著优于岗位要求"
    if value >= 70:
        return "满足岗位要求"
    if value >= 50:
        return "与岗位要求存在差距"
    return "明显低于岗位要求"


SPEC = AgentSpec(
    key="match",
    name="岗位人才匹配 Agent",
    description="岗位结构化解析、高维向量召回、硬性过滤与软性加权打分、可解释排序与补位建议。",
    nodes=[
        {"key": "parse_jd", "name": "岗位解析", "type": "llm"},
        {"key": "vectorize", "name": "岗位向量化", "type": "tool"},
        {"key": "filter", "name": "硬性过滤", "type": "branch"},
        {"key": "recall", "name": "向量召回", "type": "retrieval"},
        {"key": "rank", "name": "加权打分", "type": "llm"},
        {"key": "explain", "name": "匹配解释", "type": "llm"},
    ],
    build=build_graph,
    default_payload={"job_id": None, "top_k": 5},
)


async def run(payload: Dict[str, Any], user: Any = None, session: Any = None) -> Dict[str, Any]:
    state = new_state(payload=payload, user_id=getattr(user, "id", None),
                      operator=getattr(user, "real_name", "") or "")
    await build_graph().compile().ainvoke(state)
    state["output"] = state.get("output") or {}
    return state


__all__ = ["SPEC", "run", "build_graph"]

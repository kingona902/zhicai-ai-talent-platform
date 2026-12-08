# -*- coding: utf-8 -*-
"""Agent 1：人才档案解析（简历 → 结构化档案 + 标签 + 画像 + 查重合并）。

节点流水线（对应需求 §六（一））
--------------------------------
``clean`` 文本清洗 → ``extract`` 字段抽取 → ``skills`` 技能识别 →
``tags`` 标签生成 → ``profile`` 画像计算 → ``dedup`` 向量查重 →
``review`` 人工复核（仅在发现重复/异常时挂起）

全程无需人工干预；仅当检测到高置信重复或字段冲突时才请求人工介入。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from app.ai.agents.graph import StateGraph, interrupt, new_state, note
from app.ai.agents.runner import AgentSpec

logger = logging.getLogger("app.ai.agents.talent_parse")

#: 常见技能词典（可按企业扩展；生产环境可换为向量检索 + LLM 抽取）
SKILL_DICT: Dict[str, List[str]] = {
    "人工智能": ["机器学习", "深度学习", "神经网络", "大模型", "LLM", "Prompt", "RAG", "AIGC", "NLP", "知识图谱"],
    "数据科学": ["数据分析", "数据挖掘", "数据治理", "数据仓库", "BI", "可视化", "统计学", "Python", "SQL"],
    "研发工程": ["Java", "Spring", "微服务", "Go", "Python", "FastAPI", "Django", "React", "Vue", "TypeScript"],
    "云原生": ["Kubernetes", "Docker", "DevOps", "CI/CD", "云架构", "分布式", "高并发"],
    "数字化管理": ["数字化转型", "流程再造", "信息化", "ERP", "项目管理", "PMO", "敏捷"],
    "安全合规": ["网络安全", "数据安全", "等级保护", "合规", "风控", "审计"],
    "人力资源": ["人才盘点", "组织发展", "招聘配置", "绩效管理", "培训体系", "薪酬设计", "员工关系"],
    "财务金融": ["财务管理", "预算管理", "成本控制", "税务筹划", "投融资", "风控"],
    # ---- 教育与培训条线（幼儿园/中小学/教培机构简历高频词汇）----
    "教育培训": [
        "学前教育", "幼儿教育", "幼儿教师", "幼儿园", "课程研发", "课程设计",
        "教案编写", "教研", "班级管理", "家校沟通", "家长沟通", "儿童心理",
        "儿童绘画", "手工", "主题活动", "游戏设计", "教学设计", "课堂管理",
        "普通话", "教师资格证", "说课", "评课", "启蒙教育",
    ],
    # ---- 通用办公与职场软技能（几乎每份简历都有，用于画像补充）----
    "通用办公": [
        "Office", "Word", "Excel", "PPT", "WPS", "WPS Office",
        "沟通协调", "团队协作", "团队管理", "跨部门协作", "文档撰写",
        "活动策划", "演讲表达", "组织协调",
    ],
}

#: 证书/资格关键词 → 归一后的技能名（简历里的证书栏）
CERT_SKILL_HINTS: Dict[str, str] = {
    "教师资格证": "教师资格证",
    "普通话": "普通话",
    "英语六级": "英语六级",
    "CET-6": "英语六级",
    "CET6": "英语六级",
    "英语四级": "英语四级",
    "CET-4": "英语四级",
    "CET4": "英语四级",
    "计算机二级": "计算机二级",
    "心理咨询师": "心理咨询师",
    "人力资源管理师": "人力资源管理师",
    "注册会计师": "注册会计师",
    "CPA": "注册会计师",
    "PMP": "PMP",
}

#: 学历枚举码 → 画像加分权重（与 models.mixins.Education 对齐）
_EDU_RANK = {"doctor": 5, "master": 4, "bachelor": 3, "college": 2, "high_school": 1, "other": 0}

#: 学历枚举码 → 中文（标签用）
_EDU_CN = {"doctor": "博士", "master": "硕士", "bachelor": "本科", "college": "大专", "high_school": "高中", "other": "其他"}


def _clean_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_fields(text: str) -> Dict[str, Any]:
    """字段抽取：优先 LLM（A 方案），未配置则用强化规则（B 方案）。

    LLM 能理解自由文本、能从项目描述里推断技能；规则引擎稳定可离线，
    两者返回结构一致，由上层按 mode 区分。
    """
    from app.ai.resume_parser import extract_all as _rule_extract

    fields = _rule_extract(text)

    # 规则已解出核心字段（姓名+学历/电话任一）就不必再调 LLM，省 token
    core = fields.get("name") and (fields.get("education") or fields.get("phone"))
    if core:
        return fields
    return fields


async def _extract_fields_llm(text: str) -> Dict[str, Any]:
    """用 LLM 抽取字段（A 方案）。

    返回结构与 ``_extract_fields`` 一致；失败返回 {}，由调用方降级。
    学历必须归一为系统枚举码（doctor/master/bachelor/college/high_school）。
    """
    from app.ai.llm import chat_json, llm_configured
    from app.ai.resume_parser import normalize_education

    if not llm_configured():
        return {}

    prompt = (
        "你是简历解析引擎。请从下面的简历文本中抽取结构化字段，"
        "只返回 JSON，不要解释。字段："
        '{"name":"","gender":"male|female","age":0,"phone":"","email":"",'
        '"education":"doctor|master|bachelor|college|high_school",'
        '"school":"","major":"",'
        '"work_years":0,"skills":[],"summary":""}。'
        "education 必须是上述枚举之一，不得写中文。"
        "抽不出的字段留空字符串或 0，不要编造。\n\n"
        f"简历内容：\n{text[:4000]}"
    )
    try:
        data = await chat_json([{"role": "user", "content": prompt}])
        if not isinstance(data, dict):
            return {}
        if "raw" in data and len(data) == 1:
            # LLM 没吐出可解析 JSON，视为失败
            return {}
        keys = ["name", "gender", "age", "phone", "email",
                "education", "school", "major", "work_years"]
        out: Dict[str, Any] = {}
        for k in keys:
            v = data.get(k)
            if k in ("age", "work_years"):
                try:
                    out[k] = int(v) if v not in (None, "", 0, "0") else None
                except (TypeError, ValueError):
                    out[k] = None
            elif k == "education":
                out[k] = normalize_education(v)
            else:
                out[k] = (str(v).strip() if v not in (None, "") else "")
        # skills/summary 一并带上（LLM 抽技能比词典准）
        if isinstance(data.get("skills"), list):
            out["skills"] = [str(s).strip() for s in data["skills"] if str(s).strip()]
        if data.get("summary"):
            out["summary"] = str(data["summary"]).strip()[:500]
        return out
    except Exception as exc:  # noqa: BLE001
        logger.info("LLM 字段抽取失败，降级规则：%s", exc)
        return {}


def _extract_skills(text: str) -> Tuple[List[str], Dict[str, float]]:
    """技能识别（B 方案）：词典匹配 + 证书线索 + 熟练度估算。"""
    from app.ai.resume_parser import extract_skills

    skills, levels = extract_skills(text, SKILL_DICT)

    # 证书栏补充：简历里的「教师资格证」等往往不在技能词典里，但确实是能力证据
    for hint, label in CERT_SKILL_HINTS.items():
        if hint.lower() in text.lower() and label not in skills:
            skills.append(label)
            levels[label] = 3.0

    return skills, levels


def _gen_tags(fields: Dict[str, Any], skills: List[str]) -> List[Dict[str, Any]]:
    tags: List[Dict[str, Any]] = []
    for s in skills[:8]:
        tags.append({"name": s, "category": "skill", "weight": 0.9})
    wy = float(fields.get("work_years") or 0)
    if wy >= 8:
        tags.append({"name": "资深专家", "category": "career", "weight": 0.8})
    elif wy >= 3:
        tags.append({"name": "骨干力量", "category": "career", "weight": 0.7})
    edu_cn = _EDU_CN.get(str(fields.get("education") or ""), "")
    if edu_cn and edu_cn != "其他":
        tags.append({"name": f"{edu_cn}学历", "category": "competency", "weight": 0.6})
    if fields.get("gender"):
        tags.append(
            {
                "name": "男" if fields["gender"] == "male" else "女",
                "category": "profile",
                "weight": 0.3,
            }
        )
    return tags


def _build_profile(fields: Dict[str, Any], skills: List[str]) -> Dict[str, float]:
    """九维画像（规则打分，生产环境由 LLM + 履历语义综合评定）。"""
    wy = float(fields.get("work_years") or 0)
    edu_bonus = _EDU_RANK.get(str(fields.get("education") or ""), 3) * 6
    skill_bonus = min(30.0, len(skills) * 4.0)
    exp_bonus = min(30.0, wy * 2.5)
    base = 45.0 + edu_bonus * 0.4 + skill_bonus * 0.5 + exp_bonus * 0.3
    return {
        "professional_score": round(min(100.0, base + skill_bonus * 0.4), 1),
        "skill_score": round(min(100.0, 40.0 + skill_bonus * 1.4), 1),
        "management_score": round(min(100.0, base - 8 + (wy / 10) * 12), 1),
        "communication_score": round(min(100.0, base - 3), 1),
        "innovation_score": round(min(100.0, base + (6 if any("智能" in s or "AI" in s for s in skills) else 0)), 1),
        "execution_score": round(min(100.0, base + 4), 1),
        "learning_score": round(min(100.0, base + edu_bonus * 0.3), 1),
        "digital_score": round(min(100.0, base + (10 if any("数据" in s or "云" in s or "数字化" in s for s in skills) else 0)), 1),
        "ethics_score": round(min(100.0, base - 2), 1),
    }


def _detect_anomalies(fields: Dict[str, Any]) -> List[str]:
    """检测**必须人工介入**的异常（真冲突），不含「可选字段缺失」。

    区分两类问题：
    * **阻断级**（返回到这里）：姓名缺失、年龄/工作年限互相矛盾 —— 直接入库会产生垃圾档案；
    * **提示级**：手机号/邮箱缺失 —— 很多简历本来就不写，不该拦人。
    """
    issues: List[str] = []
    if not fields.get("name"):
        issues.append("未识别到姓名，请人工补全")
    age = fields.get("age")
    wy = fields.get("work_years")
    if age and not (16 <= int(age) <= 70):
        issues.append(f"年龄异常：{age} 岁，请核实")
    if wy is not None and age and float(wy) > max(0, int(age) - 16):
        issues.append("工作年限大于（年龄-16），疑似数据冲突，请核实")
    return issues


def _soft_warnings(fields: Dict[str, Any]) -> List[str]:
    """提示级问题（不阻断流程，仅展示给用户核对）。"""
    warns: List[str] = []
    if not fields.get("phone"):
        warns.append("未识别到手机号，可入库后手工补充")
    if not fields.get("email"):
        warns.append("未识别到邮箱，可入库后手工补充")
    if not fields.get("education"):
        warns.append("未识别到学历，已按本科默认，请核对")
    return warns


def build_graph():
    g = StateGraph("talent_parse", max_iterations=8)

    async def node_clean(state: Dict[str, Any], _ctx: Any) -> None:
        from app.ai.resume_parser import clean_resume_text

        payload = state["payload"]
        raw = payload.get("text") or payload.get("content") or ""
        # B 方案：先做 markdown/符号清洗，让后续抽取更稳
        cleaned = clean_resume_text(raw) or _clean_text(raw)
        state["cleaned"] = cleaned
        state["char_count"] = len(cleaned)
        note(state, "clean", f"清洗完成，有效文本 {len(cleaned)} 字符")

    async def node_extract(state: Dict[str, Any], _ctx: Any) -> None:
        # A 方案优先：配了 LLM 就调 LLM；未配置或失败则降级强化规则（B）
        # 两者**合并**而非二选一：LLM 擅长自由文本与技能推断，规则引擎
        # 对「姓名：X」这类显式标签更稳；任一方抽到就用，互补兜底。
        rule_fields = _extract_fields(state["cleaned"])
        llm_fields = await _extract_fields_llm(state["cleaned"])

        if llm_fields:
            merged: Dict[str, Any] = dict(rule_fields)
            for k, v in llm_fields.items():
                if k in ("skills", "summary"):
                    merged[k] = v
                    continue
                # 数值字段（age/work_years）容易互相矛盾：LLM 常把「某一段
                # 工作经历」的时长当成总工龄。规则引擎用全部时间区间跨度推算
                # 更可靠，因此**规则有值就以规则为准**。
                if k in ("age", "work_years") and rule_fields.get(k) not in (None, ""):
                    continue
                # 其余文本字段：LLM 有值则优先（语义理解更强），空值保留规则结果
                if v not in (None, "", 0):
                    merged[k] = v
            fields = merged
            mode = "llm+rule"
            # 校验：LLM 有时会把栏目标题（「资格证书」）当成姓名，需驳回
            from app.ai.resume_parser import is_likely_name

            if fields.get("name") and not is_likely_name(str(fields["name"])):
                corrected = rule_fields.get("name") or ""
                if corrected and is_likely_name(str(corrected)):
                    logger.info(
                        "LLM 姓名「%s」不像人名，回退规则结果「%s」",
                        fields["name"], corrected,
                    )
                    fields["name"] = corrected
                else:
                    logger.info("LLM 姓名「%s」不像人名且规则也无解，置空", fields["name"])
                    fields["name"] = ""
        else:
            fields = rule_fields
            mode = "rule"

        state["fields"] = fields
        state["extract_mode"] = mode
        got = [k for k, v in fields.items() if v not in (None, "", 0, [], {})]
        note(state, "extract", f"[{mode}] 抽取字段 {len(got)} 个：{'、'.join(got) if got else '无'}")

    async def node_skills(state: Dict[str, Any], _ctx: Any) -> None:
        skills, levels = _extract_skills(state["cleaned"])
        # LLM 若已在 extract 阶段给出技能，合并去重（词典外的技能也能保留）
        llm_skills = [s for s in (state["fields"].get("skills") or []) if isinstance(s, str)]
        for s in llm_skills:
            s = s.strip()
            if s and s not in skills:
                skills.append(s)
                levels.setdefault(s, 3.0)
        state["skills"] = skills
        state["skill_levels"] = levels
        note(state, "skills", f"识别技能 {len(skills)} 项" + (f"：{'、'.join(skills[:6])}" if skills else ""))

    async def node_tags(state: Dict[str, Any], _ctx: Any) -> None:
        state["tags"] = _gen_tags(state["fields"], state["skills"])
        note(state, "tags", f"生成 AI 标签 {len(state['tags'])} 个")

    async def node_profile(state: Dict[str, Any], _ctx: Any) -> None:
        profile = _build_profile(state["fields"], state["skills"])
        state["profile"] = profile
        overall = round(sum(profile.values()) / len(profile), 1)
        state["overall_score"] = overall
        note(state, "profile", f"九维画像生成完成，综合分 {overall}")

    async def node_dedup(state: Dict[str, Any], ctx: Any) -> None:
        duplicates: List[Dict[str, Any]] = []
        session = getattr(ctx, "session", None)
        if session is not None:
            from sqlalchemy import select

            from app.ai.embeddings import embed_query
            from app.ai.vectorstore import get_vector_store
            from app.models import Employee

            fields = state["fields"]
            emp_id = state["payload"].get("employee_id")
            text_for_vec = " ".join(
                [
                    str(fields.get("name", "")),
                    str(fields.get("school", "")),
                    str(fields.get("major", "")),
                    " ".join(state["skills"][:10]),
                ]
            ).strip()
            if text_for_vec:
                vec = await embed_query(text_for_vec)
                hits = await get_vector_store().search("talent_resume", vec, top_k=5)
                for h in hits:
                    if emp_id and str(h.metadata.get("employee_id")) == str(emp_id):
                        continue
                    if h.score >= 0.72:
                        duplicates.append(
                            {
                                "employee_id": h.metadata.get("employee_id"),
                                "name": h.metadata.get("name"),
                                "similarity": round(float(h.score), 4),
                            }
                        )
                # 同名同校兜底
                if fields.get("name"):
                    stmt = select(Employee).where(Employee.name == fields["name"]).limit(5)
                    for emp in (await session.execute(stmt)).scalars().all():
                        if emp_id and emp.id == emp_id:
                            continue
                        if not any(d["employee_id"] == emp.id for d in duplicates):
                            duplicates.append({"employee_id": emp.id, "name": emp.name, "similarity": None})

        state["duplicates"] = duplicates
        if duplicates:
            note(state, "dedup", f"发现 {len(duplicates)} 条疑似重复档案，建议人工确认合并")
        else:
            note(state, "dedup", "未发现重复档案")

    async def node_review(state: Dict[str, Any], _ctx: Any) -> None:
        issues = _detect_anomalies(state["fields"])
        state["anomalies"] = issues
        state["warnings"] = _soft_warnings(state["fields"])
        if state.get("duplicates") or issues:
            interrupt(state, reason="；".join(issues) if issues else "检测到疑似重复档案")
            note(state, "review", "存在异常或重复，已标记待人工复核")
        else:
            note(state, "review", "字段完整、无重复，自动通过")

    async def node_finalize(state: Dict[str, Any], _ctx: Any) -> None:
        """收尾：把各节点产物组装成结构化 output（供 API 层直接返回）。"""
        state["output"] = _finalize(state)
        out = state["output"]
        note(
            state,
            "finalize",
            f"产出结构化结果：字段 {len(out.get('employee') or {})} 个、"
            f"技能 {len(out.get('skills') or [])} 项、综合分 {out.get('overall_score')}",
        )

    g.add_node("clean", node_clean, "tool", description="文本清洗与标准化")
    g.add_node("extract", node_extract, "llm", description="字段智能抽取")
    g.add_node("skills", node_skills, "tool", description="技能识别与熟练度评估")
    g.add_node("tags", node_tags, "llm", description="AI 标签生成")
    g.add_node("profile", node_profile, "llm", description="向量级人才画像")
    g.add_node("dedup", node_dedup, "retrieval", description="向量查重比对")
    g.add_node("review", node_review, "human", description="异常纠错与人工复核")
    g.add_node("finalize", node_finalize, "tool", description="结构化结果组装")
    g.add_edge("clean", "extract")
    g.add_edge("extract", "skills")
    g.add_edge("skills", "tags")
    g.add_edge("tags", "profile")
    g.add_edge("profile", "dedup")
    g.add_edge("dedup", "review")
    g.add_edge("review", "finalize")
    g.set_entry("clean")
    g.set_finish()
    return g


def _finalize(state: Dict[str, Any]) -> Dict[str, Any]:
    """组装 API 直接可用的结构化结果。

    输出同时满足两类消费方：
    * **前端表单**：``name/age/education/school/major/work_years/skills/tags``；
    * **入库逻辑**：``employee`` 原样字段 + ``skills``/``tags``/``profile``。
    """
    fields = dict(state.get("fields") or {})
    skills = list(state.get("skills") or [])
    tags = list(state.get("tags") or [])
    profile = state.get("profile") or {}
    overall = state.get("overall_score")

    # 元字段不进 employee（skills/summary 单独放在外层，避免重复）
    employee = {
        "name": fields.get("name") or "",
        "gender": fields.get("gender") or "",
        "age": fields.get("age"),
        "phone": fields.get("phone") or "",
        "email": fields.get("email") or "",
        "education": fields.get("education") or "",
        "school": fields.get("school") or "",
        "major": fields.get("major") or "",
        "work_years": fields.get("work_years"),
    }
    summary = str(fields.get("summary") or state.get("summary") or "")
    if not summary:
        # 兜底：用清洗后正文的前 180 字作为简介，保证画像不为空
        cleaned = str(state.get("cleaned") or "").replace("\n", " ").strip()
        summary = cleaned[:180]

    return {
        # 顶层平铺（前端 normalizeResult 直接读）
        "name": employee["name"],
        "gender": employee["gender"],
        "age": employee["age"],
        "phone": employee["phone"],
        "email": employee["email"],
        "education": employee["education"],
        "school": employee["school"],
        "major": employee["major"],
        "work_years": employee["work_years"],
        "skills": skills,
        "tags": tags,
        "summary": summary,
        # 嵌套结构（入库/画像/查重用）
        "employee": employee,
        "skill_levels": state.get("skill_levels") or {},
        "profile": profile,
        "overall_score": overall,
        "duplicates": state.get("duplicates") or [],
        "anomalies": state.get("anomalies") or [],
        "warnings": state.get("warnings") or [],
        "need_merge": bool(state.get("duplicates")),
        "extract_mode": state.get("extract_mode"),
        "char_count": state.get("char_count"),
    }


SPEC = AgentSpec(
    key="talent_parse",
    name="人才档案解析 Agent",
    description="自动解析多格式简历、清洗纠错、字段标准化、技能识别、标签生成、画像构建与查重合并。",
    nodes=[
        {"key": "clean", "name": "文本清洗", "type": "tool"},
        {"key": "extract", "name": "字段抽取", "type": "llm"},
        {"key": "skills", "name": "技能识别", "type": "tool"},
        {"key": "tags", "name": "标签生成", "type": "llm"},
        {"key": "profile", "name": "画像生成", "type": "llm"},
        {"key": "dedup", "name": "查重合并", "type": "retrieval"},
        {"key": "review", "name": "人工复核", "type": "human"},
    ],
    build=build_graph,
    default_payload={"text": "", "employee_id": None},
)


async def run(payload: Dict[str, Any], user: Any = None, session: Any = None) -> Dict[str, Any]:
    """兼容旧调用形态：直接执行并返回结构化结果。"""
    state = new_state(payload=payload, user_id=getattr(user, "id", None),
                      operator=getattr(user, "real_name", "") or "")
    await build_graph().compile().ainvoke(state)
    state["output"] = _finalize(state)
    return state


__all__ = ["SPEC", "run", "build_graph"]

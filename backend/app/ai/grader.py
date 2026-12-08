# -*- coding: utf-8 -*-
"""主观题阅卷：按「参考答案 + 评分标准」给分。

为什么要单独做一层
------------------
早先主观题只用「关键词命中率」算分：答满 20 字就给满分、答得多反而扣分，
跟卷子上写的「按要点给分」完全不是一回事。既然题库里已经有参考答案和
评分标准（老师写的），就该按那个标准判。

设计取舍
--------
* **一次调用判整套**：8 道主观题逐题调模型要 8 次往返，交卷会卡十几秒。
  这里把整卷打包成一次请求，让模型返回逐题分数。
* **失败绝不影响交卷**：没配模型、超时、返回格式不对 —— 一律返回空字典，
  由调用方退回关键词规则。判分宁可粗一点，也不能让员工交不上卷。
* **分数夹紧**：模型偶尔会给出负数或超过满分的分，统一夹到 ``[0, 满分]``，
  并按 0.5 取整，跟卷面「部分正确可给 0.5 分」的约定一致。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Sequence

logger = logging.getLogger("app.ai.grader")

_SYSTEM = """你是一位严谨的阅卷老师。用户会给你一套主观题的作答，\
每道题包含题干、参考答案、评分标准、满分和学生的作答。

请逐题判分，要求：
- 严格按「评分标准」里的要点给分，答到几个要点给几分，不按字数长短给分
- 允许同义表达、合理合并步骤、不同但正确的画法/说法
- 学生答错、答偏、只复述题目、写「不知道」的，给 0 分或很低的分
- 空作答给 0 分
- 分数在 0 到该题满分之间，可以出现 0.5 的小数
- 只输出 JSON，不要解释文字

输出格式：
{"results": [{"question_id": 123, "score": 6.5, "comment": "一句话说明给分理由"}]}"""


def _clamp(value: Any, full: float) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    if score != score or score in (float("inf"), float("-inf")):  # NaN / inf
        return 0.0
    score = max(0.0, min(full, score))
    return round(score * 2) / 2  # 0.5 分档


async def grade_subjective(items: Sequence[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """给一批主观题判分。

    ``items`` 每项：``question_id`` / ``stem`` / ``reference`` / ``rubric`` /
    ``full_score`` / ``reply``。返回 ``{question_id: {"score": float, "comment": str}}``；
    任何异常或未配模型时返回空字典，调用方自行降级。
    """
    from app.ai.llm import chat_json, llm_configured

    if not items or not llm_configured():
        return {}

    # 题干/作答太长会挤掉别的题，按字数截断。参考答案给宽一点：综合题的
    # 参考答案本来就有上千字，截狠了模型会按残缺要点判分，对员工不公平。
    lines: List[str] = []
    for idx, it in enumerate(items, start=1):
        full = float(it.get("full_score") or 5)
        lines.append(
            f"【第 {idx} 题】question_id={it.get('question_id')}\n"
            f"题干：{str(it.get('stem') or '')[:300]}\n"
            f"参考答案：{str(it.get('reference') or '（无，按评分标准判）')[:1200]}\n"
            f"评分标准：{str(it.get('rubric') or '（无）')[:900]}\n"
            f"满分：{full}\n"
            f"学生作答：{str(it.get('reply') or '（空）')[:800]}\n"
        )

    try:
        data = await chat_json(
            [
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": "\n".join(lines)},
            ],
            schema_hint='{"results":[{"question_id":int,"score":number,"comment":str}]}',
            scene="subjective_grade",
            tier="standard",
            temperature=0.1,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("LLM 阅卷失败，退回关键词规则：%s", exc)
        return {}

    raw = data.get("results")
    if not isinstance(raw, list):
        return {}

    full_map = {int(it["question_id"]): float(it.get("full_score") or 5) for it in items}
    out: Dict[int, Dict[str, Any]] = {}
    for row in raw:
        if not isinstance(row, dict):
            continue
        try:
            qid = int(row.get("question_id"))
        except (TypeError, ValueError):
            continue
        if qid not in full_map:
            continue
        out[qid] = {
            "score": _clamp(row.get("score"), full_map[qid]),
            "comment": str(row.get("comment") or "")[:200],
        }
    return out


__all__ = ["grade_subjective"]

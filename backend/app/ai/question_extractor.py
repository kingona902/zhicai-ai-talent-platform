# -*- coding: utf-8 -*-
"""试卷文本 → 结构化题目抽取。

用途
----
「上传试卷 → 入题库」链路的第一步：把 docx/pdf/md/txt 里解析出来的纯文本
切成一道一道的题。规则实现，不依赖 LLM——本地没配模型时链路照样能跑。

设计取舍
--------
* **规则优先**：题号 / 选项 / 答案三样都是强格式特征，正则足够稳，且结果
  可复现、可单测。LLM 只在正则一道都抽不到时兜底（见 `extract_with_llm`），
  避免把「抽不准」和「没配模型」混在一起。
* **宁缺毋滥**：题干太短、没有选项又不像判断/填空的块直接丢弃，不往题库里
  灌噪声——题库脏了比空着更难收拾。
* **维度/难度默认值**：文本里看不出来就填 `professional` / `intermediate`，
  由使用者在题库页面后续校正，不猜。

入口
----
* :func:`extract_questions`     纯规则抽取（同步，无 IO）
* :func:`extract_with_llm`      规则失败且已配 LLM 时的兜底（异步）
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# 正则
# ---------------------------------------------------------------------------

#: 题号起始行。数字 / 全角括号数字 / 中文序号 / Q1 四种常见写法。
#: 选项行是 `A.` 开头，不含数字，不会误触发。
_Q_START = re.compile(
    r"^\s*(?:"
    r"(?P<num>\d{1,3})\s*[.、．,，)）:：]\s*"          # 1. / 1、/ 1） / 1:
    r"|[（(]\s*(?P<pnum>\d{1,3})\s*[)）]\s*"           # （1）
    r"|第\s*(?P<cn>[一二三四五六七八九十百]{1,4})\s*[.、．题问]\s*"   # 一、 / 第一题
    r"|第\s*(?P<arnum>\d{1,3})\s*[题问]\s*"          # 第1题（阿拉伯数字，综合题常见）
    r"|Q\s*(?P<qnum>\d{1,3})\s*[.、．)）]?\s*"        # Q1 / Q1.
    r")",
    re.IGNORECASE,
)

#: 选项行：`A. 文本` / `A．文本` / `A、文本` / `A）文本`
_OPT = re.compile(r"^\s*([A-Ha-h])\s*[.、．,，)）:：]\s*(\S.*)$")

#: 答案标注：`答案：B` / `【答案】B` / `【答案】Ｂ` / `正确答案：AB` / `参考答案：A、C`
#: 括号可能包在关键词外面（【答案】）也可能包在值外面（答案【B】），两头都要容忍。
_ANSWER = re.compile(
    r"[【\[]?\s*(?:正确答案|参考答案|标准答案|答案)\s*[】\]]?\s*[:：]?\s*[【\[]?\s*"
    r"([A-Ha-h](?:\s*[,，、/和]\s*[A-Ha-h])*)",
)

#: 文本型答案（主观题）：`答案：具体、可衡量…`。要求有冒号，避免把
#: 「请说出本题的答案？」这类题干误判成答案行。
_ANSWER_TEXT = re.compile(
    r"[【\[]?\s*(?:正确答案|参考答案|标准答案|答案)\s*[】\]]?\s*[:：]\s*(.+?)\s*$"
)

#: 分值标注：`（5分）` / `(本题 10 分)` / `【每题 2 分】`
_SCORE = re.compile(r"[（(【\[]\s*(?:本小题|本题|每题)?\s*(\d+(?:\.\d+)?)\s*分\s*[)）】\]]")

#: 题型提示词
_MULTI_HINT = re.compile(r"多选|多项|至少有一个|有一个以上")
_JUDGE_HINT = re.compile(r"判断|对错|是否正确|对的|错的|√|×|✓|✗|T\s*/\s*F")
_BLANK_HINT = re.compile(r"填空|____|＿{2,}")

#: 题干最短长度，短于这个的块视为噪声（页眉、页码、装饰行）
_MIN_STEM = 6

#: 题干最长长度。超过这个长度的一律认定为讲义段落而非考题——
#: 用户上传过一份 RAG 课程讲义，切出来的「题」长达几百字、answer 为 None，
#: 灌进题库只会污染后续组卷。
_MAX_STEM = 400

#: 没有答案、且没有题号的块，题干还要短于这个长度才肯当题放过（见 _parse_block）
_NO_ANSWER_MAX_STEM = 120

#: 没有答案、但有题号的块，题干长度上限。有题号说明这是卷面上的一道题，
#: 比讲义段落可信得多，所以门槛放宽——但也不能无限长。
_NO_ANSWER_MAX_STEM_NUMBERED = 300

#: 无答案但有题号的块，命中任一条才认定为「题」。
#: 光有题号不够：「第一题 RAG基本流程 本题14分。某公司的产品说明书…」这种
#: 大题题头也有题号，本身却不是一道题。所以还要有疑问词/作答动词信号。
#: 注意两个坑：``说明`` 会被「产品说明书」误命中，``怎么`` 会被场景描述里的
#: 「开不了机怎么办」误命中 —— 都要排除。
_QUESTION_SIGNAL = re.compile(
    r"[？?]|"
    r"为什么|为何|怎样|如何|哪些|哪个|哪种|什么是|是否|能否|可否|有什么|有何|"
    r"画[出制]|绘制|作图|简述|简答|列举|写出|判断|选择|填空|计算|分析|描述|"
    r"解释|比较|设计|举例|概述|总结|评价|改进|排查|补全|编写|给出|指出|标注|标明|"
    r"说明(?!书)|谈谈|分别用|分别说明|分别列举|逐条"
)

#: 节标题（第一部分 / 第二章 / 模块三 …）。这类行不是题号也不是题干，
#: 建块前整行丢掉——它们夹在两题之间，不丢就会粘到上一题题干尾部。
_SECTION_ONLY = re.compile(
    r"^(?:第\s*[一二三四五六七八九十]+\s*[部分章节篇]|模块\s*[一二三四五六七八九十\d]+)"
)

#: 答题区标签：`作图区` / `补充说明` / `切片方法与作用` / `组件作用与权限说明`。
#: Word 卷子里这些是给手写留的白，转成文本后就是一行短标签，混进题干里
#: 会让同一道题每次抽取都长得不一样，去重也就失效了。
_AREA_LABEL = re.compile(
    r"^(?:[^\s，。；：？！、,.;:?!]{1,14}?(?:区|说明|理由|作用|特点|概念|的处理|放置说明))$"
)

#: 卷面噪声：页眉页脚、密级提示、作答说明。命中任一条的行在建块前就丢掉。
_NOISE = re.compile(
    r"注意事项|本试卷|满分|请在第|请在\s*\d+\s*分钟|答题卡|第\s*\d+\s*页|共\s*\d+\s*页|"
    r"内部资料|请勿外传|保密|装订线|准考证|密封线|"
    # 卷头的姓名/学号/时间栏。写成「姓名：____ 日期：____」时行尾是冒号，
    # 会骗过「以问号或冒号结尾就当题」的规则，必须在建块前就丢掉。
    r"姓名|学号|考号|考场|座号|班级|考试时间|考试时长|考试方式|得分"
)

#: 题干结束标点。没有显式题号时，靠它往前圈定题干范围。
_SENT_TAIL = re.compile(
    r"(?:[？?：:。.！!；;]|[（(\[]\s*(?:正确|错误|对|错|是|否|T|F|√|×|✓|✗)\s*[)）\]])\s*$"
)

#: 节标题开头：`一、` / `二.` / `第一部分`
_SECTION_HEAD = re.compile(r"^(?:[一二三四五六七八九十]+\s*[、.．]|第\s*[一二三四五六七八九十]+\s*[部分章节篇])")

#: 卷头标题用词（配合长度与句尾判断，避免把「本次考试的主要内容是什么？」当标题）
_TITLE_HINT = re.compile(r"试卷|考试|认证")

#: 以问号/句号等结尾 → 是句子，不是标题
_SENTENCE_END = re.compile(r"[？?。.！!：:；;、，,]\s*$")


def _is_preamble(line: str) -> bool:
    """是否是卷头 / 节标题行（应当在题干之前剥掉）。"""
    if _SECTION_HEAD.match(line):
        return True
    return bool(_TITLE_HINT.search(line)) and len(line) <= 40 and not _SENTENCE_END.search(line)


def _strip_preamble(lines: List[str]) -> List[str]:
    """剥掉题干候选行前面的卷头/节标题。全剥掉时至少保留最后一行。"""
    i = 0
    while i < len(lines) and _is_preamble(lines[i]):
        i += 1
    return lines[i:] if i < len(lines) else lines[-1:]

#: 判断题的行内答案标记：`（对）` / `（错误）` / `（√）`，出现在题干末尾
_JUDGE_START = re.compile(r"[（(\[]\s*(正确|错误|对|错|是|否|T|F|√|×|✓|✗)\s*[)）\]]\s*$")
_JUDGE_ANSWER_MAP = {
    "正确": "对", "对": "对", "是": "对", "T": "对", "√": "对", "✓": "对",
    "错误": "错", "错": "错", "否": "错", "F": "错", "×": "错", "✗": "错",
}

#: 题干以问号/冒号结尾 → 即使没抓到答案也认为是题（答案可能在卷末答案区）
_QUESTION_TAIL = re.compile(r"[？?：:]\s*$")

#: 解析/备注行，不算题干也不算新题起点
_NOTE = re.compile(r"^\s*(?:【?解析】?|备注|说明|讲评)\s*[:：]")

#: 维度关键词 → 维度码（与 models/mixins 的维度注释保持一致）。
#: **顺序即优先级**：越具体的词放越前。中文没有分词，「数据安全管理」这类
#: 复合词如果先匹配到泛化的「管理」就会被归错维度，所以 数据/数字/AI 这些
#: 强特征词必须排在 管理/团队 之前。
_DIMENSION_KEYWORDS: Tuple[Tuple[str, str], ...] = (
    ("数字", "digital"),
    ("数据", "digital"),
    ("AI", "digital"),
    ("安全", "ethics"),
    ("合规", "ethics"),
    ("代码", "professional"),
    ("编程", "professional"),
    ("开发", "professional"),
    ("工程", "professional"),
    ("技术", "professional"),
    ("管理", "management"),
    ("领导", "management"),
    ("团队", "management"),
    ("沟通", "communication"),
    ("表达", "communication"),
    ("执行", "execution"),
    ("落地", "execution"),
    ("创新", "innovation"),
    ("创意", "innovation"),
    ("学习", "learning"),
    ("成长", "learning"),
    ("职业", "ethics"),
    ("道德", "ethics"),
    ("专业", "professional"),
)

#: 难度提示词
_DIFFICULTY_HINTS: Tuple[Tuple[str, str], ...] = (
    ("进阶", "advanced"),
    ("高级", "advanced"),
    ("困难", "advanced"),
    ("专家", "expert"),
    ("深入", "advanced"),
    ("基础", "beginner"),
    ("入门", "beginner"),
    ("简单", "beginner"),
)


def _norm_line(line: str) -> str:
    """压缩空白，去掉 markdown 强调符，统一全角标点与全角字母数字。"""
    s = line.replace(" ", " ").replace("​", "")
    s = re.sub(r"[*_`>]", "", s)
    # 全角字母/数字 → 半角：试卷里 `Ａ．Ｂ．` 与 `答案：Ａ` 很常见，
    # 不归一化的话选项和答案的正则全都对不上
    s = "".join(
        chr(ord(c) - 0xFEE0) if 0xFF10 <= ord(c) <= 0xFF19 or 0xFF21 <= ord(c) <= 0xFF5A else c
        for c in s
    )
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _guess_dimension(stem: str) -> str:
    for kw, dim in _DIMENSION_KEYWORDS:
        if kw in stem:
            return dim
    return "professional"


def _guess_difficulty(stem: str) -> str:
    for kw, lvl in _DIFFICULTY_HINTS:
        if kw in stem:
            return lvl
    return "intermediate"


def _infer_type(stem: str, option_keys: List[str], answer: str) -> str:
    """有选项 → 单选/多选；无选项 → 判断/填空/简答。"""
    if option_keys:
        if _MULTI_HINT.search(stem) or len(answer) > 1:
            return "multiple"
        return "single"
    # 答案就是「对/错」——这是判断题最硬的信号，比在题干里找关键词可靠
    if answer in ("对", "错"):
        return "judge"
    if _JUDGE_HINT.search(stem):
        return "judge"
    if _BLANK_HINT.search(stem):
        return "blank"
    return "subjective"


def _split_blocks(text: str) -> List[Tuple[int, List[str]]]:
    """把文本切成题块。

    真实试卷有两种形态，都得认：

    1. **有题号**（``1.`` / ``（1）`` / ``一、`` / ``Q1``）——最常见，按题号切。
    2. **没题号**——docx/pdf 转纯文本后经常只剩段落和选项，题号是 Word 的
      自动编号，转文本时就丢了。这时靠三个信号断题：
        * 又出现一轮选项（上一轮的选项已经结束）
        * 又出现一个带（对）/（错）标记的判断题
        * 答案行之后又出现普通文字（那是下一题的卷头或题干）

    卷头（标题、注意事项、节标题）在建块前按 :data:`_NOISE` 滤掉；
    节标题这种不带句尾标点的，由 :func:`_parse_block` 往前圈题干时排除。
    """
    lines = [_norm_line(ln) for ln in (text or "").splitlines()]
    lines = [
        ln
        for ln in lines
        if ln
        and not _NOISE.search(ln)
        and not _SECTION_ONLY.match(ln)
        and not _AREA_LABEL.match(ln)
    ]
    if not lines:
        return []

    blocks: List[List[str]] = []
    cur: List[str] = []
    seen_opt = False
    seen_ans = False
    seen_judge = False

    for line in lines:
        m_q = _Q_START.match(line)
        is_opt = bool(_OPT.match(line))
        is_ans = bool(_ANSWER.search(line) or _ANSWER_TEXT.search(line))
        is_judge = bool(_JUDGE_START.search(line))

        new_q = False
        carry: List[str] = []

        if m_q is not None:
            new_q = True
        elif is_opt and seen_opt and cur and not _OPT.match(cur[-1]):
            # 新一轮选项 → 新题；题干就是上一块结尾那几行连续的非选项文字
            new_q = True
            k = len(cur)
            while k > 0 and not _OPT.match(cur[k - 1]):
                k -= 1
            carry = cur[k:]
            cur = cur[:k]
        elif is_judge and seen_judge:
            new_q = True
        elif seen_ans and not is_opt and not _NOTE.match(line):
            # 答案行之后的普通文字属于下一题（它的卷头或题干）
            new_q = True

        if new_q:
            if cur:
                blocks.append(cur)
            # 切新块：carry 是从上一块尾部摘出来的题干行，与当前行组成新块
            cur = carry + [line]
        else:
            cur.append(line)
        # 切新块后重置状态，否则上一题的选项/答案会误导下一题的判定
        seen_opt = is_opt
        seen_ans = is_ans
        seen_judge = is_judge

    if cur:
        blocks.append(cur)
    return [(i + 1, rows) for i, rows in enumerate(blocks)]


def _parse_block(no: int, rows: List[str]) -> Optional[Dict[str, Any]]:
    """把一个题块解析成题目 dict；解析不出来返回 ``None``。"""
    if not rows:
        return None

    first_opt = next((i for i, ln in enumerate(rows) if _OPT.match(ln)), None)

    # 有显式题号 → 题号行起就是题干，原样处理
    has_number = bool(_Q_START.match(rows[0]))
    if has_number:
        body = list(rows)
    elif first_opt is None:
        # 无选项也无题号（判断/简答）：整块剥掉卷头后当题干
        body = _strip_preamble(rows)
    else:
        # 没题号：题干 = 第一个选项行之前那段连续的非选项文字，剥掉卷头/节标题。
        # 题干以「（多选）」「（10分）」结尾很常见，不能靠句尾标点圈范围。
        k = first_opt
        while k > 0 and not _OPT.match(rows[k - 1]):
            k -= 1
        body = _strip_preamble(rows[k:first_opt]) + rows[first_opt:]

    # 第一行去掉题号前缀，与后续行走同一套解析逻辑
    head = _Q_START.sub("", body[0], count=1).strip()
    rest = body[1:]

    stem_parts: List[str] = []
    options: List[Dict[str, str]] = []
    answer = ""
    score: Optional[float] = None

    for line in ([head] if head else []) + rest:
        if not line:
            continue

        m_ans = _ANSWER.search(line)
        if m_ans:
            # 选项字母答案：去掉分隔符与空白，`A、C` → `AC`
            answer = re.sub(r"[\s,，、/和]+", "", m_ans.group(1)).upper()
            continue

        m_txt = _ANSWER_TEXT.search(line)
        if m_txt:
            answer = m_txt.group(1).strip().rstrip("。.;；，,、")
            continue

        m_score = _SCORE.search(line)
        if m_score:
            try:
                score = float(m_score.group(1))
            except ValueError:
                score = None

        m_opt = _OPT.match(line)
        if m_opt:
            options.append({"key": m_opt.group(1).upper(), "text": m_opt.group(2).strip()})
            continue

        # 解析/备注行不当题干
        if _NOTE.match(line):
            continue

        stem_parts.append(line)

    stem = _SCORE.sub("", " ".join(p for p in stem_parts if p)).strip()

    # 行内判定标记（判断题常见写法）：`xxx。（对）`
    m_judge = _JUDGE_START.search(stem)
    if m_judge and not answer:
        answer = _JUDGE_ANSWER_MAP.get(m_judge.group(1), "")
        stem = stem[: m_judge.start()].strip()

    if len(stem) < _MIN_STEM:
        return None
    if _NOISE.search(stem):
        return None
    # 题干过长的一律当讲义段落处理。真实考题再长也就两三行；
    # 用户上传的「814班 RAG 基础」是课程讲义，切出来的「题」长达几百字，
    # 灌进题库只会污染后续组卷。
    if len(stem) > _MAX_STEM:
        return None

    keys = [o["key"] for o in options]
    q_type = _infer_type(stem, keys, answer)

    # 没有答案的块：分「有题号」「没题号」两档。
    # * 有题号（（1）/ 1. / 第一题）→ 是卷面上真的一道题。开卷考试大量存在
    #   「画出流程图（8分）」这类无参考答案的简答/作图题，早先按「必须以问号
    #   结尾」卡掉，结果 24 小题的卷子只认出 5 道，用户以为「只能识别 5 题」。
    # * 没题号 → 讲义段落和题干在这里长得一样，只能靠「短 + 以问号结尾」过滤。
    if not answer:
        if has_number:
            if len(stem) > _NO_ANSWER_MAX_STEM_NUMBERED or not (
                _QUESTION_SIGNAL.search(stem) or score
            ):
                return None
        elif not _QUESTION_TAIL.search(stem) or len(stem) > _NO_ANSWER_MAX_STEM:
            return None
    # 选择题必须给答案，否则没法判分
    if q_type in ("single", "multiple") and not answer:
        return None
    # 选项至少两个才有意义
    if q_type in ("single", "multiple") and len(keys) < 2:
        return None

    return {
        "code": f"IMP{no:04d}",
        "question_type": q_type,
        "category": "comprehensive",
        "dimension": _guess_dimension(stem),
        "difficulty": _guess_difficulty(stem),
        "stem": stem,
        "options": options or None,
        "answer": answer or None,
        "answer_analysis": None,
        "score": score if score else 5.0,
        "is_bank": True,
    }


def extract_questions(text: str) -> List[Dict[str, Any]]:
    """纯规则抽取题目。抽不到返回空列表（调用方可决定是否走 LLM 兜底）。"""
    out: List[Dict[str, Any]] = []
    for no, rows in _split_blocks(text or ""):
        q = _parse_block(no, rows)
        if q:
            out.append(q)
    return out


# ---------------------------------------------------------------------------
# LLM 兜底
# ---------------------------------------------------------------------------

_LLM_SYSTEM = """你是试题结构化助手。用户会给你一段从试卷文件里提取的纯文本，\
请把其中的题目逐条抽取成 JSON。

要求：
- 只输出 JSON，不要任何解释文字
- 顶层为 {"questions": [...]}
- 每题字段：question_type(single/multiple/judge/blank/subjective)、\
dimension(professional/management/communication/execution/innovation/learning/digital/ethics)、\
difficulty(beginner/intermediate/advanced/expert)、stem(题干原文，保留完整)、\
options(选择题的选项数组 [{"key":"A","text":"..."}]，非选择题给 null)、\
answer(选择题给选项字母如 "B" 或 "AB"，判断题给 "对"/"错"，其余给 null)、\
score(分值，数字，看不出给 5)
- 题干不完整、无法构成一道题的段落直接跳过，不要编造
- 抽不到任何题目时返回 {"questions": []}"""


async def extract_with_llm(text: str, *, max_chars: int = 24000) -> List[Dict[str, Any]]:
    """规则抽取失败时的 LLM 兜底。

    未配置 LLM 时返回空列表（本地启发式引擎做不了结构化抽取，硬跑只会
    产出噪声，不如明确告诉调用方「这条路走不通」）。
    """
    from app.ai.llm import chat_json, llm_configured

    if not llm_configured():
        return []

    body = (text or "")[:max_chars]
    if not body.strip():
        return []

    data = await chat_json(
        [
            {"role": "system", "content": _LLM_SYSTEM},
            {"role": "user", "content": body},
        ],
        scene="question_extract",
        tier="standard",
    )
    raw_questions = data.get("questions")
    if not isinstance(raw_questions, list):
        return []

    out: List[Dict[str, Any]] = []
    for i, item in enumerate(raw_questions, start=1):
        if not isinstance(item, dict):
            continue
        stem = str(item.get("stem") or "").strip()
        if len(stem) < _MIN_STEM:
            continue
        opts = item.get("options")
        options = None
        if isinstance(opts, list) and len(opts) >= 2:
            options = [
                {"key": str(o.get("key", "")).upper()[:1], "text": str(o.get("text", "")).strip()}
                for o in opts
                if isinstance(o, dict) and str(o.get("text", "")).strip()
            ]
            options = options or None
        q_type = str(item.get("question_type") or "subjective")
        if q_type not in ("single", "multiple", "judge", "blank", "subjective", "scale", "code"):
            q_type = _infer_type(stem, [o["key"] for o in (options or [])], str(item.get("answer") or ""))
        try:
            score = float(item.get("score") or 5)
        except (TypeError, ValueError):
            score = 5.0
        out.append(
            {
                "code": f"IMP{i:04d}",
                "question_type": q_type,
                "category": "comprehensive",
                "dimension": str(item.get("dimension") or "professional"),
                "difficulty": str(item.get("difficulty") or "intermediate"),
                "stem": stem,
                "options": options,
                "answer": (str(item.get("answer")).strip() or None) if item.get("answer") else None,
                "answer_analysis": None,
                "score": score,
                "is_bank": True,
            }
        )
    return out


__all__ = ["extract_questions", "extract_with_llm"]

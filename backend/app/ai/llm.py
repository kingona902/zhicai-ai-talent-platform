# -*- coding: utf-8 -*-
"""大模型统一接入层（Dify 中台「模型管理」底座）。

设计要点
--------
1. **协议**：配置了 ``LLM_BASE_URL`` + ``LLM_API_KEY`` 时走 OpenAI 兼容
   ``POST {base_url}/chat/completions``（httpx 异步，超时 + 重试 + 指数退避）。
2. **离线降级**：未配置时使用 :class:`LocalHeuristicLLM` —— 一个**真的有推理内容**的
   本地实现，按任务类型（意图识别 / JSON 抽取 / 摘要 / 解读 / 问答）走不同策略：
   正则 + 词典 + 统计规则 + 从 context 里抽取证据，产出结构化结果，不是复读机。
3. **模型分级**：``fast`` / ``standard`` / ``reasoning``，按任务复杂度自动选档，
   并支持 ``fallback`` 链（reasoning → standard → fast → local）。
4. **全链路日志**：每次调用写 ``AiCallLog``（模型 / token 估算 / 耗时 / 状态 / 场景 /
   traceId / 是否降级）。写日志失败绝不影响主流程。

对外签名
--------
>>> await chat(messages, model=None, temperature=0.3, json_mode=False) -> str
>>> await chat_json(messages, schema_hint=None, ...) -> dict
>>> await classify(text, labels, ...) -> str
>>> await summarize(text, max_chars=200, ...) -> str
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence

from app.core.config import settings
from app.core.limiter import (
    circuit_registry,
    is_circuit_open_error,
    is_retryable_error,
    retry_backoff,
)

logger = logging.getLogger("app.ai.llm")

# ---------------------------------------------------------------------------
# 模型分级
# ---------------------------------------------------------------------------
TIER_FAST = "fast"
TIER_STANDARD = "standard"
TIER_REASONING = "reasoning"

#: 分级 → 候选模型后缀（真实接入时按 provider 实际模型名替换）
TIER_MODEL_HINTS: Dict[str, List[str]] = {
    TIER_FAST: ["qwen-turbo", "deepseek-chat", "gpt-4o-mini"],
    TIER_STANDARD: ["deepseek-chat", "qwen-plus", "gpt-4o-mini"],
    TIER_REASONING: ["deepseek-reasoner", "qwen-max", "gpt-4o"],
}

#: 故障降级链（越往后越轻量，最后落到本地）
FALLBACK_CHAIN: Dict[str, List[str]] = {
    TIER_REASONING: [TIER_REASONING, TIER_STANDARD, TIER_FAST, "local"],
    TIER_STANDARD: [TIER_STANDARD, TIER_FAST, "local"],
    TIER_FAST: [TIER_FAST, "local"],
}

MODEL_LOCAL = "local-heuristic"


# ---------------------------------------------------------------------------
# 配置探测
# ---------------------------------------------------------------------------
def llm_configured() -> bool:
    """是否配置了真实 LLM（决定走 HTTP 还是本地启发式）。"""
    return bool((getattr(settings, "LLM_BASE_URL", "") or "").strip()) and bool(
        (getattr(settings, "LLM_API_KEY", "") or "").strip()
    )


def _base_url() -> str:
    """规范化 BaseURL（去掉尾部斜杠，缺 ``/v1`` 时补上）。"""
    url = (getattr(settings, "LLM_BASE_URL", "") or "").strip().rstrip("/")
    if not url:
        return ""
    if not re.search(r"/v\d+$", url):
        url = f"{url}/v1"
    return url


def _default_model() -> str:
    return (getattr(settings, "LLM_MODEL", "") or "deepseek-chat").strip()


def _timeout() -> float:
    return float(getattr(settings, "LLM_TIMEOUT", 60) or 60)


def _request_budget() -> float:
    """单次 chat() 的总预算（秒）。回退链最坏不能把 worker 挂满。"""
    raw = os.getenv("LLM_REQUEST_BUDGET", "90")
    try:
        return max(1.0, float(raw))
    except (TypeError, ValueError):
        return 90.0


def _max_retries() -> int:
    return max(0, int(getattr(settings, "LLM_MAX_RETRIES", 2) or 0))


def estimate_tokens(text: str) -> int:
    """粗略估算 token 数（中文按 1 字 ≈ 1 token，英文按 4 字符 ≈ 1 token）。"""
    if not text:
        return 0
    ascii_chars = len(re.findall(r"[\x00-\x7f]", text))
    cjk_chars = len(text) - ascii_chars
    return max(1, int(cjk_chars + ascii_chars / 4) + 1)


def _messages_text(messages: Sequence[Dict[str, str]]) -> str:
    return "\n".join(str(m.get("content", "")) for m in messages or [])


# ---------------------------------------------------------------------------
# 本地启发式大模型（离线可运行，但确有推理内容）
# ---------------------------------------------------------------------------
#: 中文停用词（摘要/关键词抽取用）
_STOPWORDS = {
    "的", "了", "和", "与", "是", "在", "有", "对", "为", "从", "到", "把", "被", "让",
    "我们", "你们", "他们", "这个", "那个", "这些", "那些", "一个", "一种", "可以", "需要",
    "以及", "或者", "并且", "但是", "因为", "所以", "如果", "那么", "通过", "进行", "相关",
    "如何", "什么", "哪些", "怎么", "为什么", "是否", "请", "帮我", "查看", "分析", "统计",
    "the", "a", "an", "of", "to", "in", "for", "and", "or", "is", "are", "was", "were",
    "be", "been", "with", "on", "at", "by", "as", "that", "this", "it", "from",
}

#: 数字单位（用于解读中的量词）
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _split_sentences(text: str) -> List[str]:
    """中文/英文句子切分（按句末标点 + 换行）。"""
    if not text:
        return []
    parts = re.split(r"(?<=[。！？!?；;\n])", text)
    return [p.strip() for p in parts if p and p.strip()]


def extract_keywords(text: str, top_k: int = 10) -> List[str]:
    """基于词频 + 2-gram 的中文关键词抽取（无分词库时的可用实现）。"""
    if not text:
        return []
    text = re.sub(r"\s+", "", str(text))
    freq: Dict[str, int] = {}
    # 2-gram / 3-gram 候选
    for n in (2, 3, 4):
        for i in range(len(text) - n + 1):
            gram = text[i : i + n]
            if not re.fullmatch(r"[\u4e00-\u9fff]+", gram):
                continue
            if gram in _STOPWORDS:
                continue
            if any(ch in _STOPWORDS for ch in gram if len(gram) == 1):
                continue
            freq[gram] = freq.get(gram, 0) + 1
    # 英文/数字词
    for token in re.findall(r"[A-Za-z][A-Za-z0-9+#.\-]{1,30}", str(text)):
        low = token.lower()
        if low in _STOPWORDS or len(low) < 2:
            continue
        freq[token] = freq.get(token, 0) + 2
    # 长 gram 优先 + 频次排序，做一次重叠去重
    ranked = sorted(freq.items(), key=lambda kv: (-len(kv[0]), -kv[1]))
    picked: List[str] = []
    for gram, cnt in ranked:
        if cnt < 2 and len(picked) >= top_k:
            break
        if any(gram in p for p in picked):
            continue
        picked.append(gram)
        if len(picked) >= top_k:
            break
    return picked


def _pick_evidence(text: str, keywords: List[str], limit: int = 3) -> List[str]:
    """从 context 中挑出与 question 关键词最相关的句子（抽取式证据）。"""
    sentences = _split_sentences(text)
    scored: List[tuple[float, str]] = []
    for idx, sent in enumerate(sentences):
        if len(sent) < 6:
            continue
        hit = sum(1 for k in keywords if k and k in sent)
        if hit <= 0:
            continue
        # 关键词命中权重 + 句首略微加权 + 数字句加权（证据句常带数字）
        score = hit * 2.0 + (0.5 if idx < 3 else 0.0) + (0.5 if _NUM_RE.search(sent) else 0.0)
        scored.append((score, sent))
    scored.sort(key=lambda x: -x[0])
    return [s for _, s in scored[:limit]]


def _answer_from_context(messages: Sequence[Dict[str, str]]) -> str:
    """问答类任务：优先用最后一条 user 消息配对 context，抽取证据句作答。"""
    user_text = ""
    context_text = ""
    system_text = ""
    for msg in messages or []:
        role = msg.get("role", "")
        content = str(msg.get("content", ""))
        if role == "system":
            system_text += content + "\n"
        elif role == "user":
            user_text = content  # 取最后一条
        elif role in ("tool", "assistant"):
            context_text += content + "\n"
    # context 也可能塞在 system 里
    full_context = f"{system_text}\n{context_text}"
    keywords = extract_keywords(user_text, top_k=8)
    evidence = _pick_evidence(full_context, keywords, limit=4)

    if not full_context.strip():
        return _fallback_composition(user_text, "没有提供可用的上下文资料")

    if not evidence:
        # 上下文确实不相关：如实说明，不编造
        return (
            "根据提供的资料，未找到与该问题直接相关的内容。"
            f"（已检索上下文 {len(_split_sentences(full_context))} 句，均不含问题关键词）"
        )

    joined = " ".join(evidence)
    return f"{joined}（依据上述资料抽取作答）"


def _fallback_composition(user_text: str, note: str) -> str:
    """无上下文时的兜底：给出结构化澄清式回答（不编造事实）。"""
    kws = extract_keywords(user_text, top_k=4)
    kw_str = "、".join(kws) if kws else "所提问题"
    return (
        f"当前为本地推理模式且{note}。已识别到问题关注点：{kw_str}。"
        "建议补充更多上下文（如文档片段、岗位要求或统计口径），以便给出有依据的结论。"
    )


def _json_from_prompt(messages: Sequence[Dict[str, str]]) -> str:
    """JSON 抽取类任务：按 Prompt 里提示的字段名从 context 中提取值。"""
    blob = _messages_text(messages)
    # 1) 找出 prompt 里声明的期望字段（"字段": 形式 / - field: 形式 / 数组列举）
    wanted: List[str] = []
    for m in re.finditer(r"[\"'`]([a-z_][a-z0-9_]{1,40})[\"'`]\s*[:：]", blob):
        if m.group(1) not in wanted:
            wanted.append(m.group(1))
    for m in re.finditer(r"^\s*[-*]\s*([a-z_][a-z0-9_]{1,40})\s*[:：]", blob, re.MULTILINE):
        if m.group(1) not in wanted:
            wanted.append(m.group(1))

    # 2) 从最后一条 user / tool 消息（作为待抽取文本）里找值
    source = ""
    for msg in reversed(list(messages or [])):
        if msg.get("role") in ("user", "tool"):
            source = str(msg.get("content", ""))
            break
    result: Dict[str, Any] = {}
    for fld in wanted[:30]:
        result[fld] = _guess_field_value(source, fld)
    if not result:
        result = {"result": source[:200], "note": "本地模式：未能识别字段声明，返回原文摘要"}
    return json.dumps(result, ensure_ascii=False)


_FIELD_PATTERNS: Dict[str, str] = {
    "name": r"(?:姓名|名字|name)\s*[:：]\s*([\u4e00-\u9fff]{2,4})",
    "phone": r"(1[3-9]\d{9})",
    "email": r"([\w.+-]+@[\w-]+\.[\w.]+)",
    "education": r"(博士|硕士|本科|大专|高中|bachelor|master|doctor|college)",
    "school": r"(?:毕业院校|学校|院校)\s*[:：]\s*([\u4e00-\u9fff]{2,20}(?:大学|学院|学校))",
    "major": r"(?:专业)\s*[:：]\s*([\u4e00-\u9fffA-Za-z]{2,20})",
    "years": r"(\d{1,2})\s*年(?:以上)?(?:工作)?经验",
    "company": r"(?:公司|单位|任职于)\s*[:：]\s*([\u4e00-\u9fffA-Za-z]{2,30})",
    "level": r"\b(P[4-9]|M[1-3])\b",
    "question": r"(.*)",
    "intent": r"(.*)",
}


def _guess_field_value(source: str, fld: str) -> Any:
    """按字段名匹配已知正则，取不到则返回 None（不编造）。"""
    if not source:
        return None
    key = fld.lower()
    pattern = None
    for pkey, pval in _FIELD_PATTERNS.items():
        if pkey in key or key in pkey:
            pattern = pval
            break
    if pattern is None:
        # 通用：找 "字段: 值"
        m = re.search(rf"{re.escape(fld)}\s*[:：]\s*([^\n，,；;]{{1,60}})", source, re.IGNORECASE)
        return m.group(1).strip() if m else None
    m = re.search(pattern, source, re.IGNORECASE)
    if not m:
        return None
    val = m.group(1) if m.groups() else m.group(0)
    if fld.lower() in ("years", "experience_min"):
        try:
            return int(val)
        except ValueError:
            return val
    return val.strip()


def _summarize_text(text: str, max_chars: int = 200) -> str:
    """抽取式摘要：按句子打分（关键词密度 + 位置 + 数字），保持原文语序。"""
    sentences = _split_sentences(text)
    if not sentences:
        return ""
    keywords = set(extract_keywords(text, top_k=12))
    scored: List[tuple[int, float, str]] = []
    for idx, sent in enumerate(sentences):
        if len(sent) < 4:
            continue
        hits = sum(1 for k in keywords if k in sent)
        density = hits / max(1, len(sent) / 20.0)
        position = 1.0 if idx == 0 else (0.5 if idx < 3 else 0.0)
        numeric = 0.3 if _NUM_RE.search(sent) else 0.0
        scored.append((idx, density + position + numeric, sent))
    scored.sort(key=lambda x: -x[1])
    picked: List[tuple[int, str]] = []
    total = 0
    for idx, _score, sent in scored:
        if total + len(sent) > max_chars and picked:
            break
        picked.append((idx, sent))
        total += len(sent)
    picked.sort(key=lambda x: x[0])
    return "".join(s for _, s in picked)[:max_chars]


def _classify_text(text: str, labels: Sequence[str]) -> str:
    """零样本意图分类：label 与 text 的 2-gram 重合度 + 同义词命中。"""
    if not labels:
        return ""
    text_grams = set(_ngrams(text, 2)) | set(_ngrams(text, 1))
    best_label, best_score = labels[0], -1.0
    for label in labels:
        label_grams = set(_ngrams(label, 2)) | set(_ngrams(label, 1))
        if not label_grams:
            continue
        overlap = len(text_grams & label_grams)
        # 子串命中加成（中文 label 常是问题的一部分）
        substr = 1.0 if label and label in text else 0.0
        score = overlap * 1.0 + substr * 3.0
        if score > best_score:
            best_label, best_score = label, score
    return best_label


def _ngrams(text: str, n: int) -> List[str]:
    text = re.sub(r"\s+", "", str(text or ""))
    return [text[i : i + n] for i in range(max(0, len(text) - n + 1))]


def _insight_text(messages: Sequence[Dict[str, str]]) -> str:
    """数据解读类任务：从 context 的 JSON / 数值里算出真实结论。"""
    blob = _messages_text(messages)
    # 尝试抽取形如 [{"name":"x","value":12}, ...] 的数据
    numbers = [(m.start(), float(m.group())) for m in _NUM_RE.finditer(blob)]
    if not numbers:
        return _fallback_composition(blob, "未从上下文解析到数值指标")

    values = [v for _, v in numbers]
    hi, lo = max(values), min(values)
    avg = sum(values) / len(values)
    parts: List[str] = []
    parts.append(f"共解析到 {len(values)} 个数值指标，最高 {hi:g}，最低 {lo:g}，平均值 {avg:g}。")
    if hi > 0:
        parts.append(f"极差为 {hi - lo:g}（约 {(hi - lo) / hi:.0%}），结构差异明显。")
    above = sum(1 for v in values if v > avg)
    parts.append(f"高于均值的有 {above} 项，占 {above / len(values):.0%}。")
    if lo == 0:
        parts.append("存在取值为 0 的项，需确认是数据缺失还是真实空缺。")
    return "".join(parts)


@dataclass
class LocalHeuristicLLM:
    """本地启发式推理（离线可运行）。

    任务路由依据 Prompt 内的信号词：
    * 含 ``json`` / ``输出JSON`` / ``字段`` / ``schema`` → JSON 抽取
    * 含 ``分类`` / ``意图`` / ``归类`` → 分类
    * 含 ``摘要`` / ``概括`` / ``总结`` → 摘要
    * 含 ``解读`` / ``洞察`` / ``分析结论`` → 数据解读
    * 其余 → 基于 context 的抽取式问答
    """

    name: str = MODEL_LOCAL

    async def complete(
        self,
        messages: Sequence[Dict[str, str]],
        temperature: float = 0.3,
        json_mode: bool = False,
    ) -> str:
        """模拟一次补全（极短延时，保证 async 语义与真实调用一致）。"""
        await asyncio.sleep(0)
        blob = _messages_text(messages)
        low = blob.lower()

        if json_mode or "json" in low or "schema" in low:
            return _json_from_prompt(messages)
        if any(k in blob for k in ("分类", "意图", "归类", "classify", "intent")):
            labels = re.findall(r"labels?\s*[:：]\s*\[([^\]]+)\]", blob, re.IGNORECASE)
            if labels:
                cand = [x.strip().strip("'\"") for x in labels[0].split(",") if x.strip()]
                return _classify_text(blob, cand)
            return _classify_text(blob, ["查询", "分析", "咨询", "其他"])
        if any(k in blob for k in ("摘要", "概括", "总结", "summarize")):
            return _summarize_text(blob, max_chars=240)
        if any(k in blob for k in ("解读", "洞察", "insight", "分析结论", "异常")):
            return _insight_text(messages)
        return _answer_from_context(messages)


#: 本地单例
_local_engine = LocalHeuristicLLM()


# ---------------------------------------------------------------------------
# 远程调用（OpenAI 兼容）
# ---------------------------------------------------------------------------
async def _remote_chat_raw(
    messages: Sequence[Dict[str, str]],
    model: str,
    temperature: float,
    json_mode: bool,
    timeout: float,
) -> Dict[str, Any]:
    """调 OpenAI 兼容 ``/chat/completions``（无熔断包装），返回 ``{content, usage, model}``。"""
    import httpx  # 延迟导入，避免无 httpx 环境直接崩

    url = f"{_base_url()}/chat/completions"
    payload: Dict[str, Any] = {
        "model": model,
        "messages": list(messages),
        "temperature": float(temperature),
        "max_tokens": int(getattr(settings, "LLM_MAX_TOKENS", 2048) or 2048),
        "stream": False,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    headers = {
        "Authorization": f"Bearer {getattr(settings, 'LLM_API_KEY', '')}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        body = resp.json()
    choices = body.get("choices") or []
    content = ""
    if choices:
        content = (choices[0].get("message") or {}).get("content") or ""
    return {"content": content, "usage": body.get("usage") or {}, "model": body.get("model") or model}


async def _remote_chat(
    messages: Sequence[Dict[str, str]],
    model: str,
    temperature: float,
    json_mode: bool,
    timeout: float,
) -> Dict[str, Any]:
    """经熔断器调用远程 chat（``circuit_registry`` 资源名 ``llm``）。"""
    return await circuit_registry.call(
        "llm",
        _remote_chat_raw,
        messages,
        model,
        temperature,
        json_mode,
        timeout,
    )


# ---------------------------------------------------------------------------
# 日志落库
# ---------------------------------------------------------------------------
async def _write_call_log(
    *,
    scene: str,
    model: str,
    provider: str,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int,
    status: str,
    response_text: str = "",
    error_message: str = "",
    is_fallback: bool = False,
    session: Any = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """写 ``AiCallLog``；无 session 时用独立短事务，失败静默（不阻断业务）。"""
    try:
        from app.models.ai import AiCallLog
        from app.core.response import get_trace_id

        log = AiCallLog(
            call_type=extra.get("call_type", "chat") if extra else "chat",
            scene=scene or "general",
            provider=provider,
            model_name=model,
            prompt_tokens=int(prompt_tokens),
            completion_tokens=int(completion_tokens),
            total_tokens=int(prompt_tokens) + int(completion_tokens),
            latency_ms=int(latency_ms),
            status=status,
            response_text=(response_text or "")[:2000],
            error_message=(error_message or "")[:1000] or None,
            is_fallback=bool(is_fallback),
            trace_id=get_trace_id(),
        )
        if session is not None:
            session.add(log)
            await session.flush()
            return
        # 独立事务（异步；失败静默）
        from app.db.base import AsyncSessionLocal

        async with AsyncSessionLocal() as own:
            own.add(log)
            await own.commit()
    except Exception as exc:  # noqa: BLE001 - 日志失败绝不影响主流程
        logger.debug("AiCallLog 写入失败（忽略）：%r", exc)


# ---------------------------------------------------------------------------
# 对外主入口
# ---------------------------------------------------------------------------
async def chat(
    messages: Sequence[Dict[str, str]],
    model: Optional[str] = None,
    temperature: float = 0.3,
    json_mode: bool = False,
    *,
    tier: Optional[str] = None,
    scene: str = "general",
    session: Any = None,
    max_retries: Optional[int] = None,
    timeout: Optional[float] = None,
    fallback: bool = True,
) -> str:
    """统一对话补全（带分级 / 降级 / 重试 / 日志）。

    Args:
        messages: ``[{role, content}]``，role ∈ system/user/assistant/tool。
        model: 指定模型名；留空按 ``tier`` 选。
        temperature: 采样温度。
        json_mode: 是否要求返回 JSON（远程走 ``response_format``，本地走字段抽取）。
        tier: ``fast`` / ``standard`` / ``reasoning``（默认 standard）。
        scene: 业务场景（写日志 + 统计用），如 ``resume_parse`` / ``rag_qa`` / ``nl2sql``。
        session: 可选 ``AsyncSession``，传入则日志在调用方事务内落库。
        max_retries: 覆盖配置的重试次数。
        timeout: 覆盖配置的超时秒数。
        fallback: 是否允许降级到本地引擎。

    Returns:
        模型输出文本（永不抛异常：最终降级到本地启发式）。
    """
    msgs = [{"role": str(m.get("role", "user")), "content": str(m.get("content", ""))} for m in messages or []]
    started = time.perf_counter()
    tier = (tier or TIER_STANDARD).lower()
    if tier not in FALLBACK_CHAIN:
        tier = TIER_STANDARD

    prompt_tokens = estimate_tokens(_messages_text(msgs))
    retries = _max_retries() if max_retries is None else max(0, int(max_retries))
    timeout_s = _timeout() if timeout is None else float(timeout)

    # ------- 未配置真实 LLM：直接本地推理 -------
    if not llm_configured():
        text = await _local_engine.complete(msgs, temperature=temperature, json_mode=json_mode)
        latency = int((time.perf_counter() - started) * 1000)
        await _write_call_log(
            scene=scene,
            model=MODEL_LOCAL,
            provider="local",
            prompt_tokens=prompt_tokens,
            completion_tokens=estimate_tokens(text),
            latency_ms=latency,
            status="success",
            response_text=text,
            is_fallback=False,
            session=session,
            extra={"call_type": _call_type_of(scene)},
        )
        return text

    # ------- 真实 LLM：按 fallback 链尝试 -------
    chain: List[str] = [tier] if not fallback else list(FALLBACK_CHAIN.get(tier, [tier, "local"]))
    last_err = ""
    chosen_model = model or _default_model()
    budget_s = _request_budget()
    budget_hit = False

    for hop_idx, hop in enumerate(chain):
        if hop == "local":
            text = await _local_engine.complete(msgs, temperature=temperature, json_mode=json_mode)
            latency = int((time.perf_counter() - started) * 1000)
            await _write_call_log(
                scene=scene,
                model=MODEL_LOCAL,
                provider="local",
                prompt_tokens=prompt_tokens,
                completion_tokens=estimate_tokens(text),
                latency_ms=latency,
                status="success",
                response_text=text,
                error_message=last_err,
                is_fallback=True,
                session=session,
                extra={"call_type": _call_type_of(scene)},
            )
            return text

        hop_model = chosen_model if hop_idx == 0 else (TIER_MODEL_HINTS.get(hop) or [chosen_model])[0]
        for attempt in range(retries + 1):
            elapsed = time.perf_counter() - started
            if elapsed >= budget_s:
                budget_hit = True
                last_err = f"request budget {budget_s:.0f}s exceeded; mode=local"
                logger.error(
                    "LLM 请求超过总预算 %ss，降级 mode=local scene=%s",
                    budget_s,
                    scene,
                )
                break
            call_timeout = min(timeout_s, max(1.0, budget_s - elapsed))
            try:
                result = await _remote_chat(msgs, hop_model, temperature, json_mode, call_timeout)
                content = result.get("content") or ""
                usage = result.get("usage") or {}
                latency = int((time.perf_counter() - started) * 1000)
                await _write_call_log(
                    scene=scene,
                    model=result.get("model") or hop_model,
                    provider=(getattr(settings, "LLM_PROVIDER", "") or "openai"),
                    prompt_tokens=int(usage.get("prompt_tokens") or prompt_tokens),
                    completion_tokens=int(usage.get("completion_tokens") or estimate_tokens(content)),
                    latency_ms=latency,
                    status="success",
                    response_text=content,
                    is_fallback=hop_idx > 0,
                    session=session,
                    extra={"call_type": _call_type_of(scene)},
                )
                return content
            except Exception as exc:  # noqa: BLE001 - 网络/协议异常统一降级
                last_err = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "LLM 调用失败 tier=%s model=%s attempt=%d retryable=%s err=%s",
                    hop,
                    hop_model,
                    attempt,
                    is_retryable_error(exc) and not is_circuit_open_error(exc),
                    exc,
                )
                # 熔断打开：本档立刻放弃，走 fallback 链下一档 / 本地
                if is_circuit_open_error(exc):
                    break
                # 不可重试错误（鉴权/参数/404）：不再空耗重试，直接下一档
                if not is_retryable_error(exc):
                    break
                if attempt < retries:
                    await retry_backoff(attempt)  # 指数退避 + 随机抖动
        if budget_hit:
            break

    # ------- 全部失败：记录失败日志并本地兜底 -------
    text = await _local_engine.complete(msgs, temperature=temperature, json_mode=json_mode)
    latency = int((time.perf_counter() - started) * 1000)
    await _write_call_log(
        scene=scene,
        model=MODEL_LOCAL,
        provider="local",
        prompt_tokens=prompt_tokens,
        completion_tokens=estimate_tokens(text),
        latency_ms=latency,
        status="failed",
        response_text=text,
        error_message=last_err,
        is_fallback=True,
        session=session,
        extra={"call_type": _call_type_of(scene)},
    )
    return text


def _call_type_of(scene: str) -> str:
    """场景 → ``AiCallLog.call_type``。"""
    mapping = {
        "resume_parse": "agent",
        "assessment": "agent",
        "matching": "agent",
        "training": "agent",
        "decision": "agent",
        "rag_qa": "rag",
        "nl2sql": "nl2sql",
        "embedding": "embedding",
        "rerank": "rerank",
        "dify": "dify",
    }
    return mapping.get(scene or "", "chat")


async def chat_json(
    messages: Sequence[Dict[str, str]],
    schema_hint: Optional[str] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """要求模型返回 JSON 并解析（解析失败时返回 ``{"raw": 原文}``，绝不抛异常）。"""
    if schema_hint:
        messages = list(messages)
        messages.append({"role": "system", "content": f"必须严格输出 JSON，字段结构参考：{schema_hint}"})
    kwargs["json_mode"] = True
    text = await chat(messages, **kwargs)
    return parse_json_block(text)


def parse_json_block(text: str) -> Dict[str, Any]:
    """从模型输出中稳健提取 JSON（容忍 ```json 代码块 / 前后废话 / 尾逗号）。"""
    if not text:
        return {}
    raw = str(text).strip()
    # 去 markdown 代码块
    fence = re.search(r"```(?:json)?\s*(.+?)```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1).strip()
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {"value": data}
    except Exception:  # noqa: BLE001
        pass
    # 截取第一个 { 到最后一个 }
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        candidate = raw[start : end + 1]
        candidate = re.sub(r",\s*([}\]])", r"\1", candidate)  # 去尾逗号
        try:
            data = json.loads(candidate)
            return data if isinstance(data, dict) else {"value": data}
        except Exception:  # noqa: BLE001
            pass
    return {"raw": raw}


async def classify(
    text: str,
    labels: Sequence[str],
    *,
    scene: str = "classify",
    session: Any = None,
    use_llm: bool = False,
) -> str:
    """零样本分类：默认走本地规则（快、稳定），``use_llm=True`` 时走模型。"""
    if not text or not labels:
        return ""
    if not use_llm:
        return _classify_text(text, labels)
    prompt = [
        {"role": "system", "content": "你是文本分类器。labels: [" + ",".join(labels) + "]。只输出一个 label。"},
        {"role": "user", "content": text},
    ]
    out = await chat(prompt, tier=TIER_FAST, temperature=0.0, scene=scene, session=session)
    out = (out or "").strip().strip("'\"")
    return out if out in labels else _classify_text(text, labels)


async def summarize(
    text: str,
    max_chars: int = 200,
    *,
    scene: str = "summarize",
    session: Any = None,
    use_llm: bool = False,
) -> str:
    """抽取式摘要（本地），``use_llm=True`` 时走模型生成式摘要。"""
    if not text:
        return ""
    if not use_llm:
        return _summarize_text(text, max_chars=max_chars)
    prompt = [
        {"role": "system", "content": f"你是摘要助手，输出不超过 {max_chars} 字的中文摘要。"},
        {"role": "user", "content": str(text)[:4000]},
    ]
    return (await chat(prompt, tier=TIER_FAST, scene=scene, session=session)).strip()[:max_chars]


async def health() -> Dict[str, Any]:
    """LLM 健康检查（供 /ops/system 使用）。"""
    return {
        "mode": "remote" if llm_configured() else "local",
        "configured": llm_configured(),
        "provider": getattr(settings, "LLM_PROVIDER", "local"),
        "model": _default_model() if llm_configured() else MODEL_LOCAL,
        "base_url": _base_url() or "-",
        "tiers": list(FALLBACK_CHAIN.keys()),
    }


__all__ = [
    "chat",
    "chat_json",
    "classify",
    "summarize",
    "parse_json_block",
    "estimate_tokens",
    "extract_keywords",
    "llm_configured",
    "health",
    "LocalHeuristicLLM",
    "TIER_FAST",
    "TIER_STANDARD",
    "TIER_REASONING",
    "MODEL_LOCAL",
]

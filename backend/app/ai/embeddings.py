# -*- coding: utf-8 -*-
"""Embedding 层：真实服务优先，未配置时用「中文语义哈希向量」本地降级。

本地算法（512 维，确定性、可复现）
----------------------------------
1. **字符 uni-gram + bi-gram + tri-gram**：中文单字信息量低、双字词才承载语义，
   因此 bi-gram 权重最高（1.0），uni-gram 次之（0.5），tri-gram 补充（0.6）。
2. **稳定哈希**：用 ``hashlib.md5``（**不用内置 ``hash()``**，它每次进程随机化，
   会导致重启后向量漂移、持久化向量库失效）。
3. **特征哈希 + 符号位**：``md5(feature) -> int``，取低位作桶下标、取最高位作 +1/-1
   符号（signed hashing，冲突时正负抵消，降低偏差）。
4. **TF 加权 + 次线性缩放**：``w = 1 + log(tf)``，抑制高频词。
5. **L2 归一化**：余弦相似度退化为点积，便于矩阵运算。

效果：语义相近的中文句子（共享词/字二gram）余弦相似度显著更高，
无关句子接近 0；同义但不同字面（如「机器学习」vs「深度学习」）通过
字符重叠 + 语义组词典补充权重获得一定相似度。
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from app.core.config import settings
from app.core.limiter import (
    circuit_registry,
    is_circuit_open_error,
    is_retryable_error,
    retry_backoff,
)

logger = logging.getLogger("app.ai.embeddings")

#: 本地降级向量维度（契约要求 512）
LOCAL_DIM = 512

#: 语义近义组（提升「字面不同但语义相近」的相似度，避免纯字符匹配的盲区）
_SYNONYM_GROUPS: List[Tuple[str, ...]] = [
    ("机器学习", "深度学习", "神经网络", "人工智能", "AI", "模型训练"),
    ("数据", "数据仓库", "数据治理", "大数据", "数仓", "指标"),
    ("数据库", "MySQL", "PostgreSQL", "SQL", "建表", "查询"),
    ("培训", "学习", "课程", "培养", "赋能", "成长"),
    ("测评", "考核", "评估", "考试", "评分", "能力"),
    ("匹配", "招聘", "岗位", "人选", "候选人", "适配"),
    ("离职", "流失", "辞职", "人才流出", "人员流动"),
    ("晋升", "晋级", "升职", "职级", "梯队", "继任"),
    ("薪酬", "工资", "薪资", "待遇", "收入"),
    ("绩效", "业绩", "KPI", "考核结果", "表现"),
    ("python", "django", "flask", "fastapi", "后端开发"),
    ("java", "spring", "jvm", "微服务"),
    ("前端", "react", "vue", "typescript", "javascript"),
    ("算法", "推荐", "排序", "搜索", "召回"),
    ("安全", "合规", "审计", "风控", "权限"),
    ("制度", "规范", "办法", "规定", "条列", "政策"),
    ("请假", "假期", "年假", "调休", "考勤"),
]

#: 语义组特征前缀（"SEM:组名:概念"）
_SEM_PREFIX = "\u0001SEM"

#: 英文/数字 token 词权重
_ASCII_WEIGHT = 1.4

_ASCII_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#._\-]{1,30}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


# ---------------------------------------------------------------------------
# 配置探测
# ---------------------------------------------------------------------------
def embedding_configured() -> bool:
    """是否配置了真实 Embedding 服务。

    ``EMBEDDING_PROVIDER=local`` 时强制返回 False（走本地哈希向量），
    避免复用 ``LLM_BASE_URL`` 去调一个并不存在的 ``/embeddings`` 端点。
    """
    provider = (getattr(settings, "EMBEDDING_PROVIDER", "") or "").strip().lower()
    if provider == "local":
        return False
    base = (getattr(settings, "EMBEDDING_BASE_URL", "") or "").strip() or (
        getattr(settings, "LLM_BASE_URL", "") or ""
    ).strip()
    key = (getattr(settings, "EMBEDDING_API_KEY", "") or "").strip() or (
        getattr(settings, "LLM_API_KEY", "") or ""
    ).strip()
    return bool(base and key)


def embedding_dim() -> int:
    """当前向量维度。"""
    if embedding_configured():
        # 通义 text-embedding-v3/v4 默认 1024；可用 EMBEDDING_DIM 覆盖
        return int(getattr(settings, "EMBEDDING_DIM", 1024) or 1024)
    return LOCAL_DIM


def embedding_model_name() -> str:
    """当前向量模型名（写入 DocChunk.embedding_model）。"""
    if embedding_configured():
        return (getattr(settings, "EMBEDDING_MODEL", "") or "text-embedding-v3").strip()
    return f"local-semantic-hash-{LOCAL_DIM}"


# ---------------------------------------------------------------------------
# 稳定哈希
# ---------------------------------------------------------------------------
def _stable_hash(feature: str) -> int:
    """跨进程稳定的 64 位哈希（md5，绝不用内置 hash()）。"""
    digest = hashlib.md5(feature.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


def normalize_text(text: str) -> str:
    """文本归一化：全角转半角、去多余空白、统一大小写（英文）、去标点噪音。"""
    if not text:
        return ""
    s = str(text)
    # 全角字母数字 → 半角
    out_chars: List[str] = []
    for ch in s:
        code = ord(ch)
        if 0xFF01 <= code <= 0xFF5E:
            out_chars.append(chr(code - 0xFEE0))
        elif code == 0x3000:
            out_chars.append(" ")
        else:
            out_chars.append(ch)
    s = "".join(out_chars)
    s = s.replace("\u200b", "").replace("\ufeff", "")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _features(text: str) -> Dict[str, float]:
    """抽取带权特征（uni/bi/tri-gram + 英文词 + 语义组）。"""
    s = normalize_text(text)
    if not s:
        return {}
    feats: Dict[str, float] = {}
    low = s.lower()

    # ---- 中文 n-gram ----
    # 只在连续中文片段内取 n-gram，避免跨标点产生噪声
    for segment in re.findall(r"[\u4e00-\u9fff]+", s):
        run = ""
        for ch in segment:
            run += ch
            if len(run) >= 1:
                feats[f"u:{run[-1]}"] = feats.get(f"u:{run[-1]}", 0.0) + 0.5
            if len(run) >= 2:
                feats[f"b:{run[-2:]}"] = feats.get(f"b:{run[-2:]}", 0.0) + 1.0
            if len(run) >= 3:
                feats[f"t:{run[-3:]}"] = feats.get(f"t:{run[-3:]}", 0.0) + 0.6
                # 滑动窗口不重置：run 继续增长会导致 t: 变成 4-gram，这里截断
                run = run[-2:]

    # ---- 英文/数字 token ----
    for token in _ASCII_TOKEN_RE.findall(s):
        feats[f"w:{token.lower()}"] = feats.get(f"w:{token.lower()}", 0.0) + _ASCII_WEIGHT

    # ---- 语义组（同义概念共享同一特征桶） ----
    for gid, group in enumerate(_SYNONYM_GROUPS):
        for concept in group:
            c_low = concept.lower()
            if c_low and c_low in low:
                feats[f"{_SEM_PREFIX}:{gid}"] = feats.get(f"{_SEM_PREFIX}:{gid}", 0.0) + 1.8
                break  # 同组只加成一次

    return feats


def _tf_weight(tf: float) -> float:
    """次线性 TF 加权（抑制高频重复）。"""
    return 1.0 + math.log(tf) if tf > 1.0 else tf


def hash_embed(text: str, dim: int = LOCAL_DIM) -> List[float]:
    """中文语义哈希向量（确定性、已 L2 归一化）。"""
    vec = np.zeros(dim, dtype=np.float64)
    feats = _features(text)
    for feature, tf in feats.items():
        h = _stable_hash(feature)
        idx = h % dim
        sign = 1.0 if (h >> 63) & 1 else -1.0
        vec[idx] += sign * _tf_weight(tf)

    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return [0.0] * dim
    return [float(x) for x in (vec / norm)]


# ---------------------------------------------------------------------------
# 真实 Embedding 服务
# ---------------------------------------------------------------------------
def _embed_url() -> str:
    """Embedding 端点；``EMBEDDING_PROVIDER=local`` 时返回空串（强制本地降级）。

    背景：``EMBEDDING_BASE_URL`` 留空时原先会自动复用 ``LLM_BASE_URL``，
    但某些 LLM 网关（如阿里百炼应用网关）并未开放 ``/embeddings``，
    导致启动校准反复 404。现在显式支持 ``EMBEDDING_PROVIDER=local`` 关掉远程。
    """
    provider = (getattr(settings, "EMBEDDING_PROVIDER", "") or "").strip().lower()
    if provider == "local":
        return ""

    base = (getattr(settings, "EMBEDDING_BASE_URL", "") or "").strip() or (
        getattr(settings, "LLM_BASE_URL", "") or ""
    ).strip()
    base = base.rstrip("/")
    if base and not re.search(r"/v\d+$", base):
        base = f"{base}/v1"
    return f"{base}/embeddings" if base else ""


def is_remote_embedding() -> bool:
    """是否配置了真实 Embedding 服务（``EMBEDDING_PROVIDER=local`` 时为 False）。"""
    provider = (getattr(settings, "EMBEDDING_PROVIDER", "") or "").strip().lower()
    if provider == "local":
        return False
    return bool(_embed_url())


async def _remote_embed_raw(texts: List[str], timeout: float = 30.0) -> List[List[float]]:
    """调 OpenAI 兼容 ``/embeddings``（无熔断包装）。

    通义 ``text-embedding-v3/v4`` 支持 ``dimensions`` 自定义维度；其它厂商忽略该字段一般无害。
    """
    import httpx

    key = (getattr(settings, "EMBEDDING_API_KEY", "") or "").strip() or (
        getattr(settings, "LLM_API_KEY", "") or ""
    ).strip()
    model = embedding_model_name()
    payload: Dict[str, Any] = {"model": model, "input": texts}
    # DashScope / 通义兼容接口可按 EMBEDDING_DIM 裁维
    dim = int(getattr(settings, "EMBEDDING_DIM", 0) or 0)
    if dim > 0 and any(k in model.lower() for k in ("text-embedding-v", "qwen")):
        payload["dimensions"] = dim
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(_embed_url(), json=payload, headers=headers)
        resp.raise_for_status()
        body = resp.json()
    data = body.get("data") or []
    data.sort(key=lambda d: d.get("index", 0))
    return [[float(x) for x in item.get("embedding", [])] for item in data]


async def _remote_embed(texts: List[str], timeout: float = 30.0) -> List[List[float]]:
    """经熔断器 + 分类重试调用远程 Embedding（资源名 ``embedding``）。"""
    retries = max(0, int(getattr(settings, "LLM_MAX_RETRIES", 2) or 0))
    last_exc: Optional[BaseException] = None
    for attempt in range(retries + 1):
        try:
            return await circuit_registry.call("embedding", _remote_embed_raw, texts, timeout)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if is_circuit_open_error(exc) or not is_retryable_error(exc):
                raise
            if attempt < retries:
                logger.warning(
                    "Embedding 可重试失败 attempt=%d/%d err=%s", attempt + 1, retries + 1, exc
                )
                await retry_backoff(attempt)
    assert last_exc is not None
    raise last_exc


async def _write_embedding_log(count: int, latency_ms: int, status: str, err: str = "") -> None:
    """写 Embedding 调用日志（失败静默）。"""
    try:
        from app.models.ai import AiCallLog
        from app.db.base import AsyncSessionLocal

        async with AsyncSessionLocal() as s:
            s.add(
                AiCallLog(
                    call_type="embedding",
                    scene="embedding",
                    provider="remote" if embedding_configured() else "local",
                    model_name=embedding_model_name(),
                    prompt_tokens=count * 12,
                    completion_tokens=0,
                    total_tokens=count * 12,
                    latency_ms=latency_ms,
                    status=status,
                    error_message=err or None,
                    request_json={"count": count, "dim": embedding_dim()},
                )
            )
            await s.commit()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Embedding 日志写入失败（忽略）：%r", exc)


# ---------------------------------------------------------------------------
# 对外主入口
# ---------------------------------------------------------------------------
async def embed_texts(
    texts: Sequence[str],
    *,
    normalize: bool = True,
    session: Any = None,
    log: bool = True,
) -> List[List[float]]:
    """批量向量化。

    Args:
        texts: 待向量化文本（空串返回全零点向量，保证与 ids 一一对应）。
        normalize: 是否 L2 归一化（真实 service 也可二次归一化，便于余弦=点积）。
        session: 保留参数（当前日志走独立事务）。
        log: 是否写调用日志。

    Returns:
        与 ``texts`` 等长的向量列表。永不抛异常（远端失败自动降级本地）。
    """
    items = ["" if t is None else str(t) for t in (texts or [])]
    if not items:
        return []

    started = time.perf_counter()
    dim = embedding_dim()

    if embedding_configured():
        try:
            vectors = await _remote_embed(items)
            if len(vectors) == len(items) and all(vectors):
                if normalize:
                    vectors = [_l2_normalize(v) for v in vectors]
                if log:
                    await _write_embedding_log(
                        len(items), int((time.perf_counter() - started) * 1000), "success"
                    )
                return vectors
            logger.warning("Embedding 服务返回数量不匹配，降级本地：%d != %d", len(vectors), len(items))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Embedding 服务调用失败，降级本地：%r", exc)
            if log:
                await _write_embedding_log(
                    len(items), int((time.perf_counter() - started) * 1000), "failed", str(exc)
                )

    # 本地降级
    vectors = [hash_embed(t, dim) if t.strip() else [0.0] * dim for t in items]
    if log and not embedding_configured():
        latency = int((time.perf_counter() - started) * 1000)
        if latency > 50:  # 只在明显耗时时记日志，避免刷表
            await _write_embedding_log(len(items), latency, "success")
    return vectors


async def embed_query(text: str, *, normalize: bool = True) -> List[float]:
    """单条查询向量化（检索热路径）。"""
    vectors = await embed_texts([text], normalize=normalize, log=False)
    return vectors[0] if vectors else [0.0] * embedding_dim()


def _l2_normalize(vec: Sequence[float]) -> List[float]:
    """L2 归一化（零向量原样返回）。"""
    arr = np.asarray(vec, dtype=np.float64)
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-12:
        return [0.0] * len(arr)
    return [float(x) for x in arr / norm]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """余弦相似度（入参未归一化也正确；零向量返回 0）。"""
    if a is None or b is None:
        return 0.0
    va = np.asarray(a, dtype=np.float64)
    vb = np.asarray(b, dtype=np.float64)
    if va.size == 0 or vb.size == 0 or va.size != vb.size:
        return 0.0
    na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return float(np.dot(va, vb) / (na * nb))


def cosine_matrix(query: Sequence[float], matrix: Any) -> Any:
    """批量余弦（矩阵已归一化时等价点积），返回 numpy 一维数组。"""
    q = np.asarray(query, dtype=np.float64)
    m = np.asarray(matrix, dtype=np.float64)
    if m.ndim == 1:
        m = m.reshape(1, -1)
    if m.size == 0 or q.size == 0 or m.shape[1] != q.size:
        return np.zeros(max(1, m.shape[0]), dtype=np.float64)
    qn = float(np.linalg.norm(q)) or 1.0
    mn = np.linalg.norm(m, axis=1)
    mn[mn <= 1e-12] = 1.0
    return (m @ q) / (mn * qn)


def keyword_score(query: str, text: str) -> float:
    """关键词召回分（中文 2-gram 覆盖率 + IDF 感的长度惩罚），0-1。"""
    if not query or not text:
        return 0.0
    q = normalize_text(query).lower()
    t = normalize_text(text).lower()
    if not q or not t:
        return 0.0

    def grams(s: str) -> set:
        out = set()
        for seg in re.findall(r"[\u4e00-\u9fff]+", s):
            for i in range(len(seg) - 1):
                out.add(seg[i : i + 2])
        for w in _ASCII_TOKEN_RE.findall(s):
            out.add(w.lower())
        return out

    qg, tg = grams(q), grams(t)
    if not qg:
        return 0.0
    overlap = len(qg & tg)
    if overlap <= 0:
        return 0.0
    coverage = overlap / len(qg)                      # 查询词覆盖率（主信号）
    density = overlap / max(1, len(tg))               # 文本中被命中的比例（防长文本占优）
    return float(min(1.0, 0.75 * coverage + 0.25 * min(1.0, density * 8)))


async def health() -> Dict[str, Any]:
    """Embedding 健康信息（供 /ops/system）。"""
    return {
        "mode": "remote" if embedding_configured() else "local",
        "model": embedding_model_name(),
        "dim": embedding_dim(),
        "algorithm": "hash(uni/bi/tri-gram, md5-signed, L2)" if not embedding_configured() else "openai-compatible",
    }


__all__ = [
    "embed_texts",
    "embed_query",
    "cosine",
    "cosine_matrix",
    "keyword_score",
    "hash_embed",
    "normalize_text",
    "embedding_configured",
    "embedding_dim",
    "embedding_model_name",
    "health",
    "LOCAL_DIM",
]

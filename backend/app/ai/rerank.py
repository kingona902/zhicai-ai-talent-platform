# -*- coding: utf-8 -*-
"""Rerank 层：对混合召回候选做二次精排（通义 DashScope text-rerank）。

设计
----
1. **协议**：DashScope 原生 ``POST /api/v1/services/rerank/text-rerank/text-rerank``
   （与 OpenAI compatible-mode 的 Embedding/Chat 端点不同，勿复用 ``/v1``）。
2. **默认模型**：``gte-rerank-v2``（也可用 ``qwen3-rerank``）。
3. **降级**：未配置密钥 / 熔断打开 / 调用失败时，原序返回（融合分已排好），
   绝不抛异常阻断问答主流程。
4. **弹性**：走 ``circuit_registry``（资源名 ``rerank``）+ 错误分类重试 + 抖动。
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional, Sequence

from app.core.config import settings
from app.core.limiter import (
    circuit_registry,
    is_circuit_open_error,
    is_retryable_error,
    retry_backoff,
)

logger = logging.getLogger("app.ai.rerank")

_DASHSCOPE_RERANK_PATH = "/api/v1/services/rerank/text-rerank/text-rerank"


def rerank_configured() -> bool:
    """是否具备远程 Rerank 条件（开关开 + 有密钥）。"""
    if not bool(getattr(settings, "RAG_RERANK", True)):
        return False
    provider = (getattr(settings, "RERANK_PROVIDER", "") or "").strip().lower()
    if provider in ("off", "none", "local", "disabled"):
        return False
    return bool(_api_key())


def _api_key() -> str:
    return (
        (getattr(settings, "RERANK_API_KEY", "") or "").strip()
        or (getattr(settings, "EMBEDDING_API_KEY", "") or "").strip()
        or (getattr(settings, "LLM_API_KEY", "") or "").strip()
    )


def _model_name() -> str:
    return (getattr(settings, "RERANK_MODEL", "") or "gte-rerank-v2").strip()


def _rerank_url() -> str:
    """解析 Rerank 完整 URL。

    * ``RERANK_BASE_URL`` 已是完整 path → 直接用
    * 给了 DashScope 根（``https://dashscope.aliyuncs.com``）→ 拼原生 path
    * 给了 compatible-mode → 剥到根再拼原生 path（rerank 不走 compatible）
    * 全空 → 默认公有云 DashScope
    """
    raw = (getattr(settings, "RERANK_BASE_URL", "") or "").strip().rstrip("/")
    if not raw:
        return f"https://dashscope.aliyuncs.com{_DASHSCOPE_RERANK_PATH}"
    if "text-rerank" in raw:
        return raw
    # compatible-mode /v1 → 回到域名根
    raw = re.sub(r"/compatible-mode(?:/v\d+)?$", "", raw)
    raw = re.sub(r"/compatible-api(?:/v\d+)?$", "", raw)
    raw = re.sub(r"/api/v\d+$", "", raw)
    raw = re.sub(r"/v\d+$", "", raw)
    return f"{raw.rstrip('/')}{_DASHSCOPE_RERANK_PATH}"


async def _remote_rerank_raw(
    query: str,
    documents: Sequence[str],
    top_n: int,
    timeout: float,
) -> List[Dict[str, Any]]:
    """调用 DashScope text-rerank，返回 ``[{index, relevance_score}, ...]``。"""
    import httpx

    payload = {
        "model": _model_name(),
        "input": {"query": query, "documents": list(documents)},
        "parameters": {"top_n": int(top_n), "return_documents": False},
    }
    headers = {
        "Authorization": f"Bearer {_api_key()}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(_rerank_url(), json=payload, headers=headers)
        resp.raise_for_status()
        body = resp.json()
    results = (body.get("output") or {}).get("results") or body.get("results") or []
    out: List[Dict[str, Any]] = []
    for item in results:
        try:
            out.append(
                {
                    "index": int(item.get("index", 0)),
                    "relevance_score": float(item.get("relevance_score") or 0.0),
                }
            )
        except (TypeError, ValueError):
            continue
    return out


async def _remote_rerank(
    query: str,
    documents: Sequence[str],
    top_n: int,
    timeout: float = 30.0,
) -> List[Dict[str, Any]]:
    """熔断 + 分类重试包装。"""
    retries = max(0, int(getattr(settings, "LLM_MAX_RETRIES", 2) or 0))
    last_exc: Optional[BaseException] = None
    for attempt in range(retries + 1):
        try:
            return await circuit_registry.call(
                "rerank", _remote_rerank_raw, query, documents, top_n, timeout
            )
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if is_circuit_open_error(exc) or not is_retryable_error(exc):
                raise
            if attempt < retries:
                logger.warning("Rerank 可重试失败 attempt=%d err=%s", attempt, exc)
                await retry_backoff(attempt)
    assert last_exc is not None
    raise last_exc


async def _write_rerank_log(
    count: int, latency_ms: int, status: str, err: str = ""
) -> None:
    try:
        from app.db.base import AsyncSessionLocal
        from app.models.ai import AiCallLog

        async with AsyncSessionLocal() as s:
            s.add(
                AiCallLog(
                    call_type="rerank",
                    scene="rerank",
                    provider="dashscope" if rerank_configured() else "local",
                    model_name=_model_name(),
                    prompt_tokens=count * 16,
                    completion_tokens=0,
                    total_tokens=count * 16,
                    latency_ms=latency_ms,
                    status=status,
                    error_message=err or None,
                    request_json={"count": count},
                )
            )
            await s.commit()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Rerank 日志写入失败（忽略）：%r", exc)


async def rerank(
    query: str,
    documents: Sequence[str],
    *,
    top_n: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """对候选文档精排。

    Returns:
        ``[{index, relevance_score}, ...]`` 按相关性降序。
        未配置或失败时返回按原序的占位结果（score 递减），保证调用方可继续。
    """
    docs = ["" if d is None else str(d) for d in (documents or [])]
    if not docs:
        return []
    n = top_n if top_n is not None else len(docs)
    n = max(1, min(int(n), len(docs)))

    # 未配置：按原序给一个衰减分，方便调用方统一处理
    if not rerank_configured() or not (query or "").strip():
        return [{"index": i, "relevance_score": float(max(0.0, 1.0 - i * 0.01))} for i in range(n)]

    started = time.perf_counter()
    try:
        results = await _remote_rerank(query, docs, top_n=n)
        await _write_rerank_log(len(docs), int((time.perf_counter() - started) * 1000), "success")
        if not results:
            return [{"index": i, "relevance_score": float(max(0.0, 1.0 - i * 0.01))} for i in range(n)]
        return results[:n]
    except Exception as exc:  # noqa: BLE001
        logger.warning("Rerank 调用失败，保留融合序：%r", exc)
        await _write_rerank_log(
            len(docs), int((time.perf_counter() - started) * 1000), "failed", str(exc)
        )
        return [{"index": i, "relevance_score": float(max(0.0, 1.0 - i * 0.01))} for i in range(n)]


async def rerank_hits(
    query: str,
    hits: Sequence[Dict[str, Any]],
    *,
    text_key: str = "text",
    top_n: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """对召回命中列表原地精排：写回 ``rerank_score``，按精排分重排。

    远程未启用时原序返回（仅补 ``rerank_score=融合分``）。
    """
    items = list(hits or [])
    if not items:
        return []
    if not rerank_configured():
        for h in items:
            h["rerank_score"] = float(h.get("score") or 0.0)
        return items[: top_n] if top_n else items

    docs = [str(h.get(text_key) or "") for h in items]
    ranked = await rerank(query, docs, top_n=top_n or len(docs))
    reordered: List[Dict[str, Any]] = []
    seen = set()
    for r in ranked:
        idx = int(r["index"])
        if idx < 0 or idx >= len(items) or idx in seen:
            continue
        seen.add(idx)
        row = dict(items[idx])
        row["rerank_score"] = float(r["relevance_score"])
        # 精排分并入展示分（保留原 fuse 分在 score_raw）
        row["score_raw"] = float(row.get("score") or 0.0)
        row["score"] = float(r["relevance_score"])
        reordered.append(row)
    # 补上未被返回的尾巴（极端情况下 API 少返回）
    for i, h in enumerate(items):
        if i not in seen:
            row = dict(h)
            row.setdefault("rerank_score", float(row.get("score") or 0.0))
            reordered.append(row)
    if top_n is not None:
        reordered = reordered[: int(top_n)]
    return reordered


async def health() -> Dict[str, Any]:
    """Rerank 健康信息。"""
    return {
        "mode": "remote" if rerank_configured() else "off",
        "configured": rerank_configured(),
        "model": _model_name(),
        "url": _rerank_url() if rerank_configured() else "-",
        "enabled_flag": bool(getattr(settings, "RAG_RERANK", True)),
    }


__all__ = [
    "rerank",
    "rerank_hits",
    "rerank_configured",
    "health",
]

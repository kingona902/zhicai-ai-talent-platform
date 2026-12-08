# -*- coding: utf-8 -*-
"""Dify AI 应用中台能力层。

对应需求 §三（五）：
1. 大模型统一接入（模型管理、分级、故障切换、负载均衡）；
2. Prompt 工程管理（可视化编辑、版本管理、效果对比、迭代留存）；
3. 知识库可视化运维（新建/导入/切片规则/Embedding 切换/检索参数调优）；
4. AI 应用低代码发布（Agent / RAG / NL2SQL 封装为独立应用）；
5. 全链路日志监控（调用日志、异常监控、耗时统计、效果评估）。

真实 Dify 部署时（配置 ``DIFY_BASE_URL`` + ``DIFY_API_KEY``），可代理转发；
未配置时使用本地实现，保证能力完整可用。
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

logger = logging.getLogger("app.ai.dify")

#: 应用类型 → 承载的本地能力
APP_TYPES = {
    "chatbot": ("RAG 知识问答", "knowledge"),
    "agent": ("多智能体工作流", "agents"),
    "workflow": ("技能编排流程", "skills"),
    "completion": ("文本生成", "llm"),
    "text2sql": ("自然语言问数", "nl2sql"),
}


def is_remote() -> bool:
    """是否配置了真实 Dify 服务。"""
    return bool(getattr(settings, "DIFY_BASE_URL", "") and getattr(settings, "DIFY_API_KEY", ""))


async def list_apps(session: AsyncSession) -> List[Dict[str, Any]]:
    """应用列表（含调用量与健康状态）。"""
    from app.models import DifyApp

    rows = (
        await session.execute(
            select(DifyApp).where(DifyApp.is_deleted.is_(False)).order_by(DifyApp.id.desc())
        )
    ).scalars().all()
    return [
        {
            "id": a.id,
            "code": a.code,
            "name": a.name,
            "app_type": a.app_type or "chatbot",
            "app_type_cn": APP_TYPES.get(a.app_type or "chatbot", ("自定义", "custom"))[0],
            "description": a.description or "",
            "status": "published" if a.is_published else "draft",
            "is_published": bool(a.is_published),
            "publish_version": getattr(a, "publish_version", None),
            "call_count": int(getattr(a, "call_count", 0) or 0),
            "success_rate": float(getattr(a, "success_rate", 0) or 0),
            "avg_latency_ms": float(getattr(a, "avg_latency_ms", 0) or 0),
            "kb_ids": list(getattr(a, "kb_ids", None) or []),
            "api_endpoint": getattr(a, "api_endpoint", None),
            "dify_app_id": getattr(a, "dify_app_id", None),
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in rows
    ]


async def publish_app(session: AsyncSession, payload: Dict[str, Any]) -> Dict[str, Any]:
    """把 Agent / RAG / NL2SQL 能力封装并发布为独立应用。"""
    from app.api.utils import code_of
    from app.models import DifyApp

    app_type = str(payload.get("app_type") or "chatbot")
    if app_type not in APP_TYPES:
        raise ValueError(f"不支持的应用类型：{app_type}")

    app_id = payload.get("id")
    if app_id:
        app = await session.get(DifyApp, int(app_id))
        if app is None:
            raise ValueError("应用不存在")
    else:
        app = DifyApp(code=payload.get("code") or code_of("APP"))
        session.add(app)

    app.name = str(payload.get("name") or app.name or "未命名应用")
    app.app_type = app_type
    app.description = str(payload.get("description") or "")
    app.kb_ids = payload.get("kb_ids") or []
    app.agent_type = payload.get("agent_type")
    app.config_json = payload.get("config_json") or {}
    app.is_published = bool(payload.get("is_published", True))
    if app.is_published:
        prev = str(getattr(app, "publish_version", "") or "v0").lstrip("v")
        app.publish_version = f"v{int(prev) + 1 if prev.isdigit() else 1}"
        app.dify_app_id = f"dify-{app.code}"
        app.api_endpoint = f"/v1/{app.code}/chat-messages"
    await session.flush()
    return {"id": app.id, "code": app.code, "publish_version": getattr(app, "publish_version", None)}


async def prompt_versions(session: AsyncSession, key: str) -> List[Dict[str, Any]]:
    """某 Prompt 模板的全部版本（迭代留存）。"""
    from app.models import PromptTemplate

    rows = (
        await session.execute(
            select(PromptTemplate)
            .where(PromptTemplate.code == key, PromptTemplate.is_deleted.is_(False))
            .order_by(PromptTemplate.id)
        )
    ).scalars().all()
    return [
        {
            "id": p.id,
            "version": str(p.version or "v1"),
            "content": p.content or "",
            "model_name": p.model_name,
            "temperature": float(p.temperature or 0.3),
            "usage_count": int(getattr(p, "usage_count", 0) or 0),
            "is_active": bool(p.is_active),
            "updated_at": p.updated_at.isoformat() if p.updated_at else None,
        }
        for p in rows
    ]


async def compare_prompts(session: AsyncSession, req: Dict[str, Any]) -> Dict[str, Any]:
    """Prompt 效果对比：同输入下各版本输出 + 规则化质量分。"""
    from app.ai.llm import chat

    key = str(req.get("key") or "")
    versions = req.get("versions") or []
    inputs = req.get("inputs") or {}

    all_versions = await prompt_versions(session, key)
    picked = [v for v in all_versions if not versions or v["version"] in versions] or all_versions

    items: List[Dict[str, Any]] = []
    for v in picked[:5]:
        t0 = time.perf_counter()
        prompt = v["content"]
        for k, val in inputs.items():
            prompt = prompt.replace("{{" + str(k) + "}}", str(val))
        try:
            out = await chat([{"role": "user", "content": prompt}], temperature=v["temperature"])
        except Exception as exc:  # noqa: BLE001
            out = f"（生成失败：{exc}）"
        latency = int((time.perf_counter() - t0) * 1000)
        score = _quality_score(out)
        items.append(
            {
                "version": v["version"],
                "content": v["content"],
                "output": out,
                "latency_ms": latency,
                "tokens": len(out) // 2,
                "rating": None,
                "score": score,
            }
        )

    best = max(items, key=lambda x: x["score"])["version"] if items else ""
    return {
        "key": key,
        "items": items,
        "best_version": best,
        "summary": f"共对比 {len(items)} 个版本，规则化评估下 v{best.lstrip('v')} 表现最优（结构化程度、长度与要点覆盖综合）。",
    }


def _quality_score(text: str) -> float:
    """规则化质量分 0-5：结构化、信息密度、无空话。"""
    if not text:
        return 0.0
    score = 3.0
    if any(m in text for m in ("1.", "2.", "第一", "：", "-", "**")):
        score += 0.6
    if 80 <= len(text) <= 800:
        score += 0.5
    elif len(text) < 40:
        score -= 1.2
    if text.count("\n") >= 2:
        score += 0.3
    if "无法" in text or "不知道" in text:
        score -= 0.2
    return round(max(0.0, min(5.0, score)), 2)


async def kb_tuning(session: AsyncSession, kb_id: int, tuning: Dict[str, Any]) -> Dict[str, Any]:
    """知识库检索参数调优（切片大小/重叠/召回数/阈值/检索模式）。"""
    from app.models import KnowledgeBase

    kb = await session.get(KnowledgeBase, kb_id)
    if kb is None:
        raise ValueError("知识库不存在")
    for field, key in (
        ("chunk_size", "chunk_size"),
        ("chunk_overlap", "chunk_overlap"),
        ("top_k", "top_k"),
        ("score_threshold", "score_threshold"),
        ("retrieval_mode", "retrieval_mode"),
        ("embedding_dim", "embedding_dim"),
    ):
        if key in tuning:
            setattr(kb, field, tuning[key])
    await session.flush()
    return {
        "kb_id": kb.id,
        "chunk_size": int(kb.chunk_size or 320),
        "chunk_overlap": int(kb.chunk_overlap or 60),
        "top_k": int(kb.top_k or 5),
        "score_threshold": float(kb.score_threshold or 0.25),
        "retrieval_mode": kb.retrieval_mode or "hybrid",
        "embedding_dim": int(getattr(kb, "embedding_dim", 512) or 512),
    }


async def reindex(session: AsyncSession, kb_id: int) -> Dict[str, Any]:
    """重建知识库向量索引（切换 Embedding 模型或切片规则后使用）。

    只重建**最新版**文档（``is_latest=True``），历史版本保留但不进索引，
    避免同一制度的多个版本同时被召回造成答案冲突。
    """
    from app.ai.rag import COLLECTION, _index_chunks
    from app.ai.vectorstore import get_vector_store
    from app.models import DocChunk, KnowledgeBase, KnowledgeDoc

    kb = await session.get(KnowledgeBase, kb_id)
    if kb is None:
        raise ValueError("知识库不存在")

    docs = (
        await session.execute(
            select(KnowledgeDoc).where(
                KnowledgeDoc.kb_id == kb_id,
                KnowledgeDoc.is_deleted.is_(False),
                KnowledgeDoc.is_latest.is_(True),
            )
        )
    ).scalars().all()

    total = 0
    rebuilt = 0
    store = get_vector_store()
    # 重建前必须把旧向量一起删掉：只删 DB 里的 DocChunk 不动向量库，
    # 会在 Milvus 里留下孤儿向量（实测重复重建 3 次后 collection 从 116 涨到 164），
    # 既占空间又让 row_count 与真实切片数对不上。
    for doc in docs:
        old = (await session.execute(select(DocChunk).where(DocChunk.doc_id == doc.id))).scalars().all()
        vec_ids = [c.vector_id for c in old if c.vector_id]
        if vec_ids:
            try:
                await store.delete(COLLECTION, ids=vec_ids)
            except Exception as exc:  # noqa: BLE001 - 向量删失败不阻断重建
                logger.warning("重建时清理旧向量失败（忽略）：%r", exc)
        for c in old:
            await session.delete(c)
        await session.flush()
        if doc.content:
            total += await _index_chunks(session, kb, doc)
            rebuilt += 1

    # 历史版本的向量下线（只清本库内、不在最新版集合中的切片）
    live_ids = {d.id for d in docs}
    candidates = (
        await session.execute(select(DocChunk).where(DocChunk.kb_id == kb_id))
    ).scalars().all()
    stale = [c for c in candidates if c.doc_id not in live_ids]
    for c in stale:
        await session.delete(c)
    await session.flush()

    kb.chunk_count = total
    await session.flush()
    # 收尾落盘：Milvus 不 flush 就查不到，重建会「返回成功但检索为空」
    try:
        await store.flush(COLLECTION)
    except Exception as exc:  # noqa: BLE001
        logger.warning("重建后 flush 失败：%r", exc)
    return {"kb_id": kb_id, "docs": rebuilt, "chunks": total, "stale_removed": len(stale)}


async def stats(session: AsyncSession) -> Dict[str, Any]:
    """全链路 AI 调用统计（契约 ``AiStats``）。"""
    from app.models import AiCallLog

    total = int((await session.execute(select(func.count()).select_from(AiCallLog))).scalar_one() or 0)
    ok_cnt = int(
        (await session.execute(
            select(func.count()).select_from(AiCallLog).where(AiCallLog.status == "success")
        )).scalar_one()
        or 0
    )
    avg_latency = float((await session.execute(select(func.avg(AiCallLog.latency_ms)))).scalar() or 0)
    tokens = int((await session.execute(select(func.sum(AiCallLog.total_tokens)))).scalar() or 0)

    by_scene = [
        {"scene": s or "", "count": int(c or 0), "avg_latency": round(float(l or 0), 1)}
        for s, c, l in (
            await session.execute(
                select(AiCallLog.call_type, func.count(), func.avg(AiCallLog.latency_ms)).group_by(
                    AiCallLog.call_type
                )
            )
        ).all()
    ]

    by_day_rows = (
        await session.execute(
            select(
                func.strftime("%Y-%m-%d", AiCallLog.created_at).label("d"),
                func.count().label("c"),
            )
            .group_by("d")
            .order_by("d")
        )
    ).all()
    by_day = [{"date": d or "", "count": int(c or 0)} for d, c in by_day_rows]

    return {
        "total_calls": total,
        "success_rate": round(ok_cnt / total, 4) if total else 0.0,
        "avg_latency_ms": round(avg_latency, 1),
        "tokens": tokens,
        "by_scene": by_scene,
        "by_day": by_day,
        "remote": is_remote(),
        "generated_at": datetime.now().isoformat(),
    }


async def health(session: Optional[AsyncSession] = None) -> Dict[str, Any]:
    """中台健康状态（模型 / 向量库 / RAG / NL2SQL）。"""
    from app.ai.llm import llm_configured
    from app.ai.vectorstore import get_vector_store

    store = get_vector_store()
    return {
        "mode": "remote" if is_remote() else "local",
        "llm": "remote" if llm_configured() else "local-heuristic",
        "vector_engine": store.engine,
        "vector_vectors": await store.count("knowledge_doc"),
        "skills": len(__import__("app.ai.skills", fromlist=["all_skills"]).all_skills()),
        "agents": 5,
    }


__all__ = [
    "list_apps",
    "publish_app",
    "prompt_versions",
    "compare_prompts",
    "kb_tuning",
    "reindex",
    "stats",
    "health",
    "is_remote",
    "APP_TYPES",
]

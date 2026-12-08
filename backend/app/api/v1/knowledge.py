# -*- coding: utf-8 -*-
"""知识库与 RAG 问答接口 ``/api/v1/knowledge``（契约 §7）。"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.utils import page_args, paged
from app.core.deps import get_current_user, get_db, require_perm
from app.core.exceptions import BizError
from app.core.response import ok
from app.models import ChatSession, Employee, KnowledgeBase, KnowledgeDoc

logger = logging.getLogger("app.api.knowledge")

router = APIRouter(prefix="/knowledge", tags=["知识库与 RAG 问答"])


@router.get("/bases", summary="知识库列表")
async def list_bases(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    # 按角色可见范围过滤（public/hr/manager/admin/private），与 RAG 检索同一套判定
    from app.ai.rag import _can_access

    roles = list(getattr(user, "role_codes", []) or [])
    rows = (
        await db.execute(select(KnowledgeBase).where(KnowledgeBase.is_deleted.is_(False)).order_by(KnowledgeBase.id))
    ).scalars().unique().all()
    rows = [k for k in rows if _can_access(k.visibility or "public", roles)]
    items = [
        {
            "id": kb.id,
            "code": kb.code,
            "name": kb.name,
            "description": kb.description or "",
            "level": kb.visibility or "public",
            "visibility": kb.visibility or "public",
            "doc_count": int(kb.doc_count or 0),
            "chunk_count": int(kb.chunk_count or 0),
            "chunk_size": int(getattr(kb, "chunk_size", 500) or 500),
            "chunk_overlap": int(getattr(kb, "chunk_overlap", 80) or 80),
            "top_k": int(getattr(kb, "top_k", 5) or 5),
            "retrieval_mode": getattr(kb, "retrieval_mode", None) or "hybrid",
            "updated_at": kb.updated_at.isoformat() if kb.updated_at else None,
        }
        for kb in rows
    ]
    return ok(items)


#: 按知识库类型预置的检索参数。**不要让 HR 手填这些数字**——他们不该负责回答
#: 「切多少字」「召几条」，填错的结果比默认值糟得多。
#:
#: 依据：制度是长条文，切片要够长才能保住「第 X 条 + 例外条款」的完整语境；
#: 岗位说明书是短句要点，切长了会把几个岗位的要求混进一片；培训讲义段落较长，
#: 取中间值。阈值决定"宁可拒答还是宁可错配"，制度类要求更严。
KB_PRESETS: Dict[str, Dict[str, Any]] = {
    "policy": {"chunk_size": 500, "chunk_overlap": 100, "top_k": 8, "score_threshold": 0.30, "visibility": "public"},
    "position": {"chunk_size": 360, "chunk_overlap": 70, "top_k": 5, "score_threshold": 0.25, "visibility": "hr"},
    "training": {"chunk_size": 450, "chunk_overlap": 90, "top_k": 8, "score_threshold": 0.30, "visibility": "public"},
}
DEFAULT_PRESET: Dict[str, Any] = {
    "chunk_size": 500, "chunk_overlap": 80, "top_k": 5, "score_threshold": 0.30,
    "visibility": "public",
}


@router.get("/bases/presets", summary="各类型知识库的默认检索参数")
async def kb_presets(user: Employee = Depends(get_current_user)) -> Dict[str, Any]:
    """给前端展示用：让「系统已经按类型调好了」这句话有据可查。"""
    return ok(
        {
            "presets": KB_PRESETS,
            "default": DEFAULT_PRESET,
            "note": "新建知识库自动套用；只有明确知道影响时才在高级设置里改。",
        }
    )


@router.post("/bases", summary="新建知识库")
async def create_base(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("kb:manage")),
) -> Dict[str, Any]:
    name = (body.get("name") or "").strip()
    if not name:
        raise BizError("知识库名称不能为空", code="VALIDATION_FAILED", http_status=400)
    count = int(
        (await db.execute(select(func.count()).select_from(KnowledgeBase))).scalar_one() or 0
    )
    # 没显式传参就按库类型套预设：HR 建库时不需要知道这些数字
    preset = KB_PRESETS.get(str(body.get("kb_type") or "policy"), DEFAULT_PRESET)
    kb = KnowledgeBase(
        code=f"KB{count + 1:03d}",
        name=name,
        kb_type=body.get("kb_type") or "policy",
        # 岗位说明书类默认只给 HR 看：这类内容含薪酬带宽、任职门槛，不该全员可见。
        visibility=body.get("visibility") or preset["visibility"],
        description=body.get("description") or "",
        chunk_size=int(body.get("chunk_size") or preset["chunk_size"]),
        chunk_overlap=int(body.get("chunk_overlap") or preset["chunk_overlap"]),
        top_k=int(body.get("top_k") or preset["top_k"]),
        score_threshold=float(body.get("score_threshold") or preset["score_threshold"]),
        retrieval_mode=str(body.get("retrieval_mode") or "hybrid"),
        doc_count=0,
        chunk_count=0,
    )
    db.add(kb)
    await db.flush()
    return ok({"id": kb.id, "code": kb.code, "name": kb.name})


@router.get("/docs", summary="文档列表")
async def list_docs(
    kb_id: Optional[int] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(KnowledgeDoc).where(KnowledgeDoc.is_deleted.is_(False))
    if kb_id:
        stmt = stmt.where(KnowledgeDoc.kb_id == int(kb_id))

    # 行级：只返回当前角色可见的知识库下的文档
    from app.ai.rag import _can_access

    roles = list(getattr(user, "role_codes", []) or [])
    vis_stmt = select(KnowledgeBase.id, KnowledgeBase.visibility).where(KnowledgeBase.is_deleted.is_(False))
    vis_map = {int(a): (b or "public") for a, b in (await db.execute(vis_stmt)).all()}
    allowed = [kid for kid, vis in vis_map.items() if _can_access(vis, roles)]
    if not allowed:
        return paged([], 0, page, page_size)
    stmt = stmt.where(KnowledgeDoc.kb_id.in_(allowed))
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(KnowledgeDoc.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": d.id,
            "kb_id": d.kb_id,
            "title": d.title,
            "filename": (d.file_path or d.title or "").rsplit("/", 1)[-1] or d.title,
            "file_type": d.doc_type or "",
            "size": int(d.file_size or 0),
            "chunk_count": int(d.chunk_count or 0),
            "status": d.index_status or "indexed",
            "word_count": int(d.word_count or 0),
            "created_at": d.created_at.isoformat() if d.created_at else None,
        }
        for d in rows
    ]
    return paged(items, total, page, page_size)


@router.post("/docs/upload", summary="上传文档并入库")
async def upload_doc(
    kb_id: int = Form(...),
    file: UploadFile = File(...),
    doc_code: Optional[str] = Form(default=None, description="制度文号；同文号再次上传自动升版"),
    version: Optional[str] = Form(default=None, description="留空自动递增，如 V2.0"),
    effective_date: Optional[str] = Form(default=None, description="生效日期 YYYY-MM-DD"),
    supersede: bool = Form(default=True, description="是否将旧版本标记为非最新"),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("kb:manage")),
) -> Dict[str, Any]:
    """上传文档：解析 → 切片 → 向量化 → 入库（支持版本链）。

    PDF / 图片优先走 MinerU（配置 ``MINERU_BASE_URL`` 后生效），
    失败自动降级本地解析，保证链路可用。
    """
    from datetime import datetime as _dt

    from app.ai.rag import index_text, load_document_async

    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None:
        raise BizError("知识库不存在", code="KB_NOT_FOUND", http_status=404)

    raw = await file.read()
    try:
        text = await load_document_async(raw, file.filename or "")
    except Exception as exc:  # noqa: BLE001
        raise BizError(f"文档解析失败：{exc}", code="PARSE_FAILED", http_status=400) from exc

    eff: Optional[_dt] = None
    if effective_date:
        try:
            eff = _dt.fromisoformat(effective_date)
        except ValueError:
            raise BizError("生效日期格式应为 YYYY-MM-DD", code="VALIDATION_FAILED", http_status=400)

    # 并发上传同一文号时，两个请求都会认为「没有旧版本」，于是生成同一个 doc_no，
    # 后到的那个撞 UNIQUE(kb_id, doc_no) → 500。转成 409 让调用方重试。
    try:
        doc = await index_text(
            db,
            kb,
            title=(file.filename or "未命名文档").rsplit(".", 1)[0],
            text=text,
            author=(user.real_name or ""),
            doc_code=(doc_code or None),
            version=version,
            effective_date=eff,
            supersede=supersede,
        )
    except IntegrityError as exc:
        await db.rollback()
        raise BizError(
            "同一制度文号正在被另一个请求写入，请稍后重试",
            code="DOC_CONFLICT",
            http_status=409,
        ) from exc
    return ok({
        "id": doc.id,
        "doc_no": doc.doc_no,
        "title": doc.title,
        "doc_code": doc.doc_code,
        "version": doc.version,
        "is_latest": bool(doc.is_latest),
        "effective_date": doc.effective_date.isoformat() if doc.effective_date else None,
        "chunk_count": int(doc.chunk_count or 0),
    })


@router.get("/docs/{doc_id}/versions", summary="文档版本链")
async def doc_versions(
    doc_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("kb:read")),
) -> Dict[str, Any]:
    """返回同一 doc_code 下的全部版本（按版本倒序）。"""
    doc = await db.get(KnowledgeDoc, doc_id)
    if doc is None or doc.is_deleted:
        raise BizError("文档不存在", code="DOC_NOT_FOUND", http_status=404)

    rows = []
    if doc.doc_code:
        rows = (
            await db.execute(
                select(KnowledgeDoc)
                .where(
                    KnowledgeDoc.kb_id == doc.kb_id,
                    KnowledgeDoc.doc_code == doc.doc_code,
                    KnowledgeDoc.is_deleted.is_(False),
                )
                .order_by(KnowledgeDoc.id.desc())
            )
        ).scalars().unique().all()
    else:
        rows = [doc]

    return ok([
        {
            "id": d.id,
            "doc_no": d.doc_no,
            "doc_code": d.doc_code,
            "title": d.title,
            "version": d.version,
            "is_latest": bool(d.is_latest),
            "effective_date": d.effective_date.isoformat() if d.effective_date else None,
            "expire_date": d.expire_date.isoformat() if d.expire_date else None,
            "word_count": int(d.word_count or 0),
            "chunk_count": int(d.chunk_count or 0),
            "author": d.author or "",
            "created_at": d.created_at.isoformat() if d.created_at else None,
        }
        for d in rows
    ])


@router.post("/bases/{kb_id}/tuning", summary="检索参数在线调优")
async def tune_kb(
    kb_id: int,
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("kb:manage")),
) -> Dict[str, Any]:
    """调整知识库的切片/检索参数（chunk_size、overlap、top_k、阈值、检索模式）。"""
    from app.ai.dify import kb_tuning

    try:
        result = await kb_tuning(db, kb_id, body or {})
    except ValueError as exc:
        raise BizError(str(exc), code="KB_NOT_FOUND", http_status=404) from exc
    return ok(result)


@router.post("/bases/{kb_id}/reindex", summary="重建向量索引")
async def reindex_kb(
    kb_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("kb:manage")),
) -> Dict[str, Any]:
    """按当前切片规则重建整个知识库的向量索引（改切片参数或换 Embedding 后使用）。

    只重建最新版文档，历史版本保留但不进索引。
    """
    from app.ai.dify import reindex

    try:
        result = await reindex(db, kb_id)
    except ValueError as exc:
        raise BizError(str(exc), code="KB_NOT_FOUND", http_status=404) from exc
    return ok(result)


@router.delete("/docs/{doc_id}", summary="删除文档")
async def remove_doc(
    doc_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("kb:manage")),
) -> Dict[str, Any]:
    from app.core.exceptions import NotFound

    doc = await db.get(KnowledgeDoc, doc_id)
    if doc is None or doc.is_deleted:
        raise NotFound("文档不存在")

    # 光置 is_deleted 不够：切片和向量还在，检索仍能命中 → 删了等于没删。
    # 这里连带清掉向量与切片，保证「删了就是查不到」。
    from sqlalchemy import select as _select

    from app.ai.rag import COLLECTION
    from app.ai.vectorstore import get_vector_store
    from app.models import DocChunk

    chunks = (await db.execute(_select(DocChunk).where(DocChunk.doc_id == doc.id))).scalars().all()
    vector_ids = [c.vector_id for c in chunks if c.vector_id]
    removed_vectors = 0
    if vector_ids:
        try:
            removed_vectors = int(await get_vector_store().delete(COLLECTION, ids=vector_ids) or 0)
        except Exception as exc:  # noqa: BLE001 - 向量删失败不阻断业务删除
            logger.warning("删除文档 %s 的向量失败（忽略）：%s", doc.id, exc)
    for c in chunks:
        await db.delete(c)

    doc.is_deleted = True
    doc.chunk_count = 0
    await db.flush()
    return ok({"deleted_chunks": len(chunks), "deleted_vectors": removed_vectors})


@router.post("/query", summary="RAG 问答")
async def query(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    from app.ai.rag import answer

    question = (body.get("question") or "").strip()
    if not question:
        raise BizError("请输入问题", code="VALIDATION_FAILED", http_status=400)
    kb_ids = body.get("kb_ids") or None
    session_id = body.get("session_id") or None
    result = await answer(db=db, question=question, kb_ids=kb_ids, user=user, session_id=session_id)
    return ok(result)


def _stream_sse(
    db: AsyncSession,
    user: Employee,
    question: str,
    kb_ids: Optional[List[int]],
    session_id: Optional[Any] = None,
):
    """SSE 事件流（检索引用 → 逐句答案），GET/POST 两个入口共用。"""
    from sse_starlette.sse import EventSourceResponse

    from app.ai.rag import answer_stream

    async def gen():
        try:
            async for evt in answer_stream(
                db=db, question=question, kb_ids=kb_ids, user=user, session_id=session_id
            ):
                yield {"data": _dumps(evt)}
        except Exception as exc:  # noqa: BLE001
            yield {"data": _dumps({"type": "error", "message": str(exc)})}

    return EventSourceResponse(gen())


@router.get("/query/stream", summary="RAG 问答（SSE 流式）")
async def query_stream(
    question: str = Query(...),
    kb_ids: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
):
    ids: Optional[List[int]] = [int(x) for x in kb_ids.split(",") if x.strip()] if kb_ids else None
    return _stream_sse(db, user, question, ids)


@router.post("/query/stream", summary="RAG 问答（SSE 流式，POST）")
async def query_stream_post(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
):
    """前端 streamSSE 走 POST JSON body（question / kb_ids / session_id）。

    缺这个入口时，前端每次提问先吃一个 405 再降级到非流式 ``/query``，
    逐句出答案的效果从来没出现过（2026-10-23 补）。
    GET 版保留给外部调用方。
    """
    question = (body.get("question") or "").strip()
    if not question:
        raise BizError("请输入问题", code="VALIDATION_FAILED", http_status=400)
    raw_kb = body.get("kb_ids")
    if isinstance(raw_kb, str):  # 容忍 "1,2" 这种写法，与 GET 的逗号拆分一致
        kb_ids: Optional[List[int]] = [int(x) for x in raw_kb.split(",") if x.strip()] or None
    else:
        kb_ids = raw_kb or None
    session_id = body.get("session_id") or None
    return _stream_sse(db, user, question, kb_ids, session_id)


@router.get("/sessions", summary="会话列表")
async def list_sessions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    stmt = select(ChatSession).where(ChatSession.is_deleted.is_(False))
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(ChatSession.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": s.id,
            "title": s.title or "未命名会话",
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "message_count": int(s.message_count or 0),
        }
        for s in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/sessions/{session_id}", summary="会话消息与引用")
async def get_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    from app.models import ChatCitation, ChatMessage

    session = await db.get(ChatSession, session_id)
    if session is None:
        raise BizError("会话不存在", code="SESSION_NOT_FOUND", http_status=404)
    rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id, ChatMessage.is_deleted.is_(False))
            .order_by(ChatMessage.id)
        )
    ).scalars().unique().all()
    messages: List[Dict[str, Any]] = []
    for m in rows:
        cites = (
            await db.execute(
                select(ChatCitation).where(ChatCitation.message_id == m.id).order_by(ChatCitation.rank)
            )
        ).scalars().unique().all()
        messages.append(
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "latency_ms": int(m.latency_ms or 0),
                "citations": [
                    {
                        "index": c.rank,
                        "doc_id": c.doc_id,
                        "doc_title": c.doc_title,
                        "chunk_text": c.snippet,
                        "score": round(float(c.score or 0), 4),
                        "page": None,
                    }
                    for c in cites
                ],
            }
        )
    return ok({"id": session.id, "title": session.title, "messages": messages})


def _dumps(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False, default=str)


__all__ = ["router"]

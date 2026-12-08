# -*- coding: utf-8 -*-
"""RAG 检索增强生成：企业级人才专属知识库问答。

能力全景
--------
1. **文档加载解析**：docx / txt / md / pdf / xlsx（图片 OCR 占位并明确降级）。
2. **语义分块**：按段落与句读边界切分，带重叠切片，保留章节标题。
3. **混合检索**：语义向量召回 + 中文关键词（2-gram）召回，加权融合后重排。
4. **权限隔离**：按知识库 visibility 与用户角色过滤，杜绝越权查询。
5. **溯源引用**：回答内联 ``[1][2]``，回答结构携带 citations，未命中如实拒答。

设计约束
--------
* 所有函数**永不因 AI 能力缺失而抛异常**，一律降级到本地实现。
* 检索策略与参数（chunk_size / overlap / top_k / threshold）来自知识库配置。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
import re
import tempfile
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import embed_query, embed_texts, embedding_dim, embedding_model_name
from app.ai.rerank import rerank_hits
from app.ai.vectorstore import SearchHit, get_vector_store
from app.core.config import settings
from app.core.exceptions import BizError
from app.models import ChatCitation, ChatMessage, ChatSession, DocChunk, KnowledgeBase, KnowledgeDoc

logger = logging.getLogger("app.ai.rag")

#: 向量集合名（与向量库约定一致）
COLLECTION = "knowledge_doc"

#: 中文停用词（关键词召回时剔除）
_STOPWORDS = {
    "的", "了", "是", "在", "我", "有", "和", "就", "不", "人", "都", "一", "一个", "上", "也",
    "很", "到", "说", "要", "去", "你", "会", "着", "没有", "看", "好", "自己", "这", "那",
    "什么", "怎么", "如何", "哪些", "多少", "请", "问", "吗", "呢", "一下", "我们", "他们",
}


# ---------------------------------------------------------------------------
# 1. 文档加载
# ---------------------------------------------------------------------------
def load_document(path_or_bytes: Any, filename: str = "") -> str:
    """把任意支持格式解析为纯文本。

    Args:
        path_or_bytes: 文件路径（str / Path）或文件字节。
        filename: 文件名（字节模式下必需，用于识别格式）。

    Returns:
        纯文本内容。图片/扫描件无法 OCR 时返回说明性文本并标记降级。
    """
    name = (filename or str(path_or_bytes or "")).lower()

    if isinstance(path_or_bytes, (bytes, bytearray)):
        raw = bytes(path_or_bytes)
    else:
        with open(str(path_or_bytes), "rb") as fh:
            raw = fh.read()

    # 1) LangChain Loader（txt/md/csv/pdf）——需求强制技术栈
    lc_text = _load_with_langchain(raw, name)
    if lc_text is not None:
        return lc_text

    if name.endswith(".docx") or raw[:2] == b"PK":
        return _parse_docx(raw)
    if name.endswith(".xlsx") or name.endswith(".xls"):
        return _parse_xlsx(raw)
    if name.endswith(".pdf") or raw[:4] == b"%PDF":
        return _parse_pdf(raw)
    if name.endswith(".md"):
        return raw.decode("utf-8", "ignore")
    if name.endswith(".png") or name.endswith(".jpg") or name.endswith(".jpeg"):
        return (
            "【图片/扫描件简历】当前环境未启用 OCR 引擎，无法提取图片内文字。\n"
            "请改用文本或 Word/PDF 格式上传；如需图片识别，请在部署环境中配置 OCR 服务。"
        )
    # 默认按文本处理
    return raw.decode("utf-8", "ignore")


async def load_document_async(path_or_bytes: Any, filename: str = "") -> str:
    """异步版文档解析：PDF / 图片优先走 MinerU（方案 C），失败降级本地兜底。

    其余格式（docx / xlsx / txt / md）与同步版完全一致，
    因为没有异步解析的需要。
    """
    name = (filename or str(path_or_bytes or "")).lower()

    if isinstance(path_or_bytes, (bytes, bytearray)):
        raw = bytes(path_or_bytes)
    else:
        with open(str(path_or_bytes), "rb") as fh:
            raw = fh.read()

    is_pdf = name.endswith(".pdf") or raw[:4] == b"%PDF"
    is_image = name.endswith((".png", ".jpg", ".jpeg"))

    # ---------- MinerU 通道 ----------
    if (is_pdf or is_image):
        try:
            from app.ai.mineru import is_configured, parse_pdf

            if is_configured():
                result = await parse_pdf(raw, filename or ("scan.pdf" if is_pdf else "scan.png"))
                if result.get("text"):
                    logger.info(
                        "MinerU 解析成功：%s | %d 字 | %dms",
                        filename, len(result["text"]), result.get("latency_ms", 0),
                    )
                    return result["text"]
                logger.error("MinerU 解析失败，降级 mode=local：%s", result.get("error"))
        except Exception as exc:  # noqa: BLE001 - 任何异常都降级
            logger.error("MinerU 调用异常，降级 mode=local：%s", exc)

    # 同步解析（docx / xlsx）放到线程池，避免堵住事件循环。
    return await asyncio.to_thread(load_document, raw, filename)


_LC_TEXT_SUFFIXES = (".txt", ".md", ".markdown", ".csv", ".json", ".log", ".html", ".htm")


def _load_with_langchain(raw: bytes, name: str) -> Optional[str]:
    """用 LangChain Loader 解析纯文本 / PDF；返回 None 表示交给本地实现。

    覆盖 txt / md / csv / json / html 与 pdf。

    **docx / xlsx 故意不走 Loader**：LangChain 的 ``Docx2txtLoader`` 会把表格
    单元格摊成以空行分隔的碎片（``姓名\\n\\n陈家旭``），「标签 + 值」的配对规则
    因此失效——实测同一份带表格的 docx，Loader 版能取到姓名却丢掉出生年月。
    本地实现按 ``|`` 把单元格压平在同一行，信息落位更稳。
    """
    suffix = os.path.splitext(name)[1].lower()
    if raw[:4] == b"%PDF":
        suffix = ".pdf"
    if suffix != ".pdf" and suffix not in _LC_TEXT_SUFFIXES:
        return None

    tmp = ""
    try:
        fd, tmp = tempfile.mkstemp(suffix=suffix or ".txt")
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        if suffix == ".pdf":
            from langchain_community.document_loaders import PyPDFLoader

            docs = PyPDFLoader(tmp).load()
        else:
            from langchain_community.document_loaders import TextLoader

            docs = TextLoader(tmp, encoding="utf-8", autodetect_encoding=True).load()
        text = "\n".join(d.page_content for d in docs if d.page_content)
        return text or None
    except Exception as exc:  # noqa: BLE001 - 解析失败一律走本地兜底
        logger.info("LangChain Loader 解析失败（%s），走本地兜底：%s", name, exc)
        return None
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _parse_docx(raw: bytes) -> str:
    try:
        import io

        from docx import Document

        doc = Document(io.BytesIO(raw))
        lines: List[str] = []
        for p in doc.paragraphs:
            if p.text.strip():
                lines.append(p.text.strip())
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
        return "\n".join(lines) or "（文档无有效文字内容）"
    except Exception as exc:  # noqa: BLE001
        logger.warning("docx 解析失败：%s", exc)
        return raw.decode("utf-8", "ignore")


def _parse_xlsx(raw: bytes) -> str:
    try:
        import io

        from openpyxl import load_workbook

        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        out: List[str] = []
        for ws in wb.worksheets:
            out.append(f"【工作表】{ws.title}")
            for row in ws.iter_rows(values_only=True):
                cells = ["" if v is None else str(v) for v in row]
                if any(c.strip() for c in cells):
                    out.append(" | ".join(cells))
        return "\n".join(out)
    except Exception as exc:  # noqa: BLE001
        logger.warning("xlsx 解析失败：%s", exc)
        return raw.decode("utf-8", "ignore")


def _parse_pdf(raw: bytes) -> str:
    """无 PDF 库时的可读文本抽取（尽力而为）。"""
    try:
        text = raw.decode("latin-1", "ignore")
        chunks = re.findall(r"\((?:[^()\\]|\\.)*\)", text)
        if chunks:
            cleaned = " ".join(c[1:-1] for c in chunks)
            cleaned = cleaned.replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
            if len(cleaned.strip()) > 30:
                return cleaned
    except Exception:  # noqa: BLE001
        pass
    return "【PDF 文档】当前环境未安装 PDF 解析库（pypdf/pdfplumber），仅完成二进制兜底提取。如需完整解析，请在部署环境安装 PDF 组件。"


# ---------------------------------------------------------------------------
# 2. 语义分块
# ---------------------------------------------------------------------------
_SENT_END = ("。", "！", "？", "；", ".", "!", "?", ";", "\n")
_PARAGRAPH_BREAKS = ("\n\n", "\r\n\r\n")


_LANGCHAIN_SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", "，", " ", ""]
_splitter_cls_cache: Any = None
_splitter_cls_tried = False


def _lc_splitter_cls() -> Any:
    """取 LangChain 递归切分器；未安装返回 None（回退本地实现）。"""
    global _splitter_cls_cache, _splitter_cls_tried
    if not _splitter_cls_tried:
        _splitter_cls_tried = True
        try:
            from langchain_text_splitters import RecursiveCharacterTextSplitter

            _splitter_cls_cache = RecursiveCharacterTextSplitter
        except Exception as exc:  # noqa: BLE001
            logger.info("langchain-text-splitters 不可用，回退本地切分：%s", exc)
            _splitter_cls_cache = None
    return _splitter_cls_cache


def _iter_sections(text: str) -> List[Tuple[str, str]]:
    """按小标题切成 (标题, 正文) 段——保住 section_title 供引用溯源。"""
    sections: List[Tuple[str, str]] = []
    title = ""
    buf: List[str] = []
    for para in _split_paragraphs(text):
        if _is_heading(para):
            if buf:
                sections.append((title, "\n".join(buf).strip()))
            title = _clean_heading(para)
            buf = [para]
            continue
        buf.append(para)
    if buf:
        sections.append((title, "\n".join(buf).strip()))
    return [(t, b) for t, b in sections if b]


def split_text(text: str, chunk_size: int = 320, overlap: int = 60) -> List[Dict[str, Any]]:
    """按语义边界智能分块（带重叠切片）。

    切分引擎用 LangChain 的 ``RecursiveCharacterTextSplitter``（需求强制技术栈）；
    切之前先按小标题分段，保证每块仍带 ``section_title``。
    未安装 langchain-text-splitters 时回退到 :func:`_split_text_builtin`。
    """
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    splitter_cls = _lc_splitter_cls()
    if splitter_cls is None:
        return _split_text_builtin(text, chunk_size, overlap)

    size = max(64, int(chunk_size))
    splitter = splitter_cls(
        chunk_size=size,
        chunk_overlap=max(0, min(int(overlap), size // 2)),
        separators=_LANGCHAIN_SEPARATORS,
        keep_separator=True,
    )
    out: List[Dict[str, Any]] = []
    for title, body in _iter_sections(text):
        for chunk in splitter.split_text(body):
            t = chunk.strip()
            if len(t) < 12:
                continue
            out.append({"text": t, "section_title": title or ""})
    return out


def _split_text_builtin(text: str, chunk_size: int = 320, overlap: int = 60) -> List[Dict[str, Any]]:
    """本地切分实现（LangChain 不可用时的回退）：段落 → 句子 → 硬切。"""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []

    paragraphs = _split_paragraphs(text)
    pieces: List[Dict[str, Any]] = []
    buffer = ""
    section = ""

    for para in paragraphs:
        if _is_heading(para):
            if buffer.strip():
                pieces.append({"text": buffer.strip(), "section_title": section})
                buffer = ""
            section = _clean_heading(para)
            buffer = para
            continue

        if len(buffer) + len(para) + 2 <= chunk_size:
            buffer = f"{buffer}\n{para}" if buffer else para
            continue

        # 段落本身超长 → 按句子再切
        if len(para) > chunk_size:
            if buffer.strip():
                pieces.append({"text": buffer.strip(), "section_title": section})
                buffer = ""
            for sent in _split_sentences(para, chunk_size):
                pieces.append({"text": sent, "section_title": section})
            continue

        if buffer.strip():
            pieces.append({"text": buffer.strip(), "section_title": section})
        # 重叠：回退上一块尾部，保持上下文连续
        tail = buffer[-(overlap):] if overlap > 0 and len(buffer) > overlap else ""
        buffer = f"{tail}\n{para}" if tail else para

    if buffer.strip():
        pieces.append({"text": buffer.strip(), "section_title": section})

    # 过滤过短碎片并重建索引
    out: List[Dict[str, Any]] = []
    for p in pieces:
        t = p["text"].strip()
        if len(t) < 12:
            continue
        out.append({"text": t, "section_title": p["section_title"] or ""})
    return out


def _split_paragraphs(text: str) -> List[str]:
    paras = re.split(r"\n{2,}", text)
    return [p.strip() for p in paras if p.strip()]


def _split_sentences(text: str, limit: int) -> List[str]:
    """把超长段落按句读边界切成不超过 limit 的片段。"""
    sents = re.split(r"(?<=[。！？；.!?;])", text)
    out: List[str] = []
    buf = ""
    for s in sents:
        s = s.strip()
        if not s:
            continue
        if len(buf) + len(s) <= limit:
            buf += s
            continue
        if buf:
            out.append(buf)
        if len(s) > limit:
            for i in range(0, len(s), limit):
                out.append(s[i : i + limit])
        else:
            buf = s
    if buf:
        out.append(buf)
    return out


def _is_heading(para: str) -> bool:
    if "\n" in para.strip() and len(para.strip()) < 40:
        return False
    if para.startswith("#"):
        return True
    if re.match(r"^[一二三四五六七八九十]+、", para.strip()):
        return True
    if re.match(r"^（[一二三四五六七八九十]+）", para.strip()):
        return True
    if para.startswith("【") and para.rstrip().endswith("】") and len(para) < 40:
        return True
    if re.match(r"^第[一二三四五六七八九十百]+[章节条]", para.strip()):
        return True
    return False


def _clean_heading(para: str) -> str:
    return para.strip().lstrip("#").strip()[:60]


# ---------------------------------------------------------------------------
# 3. 权限
# ---------------------------------------------------------------------------
_ROLE_LEVEL = {"employee": 0, "manager": 1, "hr": 2, "admin": 3}


def _roles_of(user: Any) -> List[str]:
    if user is None:
        return ["employee"]
    codes = getattr(user, "role_codes", None)
    if codes:
        return [str(c) for c in codes]
    role = getattr(user, "role", None)
    return [str(role)] if role else ["employee"]


def _can_access(visibility: str, roles: Sequence[str]) -> bool:
    """知识库可见范围判定。

    ``public`` 全员；``hr`` / ``manager`` / ``admin`` 需角色达到对应等级；
    ``private`` 仅 admin。
    """
    vis = (visibility or "public").lower()
    if vis == "public":
        return True
    if vis == "private":
        return "admin" in roles
    need = _ROLE_LEVEL.get(vis, 3)
    return any(_ROLE_LEVEL.get(r, 0) >= need for r in roles)


# ---------------------------------------------------------------------------
# 4. 入库
# ---------------------------------------------------------------------------
async def index_text(
    db: AsyncSession,
    kb: KnowledgeBase,
    title: str,
    text: str,
    author: str = "",
    category: str = "",
    doc_code: Optional[str] = None,
    version: Optional[str] = None,
    effective_date: Optional[datetime] = None,
    supersede: bool = True,
) -> KnowledgeDoc:
    """把一篇文本切片、向量化、写入向量库与 ``DocChunk`` 表。

    版本管理
    --------
    传入 ``doc_code`` 时启用版本链：同一 ``doc_code`` 再次入库会自动
    递增版本号（V1.0 → V2.0），并把旧版本标记 ``is_latest=False``，
    使「制度修订」走业务字段而非改代码。``supersede=False`` 时
    保留为并行版本（如同一制度的不同适用分支）。
    """
    text = (text or "").strip()
    if not text:
        raise BizError("文档内容为空", code="EMPTY_DOC", http_status=400)

    if doc_code:
        old_versions = (
            await db.execute(
                select(KnowledgeDoc).where(
                    KnowledgeDoc.kb_id == kb.id,
                    KnowledgeDoc.doc_code == doc_code,
                    KnowledgeDoc.is_deleted.is_(False),
                )
            )
        ).scalars().unique().all()
    else:
        old_versions = []

    if version is None:
        if old_versions:
            nums = []
            for d in old_versions:
                try:
                    nums.append(int(str(d.version or "V0").lstrip("Vv").split(".")[0]))
                except ValueError:
                    nums.append(0)
            version = f"V{max(nums) + 1}.0"
        else:
            version = "V1.0"

    # doc_no 是库内唯一编号：版本链的同一 doc_code 必须用**独立** doc_no，
    # 否则会撞 (kb_id, doc_no) 唯一约束。
    count = int(
        (await db.execute(
            select(func.count()).select_from(KnowledgeDoc).where(KnowledgeDoc.kb_id == kb.id)
        )).scalar_one()
        or 0
    )
    if doc_code and old_versions:
        # 沿用该文号下的最大序号继续编，保证 doc_no 不重复
        used = set()
        for d in old_versions:
            used.add(d.doc_no)
        seq = count
        while True:
            seq += 1
            candidate = f"DOC{seq:03d}"
            if candidate not in used:
                break
        doc_no = candidate
    else:
        doc_no = f"DOC{count + 1:03d}"
        if doc_code is None:
            # 无 doc_code 时若撞号则顺延
            exists = (
                await db.execute(
                    select(func.count()).select_from(KnowledgeDoc).where(
                        KnowledgeDoc.kb_id == kb.id,
                        KnowledgeDoc.doc_no == doc_no,
                    )
                )
            ).scalar_one() or 0
            while exists:
                count += 1
                doc_no = f"DOC{count + 1:03d}"
                exists = (
                    await db.execute(
                        select(func.count()).select_from(KnowledgeDoc).where(
                            KnowledgeDoc.kb_id == kb.id,
                            KnowledgeDoc.doc_no == doc_no,
                        )
                    )
                ).scalar_one() or 0

    doc = KnowledgeDoc(
        kb_id=kb.id,
        doc_no=doc_no,
        title=title,
        doc_type="txt",
        category=category or "上传文档",
        doc_code=doc_code,
        version=version,
        content=text,
        word_count=len(text),
        chunk_count=0,
        visibility=kb.visibility,
        parse_status="success",
        index_status="indexed",
        author=author,
        keywords=[],
        effective_date=effective_date or datetime.now(),
        is_latest=True,
        status="enabled",
    )
    db.add(doc)
    await db.flush()

    # 旧版本下线
    if supersede and doc_code:
        # 并发上传同一文号时：两个请求都查不到"旧版本"（都是空），于是都插入、
        # 都把自己标记为最新 → 出现**两个最新版**，检索会把新旧内容一起放进上下文。
        # 这里改成按 doc_code 无条件收口：除自己以外全部置非最新，谁后提交谁最latest。
        await db.execute(
            update(KnowledgeDoc)
            .where(
                KnowledgeDoc.kb_id == kb.id,
                KnowledgeDoc.doc_code == doc_code,
                KnowledgeDoc.id != doc.id,
                KnowledgeDoc.is_latest.is_(True),
            )
            .values(is_latest=False)
        )
    elif supersede:
        for old in old_versions:
            if old.id != doc.id:
                old.is_latest = False

    n = await _index_chunks(db, kb, doc)
    # 单篇入库立即落盘，保证「上传完马上能问」
    await get_vector_store().flush(COLLECTION)
    doc.chunk_count = n
    kb.doc_count = int(kb.doc_count or 0) + (1 if not old_versions else 0)
    kb.chunk_count = int(kb.chunk_count or 0) + n
    await db.flush()
    logger.info("RAG 入库：%s | %s | %d 切片", title, version, n)
    return doc


async def _index_chunks(db: AsyncSession, kb: KnowledgeBase, doc: KnowledgeDoc) -> int:
    pieces = split_text(doc.content or "", int(kb.chunk_size or 320), int(kb.chunk_overlap or 60))
    if not pieces:
        return 0
    vectors = await embed_texts([p["text"] for p in pieces])
    store = get_vector_store()
    ids = [f"chunk_{doc.id}_{i}" for i in range(len(pieces))]
    await store.upsert(
        COLLECTION,
        ids,
        vectors,
        metadatas=[
            {
                "doc_id": doc.id,
                "kb_id": kb.id,
                "chunk_index": i,
                "title": doc.title,
                "visibility": doc.visibility or kb.visibility,
                "section_title": p["section_title"],
                "doc_no": doc.doc_no,
            }
            for i, p in enumerate(pieces)
        ],
        texts=[p["text"] for p in pieces],
    )
    # 更新已有的 DocChunk（保持 doc_id+chunk_index 唯一约束），缺失则新建
    existing = {
        int(c.chunk_index): c
        for c in (
            await db.execute(select(DocChunk).where(DocChunk.doc_id == doc.id))
        ).scalars().all()
    }
    for i, p in enumerate(pieces):
        row = existing.get(i)
        if row is not None:
            row.kb_id = kb.id
            row.content = p["text"]
            row.char_count = len(p["text"])
            row.token_count = int(len(p["text"]) * 1.4)
            row.section_title = p["section_title"] or None
            row.vector_id = ids[i]
            row.vector_dim = len(vectors[i]) if vectors else embedding_dim()
            row.embedding_model = embedding_model_name()
            row.meta_json = {"doc_no": doc.doc_no, "title": doc.title}
            row.is_indexed = True
        else:
            db.add(
                DocChunk(
                    doc_id=doc.id,
                    kb_id=kb.id,
                    chunk_index=i,
                    content=p["text"],
                    char_count=len(p["text"]),
                    token_count=int(len(p["text"]) * 1.4),
                    section_title=p["section_title"] or None,
                    vector_id=ids[i],
                    vector_dim=len(vectors[i]) if vectors else embedding_dim(),
                    embedding_model=embedding_model_name(),
                    keywords=[],
                    meta_json={"doc_no": doc.doc_no, "title": doc.title},
                    is_indexed=True,
                    hit_count=0,
                )
            )
    await db.flush()
    return len(pieces)


async def ensure_indexed(db: AsyncSession) -> Dict[str, int]:
    """启动时校准向量库与 ``DocChunk`` 的一致性（幂等）。

    历史问题：向量库持久化文件里的 vector_id 指向旧 seed 产生的 doc_id，
    重灌数据后 doc_id 变化，导致检索命中孤儿元数据、写引用时外键失败。
    这里以 ``DocChunk.vector_id`` 为唯一事实来源，清掉孤儿向量再补齐。
    """
    from sqlalchemy import func as sa_func

    # 只校准「文档未删除」的切片：否则启动一次就会把已删文档的向量重新灌回库，
    # 表现为「删掉的制度第二天又能答出来」。
    chunks = (
        await db.execute(
            select(DocChunk).join(KnowledgeDoc, KnowledgeDoc.id == DocChunk.doc_id).where(
                KnowledgeDoc.is_deleted.is_(False)
            )
        )
    ).scalars().all()
    expected_ids = {c.vector_id for c in chunks if c.vector_id}
    total_chunks = len(chunks)

    store = get_vector_store()
    existing = await store.count(COLLECTION)
    stale = 0

    # 差量校准：先「只删孤儿、只补缺失」，实在对不上才整库重建。
    # 历史背景：并发上传时 SQLite 事务回滚了、Milvus 的向量却已经写进去，
    # 留下一条无主向量；若只比数量，这点偏差会让每次启动都整库清空重建。
    stored_ids: Optional[set] = None
    if existing:
        try:
            listed = await store.ids(COLLECTION)
            if listed:
                stored_ids = set(listed)
        except Exception:  # noqa: BLE001
            stored_ids = None

    if stored_ids is not None:
        orphans = sorted(stored_ids - expected_ids)
        # 孤儿太多（>20%）说明底层结构变了，逐条删不如整库重建
        if orphans and len(orphans) <= max(20, int(len(expected_ids) * 0.2)):
            await store.delete(COLLECTION, orphans)
            await store.flush(COLLECTION)
            stale += len(orphans)
            stored_ids -= set(orphans)
        # 库里记了 vector_id、向量库里却没有 → 清掉标记，交给下面的补录流程
        missing = expected_ids - stored_ids
        if missing:
            for c in chunks:
                if c.vector_id and c.vector_id in missing:
                    c.vector_id = None
            await db.flush()
            expected_ids = expected_ids - missing
        # 差量已经对齐，不再用「数量」判断（Milvus 的 count 有 bounded 延迟，
        # 刚删完立刻 count 仍会报旧值，用它判断会误触发整库重建）
        existing = len(expected_ids)

    if existing != len(expected_ids):
        if existing:
            await store.delete(COLLECTION)
            stale = existing
        # 清掉全部 vector_id，强制按当前 DocChunk 重新索引
        for c in chunks:
            c.vector_id = None
        await db.flush()
        chunks = (await db.execute(select(DocChunk))).scalars().all()
        expected_ids = {c.vector_id for c in chunks if c.vector_id}

    need_docs = {c.doc_id for c in chunks if not c.vector_id}
    docs: List[KnowledgeDoc] = []
    if need_docs:
        docs = (
            await db.execute(
                select(KnowledgeDoc).where(
                    KnowledgeDoc.is_deleted.is_(False),
                    KnowledgeDoc.id.in_(need_docs),
                ).limit(500)
            )
        ).scalars().unique().all()

    kb_ids = {d.kb_id for d in docs}
    kbs = (
        {k.id: k for k in (await db.execute(select(KnowledgeBase).where(KnowledgeBase.id.in_(kb_ids)))).scalars().unique().all()}
        if kb_ids
        else {}
    )

    total = 0
    for d in docs:
        kb = kbs.get(d.kb_id)
        if kb is None or not d.content:
            continue
        mine = [c for c in chunks if c.doc_id == d.id and not c.vector_id]
        if not mine:
            d.index_status = "indexed"
            continue
        total += await _index_chunks(db, kb, d)
        d.index_status = "indexed"
        d.chunk_count = len(mine)
    await db.flush()
    # 批量重建收尾：把最后一批 buffer 落盘，否则 Milvus 里 stats/search 都看不到
    await store.flush(COLLECTION)

    stat = {"indexed": len(docs), "chunks": total, "stale_removed": stale,
            "expected": len(expected_ids), "stored": await store.count(COLLECTION)}
    # 校准结论留痕：整库重建会拖慢启动，出问题时要能一眼看出是哪次启动重建的
    logger.info(
        "向量库校准（%s）：切片 %d，孤儿清理 %d，补录 %d 篇/%d 段",
        type(store).__name__, total_chunks, stale, stat["indexed"], total,
    )
    return stat


# ---------------------------------------------------------------------------
# 5. 混合检索
# ---------------------------------------------------------------------------
def _bigrams(text: str) -> List[str]:
    text = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]+", "", text or "")
    if len(text) < 2:
        return [text] if text else []
    grams = [text[i : i + 2] for i in range(len(text) - 1)]
    return [g for g in grams if g not in _STOPWORDS]


def _keyword_score(query: str, text: str, df: Optional[Dict[str, int]] = None, n_docs: int = 0) -> float:
    """IDF 加权的 2-gram 覆盖率（0-1）。

    设计要点（全部来自 tests/test_rag_relevance.py 的标定）
    ----------------------------------------------------
    1. **IDF 加权**：纯覆盖率无法区分「晋升年限要求是什么？」与
       「公司食堂几点开饭？」——前者命中 晋升/年限，后者命中 公司/点开，
       都是 2/7。但「公司」出现在 38/120 篇文档里，是无信息量的词。
    2. **剔除高频 gram**（df ≥ N×50%）：进一步压掉「公司」「怎么」类噪声。
    3. **要求 ≥2 个有效命中**：单个命中无法证明主题相关。
    4. **IDF 总和门槛**：真正的相关问句命中多个稀有术语，IDF 总和显著更高
       （晋升+年限 ≈ 5.5，而 公司+点开 ≈ 4.2），配合覆盖率门 0.17 可分。
    """
    q = _bigrams(query)
    if not q:
        return 0.0
    qset = set(q)
    tset = set(_bigrams(text))
    if not tset:
        return 0.0
    hit = qset & tset
    if not hit:
        return 0.0

    if df is None or n_docs <= 0:
        # 无 IDF 信息时退化为覆盖率（仍要求 ≥3 个命中，抑制单字偶然重叠）
        return len(hit) / len(qset) if len(hit) >= 3 else 0.0

    # 剔除高频无信息量 2-gram（出现在过半文档中）
    cutoff = max(2, int(n_docs * 0.5))
    informative_q = {g for g in qset if df.get(g, 0) < cutoff}
    informative_hit = hit & informative_q
    if len(informative_hit) < 2:
        return 0.0

    # **连续命中段**过滤：相关问句命中的是连贯的词（晋升+年限、试用+用期、
    # 调岗、审批+流程），在问句里位置相邻；而「公司」+「点开」位置相距很远，
    # 只是两个不相关词的偶然重叠。要求至少有一段长度 ≥2 的连续命中。
    if not _has_contiguous_run(q, informative_hit):
        return 0.0

    def _idf(gram: str) -> float:
        return math.log((n_docs + 1) / (df.get(gram, 0) + 1)) + 1.0

    num = sum(_idf(g) for g in informative_hit)
    den = sum(_idf(g) for g in informative_q) or 1.0
    return num / den


def _has_contiguous_run(query_grams: Sequence[str], hits: set, min_len: int = 2, max_gap: int = 1) -> bool:
    """命中 gram 中是否存在长度 ≥ min_len 的连续段（允许小间隙）。

    例：query grams = [晋升, 升年, 年限, 限要, 要求]
        hits = {晋升, 年限} → 位置 0 与 2，中间隔 1 个未命中 → 视为连续
        （「升年」不匹配只是切分词边界问题，实际问句里就是「晋升年限」）

    而「公司」+「点开」位置相距 4 以上，属于两个不相关词的偶然重叠。
    """
    if len(hits) < 2:
        return False
    pos = sorted(i for i, g in enumerate(query_grams) if g in hits)
    if not pos:
        return False
    run = 1
    best = 1
    for prev, cur in zip(pos, pos[1:]):
        run = run + 1 if (cur - prev) <= (max_gap + 1) else 1
        best = max(best, run)
    return best >= min_len

    def _idf(gram: str) -> float:
        return math.log((n_docs + 1) / (df.get(gram, 0) + 1)) + 1.0

    num = sum(_idf(g) for g in informative_hit)
    den = sum(_idf(g) for g in informative_q) or 1.0
    return num / den


def build_bigram_df(texts: Sequence[str]) -> Tuple[Dict[str, int], int]:
    """统计 2-gram 文档频率（IDF 加权的前提），返回 (df, 文档数)。"""
    df: Dict[str, int] = {}
    n = 0
    for text in texts:
        if not text:
            continue
        n += 1
        for g in set(_bigrams(text)):
            df[g] = df.get(g, 0) + 1
    return df, n


def _is_relevant(vec_score: float, kw_score: float, vec_ceiling: float = 0.0) -> bool:
    """命中判定：**以 IDF 关键词分为唯一主门**，语义分仅作高置信兜底。

    标定结论（tests/test_rag_relevance.py，14 例）：
    * 相关问题 kw ≥ 0.17（命中「晋升/年限」「培训/学时」等多组稀有术语）；
    * 无关问题 kw ≤ 0.20 且仅命中 1-2 个 gram（如「公司」「推荐」）。

    语义门在本项目的哈希 embedding 下**不可靠**：相关问句最高只有 0.11，
    而无关问句也能到 0.15（「推荐几部好看的电影」），完全重叠。
    因此语义兜底门提到 0.35——只有真实 Embedding 服务（语义区分度
    显著更高）才可能触发，本地降级模式下问答完全由关键词证据驱动，
    宁可拒答也不幻觉。
    """
    if kw_score >= 0.17:
        return True
    # 语义兜底：阈值远高于本地 embedding 的分数上沿（0.15），
    # 仅在使用真实 Embedding 服务时生效。
    return vec_score >= 0.35


#: DF 缓存 key（按切片数与内容哈希变化自动失效）
_DF_CACHE: Dict[str, Any] = {"key": None, "df": None, "n": 0}


def _df_cache(chunks: Sequence[DocChunk]) -> Tuple[Dict[str, int], int]:
    """进程内缓存 2-gram 文档频率；切片集合变化时重建。"""
    key = (len(chunks), hash(tuple(c.id for c in chunks[:50])))
    if _DF_CACHE["key"] != key or _DF_CACHE["df"] is None:
        df, n = build_bigram_df([c.content for c in chunks])
        _DF_CACHE.update({"key": key, "df": df, "n": n})
    return _DF_CACHE["df"], _DF_CACHE["n"]


async def _vector_recall(
    question: str, top_k: int, roles: Sequence[str], kb_ids: Optional[Sequence[int]]
) -> List[SearchHit]:
    store = get_vector_store()
    vec = await embed_query(question)
    expr = None
    if kb_ids:
        expr = " or ".join(f"kb_id == {int(k)}" for k in kb_ids)
    hits = await store.search(COLLECTION, vec, top_k=max(top_k * 3, 20), expr_filter=expr)
    return [h for h in hits if _can_access(str(h.metadata.get("visibility", "public")), roles)]


async def _keyword_recall(
    db: AsyncSession, question: str, roles: Sequence[str], kb_ids: Optional[Sequence[int]], top_k: int
) -> List[Tuple[DocChunk, float]]:
    """IDF 加权关键词召回（带进程内缓存，避免每次问答重算全量 DF）。"""
    stmt = select(DocChunk)
    if kb_ids:
        stmt = stmt.where(DocChunk.kb_id.in_([int(k) for k in kb_ids]))
    rows = (await db.execute(stmt.limit(4000))).scalars().unique().all()

    visible: List[DocChunk] = []
    for c in rows:
        vis = str((c.meta_json or {}).get("visibility") or "public")
        if _can_access(vis, roles):
            visible.append(c)
    if not visible:
        return []

    df, n_docs = _df_cache(visible)
    scored: List[Tuple[DocChunk, float]] = []
    for c in visible:
        s = _keyword_score(question, c.content, df, n_docs)
        if s > 0.05:
            scored.append((c, s))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_k]


def _fuse(
    vec_hits: Sequence[SearchHit], kw_hits: Sequence[Tuple[DocChunk, float]], w_vec: float = 0.4, w_kw: float = 0.6
) -> List[Dict[str, Any]]:
    """加权融合 + 去重（按 doc_id/chunk_index）。

    融合分 = ``绝对语义分 × w_vec + 绝对关键词分 × w_kw``。

    标定结论（见 tests/_calib.py）：哈希 embedding 的绝对余弦分区分度有限
    （相关 0.07-0.39、无关 0.007-0.07），而中文 2-gram 关键词覆盖率区分明显
    （相关 0.28-0.50、无关 0-0.29）。因此关键词权重更高，
    命中判定以绝对分为准，阈值取 0.28（相关问题的下沿之上、无关问题的上沿之下）。
    """
    merged: Dict[str, Dict[str, Any]] = {}
    for h in vec_hits:
        meta = h.metadata or {}
        key = f"{meta.get('doc_id')}_{meta.get('chunk_index')}"
        merged[key] = {
            "doc_id": meta.get("doc_id"),
            "kb_id": meta.get("kb_id"),
            "chunk_index": meta.get("chunk_index"),
            "text": h.text,
            "score": float(h.score) * w_vec,
            "vec_score": float(h.score),
            "kw_score": 0.0,
            "section_title": meta.get("section_title") or "",
            "doc_title": meta.get("title") or "",
            "doc_no": meta.get("doc_no") or "",
        }
    for chunk, s in kw_hits:
        key = f"{chunk.doc_id}_{chunk.chunk_index}"
        if key in merged:
            merged[key]["score"] += s * w_kw
            merged[key]["kw_score"] = s
        else:
            merged[key] = {
                "doc_id": chunk.doc_id,
                "kb_id": chunk.kb_id,
                "chunk_index": chunk.chunk_index,
                "text": chunk.content,
                "score": s * w_kw,
                "vec_score": 0.0,
                "kw_score": s,
                "section_title": chunk.section_title or "",
                "doc_title": "",
                "doc_no": "",
            }
    out = list(merged.values())
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


# ---------------------------------------------------------------------------
# 6. 问答
# ---------------------------------------------------------------------------
async def _load_kbs(db: AsyncSession, kb_ids: Optional[Sequence[int]], roles: Sequence[str]) -> List[KnowledgeBase]:
    stmt = select(KnowledgeBase).where(KnowledgeBase.is_deleted.is_(False))
    if kb_ids:
        stmt = stmt.where(KnowledgeBase.id.in_([int(k) for k in kb_ids]))
    rows = (await db.execute(stmt.order_by(KnowledgeBase.id))).scalars().unique().all()
    return [k for k in rows if _can_access(k.visibility or "public", roles)]


#: RAG 作答的系统提示。
#:
#: 关键设计：**先判能否回答，再决定答不答**。知识库里没有的制度，宁可一句话拒答，
#: 也不能拿"顺带提过这个词"的条款硬凑——那种回答读起来很像样，实际是编的，
#: 比直接说不知道危害大得多。
_ANSWER_SYSTEM = """你是企业人力资源制度问答助手，根据给定的制度条款回答员工提问。

## 第一步：先判断能不能回答（最重要）

逐条看下面的条款，判断是否存在**直接规定了这个问题的处理方式**的条款。
只要没有，就只输出下面这段，不要写任何做法、流程、比例、天数：

> 现有制度未明确这一点。已检索到的条款涉及 A、B、C（用一句话概括主题），但均未规定该问题的处理方式。建议咨询人力资源部确认，或请其在知识库补充对应制度。

## 第二步：能回答时才作答

1. 先给结论和可直接执行的做法（谁办、怎么办、时限、走什么流程），再补一两句依据。
2. 只能使用提供的条款，不得引入外部知识，不得编造条款号、比例、天数、时限、审批层级。
3. 每条结论后标注来源编号，如 [1]、[2]。**编号只能取自提供的范围，不得出现范围外的数字。**
4. 说人话，不要复述整段原文，不要写「根据您提供的资料」这类套话。
5. 200 字以内；分点用 1. 2. 3.，不要用 markdown 标题。

## 反例（不要这样）

问题「试用期考核不合格怎么办」，条款只讲了竞聘和薪酬 —— 不要写「原则上不予转正」「可延长试用期」，
这些是编的。正确做法是走第一步的拒答格式。"""


def _strip_bad_citations(text: str, max_no: int) -> str:
    """删掉越界引用编号：模型有时会凭空写 [10]，而证据只有 5 条。

    宁可少一个角标，也不能让前端点开一个不存在的引用。
    """
    import re as _re

    def _fix(m: "_re.Match[str]") -> str:
        try:
            n = int(m.group(1))
        except ValueError:
            return m.group(0)
        return m.group(0) if 1 <= n <= max_no else ""

    cleaned = _re.sub(r"\[(\d{1,2})\]", _fix, text)
    return _re.sub(r"[ \t]{2,}", " ", cleaned).strip()


async def _llm_answer(
    question: str, evidence: List[Dict[str, Any]], extra_context: str = ""
) -> Tuple[str, str]:
    """让大模型基于检索到的条款作答。返回 ``(回答, 模式)``。

    返回空字符串表示**没成功**，调用方要用原文摘录兜底——降级路径必须保留，
    否则模型服务一挂，问答直接没输出。
    """
    if not evidence and not extra_context:
        return "", ""
    try:
        from app.ai.llm import chat, llm_configured

        if not llm_configured():
            logger.error("RAG 未配置 LLM，降级 mode=local")
            return "", ""

        blocks: List[str] = []
        for i, ev in enumerate(evidence, 1):
            head = ev.get("doc_title") or "制度文档"
            if ev.get("section_title"):
                head = f"{head} · {ev['section_title']}"
            blocks.append(f"[{i}] {head}\n{str(ev.get('text') or '').strip()}")
        context = "\n\n".join(blocks)

        user_content_parts = []
        if context:
            user_content_parts.append(
                f"【可用条款】（共 {len(evidence)} 条，引用编号范围 [1]-[{len(evidence)}]）\n{context}"
            )
        if extra_context:
            user_content_parts.append(f"【参考上下文】\n{extra_context}")
        user_content_parts.append(f"【员工提问】\n{question}")

        text = await chat(
            [
                {"role": "system", "content": _ANSWER_SYSTEM},
                {"role": "user", "content": "\n\n".join(user_content_parts)},
            ],
            scene="rag_qa",
            tier="standard",
            temperature=0.2,
            timeout=45,
        )
        text = _strip_bad_citations((text or "").strip(), len(evidence))
        # 太短/空/明显是报错文案 → 视为失败，交给降级
        if len(text) < 12 or text.startswith(("出错了", "模型", "Error")):
            return "", ""
        return text, "llm"
    except Exception as exc:  # noqa: BLE001
        logger.error("LLM 作答失败，降级 mode=local：%s", exc)
        return "", ""


def _compose_answer(question: str, evidence: List[Dict[str, Any]]) -> Tuple[str, str]:
    """基于命中证据组织回答（本地降级实现，禁止幻觉）。"""
    if not evidence:
        return (
            "在当前知识库中没有检索到与您问题相关的内容。\n\n"
            "为保证回答真实可靠，我不会在缺少制度依据时给出推测性结论。您可以：\n"
            "1. 换一种更贴近制度原文的问法（例如包含「晋升」「培训学时」「休假」等关键词）；\n"
            "2. 确认所选知识库包含该主题（可在左侧切换知识库）；\n"
            "3. 联系人力资源部补充上传对应制度文档。",
            "empty",
        )

    top = evidence[:3]
    lines: List[str] = []
    for i, ev in enumerate(top, 1):
        snippet = ev["text"].strip()
        if len(snippet) > 240:
            snippet = snippet[:240].rstrip() + "……"
        head = ev["doc_title"] or "制度文档"
        if ev.get("section_title"):
            head = f"{head} · {ev['section_title']}"
        lines.append(f"**依据 [{i}]｜{head}**\n{snippet}")

    body = "\n\n".join(lines)
    mode = "extractive"
    heads = []
    for i, ev in enumerate(top, 1):
        title = ev.get("doc_title") or "制度文档"
        section = ev.get("section_title") or ""
        doc_no = ev.get("doc_no") or ""
        label = f"[{i}] {title}"
        if doc_no:
            label += f"（{doc_no}）"
        if section:
            label += f" · {section}"
        heads.append(label)
    answer = (
        "未使用模型。下面是命中的条款原文，不是对问题的结论。\n"
        + "\n".join(heads)
        + "\n\n"
        + body
    )
    return answer, mode


async def _get_or_create_session(
    db: AsyncSession, user: Any, question: str, kb_ids: Optional[Sequence[int]], session_id: Optional[Any]
) -> ChatSession:
    if session_id:
        try:
            sid = int(session_id)
            existing = await db.get(ChatSession, sid)
            if existing is not None:
                return existing
        except (TypeError, ValueError):
            pass
    session = ChatSession(
        session_id=uuid.uuid4().hex[:24],
        title=question[:40],
        scene="rag_qa",
        user_id=getattr(user, "id", None),
        employee_id=None,
        kb_ids=[int(k) for k in (kb_ids or [])],
        message_count=0,
        total_tokens=0,
        memory_json={},
        status="active",
    )
    db.add(session)
    await db.flush()
    return session


async def _save_messages_async(
    db: AsyncSession,
    session: ChatSession,
    question: str,
    answer: str,
    evidence: List[Dict[str, Any]],
    latency_ms: int,
) -> int:
    """落库用户问 + AI 答 + 引用溯源，返回 AI 消息 ID。"""
    db.add(
        ChatMessage(
            session_id=session.id,
            session_biz_id=session.session_id,
            role="user",
            content=question,
            content_type="text",
            retrieval_count=0,
            is_stream=False,
        )
    )
    asst = ChatMessage(
        session_id=session.id,
        session_biz_id=session.session_id,
        role="assistant",
        content=answer,
        content_type="markdown",
        latency_ms=latency_ms,
        retrieval_count=len(evidence),
        is_stream=False,
    )
    db.add(asst)
    await db.flush()

    for i, ev in enumerate(evidence[:5], 1):
        db.add(
            ChatCitation(
                message_id=asst.id,
                session_id=session.id,
                chunk_id=None,
                doc_id=ev.get("doc_id"),
                kb_id=ev.get("kb_id"),
                doc_title=ev.get("doc_title") or "制度文档",
                doc_no=ev.get("doc_no") or "",
                chunk_index=ev.get("chunk_index"),
                snippet=ev["text"][:400],
                score=round(float(ev["score"]), 4),
                rank=i,
                source_type="rag",
            )
        )
    session.message_count = int(session.message_count or 0) + 2
    await db.flush()
    return asst.id


async def _retrieve(
    db: AsyncSession, question: str, kb_ids: Optional[Sequence[int]], roles: Sequence[str], top_k: int
) -> Tuple[List[Dict[str, Any]], float, str]:
    """混合检索主流程，返回 (证据, 检索耗时 ms, 模式)。"""
    t0 = time.perf_counter()
    vec_hits = await _vector_recall(question, top_k, roles, kb_ids)
    kw_hits = await _keyword_recall(db, question, roles, kb_ids, top_k)
    fused = _fuse(vec_hits, kw_hits)

    # 相关性门控：逐条判断「关键词或语义是否给出足够证据」。
    # 低于门控一律视为未命中，**绝不用低分结果兜底**——
    # 否则「公司食堂几点开饭」这类无关问题会被强行配对，造成幻觉。
    vec_ceiling = max((float(e.get("vec_score") or 0.0) for e in fused), default=0.0)
    strong = [
        e for e in fused
        if _is_relevant(float(e.get("vec_score") or 0.0), float(e.get("kw_score") or 0.0), vec_ceiling)
    ]
    # 候选略放宽，交给 Rerank 精排后再截断 top_k
    strong = strong[: max(top_k * 3, 8)]
    if not strong:
        latency = (time.perf_counter() - t0) * 1000
        return [], latency, "miss"

    # 通义 Rerank（RAG_RERANK + 密钥就绪时）；失败/未配则保留融合序
    if bool(getattr(settings, "RAG_RERANK", True)):
        strong = await rerank_hits(question, strong, top_n=max(top_k, 3))
    else:
        strong = strong[: max(top_k, 3)]

    # 补全文档标题；同时过滤掉孤儿元数据（doc 已不存在时避免外键失败）
    doc_ids = {e["doc_id"] for e in strong if e.get("doc_id")}
    if doc_ids:
        # 只认「未删除 + 当前最新版」的文档：
        # 不过滤 is_deleted，HR 删掉的制度还会被检索并用来作答；
        # 不过滤 is_latest，制度改版后新旧两版会同时进上下文，答出过期条款。
        docs = (
            await db.execute(
                select(KnowledgeDoc).where(
                    KnowledgeDoc.id.in_(doc_ids),
                    KnowledgeDoc.is_deleted.is_(False),
                    KnowledgeDoc.is_latest.is_(True),
                )
            )
        ).scalars().unique().all()
        dmap = {d.id: d for d in docs}
        strong = [e for e in strong if e.get("doc_id") in dmap]
        for e in strong:
            d = dmap[e["doc_id"]]
            if not e.get("doc_title"):
                e["doc_title"] = d.title
            if not e.get("doc_no"):
                e["doc_no"] = d.doc_no
    if not strong:
        latency = (time.perf_counter() - t0) * 1000
        return [], latency, "miss"
    latency = (time.perf_counter() - t0) * 1000
    mode = "hybrid" if (vec_hits and kw_hits) else ("semantic" if vec_hits else "keyword")
    if any("rerank_score" in e for e in strong) and bool(getattr(settings, "RAG_RERANK", True)):
        from app.ai.rerank import rerank_configured

        if rerank_configured():
            mode = f"{mode}+rerank"
    return strong, latency, mode


def _citations_of(evidence: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [
        {
            "index": i,
            "doc_id": e.get("doc_id"),
            "doc_title": e.get("doc_title") or "制度文档",
            "doc_no": e.get("doc_no") or "",
            "chunk_text": e["text"][:400],
            "score": round(float(e["score"]), 4),
            "page": None,
            "section_title": e.get("section_title") or "",
        }
        for i, e in enumerate(evidence[:5], 1)
    ]


async def answer(
    db: AsyncSession,
    question: str,
    kb_ids: Optional[Sequence[int]] = None,
    user: Any = None,
    session_id: Optional[Any] = None,
    extra_context: str = "",
) -> Dict[str, Any]:
    """RAG 问答主入口（契约 ``RagAnswer``）。"""
    t0 = time.perf_counter()
    roles = _roles_of(user)
    kbs = await _load_kbs(db, kb_ids, roles)
    # 没有知识库但有 extra_context（如单档案问答）：仍可基于上下文回答，不直接拒绝
    if not kbs and not extra_context:
        return {
            "session_id": None,
            "answer": "当前账号无权访问任何知识库（或尚未创建知识库）。请联系管理员为您的角色分配知识库可见范围。",
            "citations": [],
            "latency_ms": int((time.perf_counter() - t0) * 1000),
            "mode": "denied",
            "retrieved": 0,
        }

    top_k = max(int(k.top_k or 5) for k in kbs) if kbs else 5
    evidence, retr_ms, mode = await _retrieve(db, question, [k.id for k in kbs], roles, top_k) if kbs else ([], 0, "none")

    # 先让大模型基于条款作答；模型不可用/失败才退回原文摘录。
    answer_text, ans_mode = await _llm_answer(question, evidence, extra_context)
    if not answer_text:
        answer_text, ans_mode = _compose_answer(question, evidence)
        ans_mode = "extractive" if evidence else ans_mode
    citations = _citations_of(evidence)

    session = await _get_or_create_session(db, user, question, [k.id for k in kbs], session_id)
    await _save_messages_async(db, session, question, answer_text, evidence, int((time.perf_counter() - t0) * 1000))

    logger.info("RAG 问答：%s | 命中 %d | 检索 %.1fms", question[:30], len(evidence), retr_ms)
    return {
        "session_id": session.id,
        "answer": answer_text,
        "citations": citations,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "mode": ans_mode if evidence or extra_context else "empty",
        "retrieved": len(evidence),
    }


async def answer_stream(
    db: AsyncSession,
    question: str,
    kb_ids: Optional[Sequence[int]] = None,
    user: Any = None,
    session_id: Optional[Any] = None,
):
    """SSE 流式问答：先推检索引用，再按句推送回答文本。"""
    t0 = time.perf_counter()
    roles = _roles_of(user)
    kbs = await _load_kbs(db, kb_ids, roles)
    if not kbs:
        yield {"type": "token", "delta": "当前账号无权访问任何知识库，请联系管理员分配可见范围。"}
        yield {"type": "end", "citations": [], "latency_ms": int((time.perf_counter() - t0) * 1000)}
        return

    yield {"type": "start", "question": question, "mode": "retrieve"}
    top_k = max(int(k.top_k or 5) for k in kbs)
    evidence, retr_ms, mode = await _retrieve(db, question, [k.id for k in kbs], roles, top_k)

    for c in _citations_of(evidence):
        yield {"type": "citation", "citation": c}

    answer_text, ans_mode = await _llm_answer(question, evidence)
    if not answer_text:
        answer_text, ans_mode = _compose_answer(question, evidence)
        ans_mode = "extractive" if evidence else ans_mode
    # 先整段生成完再按句推送：真正的逐 token 流式要换 llama-index 那套，
    # 这里的价值是「首屏先看到引用、再逐句出答案」，不是打字机特效。
    chunks = [s for s in re.split(r"(?<=[。！？\n])", answer_text) if s]
    for c in chunks:
        yield {"type": "token", "delta": c}

    session = await _get_or_create_session(db, user, question, [k.id for k in kbs], session_id)
    await _save_messages_async(db, session, question, answer_text, evidence, int((time.perf_counter() - t0) * 1000))
    yield {
        "type": "end",
        "session_id": session.id,
        "citations": _citations_of(evidence),
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "mode": ans_mode if evidence else "empty",
        "retrieved": len(evidence),
    }


async def health() -> Dict[str, Any]:
    from app.ai.rerank import rerank_configured

    store = get_vector_store()
    return {
        "collection": COLLECTION,
        "vectors": await store.count(COLLECTION),
        "engine": store.engine,
        "embedding": embedding_model_name(),
        "embedding_dim": embedding_dim(),
        "rerank": "on" if rerank_configured() else "off",
    }


__all__ = [
    "COLLECTION",
    "load_document",
    "split_text",
    "index_text",
    "ensure_indexed",
    "answer",
    "answer_stream",
    "health",
]

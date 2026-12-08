# -*- coding: utf-8 -*-
"""向量库适配层（Milvus 优先，本地内存兜底 + JSON 持久化）。

架构
----
* :class:`VectorStore`           抽象接口
  - ``upsert(collection, ids, vectors, metadatas, texts)``
  - ``search(collection, vector, top_k, expr_filter=None)``
  - ``delete(collection, ids)`` / ``count(collection)``
* :class:`InMemoryVectorStore`   默认实现：numpy 矩阵 + 余弦相似度 + 元数据过滤 + JSON 持久化
* :class:`MilvusVectorStore`     安装 ``pymilvus`` 且配置 ``MILVUS_URI`` 时启用
* :func:`get_vector_store`       工厂（进程内单例）

元数据过滤表达式（Milvus 风格，自研解析器）
--------------------------------------------
支持::

    kb_id in [1, 2] and visibility == "public"
    score >= 0.5 or dept == "研发中心"
    not (status == "archived")
    doc_id == 12 and chunk_index < 5

运算符：``== != > < >= <=`` ``in`` ``not in`` ``and`` ``or`` ``not`` ``()``，
字面量：数字、``"字符串"`` / ``'字符串'``、``true/false/null``。

集合常量与业务映射
------------------
=====================  ==========================================
talent_resume          简历文本向量（查重/语义检索）
job_requirement        岗位说明书向量（JD 召回）
knowledge_doc          知识库切片向量（RAG）
assessment_question    题库向量（相似题召回/去重）
talent_profile         人才画像向量（岗位匹配召回）
=====================  ==========================================
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from app.core.config import settings
from app.ai.embeddings import embedding_dim, cosine_matrix

logger = logging.getLogger("app.ai.vectorstore")

# ---------------------------------------------------------------------------
# 集合常量
# ---------------------------------------------------------------------------
COLLECTION_TALENT_RESUME = "talent_resume"
COLLECTION_JOB_REQUIREMENT = "job_requirement"
COLLECTION_KNOWLEDGE_DOC = "knowledge_doc"
COLLECTION_ASSESSMENT_QUESTION = "assessment_question"
COLLECTION_TALENT_PROFILE = "talent_profile"

#: 全部集合（初始化时预建，避免首次写入抖动）
ALL_COLLECTIONS: Tuple[str, ...] = (
    COLLECTION_TALENT_RESUME,
    COLLECTION_JOB_REQUIREMENT,
    COLLECTION_KNOWLEDGE_DOC,
    COLLECTION_ASSESSMENT_QUESTION,
    COLLECTION_TALENT_PROFILE,
)

#: 持久化文件
VECTOR_STORE_PATH: Path = Path(settings.LOG_DIR_PATH).parent / "vector_store.json"
if not VECTOR_STORE_PATH.parent.exists():  # pragma: no cover - 目录由 config 保证
    VECTOR_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# 检索结果
# ---------------------------------------------------------------------------
@dataclass
class SearchHit:
    """一条召回结果。"""

    id: str
    score: float
    text: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "score": round(float(self.score), 6), "text": self.text, "metadata": dict(self.metadata)}


@dataclass
class SearchStats:
    """检索耗时统计（用于证明「向量检索 ≤ 500ms」）。"""

    collection: str = ""
    candidates: int = 0
    returned: int = 0
    latency_ms: float = 0.0
    engine: str = "inmemory"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collection": self.collection,
            "candidates": self.candidates,
            "returned": self.returned,
            "latency_ms": round(self.latency_ms, 2),
            "engine": self.engine,
        }


# 进程内最近一次检索统计（供 /ops/system、测试与监控读取）
LAST_SEARCH_STATS: Dict[str, Any] = {}
SEARCH_LATENCY_SAMPLES: List[float] = []


def record_search_latency(ms: float) -> None:
    """记录检索耗时样本（保留最近 500 条）。"""
    global LAST_SEARCH_STATS
    SEARCH_LATENCY_SAMPLES.append(float(ms))
    if len(SEARCH_LATENCY_SAMPLES) > 500:
        del SEARCH_LATENCY_SAMPLES[: len(SEARCH_LATENCY_SAMPLES) - 500]
    LAST_SEARCH_STATS["latency_ms"] = round(float(ms), 2)


def latency_percentile(p: float = 0.95) -> float:
    """检索耗时分位值（默认 P95）。"""
    if not SEARCH_LATENCY_SAMPLES:
        return 0.0
    arr = sorted(SEARCH_LATENCY_SAMPLES)
    idx = min(len(arr) - 1, max(0, int(round(p * (len(arr) - 1)))))
    return round(arr[idx], 2)


# ---------------------------------------------------------------------------
# 过滤器表达式解析（Milvus 风格子集）
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(
    r"""
    \s*(?:
        (?P<op><=|>=|==|!=|<|>)
      | (?P<lparen>\()
      | (?P<rparen>\))
      | (?P<comma>,)
      | (?P<lbracket>\[)
      | (?P<rbracket>\])
      | (?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
      | (?P<num>-?\d+(?:\.\d+)?)
      | (?P<ident>[A-Za-z_][A-Za-z0-9_.]*)
    )
    """,
    re.VERBOSE,
)

_KEYWORDS = {"and", "or", "not", "in", "true", "false", "null", "none"}


class FilterSyntaxError(ValueError):
    """过滤表达式语法错误。"""


@dataclass
class _Tok:
    kind: str
    value: Any


def _tokenize(expr: str) -> List[_Tok]:
    """把表达式切成 token 流。"""
    tokens: List[_Tok] = []
    pos = 0
    n = len(expr)
    while pos < n:
        m = _TOKEN_RE.match(expr, pos)
        if not m:
            if expr[pos:].strip() == "":
                break
            raise FilterSyntaxError(f"无法解析的字符：{expr[pos:pos + 20]!r}")
        pos = m.end()
        for kind in ("op", "lparen", "rparen", "comma", "lbracket", "rbracket", "str", "num", "ident"):
            val = m.group(kind)
            if val is not None:
                if kind == "str":
                    tokens.append(_Tok("str", val[1:-1]))
                elif kind == "num":
                    tokens.append(_Tok("num", float(val) if "." in val else int(val)))
                elif kind == "ident":
                    low = val.lower()
                    if low in _KEYWORDS:
                        tokens.append(_Tok(low, low))
                    else:
                        tokens.append(_Tok("field", val))
                else:
                    tokens.append(_Tok(kind, val))
                break
    return tokens


class _FilterParser:
    """递归下降解析器：``or_expr := and_expr ('or' and_expr)*`` 等。"""

    def __init__(self, tokens: List[_Tok]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> Optional[_Tok]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def next(self) -> _Tok:
        tok = self.peek()
        if tok is None:
            raise FilterSyntaxError("表达式意外结束")
        self.pos += 1
        return tok

    def expect(self, kind: str) -> _Tok:
        tok = self.next()
        if tok.kind != kind:
            raise FilterSyntaxError(f"期望 {kind}，实际 {tok.kind}({tok.value!r})")
        return tok

    # or_expr
    def parse(self) -> Any:
        node = self.parse_or()
        if self.peek() is not None:
            raise FilterSyntaxError(f"多余的内容：{self.peek()}")
        return node

    def parse_or(self) -> Any:
        node = self.parse_and()
        while self.peek() is not None and self.peek().kind == "or":
            self.next()
            right = self.parse_and()
            node = ("or", node, right)
        return node

    def parse_and(self) -> Any:
        node = self.parse_not()
        while self.peek() is not None and self.peek().kind == "and":
            self.next()
            right = self.parse_not()
            node = ("and", node, right)
        return node

    def parse_not(self) -> Any:
        if self.peek() is not None and self.peek().kind == "not":
            self.next()
            return ("not", self.parse_not())
        return self.parse_atom()

    def parse_atom(self) -> Any:
        tok = self.peek()
        if tok is None:
            raise FilterSyntaxError("表达式意外结束")
        if tok.kind == "lparen":
            self.next()
            node = self.parse_or()
            self.expect("rparen")
            return node
        # 字段比较
        field_tok = self.expect("field")
        field_name = str(field_tok.value)
        nxt = self.peek()
        if nxt is None:
            raise FilterSyntaxError(f"字段 {field_name} 后缺少运算符")
        if nxt.kind == "op":
            op = self.next().value
            value = self.parse_literal()
            return ("cmp", field_name, op, value)
        if nxt.kind == "in":
            self.next()
            return ("in", field_name, self.parse_list())
        if nxt.kind == "not":
            self.next()
            self.expect("in")
            return ("not_in", field_name, self.parse_list())
        raise FilterSyntaxError(f"字段 {field_name} 后无法识别的运算符 {nxt!r}")

    def parse_literal(self) -> Any:
        tok = self.next()
        if tok.kind in ("str", "num", "true", "false", "null"):
            if tok.kind == "true":
                return True
            if tok.kind == "false":
                return False
            if tok.kind == "null":
                return None
            return tok.value
        raise FilterSyntaxError(f"期望字面量，实际 {tok!r}")

    def parse_list(self) -> List[Any]:
        self.expect("lbracket")
        items: List[Any] = []
        if self.peek() is not None and self.peek().kind == "rbracket":
            self.next()
            return items
        while True:
            items.append(self.parse_literal())
            tok = self.peek()
            if tok is not None and tok.kind == "comma":
                self.next()
                continue
            break
        self.expect("rbracket")
        return items


def parse_filter(expr: Optional[str]) -> Optional[Any]:
    """解析过滤表达式为 AST（空表达式返回 ``None``）。"""
    if not expr or not str(expr).strip():
        return None
    return _FilterParser(_tokenize(str(expr))).parse()


#: Milvus schema 里的真实顶层字段（不过滤表达式时不该被改写成 JSON 下标）
_MILVUS_TOP_FIELDS = {"id", "text"}


def _exc_text(exc: BaseException) -> str:
    """把异常格式化成排障时看得懂的文本。

    pymilvus 的 ``MilvusException`` 调的是 ``super().__init__()``（无参），
    所以 ``%r`` 打出来永远是空壳 ``MilvusException()``，真正的 code/message
    只在 ``str()`` 里。日志里用 %r 等于把错误信息整个吃掉——
    之前 101 次「Milvus search 失败」全都写着空异常，就是这个原因。
    """
    code = getattr(exc, "code", None)
    msg = getattr(exc, "message", None)
    if code is not None or msg:
        return f"<{type(exc).__name__}: (code={code}, message={msg})>"
    return f"{type(exc).__name__}: {exc}"


def _milvus_field(field_name: str) -> str:
    """把逻辑字段名渲染成 Milvus 可识别的字段引用。

    内存库存的是扁平 metadata 字典，表达式写成 ``kb_id == 1``；
    Milvus 的 schema 里没有 kb_id 这个顶层列，直接透传会报
    ``field kb_id not exist``（code=1100），所以这里统一改写成
    JSON 下标 ``metadata["kb_id"]``。嵌套键 ``a.b`` 渲染成
    ``metadata["a"]["b"]``。
    """
    name = str(field_name)
    if name in _MILVUS_TOP_FIELDS:
        return name
    parts = name.split(".")
    return "metadata" + "".join(f'["{p}"]' for p in parts)


def _milvus_literal(value: Any) -> str:
    """把 Python 字面量渲染成 Milvus 表达式字面量。"""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def render_milvus_expr(ast: Any) -> str:
    """把 :func:`parse_filter` 的 AST 渲染成 Milvus 过滤表达式。"""
    if ast is None:
        return ""
    kind = ast[0]
    if kind == "cmp":
        _, field_name, op, expected = ast
        return f"{_milvus_field(field_name)} {op} {_milvus_literal(expected)}"
    if kind == "in":
        _, field_name, items = ast
        inner = ", ".join(_milvus_literal(v) for v in items)
        return f"{_milvus_field(field_name)} in [{inner}]"
    if kind == "not_in":
        _, field_name, items = ast
        inner = ", ".join(_milvus_literal(v) for v in items)
        return f"{_milvus_field(field_name)} not in [{inner}]"
    if kind == "and":
        return f"({render_milvus_expr(ast[1])} and {render_milvus_expr(ast[2])})"
    if kind == "or":
        return f"({render_milvus_expr(ast[1])} or {render_milvus_expr(ast[2])})"
    if kind == "not":
        return f"(not {render_milvus_expr(ast[1])})"
    return ""


def _meta_get(meta: Dict[str, Any], field_name: str) -> Any:
    """按字段名（支持 ``a.b`` 嵌套）取元数据值。"""
    if field_name in meta:
        return meta[field_name]
    cur: Any = meta
    for part in str(field_name).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _eval(ast: Any, meta: Dict[str, Any]) -> bool:
    """对单条元数据求解过滤 AST。"""
    if ast is None:
        return True
    kind = ast[0]
    if kind == "and":
        return _eval(ast[1], meta) and _eval(ast[2], meta)
    if kind == "or":
        return _eval(ast[1], meta) or _eval(ast[2], meta)
    if kind == "not":
        return not _eval(ast[1], meta)
    if kind == "in":
        return _meta_get(meta, ast[1]) in ast[2]
    if kind == "not_in":
        return _meta_get(meta, ast[1]) not in ast[2]
    if kind == "cmp":
        _, field_name, op, expected = ast
        actual = _meta_get(meta, field_name)
        if actual is None:
            return False
        try:
            if op == "==":
                return str(actual) == str(expected) if isinstance(actual, str) else actual == expected
            if op == "!=":
                return str(actual) != str(expected) if isinstance(actual, str) else actual != expected
            a, b = float(actual), float(expected)
            if op == ">":
                return a > b
            if op == "<":
                return a < b
            if op == ">=":
                return a >= b
            if op == "<=":
                return a <= b
        except (TypeError, ValueError):
            return False
        return False
    return True


# ---------------------------------------------------------------------------
# 抽象接口
# ---------------------------------------------------------------------------
class VectorStore(ABC):
    """向量库抽象接口（Milvus / 内存实现共同遵守）。"""

    engine: str = "abstract"

    @abstractmethod
    async def upsert(
        self,
        collection: str,
        ids: Sequence[str],
        vectors: Sequence[Sequence[float]],
        metadatas: Optional[Sequence[Dict[str, Any]]] = None,
        texts: Optional[Sequence[str]] = None,
    ) -> int:
        """写入或覆盖向量，返回写入条数。"""

    @abstractmethod
    async def search(
        self,
        collection: str,
        vector: Sequence[float],
        top_k: int = 5,
        expr_filter: Optional[str] = None,
        score_threshold: Optional[float] = None,
    ) -> List[SearchHit]:
        """向量检索（余弦相似度降序）。"""

    @abstractmethod
    async def delete(self, collection: str, ids: Optional[Sequence[str]] = None) -> int:
        """删除指定 ID（``ids=None`` 时清空集合），返回删除条数。"""

    @abstractmethod
    async def count(self, collection: str) -> int:
        """集合内向量数量。"""

    async def get(self, collection: str, ids: Sequence[str]) -> List[SearchHit]:
        """按 ID 取回记录（默认实现：子类可覆盖）。"""
        return []

    async def ids(self, collection: str, limit: int = 100000) -> List[str]:
        """列出集合内全部向量 ID（用于与业务库做差量校准）。

        默认实现返回空列表，表示「无法枚举」——调用方需退回全量重建策略。
        """
        return []

    async def flush(self, collection: str) -> None:
        """把缓冲写进落地存储。内存实现无需动作，Milvus 必须 flush 才可检索。"""
        return None

    async def close(self) -> None:
        """释放资源（默认无操作）。"""
        return None


# ---------------------------------------------------------------------------
# 内存实现
# ---------------------------------------------------------------------------
class InMemoryVectorStore(VectorStore):
    """numpy 矩阵 + 余弦相似度 + 元数据过滤 + JSON 持久化。

    数据结构::

        self._data[collection] = {
            "ids": ["id1", ...],
            "matrix": np.ndarray (N, dim)  # 已 L2 归一化
            "metadatas": [dict, ...],
            "texts": [str, ...],
        }

    * 写入自动 flush 到 ``backend/data/vector_store.json``（可用 ``auto_flush=False`` 关闭）。
    * 检索耗时记录到 :data:`SEARCH_LATENCY_SAMPLES`。
    """

    engine = "inmemory"

    def __init__(self, path: Optional[Path] = None, auto_flush: bool = True) -> None:
        self.path: Path = Path(path) if path else VECTOR_STORE_PATH
        self.auto_flush = auto_flush
        self._data: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._dirty = False
        self._load()

    # ---------------- 持久化 ----------------
    def _empty(self, dim: int) -> Dict[str, Any]:
        return {
            "ids": [],
            "matrix": np.zeros((0, dim), dtype=np.float32),
            "metadatas": [],
            "texts": [],
        }

    def _load(self) -> None:
        """从 JSON 载入（文件不存在 / 损坏时静默从空开始）。"""
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            collections = raw.get("collections") or {}
            for name, blob in collections.items():
                ids = list(blob.get("ids") or [])
                vectors = blob.get("vectors") or []
                metadatas = list(blob.get("metadatas") or [])
                texts = list(blob.get("texts") or [])
                if not ids or not vectors:
                    continue
                dim = len(vectors[0])
                mat = np.asarray(vectors, dtype=np.float32)
                # 归一化，保证余弦 = 点积
                norms = np.linalg.norm(mat, axis=1, keepdims=True)
                norms[norms <= 1e-12] = 1.0
                mat = mat / norms
                n = min(len(ids), mat.shape[0])
                self._data[name] = {
                    "ids": ids[:n],
                    "matrix": mat[:n],
                    "metadatas": (metadatas + [{}] * n)[:n],
                    "texts": (texts + [""] * n)[:n],
                }
            logger.info("向量库已从 %s 载入：%s", self.path, {k: len(v["ids"]) for k, v in self._data.items()})
        except Exception as exc:  # noqa: BLE001 - 损坏文件不阻断启动
            logger.warning("向量库文件载入失败（将从空库开始）：%r", exc)
            self._data = {}

    def flush(self) -> None:
        """落盘到 JSON（先写临时文件再原子替换）。"""
        with self._lock:
            payload: Dict[str, Any] = {"version": 1, "dim": 0, "collections": {}}
            for name, blob in self._data.items():
                mat = blob["matrix"]
                if mat.size == 0:
                    payload["collections"][name] = {
                        "ids": [],
                        "vectors": [],
                        "metadatas": [],
                        "texts": [],
                    }
                    continue
                payload["dim"] = int(mat.shape[1])
                payload["collections"][name] = {
                    "ids": list(blob["ids"]),
                    "vectors": [[round(float(x), 6) for x in row] for row in mat],
                    "metadatas": [dict(m) for m in blob["metadatas"]],
                    "texts": list(blob["texts"]),
                }
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, self.path)
                self._dirty = False
            except Exception as exc:  # noqa: BLE001
                logger.warning("向量库落盘失败：%r", exc)

    def maybe_flush(self) -> None:
        """按需落盘（``auto_flush`` 开启时）。"""
        if self.auto_flush and self._dirty:
            self.flush()

    def _ensure(self, collection: str, dim: int) -> Dict[str, Any]:
        blob = self._data.get(collection)
        if blob is None:
            blob = self._empty(dim)
            self._data[collection] = blob
        elif blob["matrix"].shape[1] != dim and blob["ids"]:
            # 维度切换（embedding 模型变了）：重建矩阵，保留元数据与文本
            logger.warning(
                "集合 %s 维度由 %d 变为 %d，重建空矩阵（请重新入库）",
                collection, blob["matrix"].shape[1], dim,
            )
            blob["matrix"] = np.zeros((0, dim), dtype=np.float32)
            blob["ids"] = []
            blob["metadatas"] = []
            blob["texts"] = []
        return blob

    # ---------------- 写 ----------------
    async def upsert(
        self,
        collection: str,
        ids: Sequence[str],
        vectors: Sequence[Sequence[float]],
        metadatas: Optional[Sequence[Dict[str, Any]]] = None,
        texts: Optional[Sequence[str]] = None,
    ) -> int:
        ids = [str(i) for i in (ids or [])]
        vectors = list(vectors or [])
        if not ids:
            return 0
        if len(vectors) != len(ids):
            raise ValueError(f"ids 与 vectors 数量不一致：{len(ids)} != {len(vectors)}")
        dim = len(vectors[0]) if vectors else embedding_dim()
        metadatas = list(metadatas or [{} for _ in ids])
        texts = list(texts or ["" for _ in ids])
        if len(metadatas) < len(ids):
            metadatas += [{}] * (len(ids) - len(metadatas))
        if len(texts) < len(ids):
            texts += [""] * (len(ids) - len(texts))

        mat = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms <= 1e-12] = 1.0
        mat = mat / norms

        with self._lock:
            blob = self._ensure(collection, dim)
            index = {vid: i for i, vid in enumerate(blob["ids"])}
            new_ids, new_rows, new_metas, new_texts = [], [], [], []
            for k, vid in enumerate(ids):
                if vid in index:
                    pos = index[vid]
                    blob["matrix"][pos] = mat[k]
                    blob["metadatas"][pos] = dict(metadatas[k])
                    blob["texts"][pos] = str(texts[k])
                else:
                    new_ids.append(vid)
                    new_rows.append(mat[k])
                    new_metas.append(dict(metadatas[k]))
                    new_texts.append(str(texts[k]))
            if new_ids:
                add = np.asarray(new_rows, dtype=np.float32)
                blob["matrix"] = np.vstack([blob["matrix"], add]) if blob["matrix"].size else add
                blob["ids"].extend(new_ids)
                blob["metadatas"].extend(new_metas)
                blob["texts"].extend(new_texts)
            self._dirty = True
        self.maybe_flush()
        return len(ids)

    async def delete(self, collection: str, ids: Optional[Sequence[str]] = None) -> int:
        with self._lock:
            blob = self._data.get(collection)
            if blob is None:
                return 0
            if ids is None:
                n = len(blob["ids"])
                self._data[collection] = self._empty(blob["matrix"].shape[1] if blob["matrix"].size else embedding_dim())
                self._dirty = True
                self.maybe_flush()
                return n
            drop = {str(i) for i in ids}
            keep = [k for k, vid in enumerate(blob["ids"]) if vid not in drop]
            removed = len(blob["ids"]) - len(keep)
            if removed:
                blob["matrix"] = blob["matrix"][keep] if keep else np.zeros(
                    (0, blob["matrix"].shape[1]), dtype=np.float32
                )
                blob["ids"] = [blob["ids"][k] for k in keep]
                blob["metadatas"] = [blob["metadatas"][k] for k in keep]
                blob["texts"] = [blob["texts"][k] for k in keep]
                self._dirty = True
        self.maybe_flush()
        return removed

    # ---------------- 读 ----------------
    async def search(
        self,
        collection: str,
        vector: Sequence[float],
        top_k: int = 5,
        expr_filter: Optional[str] = None,
        score_threshold: Optional[float] = None,
    ) -> List[SearchHit]:
        started = time.perf_counter()
        with self._lock:
            blob = self._data.get(collection)
            if blob is None or not blob["ids"]:
                elapsed = (time.perf_counter() - started) * 1000
                record_search_latency(elapsed)
                return []
            ids = list(blob["ids"])
            mat = blob["matrix"]
            metas = blob["metadatas"]
            texts = blob["texts"]

        ast = parse_filter(expr_filter)
        # 先做元数据过滤（缩小矩阵规模），再做矩阵乘
        if ast is None:
            cand_idx = list(range(len(ids)))
        else:
            cand_idx = [k for k in range(len(ids)) if _eval(ast, metas[k])]
        if not cand_idx:
            elapsed = (time.perf_counter() - started) * 1000
            record_search_latency(elapsed)
            LAST_SEARCH_STATS.update(SearchStats(collection, 0, 0, elapsed, self.engine).to_dict())
            return []

        sub = mat[cand_idx]
        scores = cosine_matrix(vector, sub)
        threshold = 0.0 if score_threshold is None else float(score_threshold)
        k = max(1, int(top_k))
        # argpartition 取 top-k（O(n)），再排序
        if scores.size > k:
            top_local = np.argpartition(-scores, k - 1)[:k]
        else:
            top_local = np.arange(scores.size)
        ordered = sorted(top_local.tolist(), key=lambda i: -float(scores[i]))
        hits: List[SearchHit] = []
        for local in ordered:
            score = float(scores[local])
            if score < threshold:
                continue
            gidx = cand_idx[local]
            hits.append(
                SearchHit(
                    id=str(ids[gidx]),
                    score=score,
                    text=texts[gidx] or "",
                    metadata=dict(metas[gidx] or {}),
                )
            )
        if len(hits) < k and threshold <= 0.0 and len(cand_idx) > len(hits):
            # 阈值过滤后不足 k 条时，用剩余候选中分数最低者补足（保证召回稳定性由调用方决定）
            pass
        elapsed = (time.perf_counter() - started) * 1000
        record_search_latency(elapsed)
        LAST_SEARCH_STATS.update(SearchStats(collection, len(cand_idx), len(hits), elapsed, self.engine).to_dict())
        return hits

    async def get(self, collection: str, ids: Sequence[str]) -> List[SearchHit]:
        want = [str(i) for i in (ids or [])]
        with self._lock:
            blob = self._data.get(collection)
            if blob is None or not blob["ids"]:
                return []
            index = {vid: k for k, vid in enumerate(blob["ids"])}
            out: List[SearchHit] = []
            for vid in want:
                k = index.get(vid)
                if k is None:
                    continue
                row = blob["matrix"][k]
                out.append(
                    SearchHit(
                        id=vid,
                        score=float(np.linalg.norm(row)),
                        text=blob["texts"][k] or "",
                        metadata=dict(blob["metadatas"][k] or {}),
                    )
                )
        return out

    async def count(self, collection: str) -> int:
        with self._lock:
            blob = self._data.get(collection)
            return len(blob["ids"]) if blob else 0

    async def ids(self, collection: str, limit: int = 100000) -> List[str]:
        with self._lock:
            blob = self._data.get(collection)
            if not blob:
                return []
            return [str(v) for v in blob["ids"][:limit]]

    async def count_all(self) -> Dict[str, int]:
        """所有集合计数（供健康检查/中台总览）。"""
        with self._lock:
            return {name: len(blob["ids"]) for name, blob in self._data.items()}

    async def clear(self, collection: Optional[str] = None) -> None:
        """清空集合（``None`` 表示清空全部）。"""
        with self._lock:
            if collection is None:
                self._data = {}
            else:
                self._data.pop(collection, None)
            self._dirty = True
        self.maybe_flush()


# 兼容别名
MemoryVectorStore = InMemoryVectorStore


# ---------------------------------------------------------------------------
# Milvus 实现（pymilvus 可用且配置 MILVUS_URI 时启用）
# ---------------------------------------------------------------------------
class MilvusVectorStore(VectorStore):
    """Milvus 适配（懒加载 ``pymilvus.MilvusClient``，接口与内存实现一致）。

    说明
    ----
    * 每个集合按 ``collection_<name>`` 命名，schema 固定为
      ``id VARCHAR(128) PK / vector FLOAT_VECTOR(dim) / text VARCHAR(8192) / metadata JSON``。
    * Milvus 的 expr 语法与本地过滤表达式高度兼容，直接透传给 ``filter`` 参数。
    * 任何初始化/调用异常都降级到 :class:`InMemoryVectorStore`，保证可用性。
    """

    engine = "milvus"

    def __init__(self, uri: Optional[str] = None, token: Optional[str] = None, dim: Optional[int] = None) -> None:
        self.uri = (uri or getattr(settings, "MILVUS_URI", "") or "").strip()
        self.token = (token or getattr(settings, "MILVUS_TOKEN", "") or "").strip()
        self.dim = int(dim or embedding_dim())
        self._client: Any = None
        self._fallback: Optional[InMemoryVectorStore] = None
        self._ready = False
        # 待 flush 条数 / 上次 flush 时间（按 collection 记），避免逐条 flush 拖死重建
        self._pending: Dict[str, int] = {}
        self._last_flush: Dict[str, float] = {}

    def _make_client(self) -> Any:
        """创建 MilvusClient（失败返回 None）。"""
        try:
            from pymilvus import MilvusClient  # type: ignore

            kwargs: Dict[str, Any] = {"uri": self.uri}
            if self.token:
                kwargs["token"] = self.token
            return MilvusClient(**kwargs)
        except Exception as exc:  # noqa: BLE001 - 未安装或连不上都降级
            logger.warning("Milvus 不可用（降级内存向量库）：%s", _exc_text(exc))
            return None

    def _ensure(self) -> Any:
        """懒初始化客户端（只尝试一次）。"""
        if self._ready:
            return self._client
        self._ready = True
        self._client = self._make_client()
        if self._client is None:
            self._fallback = get_vector_store(force_memory=True)
        return self._client

    def _name(self, collection: str) -> str:
        return f"collection_{collection}"

    @staticmethod
    def _milvus_expr(expr: Optional[str]) -> str:
        """把调用方的扁平键表达式翻译成 Milvus 方言。

        不翻译的后果是静默的：带知识库范围的问答每次检索都失败，
        然后降级到内存库——功能「看起来」能用，语义召回实际已失效。
        """
        if not expr or not str(expr).strip():
            return ""
        try:
            ast = parse_filter(expr)
        except FilterSyntaxError:
            # 解析不了就原样透传，让 Milvus 报错走既有降级路径
            return str(expr)
        return render_milvus_expr(ast)

    def _ensure_collection(self, client: Any, collection: str) -> None:
        from pymilvus import DataType  # type: ignore

        name = self._name(collection)
        if client.has_collection(name):
            return
        schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
        schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=128)
        schema.add_field("vector", DataType.FLOAT_VECTOR, dim=self.dim)
        schema.add_field("text", DataType.VARCHAR, max_length=8192)
        schema.add_field("metadata", DataType.JSON)
        index_params = client.prepare_index_params()
        index_params.add_index(field_name="vector", index_type="AUTOINDEX", metric_type="COSINE")
        client.create_collection(collection_name=name, schema=schema, index_params=index_params)

    async def upsert(
        self,
        collection: str,
        ids: Sequence[str],
        vectors: Sequence[Sequence[float]],
        metadatas: Optional[Sequence[Dict[str, Any]]] = None,
        texts: Optional[Sequence[str]] = None,
    ) -> int:
        client = self._ensure()
        if client is None:
            return await self._fallback.upsert(collection, ids, vectors, metadatas, texts)  # type: ignore[union-attr]
        ids = [str(i) for i in (ids or [])]
        metadatas = list(metadatas or [{} for _ in ids])
        texts = list(texts or ["" for _ in ids])
        rows = [
            {"id": vid, "vector": [float(x) for x in vec], "text": str(txt)[:8000], "metadata": dict(meta)}
            for vid, vec, meta, txt in zip(ids, vectors, metadatas, texts)
        ]
        try:
            self._ensure_collection(client, collection)
            name = self._name(collection)
            client.upsert(collection_name=name, data=rows)
            # Milvus 的 upsert 只是写进内存 buffer，**不 flush 时 stats 与 search 都看不到**
            # （实测 upsert 返回 {"upsert_count": 1} 但 row_count 仍为 0）。
            # 但每条都 flush 会触发 segment 落盘：116 个切片逐条 flush 直接把启动卡死，
            # 所以按「累计 64 条」或「距上次 flush 超过 1.5 秒」触发，
            # 批量重建结束时会由调用方显式 flush 收尾。
            self._pending[name] = self._pending.get(name, 0) + len(rows)
            last = self._last_flush.get(name, 0.0)
            if self._pending[name] >= 64 or (time.time() - last) > 1.5:
                self._flush_now(client, name)
            return len(rows)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Milvus upsert 失败，降级内存：%s", _exc_text(exc))
            return await self._fallback_fs().upsert(collection, ids, vectors, metadatas, texts)

    def _flush_now(self, client: Any, name: str) -> None:
        try:
            client.flush(name)
        except Exception as exc:  # noqa: BLE001 - flush 失败不影响已写入的数据
            logger.warning("Milvus flush 失败（数据已写入 buffer）：%s", _exc_text(exc))
        self._pending[name] = 0
        self._last_flush[name] = time.time()

    async def flush(self, collection: str) -> None:
        """批量重建结束后由调用方显式调用，保证最后一批也落盘可检索。"""
        client = self._ensure()
        if client is None:
            return
        name = self._name(collection)
        if self._pending.get(name):
            self._flush_now(client, name)
        try:
            client.load_collection(name)
        except Exception:  # noqa: BLE001
            pass

    def _fallback_fs(self) -> InMemoryVectorStore:
        if self._fallback is None:
            self._fallback = get_vector_store(force_memory=True)
        return self._fallback

    async def search(
        self,
        collection: str,
        vector: Sequence[float],
        top_k: int = 5,
        expr_filter: Optional[str] = None,
        score_threshold: Optional[float] = None,
    ) -> List[SearchHit]:
        client = self._ensure()
        if client is None:
            return await self._fallback.search(collection, vector, top_k, expr_filter, score_threshold)  # type: ignore[union-attr]
        started = time.perf_counter()
        try:
            self._ensure_collection(client, collection)
            name = self._name(collection)
            try:
                client.load_collection(name)
            except Exception:  # noqa: BLE001 - 已加载时会报「已加载」，忽略
                pass
            results = client.search(
                collection_name=name,
                data=[[float(x) for x in vector]],
                limit=max(1, int(top_k)),
                filter=self._milvus_expr(expr_filter),
                output_fields=["text", "metadata"],
                search_params={"metric_type": "COSINE"},
            )
            hits: List[SearchHit] = []
            threshold = 0.0 if score_threshold is None else float(score_threshold)
            for row in (results[0] if results else []):
                score = float(row.get("distance", 0.0))
                if score < threshold:
                    continue
                entity = row.get("entity") or {}
                hits.append(
                    SearchHit(
                        id=str(row.get("id", "")),
                        score=score,
                        text=str(entity.get("text") or ""),
                        metadata=dict(entity.get("metadata") or {}),
                    )
                )
            elapsed = (time.perf_counter() - started) * 1000
            record_search_latency(elapsed)
            LAST_SEARCH_STATS.update(SearchStats(collection, -1, len(hits), elapsed, self.engine).to_dict())
            return hits
        except Exception as exc:  # noqa: BLE001
            logger.error("Milvus search 失败，降级 mode=degraded：%s", _exc_text(exc))
            hits = await self._fallback_fs().search(collection, vector, top_k, expr_filter, score_threshold)
            LAST_SEARCH_STATS["mode"] = "degraded"
            LAST_SEARCH_STATS["degraded_from"] = "milvus"
            return hits

    async def delete(self, collection: str, ids: Optional[Sequence[str]] = None) -> int:
        client = self._ensure()
        if client is None:
            return await self._fallback.delete(collection, ids)  # type: ignore[union-attr]
        try:
            name = self._name(collection)
            if not client.has_collection(name):
                return 0
            if ids is None:
                n = await self.count(collection)
                client.drop_collection(name)
                return n
            client.delete(collection_name=name, ids=[str(i) for i in ids])
            return len(ids)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Milvus delete 失败，降级内存：%s", _exc_text(exc))
            return await self._fallback_fs().delete(collection, ids)

    async def count(self, collection: str) -> int:
        client = self._ensure()
        if client is None:
            return await self._fallback.count(collection)  # type: ignore[union-attr]
        try:
            name = self._name(collection)
            if not client.has_collection(name):
                return 0
            stats = client.get_collection_stats(name)
            return int(stats.get("row_count", 0))
        except Exception:  # noqa: BLE001
            return await self._fallback_fs().count(collection)

    async def ids(self, collection: str, limit: int = 100000) -> List[str]:
        """分页枚举集合内全部向量 ID。

        Milvus 的查询窗口是硬限制：``offset + limit`` 必须在 [1, 16384]，
        直接传 10 万会抛 ``invalid max query result window``，所以这里按页翻。
        """
        client = self._ensure()
        if client is None:
            return await self._fallback.ids(collection, limit)  # type: ignore[union-attr]
        try:
            name = self._name(collection)
            if not client.has_collection(name):
                return []
            # 未加载的集合只会返回已封存段的数据，刚 flush 进来的新段看不到，
            # 会导致「count 有、ids 没有」的假不一致，所以先加载再枚举。
            try:
                client.load_collection(name)
            except Exception:  # noqa: BLE001 - 已加载/不支持都忽略
                pass
            page = 4096  # Milvus 单次查询窗口上限 16384，留足余量
            out: List[str] = []
            offset = 0
            while len(out) < limit:
                size = min(page, limit - len(out))
                rows = client.query(
                    collection_name=name,
                    filter="",
                    output_fields=["id"],
                    limit=size,
                    offset=offset,
                    consistency_level="Strong",  # 默认 Bounded 会漏掉刚写入的段
                )
                if not rows:
                    break
                out.extend(str(r.get("id")) for r in rows if r.get("id") is not None)
                if len(rows) < size:
                    break
                offset += len(rows)
            return out
        except Exception as exc:  # noqa: BLE001
            logger.warning("Milvus 枚举 id 失败，降级内存：%s", _exc_text(exc))
            return await self._fallback_fs().ids(collection, limit)

    async def count_all(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for name in ALL_COLLECTIONS:
            out[name] = await self.count(name)
        return out

    async def close(self) -> None:
        self._client = None
        self._ready = False


# ---------------------------------------------------------------------------
# 工厂
# ---------------------------------------------------------------------------
_STORE: Optional[VectorStore] = None
_STORE_LOCK = threading.Lock()


def milvus_available() -> bool:
    """``pymilvus`` 是否安装且配置了 ``MILVUS_URI``。"""
    if not (getattr(settings, "MILVUS_URI", "") or "").strip():
        return False
    try:
        import pymilvus  # type: ignore  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


def get_vector_store(force_memory: bool = False) -> VectorStore:
    """获取向量库单例（Milvus 优先，不可用则内存实现）。"""
    global _STORE
    if force_memory:
        return InMemoryVectorStore()
    with _STORE_LOCK:
        if _STORE is None:
            if milvus_available():
                _STORE = MilvusVectorStore()
                logger.info("向量库引擎：Milvus（%s）", getattr(settings, "MILVUS_URI", ""))
            else:
                _STORE = InMemoryVectorStore()
                logger.info("向量库引擎：InMemory + JSON 持久化（%s）", VECTOR_STORE_PATH)
        return _STORE


def reset_vector_store() -> None:
    """重置单例（测试用）。"""
    global _STORE
    with _STORE_LOCK:
        _STORE = None


async def health() -> Dict[str, Any]:
    """向量库健康信息（供 /ops/system）。"""
    store = get_vector_store()
    counts: Dict[str, int] = {}
    try:
        if isinstance(store, InMemoryVectorStore):
            counts = await store.count_all()
        else:
            counts = await store.count_all()  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        counts = {}
    return {
        "engine": store.engine,
        "ok": True,
        "collections": counts,
        "total": sum(counts.values()) if counts else 0,
        "last_search": dict(LAST_SEARCH_STATS),
        "p95_latency_ms": latency_percentile(0.95),
        "path": str(VECTOR_STORE_PATH) if isinstance(store, InMemoryVectorStore) else None,
    }


__all__ = [
    "VectorStore",
    "InMemoryVectorStore",
    "MemoryVectorStore",
    "MilvusVectorStore",
    "SearchHit",
    "SearchStats",
    "get_vector_store",
    "reset_vector_store",
    "parse_filter",
    "milvus_available",
    "health",
    "record_search_latency",
    "latency_percentile",
    "LAST_SEARCH_STATS",
    "SEARCH_LATENCY_SAMPLES",
    "VECTOR_STORE_PATH",
    "COLLECTION_TALENT_RESUME",
    "COLLECTION_JOB_REQUIREMENT",
    "COLLECTION_KNOWLEDGE_DOC",
    "COLLECTION_ASSESSMENT_QUESTION",
    "COLLECTION_TALENT_PROFILE",
    "ALL_COLLECTIONS",
]

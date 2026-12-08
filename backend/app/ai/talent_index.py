# -*- coding: utf-8 -*-
"""人才画像向量索引（``talent_profile`` 集合）。

为什么需要这个模块
------------------
代码里早就有读的一侧：``/talents/duplicates`` 做查重、``/matches/run`` 做语义召回，
都往 ``talent_profile`` 里搜。但**没有任何地方往里写**——集合一直是空的，
所以「简历查重」永远查不到重复、「语义召回」永远命中 0 人。
需求里「Milvus 向量比对实现简历查重」「岗位与人才向量化后高维检索」，
差的就是这一段写入。

设计取舍
--------
* **幂等**：向量条数与在册员工数不一致就整体重建（清空 + 重灌）。数量一致则跳过，
  服务每次重启不会重复调用嵌入接口。
* **文本只放判别性信息**：姓名 + 岗位 + 技能 + 标签 + 学历专业 + 摘要。
  把整份简历原文塞进去会让相似度退化成「谁的字多谁像」。
* **元数据带 employee_id**：召回侧统一用 ``metadata["employee_id"]`` 回表，
  和 ``talents.py`` 里的读法保持一致。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("app.ai.talent_index")

COLLECTION = "talent_profile"


def _profile_text(emp: Any) -> str:
    parts: List[str] = [
        str(emp.name or ""),
        str(emp.position_name or ""),
        str(emp.dept_name or ""),
        str(emp.level or ""),
        f"{emp.education or ''} {emp.school or ''} {emp.major or ''}".strip(),
    ]
    skills = [str(s) for s in (emp.skills or [])][:15]
    tags = [str(t) for t in (emp.tags or [])][:10]
    if skills:
        parts.append("技能：" + "、".join(skills))
    if tags:
        parts.append("标签：" + "、".join(tags))
    if emp.summary:
        parts.append(str(emp.summary)[:200])
    return " ".join(p for p in parts if p).strip()


async def ensure_talent_indexed(db: AsyncSession) -> Dict[str, int]:
    """保证 ``talent_profile`` 与在册员工一致（幂等）。返回统计。"""
    from app.ai.embeddings import embed_texts
    from app.ai.vectorstore import get_vector_store
    from app.models import Employee
    from app.models.mixins import EmployeeStatus

    rows = (
        await db.execute(
            select(Employee).where(
                Employee.is_deleted.is_(False),
                Employee.status.in_(list(EmployeeStatus.IN_SERVICE)),
            )
        )
    ).scalars().unique().all()
    staff = len(rows)

    store = get_vector_store()
    # 用 ids() 而不是 count()：Milvus 的 row_count 有界陈旧，
    # 删除未压实前会多报，导致每次重启都误判「不一致」而整库重建。
    stored = await store.ids(COLLECTION)
    existing = len(stored)
    if existing == staff and staff > 0:
        return {"staff": staff, "before": existing, "indexed": 0, "rebuilt": 0}

    if existing:
        # 只删不再需要的人（离职/软删），保留仍在册的，避免整库重建
        keep = {f"emp:{emp.id}" for emp in rows}
        stale = sorted(set(stored) - keep)
        if stale:
            await store.delete(COLLECTION, stale)
            await store.flush(COLLECTION)
            logger.info("人才索引清理离职/已删档案 %d 条", len(stale))
            stored = await store.ids(COLLECTION)
            existing = len(stored)

    # 只补缺失的人：已在索引里的不重新向量化（重启不重复调嵌入接口）
    missing = [emp for emp in rows if f"emp:{emp.id}" not in set(stored)]
    if not missing:
        return {"staff": staff, "before": existing, "indexed": 0, "rebuilt": 0}

    ids: List[str] = []
    texts: List[str] = []
    metas: List[Dict[str, Any]] = []
    for emp in missing:
        text = _profile_text(emp)
        if not text:
            continue
        ids.append(f"emp:{emp.id}")
        texts.append(text)
        metas.append({"employee_id": int(emp.id), "name": emp.name or "", "biz_type": "talent_profile"})

    if not ids:
        return {"staff": staff, "before": existing, "indexed": 0, "rebuilt": 0}

    vectors = await embed_texts(texts)
    if not vectors or len(vectors) != len(ids):
        logger.warning("人才画像向量化失败，跳过索引（staff=%d）", staff)
        return {"staff": staff, "before": existing, "indexed": 0, "rebuilt": 0}

    await store.upsert(COLLECTION, ids=ids, vectors=vectors, metadatas=metas, texts=texts)
    # 批量写完后必须显式 flush，否则 Milvus 里查不到（buffer 未落盘）
    await store.flush(COLLECTION)
    logger.info("人才画像向量索引完成：新增 %d 人（原 %d 条，在册 %d）", len(ids), existing, staff)
    return {"staff": staff, "before": existing, "indexed": len(ids), "rebuilt": 0}


async def index_talent(emp: Any) -> bool:
    """把单个人才写进向量索引（新建 / 更新档案时调用）。

    为什么需要它：``ensure_talent_indexed`` 只在启动时跑，运行期内新建的人才
    要等到下次重启才进索引——这期间查重查不到他、语义召回也召不到他。
    入职当天导进来的人「查无此人」，是不能接受的。
    """
    from app.ai.embeddings import embed_texts
    from app.ai.vectorstore import get_vector_store

    text = _profile_text(emp)
    if not text:
        return False
    try:
        vectors = await embed_texts([text])
        if not vectors:
            return False
        store = get_vector_store()
        await store.upsert(
            COLLECTION,
            ids=[f"emp:{emp.id}"],
            vectors=vectors,
            metadatas=[{"employee_id": int(emp.id), "name": emp.name or "", "biz_type": "talent_profile"}],
            texts=[text],
        )
        # 单条也要 flush：不落盘的话 count 和 search 都看不到（Milvus 语义）
        await store.flush(COLLECTION)
        return True
    except Exception as exc:  # noqa: BLE001 - 索引失败不能阻断建档
        logger.warning("单条人才索引失败（emp=%s）：%r", emp.id, exc)
        return False


async def unindex_talent(emp_id: int) -> None:
    """把单个人才从向量索引摘掉（软删除 / 离职时调用）。

    不摘的后果：查重还能匹配到已删档案，语义召回会把离职的人推给岗位。
    """
    from app.ai.vectorstore import get_vector_store

    try:
        store = get_vector_store()
        await store.delete(COLLECTION, [f"emp:{emp_id}"])
        await store.flush(COLLECTION)
    except Exception as exc:  # noqa: BLE001
        logger.warning("单条人才索引摘除失败（emp=%s）：%r", emp_id, exc)


async def talent_index_stat(db: AsyncSession) -> Dict[str, int]:
    """只统计，不重建（运维接口用）。

    注意用 ``ids()`` 而不是 ``count()``：Milvus 的 ``row_count`` 是**有界陈旧**的，
    删除后未压实前仍会把墓碑算进去（实测删 4 条探针后 count 仍报 57），
    会让健康检查在索引其实已经对齐时误报不健康。
    """
    from app.ai.vectorstore import get_vector_store
    from app.models import Employee
    from app.models.mixins import EmployeeStatus

    staff = int(
        (
            await db.execute(
                select(func.count(Employee.id)).where(
                    Employee.is_deleted.is_(False),
                    Employee.status.in_(list(EmployeeStatus.IN_SERVICE)),
                )
            )
        ).scalar_one()
        or 0
    )
    store = get_vector_store()
    vectors = len(await store.ids(COLLECTION))
    return {"staff": staff, "vectors": vectors}


__all__ = [
    "ensure_talent_indexed",
    "talent_index_stat",
    "index_talent",
    "unindex_talent",
    "COLLECTION",
]

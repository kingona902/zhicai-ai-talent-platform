# -*- coding: utf-8 -*-
"""自然语言数据决策接口 ``/api/v1/analytics``（契约 §8）。"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_db, require_perm
from app.core.exceptions import BizError, NotFound
from app.core.response import ok
from app.models import Employee

logger = logging.getLogger("app.api.analytics")

router = APIRouter(prefix="/analytics", tags=["数据决策"])


@router.post("/query", summary="自然语言问数")
async def query(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("data:query")),
) -> Dict[str, Any]:
    from app.ai.nl2sql import query as nl_query

    question = (body.get("question") or "").strip()
    if not question:
        raise BizError("请输入数据查询问题", code="VALIDATION_FAILED", http_status=400)
    result = await nl_query(db, question, user)
    return ok(result)


@router.get("/examples", summary="示例问句")
async def examples(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    from app.ai.nl2sql import examples as nl_examples

    return ok(await nl_examples())


@router.get("/overview", summary="平台总览数据")
async def overview(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    from app.ai.nl2sql import overview as nl_overview

    return ok(await nl_overview(db, user))


@router.post("/report", summary="生成分析报告")
async def report(
    body: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("report:export")),
) -> Dict[str, Any]:
    from app.ai.nl2sql import generate_report

    result = await generate_report(db, body, user)
    return ok(result)


@router.get("/reports", summary="报告列表")
async def reports(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Dict[str, Any]:
    from sqlalchemy import select

    from app.core.deps import user_roles
    from app.models import ExportJob

    stmt = select(ExportJob).where(ExportJob.is_deleted.is_(False))
    # 普通用户只能看到自己生成的报告；admin/超管可见全部（IDOR 防护）
    is_admin = bool(getattr(user, "is_superuser", False)) or "admin" in user_roles(user)
    if not is_admin:
        stmt = stmt.where(ExportJob.user_id == user.id)
    rows = (
        await db.execute(stmt.order_by(ExportJob.id.desc()).limit(50))
    ).scalars().unique().all()
    items = [
        {
            "file_id": getattr(r, "file_id", None) or str(r.id),
            "filename": getattr(r, "file_name", None) or "",
            "format": getattr(r, "format", None) or "docx",
            "size": int(getattr(r, "file_size", 0) or 0),
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "download_url": f"/api/v1/analytics/download/{getattr(r, 'file_id', None) or r.id}",
        }
        for r in rows
    ]
    return ok(items)


@router.get("/download/{file_id}", summary="下载导出文件")
async def download(
    file_id: str,
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(get_current_user),
) -> Any:
    from app.core.deps import user_roles
    from app.models import ExportJob
    from sqlalchemy import select

    # 先查归属：只有本人或 admin 可下载（IDOR 防护）
    job_id = int(file_id) if str(file_id).isdigit() else None
    job = (
        await db.execute(select(ExportJob).where(ExportJob.id == job_id))
    ).scalar_one_or_none() if job_id is not None else None
    if job is None or job.is_deleted:
        raise NotFound("文件不存在或已过期")
    is_admin = bool(getattr(user, "is_superuser", False)) or "admin" in user_roles(user)
    if not is_admin and job.user_id != user.id:
        from app.core.exceptions import Forbidden

        raise Forbidden("无权下载该文件")

    from app.ai.nl2sql import download_path

    path = await download_path(file_id)
    if path is None or not path.exists():
        raise NotFound("文件不存在或已过期")
    return FileResponse(str(path), filename=path.name)


__all__ = ["router"]

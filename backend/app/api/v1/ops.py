# -*- coding: utf-8 -*-
"""运维 / 审计 / 通知接口 ``/api/v1/ops``（契约 §10）。"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.utils import page_args, paged
from app.core.config import settings
from app.core.deps import get_current_user, get_db, require_perm
from app.core.exceptions import BizError
from app.core.response import ok
from app.models import AuditLog, Employee, LoginLog, Notification, OperationLog, SystemConfig, User

logger = logging.getLogger("app.api.ops")

router = APIRouter(prefix="/ops", tags=["运维与安全"])

#: 进程启动时刻（模块在应用启动时导入，用来算真实运行时长；原来是写死的 0）
_STARTED_AT = datetime.now()


@router.get("/logs", summary="操作日志")
async def list_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    module: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    keyword: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("system:log")),
) -> Dict[str, Any]:
    page, page_size, offset = page_args(page, page_size)
    # 注意：OperationLog 用的是 TimestampMixin 而非 AuditMixin，没有 is_deleted 列，
    # 早年这里写了 `OperationLog.is_deleted.is_(False)`，一调就 AttributeError → 500，
    # 运维日志页从来没能真正打开过。
    stmt = select(OperationLog)
    if module:
        stmt = stmt.where(OperationLog.module == module)
    if action:
        stmt = stmt.where(OperationLog.action == action)
    if keyword:
        stmt = stmt.where(OperationLog.user_name.like(f"%{keyword.strip()}%"))
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(OperationLog.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": r.id,
            "user": r.real_name or r.user_name or "",
            "action": r.action or "",
            "module": r.module or "",
            "ip": r.ip_address or "",
            "status": "success" if r.success else "failed",
            "created_at": r.created_at.isoformat() if r.created_at else None,
            # 早年这里取 `request_params`，该字段在本模型上不存在，getattr 兜底让
            # detail 永远是空串；改用 operation（中文操作描述）才有可读内容
            "detail": (r.operation or "")[:120],
            "path": r.path or "",
            "method": r.method or "",
        }
        for r in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/audits", summary="审计日志")
async def list_audits(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    module: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("system:log")),
) -> Dict[str, Any]:
    """审计日志（数据变更前后快照），权限 system:log，支持 module/action 过滤。"""
    page, page_size, offset = page_args(page, page_size)
    stmt = select(AuditLog)
    if module:
        stmt = stmt.where(AuditLog.module == module)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    total = int(
        (await db.execute(select(func.count()).select_from(stmt.order_by(None).subquery()))).scalar_one() or 0
    )
    rows = (await db.execute(stmt.order_by(AuditLog.id.desc()).offset(offset).limit(page_size))).scalars().unique().all()
    items = [
        {
            "id": r.id,
            "audit_no": r.audit_no or "",
            "operator_name": r.operator_name or "",
            "action": r.action or "",
            "entity_type": r.entity_type or "",
            "entity_id": r.entity_id,
            "entity_name": r.entity_name or "",
            "module": r.module or "",
            "risk_level": r.risk_level or "low",
            "success": bool(r.success),
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "before_json": r.before_json,
            "after_json": r.after_json,
            "diff_json": r.diff_json,
        }
        for r in rows
    ]
    return paged(items, total, page, page_size)


@router.get("/notifications", summary="我的消息通知")
async def list_notifications(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    """只返回**发给当前登录人**的通知，外加未指定接收人的系统公告。

    之前这里只有 `is_deleted=False`，等于把全库通知摊给所有登录用户：
    员工能看到别人的「补考安排」「学习滞后预警」，HR 能看到全员的。
    通知内容本身带姓名和考核结果，这属于数据泄露。
    """
    rows = (
        await db.execute(
            select(Notification)
            .where(
                Notification.is_deleted.is_(False),
                # 严格按接收人过滤：不把 `user_id IS NULL` 当广播放行。
                # 实测库里那 9 条 NULL 全是"学习完成已安排复测：王梓涵"这类**个人事件**，
                # 是早期没解析出接收人留下的，当广播放出去等于泄漏别人的考核进展。
                Notification.user_id == user.id,
            )
            .order_by(Notification.id.desc())
            .limit(30)
        )
    ).scalars().unique().all()
    items = [
        {
            "id": n.id,
            "title": n.title or "",
            "content": n.content or "",
            "level": n.level or "info",
            "notify_type": n.notify_type or "system",
            "biz_type": n.biz_type or "",
            "action_url": n.action_url or "",
            "is_read": bool(n.is_read),
            "created_at": n.created_at.isoformat() if n.created_at else None,
        }
        for n in rows
    ]
    return ok(items)


@router.post("/notifications/{notification_id}/read", summary="标记已读")
async def read_notification(
    notification_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Dict[str, Any]:
    from app.core.exceptions import NotFound

    n = await db.get(Notification, notification_id)
    if n is None or n.is_deleted:
        raise NotFound("通知不存在")
    # 只能标记自己的通知：否则任何登录用户都能把别人的提醒标记成已读，
    # 对方永远不会再看到那条提醒。
    if n.user_id is not None and int(n.user_id) != int(user.id):
        raise BizError("无权操作该通知", code="PERMISSION_DENIED", http_status=403)
    n.is_read = True
    n.read_at = datetime.now()
    await db.flush()
    return ok({"id": n.id, "is_read": True})


@router.get("/system", summary="系统配置与健康检查")
async def system_status(
    db: AsyncSession = Depends(get_db),
    user: Employee = Depends(require_perm("system:config")),
) -> Dict[str, Any]:
    from app.db.base import healthcheck

    checks: Dict[str, Any] = {"db": "up" if await healthcheck() else "down"}

    # 向量库
    try:
        from app.ai.vectorstore import get_vector_store

        vs = get_vector_store()
        checks["vector"] = "up" if await vs.count("knowledge_doc") >= 0 else "down"
    except Exception:  # noqa: BLE001
        checks["vector"] = "down"

    # 缓存：配了 Redis 就真探活；没配就是进程内内存缓存（天然可用，如实标注模式，
    # 别把「没配 Redis」显示成一片红——之前四项全「未上报」就是这类假故障）
    try:
        redis_url = (settings.REDIS_URL or "").strip()
        if redis_url:
            import redis.asyncio as aioredis  # type: ignore

            client = aioredis.from_url(redis_url, decode_responses=True)
            try:
                await client.ping()
                checks["cache"] = "up"
            finally:
                await client.close()
        else:
            checks["cache"] = "memory"
    except Exception:  # noqa: BLE001
        checks["cache"] = "down"

    # LLM
    try:
        from app.ai.llm import chat

        text = await chat([{"role": "user", "content": "ping"}])
        checks["llm"] = "up" if text else "down"
    except Exception:  # noqa: BLE001
        checks["llm"] = "down"

    # 熔断器快照（LLM / Embedding / Rerank 等依赖）
    try:
        from app.core.limiter import circuit_registry

        circuit_snap = circuit_registry.snapshot()
    except Exception:  # noqa: BLE001
        circuit_snap = []

    configs = (
        await db.execute(select(SystemConfig).where(SystemConfig.is_deleted.is_(False)).limit(50))
    ).scalars().unique().all()

    # "memory"（进程内缓存）与 "up" 一样算健康，否则没配 Redis 时总状态永远 degraded
    healthy = {"up", "memory"}
    return ok(
        {
            "status": "ok" if all(v in healthy for v in checks.values()) else "degraded",
            "checks": checks,
            "circuits": circuit_snap,
            "version": settings.APP_VERSION,
            "uptime_s": int((datetime.now() - _STARTED_AT).total_seconds()),
            "config": [
                {"key": c.config_key if hasattr(c, "config_key") else getattr(c, "key", ""), "value": getattr(c, "config_value", None) or getattr(c, "value", "")}
                for c in configs
            ],
            "login_logs": int((await db.execute(select(func.count()).select_from(LoginLog))).scalar_one() or 0),
        }
    )


@router.get("/scheduler", summary="业务调度器状态")
async def scheduler_status(
    user: Employee = Depends(require_perm("system:config")),
) -> Dict[str, Any]:
    """调度器是否在跑、上一轮跑了什么。

    「无人化」不能只写在方案里——这条接口就是它真的在转的证据。
    """
    from app.services import scheduler

    return ok(scheduler.status())


@router.post("/scheduler/run", summary="手动触发一轮调度（演示 / 排障用）")
async def scheduler_run_once(
    user: Employee = Depends(require_perm("system:config")),
) -> Dict[str, Any]:
    """立刻跑一轮，不用等下一个周期。返回每条规则的实际产出。"""
    from app.services import scheduler

    result = await scheduler.run_once()
    total = sum(v for v in result.values() if v > 0)
    return ok({"result": result, "total": total}, message=f"本轮产生 {total} 项动作")


__all__ = ["router"]

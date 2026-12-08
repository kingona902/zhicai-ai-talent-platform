# -*- coding: utf-8 -*-
"""``/api/v1`` 路由聚合。

各业务模块（auth/users/talents/...）分别定义 ``router``，此处统一挂载到
``settings.API_V1_PREFIX`` 之下，供 ``app.main`` 一次性 include。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter

from app.api.v1 import ai, analytics, assessments, auth, knowledge, matches, ops, talents, training, users

logger = logging.getLogger("app.api.router")

api_router = APIRouter()

api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(talents.router)
api_router.include_router(assessments.router)
api_router.include_router(matches.router)
api_router.include_router(training.router)
api_router.include_router(knowledge.router)
api_router.include_router(analytics.router)
api_router.include_router(ai.router)
api_router.include_router(ops.router)


@api_router.get("/ping", tags=["系统"], summary="Ping")
async def ping() -> dict:
    """简单连通性检查（前端联调用）。"""
    from app.core.response import ok

    return ok({"pong": True})


__all__ = ["api_router"]

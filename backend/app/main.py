# -*- coding: utf-8 -*-
"""FastAPI 应用装配入口。

职责
----
1. 创建 FastAPI 实例（标题 / 版本 / OpenAPI 文档）
2. 注册中间件：CORS → traceId → 限流（可选，缺失时自动跳过）
3. 注册全局异常处理器（``app.core.exceptions.register_exception_handlers``）
4. lifespan 内完成 ``init_db()`` 建表 + 种子数据（若存在）
5. 注册 ``/api/v1`` 全部业务路由 + ``/health`` 探活

运行::

    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import REJECTED_SECRET, assert_runtime_config, is_production, settings
from app.core.exceptions import register_exception_handlers
from app.core.response import new_trace_id, ok, set_trace_id

logger = logging.getLogger("app.main")

# 日志系统必须显式初始化：`app` logger 默认没有任何 handler，
# 不初始化就只剩 Python 的 lastResort（WARNING 以上），INFO 级运行日志
# （启动校准、调度器、Agent 轨迹）全部丢失，也不会生成 data/logs/app.log。
try:
    from app.core.logging import configure_logging

    configure_logging()
except Exception as _exc:  # noqa: BLE001 - 日志不可用不能拖垮启动
    logging.getLogger(__name__).warning("日志系统初始化失败：%s", _exc)

# ---------------------------------------------------------------------------
# 中间件：traceId 贯穿 + 访问日志
# ---------------------------------------------------------------------------
class TraceIdMiddleware(BaseHTTPMiddleware):
    """为每个请求生成/透传 traceId，并写入响应头与日志。"""

    async def dispatch(self, request: Request, call_next):  # noqa: ANN001
        trace_id = request.headers.get("x-trace-id") or new_trace_id()
        set_trace_id(trace_id)
        started = time.perf_counter()
        response = await call_next(request)
        duration_ms = int((time.perf_counter() - started) * 1000)
        response.headers["X-Trace-Id"] = trace_id
        response.headers["X-Response-Time-Ms"] = str(duration_ms)
        # 业务日志（静态资源/文档不记）
        path = request.url.path
        if not path.startswith(("/docs", "/redoc", "/openapi.json", "/static")):
            logger.info(
                "%s %s -> %s | %dms | trace=%s",
                request.method,
                path,
                getattr(response, "status_code", "-"),
                duration_ms,
                trace_id,
            )
        return response


# ---------------------------------------------------------------------------
# 限流中间件（若 core/limiter.py 已提供则复用，否则内置轻量实现）
# ---------------------------------------------------------------------------
class _FallbackRateLimitMiddleware(BaseHTTPMiddleware):
    """内存滑动窗口限流（兜底实现）。

    配置：``RATE_LIMIT_ENABLED / RATE_LIMIT_REQUESTS / RATE_LIMIT_WINDOW_SECONDS / RATE_LIMIT_WHITELIST``
    """

    def __init__(self, app, requests: int = 300, window: int = 60, whitelist: list[str] | None = None) -> None:
        super().__init__(app)
        self.requests = int(requests)
        self.window = int(window)
        self.whitelist = tuple(whitelist or ())
        self._hits: Dict[str, list[float]] = {}

    async def dispatch(self, request: Request, call_next):  # noqa: ANN001
        path = request.url.path
        if not settings.RATE_LIMIT_ENABLED or any(path.startswith(p) for p in self.whitelist):
            return await call_next(request)
        forwarded = request.headers.get("x-forwarded-for") or ""
        client = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")
        key = f"{client}|{path.split('/')[3] if len(path.split('/')) > 3 else path}"
        now = time.time()
        bucket = [t for t in self._hits.get(key, []) if now - t < self.window]
        if len(bucket) >= self.requests:
            body = {
                "code": "RATE_LIMITED",
                "message": "请求过于频繁，请稍后重试",
                "data": None,
                "traceId": request.headers.get("x-trace-id") or new_trace_id(),
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
            return JSONResponse(status_code=429, content=body, headers={"Retry-After": str(self.window)})
        bucket.append(now)
        self._hits[key] = bucket
        return await call_next(request)


def _build_rate_limit_middleware(app: FastAPI) -> None:
    """优先使用 core.limiter 的实现，缺失时退回内置实现。"""
    try:
        from app.core import limiter as limiter_module  # type: ignore

        register = getattr(limiter_module, "register_rate_limit_middleware", None) or getattr(
            limiter_module, "install", None
        )
        if callable(register):
            register(app)
            logger.info("已启用 app.core.limiter 限流中间件")
            return
        middleware_cls = getattr(limiter_module, "RateLimitMiddleware", None)
        if middleware_cls is not None:
            app.add_middleware(middleware_cls)
            logger.info("已启用 app.core.limiter.RateLimitMiddleware")
            return
    except Exception as exc:  # noqa: BLE001 - limiter 未就绪
        logger.info("app.core.limiter 不可用，使用内置限流：%s", exc)
    app.add_middleware(
        _FallbackRateLimitMiddleware,
        requests=int(settings.RATE_LIMIT_REQUESTS),
        window=int(settings.RATE_LIMIT_WINDOW_SECONDS),
        whitelist=settings.rate_limit_whitelist,
    )


# ---------------------------------------------------------------------------
# lifespan：建表 + 种子
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """应用启动/关闭钩子。"""
    logger.info("=" * 68)
    logger.info("%s v%s 启动中（env=%s）", settings.APP_NAME, settings.APP_VERSION, settings.ENV)

    # 生产环境：弱密钥、CORS *、演示种子、空库回落 SQLite，一律拒绝启动。
    assert_runtime_config(settings)

    _secret = (settings.SECRET_KEY or "").strip()
    if not is_production(settings.ENV) and (len(_secret) < 32 or _secret == REJECTED_SECRET):
        logger.warning(
            "⚠️ SECRET_KEY 未设置、太短或仍是已知弱口令（仅限本地开发）："
            "任何人可伪造登录令牌。请在 .env 设置强随机 SECRET_KEY（≥32 位）"
        )

    try:
        from app.db.base import init_db
        from app.models import ALL_MODELS

        await init_db()
        logger.info("数据库初始化完成，模型 %d 张表", len({m.__tablename__ for m in ALL_MODELS}))
    except Exception as exc:  # noqa: BLE001
        logger.error("数据库初始化失败：%s", exc, exc_info=True)
        if is_production(settings.ENV):
            raise

    # 种子数据（若 backend-core 已提供 app.db.seed）
    try:
        from app.db import seed as seed_module  # type: ignore

        runner = getattr(seed_module, "seed_all", None) or getattr(seed_module, "main", None) or getattr(
            seed_module, "run", None
        )
        # 内网自建/演示部署可能需要在生产模式灌一次演示数据（登录页就印着这些账号）。
        # 默认仍禁止；只有显式 SEED_ENABLED=true 且 ALLOW_SEED_IN_PROD=true 才放行。
        allow_seed_in_prod = str(os.environ.get("ALLOW_SEED_IN_PROD", "") or "").strip().lower() in (
            "1", "true", "yes",
        )
        seed_allowed = settings.SEED_ENABLED and (
            not is_production(settings.ENV) or allow_seed_in_prod
        )
        if callable(runner) and seed_allowed:
            from app.db.base import AsyncSessionLocal

            async with AsyncSessionLocal() as session:
                try:
                    if runner is seed_module.seed_all:
                        # seed_all(db) 需要会话
                        await runner(session)
                    else:
                        result = runner()
                        if hasattr(result, "__await__"):
                            await result
                finally:
                    await session.rollback()
            logger.info("种子数据检查完成")

        # 向量库校准（清孤儿 + 补缺失，保证 RAG 检索与引用外键一致）
        try:
            from app.ai.rag import ensure_indexed
            from app.db.base import AsyncSessionLocal

            async with AsyncSessionLocal() as session:
                stat = await ensure_indexed(session)
                await session.commit()
            logger.info("向量库校准完成：%s", stat)
        except Exception as exc:  # noqa: BLE001
            logger.warning("向量库校准失败（忽略）：%s", exc)

        # 人才画像向量索引：查重与岗位语义匹配都靠它，集合空了这些功能等于没有
        try:
            from app.ai.talent_index import ensure_talent_indexed
            from app.db.base import AsyncSessionLocal

            async with AsyncSessionLocal() as session:
                stat = await ensure_talent_indexed(session)
                await session.commit()
            logger.info("人才画像索引校准完成：%s", stat)
        except Exception as exc:  # noqa: BLE001
            logger.warning("人才画像索引校准失败（忽略）：%s", exc)
    except ModuleNotFoundError:
        logger.info("未发现 app.db.seed，跳过种子数据")
    except Exception as exc:  # noqa: BLE001
        logger.warning("种子数据执行失败（忽略）：%s", exc)

    # 演示账号登录保活只在本地开发、且允许种子时启动。生产环境没有演示账号。
    # PBKDF2 冷登录 ~400ms，缓存 TTL 120s——闲置两分钟后切换又得付一次冷启动。
    # 这里每 60 秒把 4 个演示账号重验一遍（≈单核 2.7%），保证「任何时候切换都 <200ms」。
    # 演示账号密码本就印在登录页，保活只是提前跑校验——不动任何账号的迭代参数。
    _dev_env = str(settings.ENV).strip().lower() in ("dev", "development", "local")
    try:
        if _dev_env and settings.SEED_ENABLED:
            import threading

            from app.db.seed import USERS as _DEMO_USERS

            def _demo_login_keepwarm() -> None:
                import asyncio
                import time as _time

                from sqlalchemy import select

                from app.core.security import verify_password
                from app.db.base import AsyncSessionLocal
                from app.models import User

                async def _once() -> int:
                    warmed = 0
                    async with AsyncSessionLocal() as db:
                        for item in _DEMO_USERS:
                            try:
                                row = (
                                    await db.execute(select(User).where(User.username == item["username"]))
                                ).scalar_one_or_none()
                                if row is None or row.is_deleted:
                                    continue
                                if verify_password(item["password"], row.password_hash or ""):
                                    warmed += 1
                            except Exception:  # noqa: BLE001 - 单个账号失败不影响其他
                                continue
                    return warmed

                first = True
                while True:
                    try:
                        n = asyncio.run(_once())
                        if first:
                            logger.info("演示账号登录保活启动（%d 个账号，每 60s 刷新）", n)
                            first = False
                    except Exception as exc:  # noqa: BLE001
                        logger.info("演示账号保活失败（忽略，下次重试）：%s", exc)
                    _time.sleep(60)

            threading.Thread(
                target=_demo_login_keepwarm, name="demo-login-keepwarm", daemon=True
            ).start()
    except Exception as exc:  # noqa: BLE001
        logger.info("演示账号保活未启动（忽略）：%s", exc)

    logger.info("服务已就绪：http://%s:%s%s", settings.HOST, settings.PORT, settings.DOCS_URL)
    logger.info("=" * 68)

    # 业务调度器：超时提醒 / 异常答题 / 补考 / 学习预警 / 复测，全靠它推进
    try:
        from app.services import scheduler

        scheduler.start()
    except Exception as exc:  # noqa: BLE001 - 调度器起不来不阻断服务
        logger.warning("调度器启动失败（忽略）：%s", exc)

    yield
    # ---------------- 关闭 ----------------
    try:
        from app.services import scheduler

        await scheduler.stop()
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.db.base import dispose_engines

        await dispose_engines()
        logger.info("数据库连接池已释放")
    except Exception as exc:  # noqa: BLE001
        logger.warning("释放数据库连接失败：%s", exc)


# ---------------------------------------------------------------------------
# 应用工厂
# ---------------------------------------------------------------------------
def create_app() -> FastAPI:
    """创建并装配 FastAPI 应用。"""
    prod = is_production(settings.ENV)
    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=settings.APP_DESCRIPTION,
        docs_url=None if prod else settings.DOCS_URL,
        redoc_url=None if prod else "/redoc",
        openapi_url=None if prod else "/openapi.json",
        lifespan=lifespan,
        swagger_ui_parameters={"defaultModelsExpandDepth": -1, "docExpansion": "none"},
    )

    # 1) CORS（最外层，先于业务中间件）
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Trace-Id", "X-Response-Time-Ms", "Content-Disposition"],
        max_age=600,
    )

    # 2) traceId
    application.add_middleware(TraceIdMiddleware)

    # 3) 限流（后加的先执行 => 限流在 traceId 之后）
    _build_rate_limit_middleware(application)

    # 4) 统一异常处理器
    register_exception_handlers(application)

    # 5) 健康检查
    @application.get("/health", tags=["系统"], summary="健康检查")
    async def health() -> Dict[str, Any]:
        """探活：返回服务状态、数据库连通性、模型/路由统计。"""
        db_ok = False
        try:
            from app.db.base import healthcheck

            db_ok = await healthcheck()
        except Exception:  # noqa: BLE001
            db_ok = False
        return ok(
            {
                "status": "ok",
                "app": settings.APP_NAME,
                "version": settings.APP_VERSION,
                "env": settings.ENV,
                "db": "up" if db_ok else "down",
                "routes": len(application.routes),
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
        )

    @application.get("/readyz", tags=["系统"], summary="就绪检查")
    async def readyz() -> JSONResponse:
        """数据库不可用时返回 503。进程活着但库挂了，不能算就绪。"""
        db_ok = False
        try:
            from app.db.base import healthcheck

            db_ok = await healthcheck()
        except Exception:  # noqa: BLE001
            db_ok = False
        body = ok(
            {
                "status": "ready" if db_ok else "not_ready",
                "db": "up" if db_ok else "down",
            }
        )
        return JSONResponse(status_code=200 if db_ok else 503, content=body)

    # 6) 业务路由
    from app.api.v1.router import api_router

    application.include_router(api_router, prefix=settings.API_V1_PREFIX)

    # 7) 根路径提示
    @application.get("/", include_in_schema=False)
    async def root() -> Dict[str, Any]:
        return ok(
            {
                "name": settings.APP_NAME,
                "version": settings.APP_VERSION,
                "docs": settings.DOCS_URL,
                "api": settings.API_V1_PREFIX,
            }
        )

    return application


#: 全局应用实例（uvicorn 入口：``app.main:app``）
app: FastAPI = create_app()

__all__ = ["app", "create_app"]

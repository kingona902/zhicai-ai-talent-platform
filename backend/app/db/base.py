# -*- coding: utf-8 -*-
"""数据库引擎与建表（SQLAlchemy 2.0 异步）。

双库架构
--------
* **主库（业务库）**：``DATABASE_URL_MAIN``
  本地默认 ``sqlite+aiosqlite:///backend/data/app.db``；
  生产 MySQL：``mysql+aiomysql://user:pwd@host:3306/talent?charset=utf8mb4``
  （PyMySQL 同步驱动亦可：``mysql+pymysql://`` 配合 `create_async_engine` 之外的同步会话，
   本实现统一走异步驱动，推荐 aiomysql / asyncmy）。

* **分析库**：``DATABASE_URL_ANALYTICS``
  生产 PgSQL：``postgresql+asyncpg://user:pwd@host:5432/talent_analytics``；
  未配置时回退到主库（保证本地零依赖可运行）。

统一约束：所有建表/查询均通过 ORM 元数据与 ``select()`` 表达，**业务代码严禁裸 SQL**。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, AsyncIterator, Optional

from sqlalchemy import event, inspect, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import DATA_DIR, assert_runtime_config, settings

# 生产环境在创建引擎之前拒绝弱配置，避免先去加载 MySQL 驱动、把真正的原因淹没掉。
assert_runtime_config(settings)
from app.models import ALL_MODELS, ANALYTICS_MODELS, MAIN_MODELS, Base, metadata_obj
from app.models.analytics import (  # noqa: F401 - 确保分析库模型被注册到元数据
    AggKpiDaily,
    DimDate,
    DimDepartment,
    DimEmployee,
    DimPosition,
    FactAssessmentScore,
    FactLearningProgress,
    FactRecruitFunnel,
    FactTalentFlow,
    FactTalentMetric,
)

logger = logging.getLogger("app.db")

# 确保数据目录存在（SQLite 文件路径依赖）
DATA_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# 引擎构造
# ---------------------------------------------------------------------------
def _engine_kwargs(url: str) -> dict[str, Any]:
    """按数据库类型返回差异化引擎参数（SQLite 不支持连接池大小）。"""
    common: dict[str, Any] = {"echo": bool(settings.DB_ECHO), "future": True, "pool_pre_ping": bool(settings.DB_POOL_PRE_PING)}
    if url.startswith("sqlite"):
        # SQLite：使用默认连接池，禁用 pool_size 相关参数
        return common
    return {
        **common,
        "pool_size": int(settings.DB_POOL_SIZE),
        "max_overflow": int(settings.DB_MAX_OVERFLOW),
        "pool_recycle": int(settings.DB_POOL_RECYCLE),
    }


def _create_engine(url: str) -> AsyncEngine:
    """创建异步引擎，并为 SQLite 注入必要 PRAGMA。"""
    engine = create_async_engine(url, **_engine_kwargs(url))
    if url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragma(dbapi_conn, _record):  # pragma: no cover - 驱动回调
            """SQLite 连接初始化：开启外键约束、WAL 日志、合理超时。"""
            cursor = dbapi_conn.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA busy_timeout=8000")
            finally:
                cursor.close()

    return engine


#: 业务主库引擎（MySQL / SQLite）；.env 留空时自动回落 SQLite
engine: AsyncEngine = _create_engine(settings.effective_main_url)

#: 分析库引擎（PgSQL；未配置时与主库同源）
analytics_engine: AsyncEngine = (
    engine
    if settings.effective_analytics_url == settings.effective_main_url
    else _create_engine(settings.effective_analytics_url)
)

#: 主库会话工厂
AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)

#: 分析库会话工厂
AnalyticsSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=analytics_engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


# ---------------------------------------------------------------------------
# 会话依赖
# ---------------------------------------------------------------------------
async def get_session() -> AsyncIterator[AsyncSession]:
    """获取主库会话（FastAPI 依赖注入用，自动提交/回滚/关闭）。

    用法::

        @router.get("/x")
        async def handler(db: AsyncSession = Depends(get_session)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_analytics_session() -> AsyncIterator[AsyncSession]:
    """获取分析库会话（NL2SQL / 报表分析用，只读为主）。"""
    async with AnalyticsSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


# ---------------------------------------------------------------------------
# 建表
# ---------------------------------------------------------------------------
#: 后加的列：``create_all`` 只建新表，**不会**给已存在的表补列。
#: 每项 ``(表名, 列名, 列定义)``，启动时按需 ALTER，已存在则跳过。
_ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("questions", "source_paper", "VARCHAR(128)"),
    ("job_requirements", "match_rules", "TEXT"),
    ("users", "must_change_password", "BOOLEAN NOT NULL DEFAULT 0"),
    ("assessment_reports", "followup_json", "TEXT"),
)


async def _ensure_columns(conn) -> None:
    """给已存在的表补上后加的列（幂等）。"""
    for table, column, ddl in _ADDED_COLUMNS:
        try:
            existing = await conn.run_sync(
                lambda sync_conn, t=table: {c["name"] for c in inspect(sync_conn).get_columns(t)}
            )
        except Exception:  # noqa: BLE001 - 表还不存在时交给 create_all
            continue
        if column in existing:
            continue
        await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        logger.info("补列：%s.%s", table, column)


def migration_targets(main_url: str, analytics_url: str, create_analytics: bool = True) -> list[str]:
    """主库必迁。分析库地址不同时再迁一次，避免生产启动留下空的分析库。"""
    targets = [main_url]
    other = (analytics_url or "").strip()
    if create_analytics and other and other != main_url:
        targets.append(other)
    return targets


def alembic_upgrade(url: str | None = None) -> None:
    """生产启动只跑迁移。URL 保持应用正在用的驱动，不改写成 pymysql / psycopg。"""
    import os

    from alembic import command
    from alembic.config import Config

    from app.core.config import BACKEND_DIR, settings

    target = (url or settings.effective_main_url).strip()
    os.environ["ALEMBIC_DATABASE_URL"] = target
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", target.replace("%", "%%"))
    command.upgrade(cfg, "head")


async def init_db(create_analytics: bool = True) -> None:
    """创建全部数据表（幂等，已存在则跳过），并补齐后加的列。

    开发 / 测试继续 ``create_all``，空库即可启动。
    生产只执行 ``alembic upgrade head``。

    Args:
        create_analytics: 是否同时创建分析库表。当分析库与主库同源时自动合并执行。
    """
    from app.core.config import is_production, settings

    if is_production(settings.ENV):
        for target in migration_targets(
            settings.effective_main_url,
            settings.effective_analytics_url,
            create_analytics,
        ):
            await asyncio.to_thread(alembic_upgrade, target)
            logger.info("已执行 alembic upgrade head：%s", target.split("@")[-1])
        return

    async with engine.begin() as conn:
        # run_sync 内部使用 ORM 元数据生成 DDL，等价于 Base.metadata.create_all
        await conn.run_sync(metadata_obj.create_all)
        await _ensure_columns(conn)
    logger.info("主库建表完成：%d 张表", len(metadata_obj.tables))

    if create_analytics and analytics_engine is not engine:
        async with analytics_engine.begin() as conn:
            await conn.run_sync(metadata_obj.create_all)
            await _ensure_columns(conn)
        logger.info("分析库建表完成")


async def drop_all(confirm: bool = False) -> None:
    """危险操作：删除全部表（仅开发/测试使用）。"""
    if not confirm:
        raise RuntimeError("drop_all 需要显式 confirm=True")
    async with engine.begin() as conn:
        await conn.run_sync(metadata_obj.drop_all)
    if analytics_engine is not engine:
        async with analytics_engine.begin() as conn:
            await conn.run_sync(metadata_obj.drop_all)
    logger.warning("全部数据表已删除")


async def healthcheck() -> bool:
    """数据库连通性检查（ORM 表达式，非裸 SQL）。"""
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("数据库健康检查失败：%s", exc)
        return False


async def dispose_engines() -> None:
    """释放连接池（应用关闭钩子调用）。"""
    await engine.dispose()
    if analytics_engine is not engine:
        await analytics_engine.dispose()


def table_names() -> list[str]:
    """获取元数据中已注册的全部表名（按搭建顺序）。"""
    return sorted(metadata_obj.tables.keys())


def main_table_names() -> list[str]:
    """主库表名清单。"""
    return sorted({m.__tablename__ for m in MAIN_MODELS})


def analytics_table_names() -> list[str]:
    """分析库表名清单。"""
    return sorted({m.__tablename__ for m in ANALYTICS_MODELS})


__all__ = [
    "Base",
    "engine",
    "analytics_engine",
    "AsyncSessionLocal",
    "AnalyticsSessionLocal",
    "get_session",
    "get_analytics_session",
    "init_db",
    "drop_all",
    "healthcheck",
    "dispose_engines",
    "table_names",
    "main_table_names",
    "analytics_table_names",
    "ALL_MODELS",
]

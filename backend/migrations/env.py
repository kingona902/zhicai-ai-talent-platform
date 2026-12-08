# -*- coding: utf-8 -*-
"""Alembic 环境。沿用应用的数据库 URL，不把异步驱动换成另一套同步驱动。"""

from __future__ import annotations

import asyncio
import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import settings
from app.models.base import metadata_obj

import app.models  # noqa: F401  注册全部表

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = metadata_obj


def _url() -> str:
    return (os.environ.get("ALEMBIC_DATABASE_URL") or settings.effective_main_url).strip()


def _async_url(url: str) -> bool:
    return url.startswith("sqlite+aiosqlite") or "+aio" in url or "+asyncpg" in url


config.set_main_option("sqlalchemy.url", _url().replace("%", "%%"))


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def _run_with_connection(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _url()
    if _async_url(url):
        async def _run() -> None:
            connectable = create_async_engine(url, poolclass=pool.NullPool)
            async with connectable.connect() as connection:
                await connection.run_sync(_run_with_connection)
            await connectable.dispose()

        asyncio.run(_run())
        return
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        _run_with_connection(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

# -*- coding: utf-8 -*-
"""开发辅助：统计各表行数，确认种子数据是否已灌入。"""
from __future__ import annotations

import asyncio
import sys

from sqlalchemy import func, select

from app.db.base import AsyncSessionLocal
from app.models import ALL_MODELS


async def main() -> None:
    async with AsyncSessionLocal() as db:
        for model in ALL_MODELS:
            try:
                total = (await db.execute(select(func.count()).select_from(model))).scalar_one()
            except Exception as exc:  # noqa: BLE001
                total = f"ERR {type(exc).__name__}"
            sys.stdout.write(f"{model.__tablename__}: {total}\n")
        # 账号
        from app.models import User

        rows = (await db.execute(select(User.id, User.username, User.real_name, User.status))).all()
        sys.stdout.write("\nUSERS:\n")
        for r in rows:
            sys.stdout.write(f"  {r}\n")


asyncio.run(main())

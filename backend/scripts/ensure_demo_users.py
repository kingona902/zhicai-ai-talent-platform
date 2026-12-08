# -*- coding: utf-8 -*-
"""为新增的 hrbp 角色创建演示账号（幂等）。

    python scripts/ensure_demo_users.py
"""

from __future__ import annotations

import asyncio
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

from sqlalchemy import select

from app.core.security import hash_password
from app.db.base import AsyncSessionLocal
from app.models import Role, User
from app.models.user import user_roles

#: (username, password, real_name, role_code, dept_id, employee_id, status)
DEMO_USERS = [
    ("hrbp", "Hrbp@2026", "周敏（HRBP）", "hrbp", 3, 3, "active"),
]


async def main() -> int:
    async with AsyncSessionLocal() as db:
        roles = {r.code: r for r in (await db.execute(select(Role))).scalars().all()}

        for username, pwd, real_name, role_code, dept_id, emp_id, status in DEMO_USERS:
            role = roles.get(role_code)
            if role is None:
                print(f"✗ 角色不存在：{role_code}（先跑 rebuild_permissions_v2.py）")
                return 1

            user = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
            if user is None:
                user = User(
                    username=username,
                    password_hash=hash_password(pwd),
                    real_name=real_name,
                    status=status,
                    is_superuser=False,
                    dept_id=dept_id,
                    employee_id=emp_id,
                    email=f"{username}@example.local",
                )
                db.add(user)
                await db.flush()
                action = "created"
            else:
                user.password_hash = hash_password(pwd)
                user.real_name = real_name
                user.dept_id = dept_id
                user.employee_id = emp_id
                user.status = status
                action = "updated"

            # 绑定角色（先清后建，避免重复）
            await db.execute(user_roles.delete().where(user_roles.c.user_id == user.id))
            await db.execute(user_roles.insert().values(user_id=user.id, role_id=role.id))

            print(f"✓ {username:10s} / {pwd:14s} 角色={role_code:9s} "
                  f"部门={dept_id} 绑定人才={emp_id}（{action}）")

        await db.commit()

    print("\n完成。演示账号：")
    for username, pwd, real_name, role_code, *_ in DEMO_USERS:
        print(f"  {username:9s} / {pwd:14s} {real_name}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
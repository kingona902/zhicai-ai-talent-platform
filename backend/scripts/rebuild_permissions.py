# -*- coding: utf-8 -*-
"""按决策重建角色权限映射（幂等）。

决策（2026-10-20，用户拍板）
---------------------------
1. **admin 只管系统 + AI**：取消超级管理员特权，权限表成为唯一事实来源。
   保留：``ai:admin`` ``system:config`` ``system:log``（系统治理）
        ``talent:read`` ``kb:read`` ``org:read``（方案 a：运维可读，便于排障）
2. **manager 安全优先**：收回 ``data:query`` 与 ``report:export``
   （自然语言问数能挖出全量数据，危险度高于导出），仅保留只读。
3. employee 保持现状（6 个权限，无问数）。
4. hr 保持现状（19 个业务权限，独占业务执行权）。

执行：
    cd backend
    python scripts/rebuild_permissions.py
"""

from __future__ import annotations

import asyncio
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import AsyncSessionLocal
from app.models import Permission, Role, User
from app.models.user import role_permissions

# ---------------------------------------------------------------------------
# 目标权限矩阵
# ---------------------------------------------------------------------------
ADMIN_PERMS = [
    # 系统治理
    "system:config",
    "system:log",
    "ai:admin",
    # 运维可读（方案 a）
    "talent:read",
    "kb:read",
    "org:read",
]

HR_PERMS = [
    "talent:read", "talent:write", "talent:manage", "talent:export",
    "assess:read", "assess:manage",
    "match:read", "match:manage",
    "train:read", "train:manage",
    "kb:read", "kb:manage",
    "ai:use",
    "data:query",
    "report:read", "report:export",
    "org:read", "org:manage",
    "system:log",
]

MANAGER_PERMS = [
    # 安全优先：收回 data:query / report:export
    "talent:read",
    "assess:read",
    "match:read",
    "train:read",
    "kb:read",
    "ai:use",
    "report:read",
    "org:read",
]

EMPLOYEE_PERMS = [
    "talent:read",
    "assess:read",
    "train:read",
    "kb:read",
    "ai:use",
    "report:read",
]

TARGET = {
    "admin": ADMIN_PERMS,
    "hr": HR_PERMS,
    "manager": MANAGER_PERMS,
    "employee": EMPLOYEE_PERMS,
}


async def main() -> int:
    async with AsyncSessionLocal() as db:
        perms = (await db.execute(select(Permission))).scalars().all()
        by_code = {p.code: p.id for p in perms}
        missing = [
            c
            for codes in TARGET.values()
            for c in codes
            if c not in by_code
        ]
        if missing:
            print("✗ 权限表中缺少以下权限点，无法重建：", missing)
            return 1

        roles = (await db.execute(select(Role))).scalars().all()
        role_by_code = {r.code: r for r in roles}

        print("=" * 62)
        print("角色权限重建")
        print("=" * 62)

        for code, want in TARGET.items():
            role = role_by_code.get(code)
            if role is None:
                print(f"  ! 角色 {code} 不存在，跳过")
                continue

            current = set(
                (
                    await db.execute(
                        select(role_permissions.c.permission_id).where(
                            role_permissions.c.role_id == role.id
                        )
                    )
                ).scalars().all()
            )
            want_ids = {by_code[c] for c in want}

            to_add = want_ids - current
            to_del = current - want_ids

            for pid in to_del:
                await db.execute(
                    delete(role_permissions).where(
                        role_permissions.c.role_id == role.id,
                        role_permissions.c.permission_id == pid,
                    )
                )
            for pid in to_add:
                db.add({"role_id": role.id, "permission_id": pid})

            code_to_pid = {v: k for k, v in by_code.items()}
            print(f"\n  {role.code}（{role.name}）data_scope={role.data_scope}")
            print(f"    保留 {len(want)} 项"
                  + (f"，移除 {sorted(code_to_pid[p] for p in to_del)}" if to_del else "")
                  + (f"，新增 {sorted(code_to_pid[p] for p in to_add)}" if to_add else ""))

        # 决策 1：取消 admin 的超级管理员特权
        admin_user = (
            await db.execute(select(User).where(User.username == "admin"))
        ).scalar_one_or_none()
        if admin_user is not None and admin_user.is_superuser:
            admin_user.is_superuser = False
            print("\n  ✓ admin.is_superuser 已改为 False（权限表成为唯一事实来源）")

        await db.commit()

        # 回读校验
        print("\n" + "=" * 62)
        print("重建后校验")
        print("=" * 62)
        for code in TARGET:
            role = role_by_code[code]
            ids = (
                await db.execute(
                    select(role_permissions.c.permission_id).where(
                        role_permissions.c.role_id == role.id
                    )
                )
            ).scalars().all()
            code_to_pid = {v: k for k, v in by_code.items()}
            print(f"  {code:<10} {len(ids):>2} 项  {', '.join(sorted(code_to_pid[i] for i in ids))}")

        print("\n完成。")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
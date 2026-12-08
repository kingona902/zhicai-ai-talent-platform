# -*- coding: utf-8 -*-
"""权限体系 v2：按真实业务场景修订权责划分。

背景
----
第一版权限按「HR 是业务唯一执行者」设计，导致：

1. **manager 什么都不能做** —— 新员工入职补岗位信息、发起转正评估、
   给下属安排培训，全都要找 HR；而 line manager 才是团队人事第一责任人。
2. **manager 看不到跨部门人才** —— 关键岗位招聘、继任盘点需要横向找人，
   但 ``data_scope=dept`` 把他锁在本部门。
3. **admin 权限过窄且没有应急兜底** —— 取消超管后无人能应急处理，
   且 admin 误配无备份可恢复。
4. **HR 权限过载且无部门边界** —— 多人共用的 HR 专员账号都能改全公司，
   误操作与交接风险高；也支持不了「HRBP 只管对接部门」的分工。
5. **employee 的 report:read 业务价值为零**（只看自己），
   反而缺了「看自己晋升通道」这个真实需求。

本次修订
--------
=========  ======================================================
问题       解决方式
=========  ======================================================
1        manager 新增 ``talent:write`` / ``assess:manage`` /
         ``train:manage``，全部受 ``data_scope=dept`` 限制
          （能管兵，但动不了别的部门）
2        新增权限点 ``talent:pool_read``：只读全公司人才池
         （姓名/部门/岗位/职级/技能），**脱敏**（无薪资/绩效/测评/潜力）
3        新增权限点 ``system:breakglass`` + ``emergency`` 应急账号
         （默认禁用，需显式启用；仅授予系统/AI 治理权限）
4        新增角色 ``hrbp``：HR 全量业务权限 + ``data_scope=dept``
5        employee 去掉 ``report:read``，改为 ``org:read``
          （能看职级体系与晋升通道）
=========  ======================================================

用法::

    # 1) 先停后端（重要：运行中改库会因身份缓存导致校验不一致）
    # 2) python scripts/rebuild_permissions.py --v2
    # 3) 重启后端
"""

from __future__ import annotations

import asyncio
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import AsyncSessionLocal
from app.models import Permission, Role, User
from app.models.user import role_permissions
from app.core.security import hash_password

# ---------------------------------------------------------------------------
# 新增权限点
# ---------------------------------------------------------------------------
NEW_PERMISSIONS = [
    # (code, name, resource, action, module)
    ("talent:pool_read", "查看全公司人才池（脱敏）", "talent", "pool_read", "talent"),
    ("system:breakglass", "应急治理（break-glass）", "system", "breakglass", "system"),
]

# ---------------------------------------------------------------------------
# 角色权限矩阵（v2）
# ---------------------------------------------------------------------------
#: 系统治理：AI 中台 + 系统配置 + 日志 + 应急
GOV_PERMS = [
    "system:config", "system:log", "ai:admin", "system:breakglass",
    # 运维只读（便于排障，不参与业务）
    "talent:read", "kb:read", "org:read",
]

#: HR 专员：全业务 + 全公司数据
HR_PERMS = [
    "talent:read", "talent:write", "talent:manage", "talent:export", "talent:pool_read",
    "assess:read", "assess:manage",
    "match:read", "match:manage",
    "train:read", "train:manage",
    "kb:read", "kb:manage",
    "ai:use",
    "data:query", "report:read", "report:export",
    "org:read", "org:manage",
    "system:log",
]

#: HRBP：业务权限同 HR，但数据范围限本部门
HRBP_PERMS = [p for p in HR_PERMS if p != "report:export"] + ["report:export"]

#: 部门管理者：能管兵（本部门范围内可写），横向可查人才池
MANAGER_PERMS = [
    # 本部门内可写（范围由 data_scope=dept 限制）
    "talent:read", "talent:write",
    "assess:read", "assess:manage",
    "match:read",
    "train:read", "train:manage",
    # 跨部门只读人才池（脱敏）
    "talent:pool_read",
    # 只读与工具
    "kb:read", "ai:use", "org:read", "report:read",
]

#: 普通员工：v3 收敛 —— 只做「答题 + 学课 + 查制度 + 看自己档案」
#: 取舍：去掉 org:read（看晋升通道属管理诉求，员工不需要），
#:      去掉 report:read（只能看自己报表，价值为零）。
#:      保留 kb:read + ai:use：查制度是高频真实需求，且只读无越权风险。
EMPLOYEE_PERMS = [
    "talent:read",      # 看自己的档案
    "assess:read",      # 看自己的测评任务与结果
    "train:read",       # 看自己的学习任务
    "kb:read",          # 查制度（问 AI）
    "ai:use",           # 用 AI 问答
]

TARGET = {
    "admin": GOV_PERMS,
    "hr": HR_PERMS,
    "hrbp": HRBP_PERMS,
    "manager": MANAGER_PERMS,
    "employee": EMPLOYEE_PERMS,
}

DATA_SCOPE = {
    "admin": "all",
    "hr": "all",
    "hrbp": "dept",
    "manager": "dept",
    "employee": "self",
}

ROLE_META = {
    "hrbp": {
        "name": "HRBP（人力资源业务伙伴）",
        "description": "业务权限同 HR 专员，但数据范围限于所对接部门（data_scope=dept），"
                       "支持按部门分工、降低误操作面。",
    },
}


async def ensure_permissions(db: AsyncSession) -> int:
    """补充新增权限点（幂等）。"""
    existing = {p.code: p for p in (await db.execute(select(Permission))).scalars().all()}
    added = 0
    for code, name, resource, action, module in NEW_PERMISSIONS:
        if code in existing:
            continue
        db.add(Permission(code=code, name=name, resource=resource,
                          action=action, module=module,
                          description=name, is_builtin=True))
        added += 1
    if added:
        await db.flush()
    return added


async def ensure_role(db: AsyncSession, code: str) -> Role:
    role = (await db.execute(select(Role).where(Role.code == code))).scalar_one_or_none()
    if role is None:
        meta = ROLE_META.get(code, {})
        role = Role(
            code=code,
            name=meta.get("name", code),
            description=meta.get("description", ""),
            data_scope=DATA_SCOPE.get(code, "self"),
            status="enabled",
        )
        db.add(role)
        await db.flush()
    return role


async def ensure_emergency_account(db: AsyncSession) -> str:
    """应急账号（默认禁用）。"""
    name = "emergency"
    user = (await db.execute(select(User).where(User.username == name))).scalar_one_or_none()
    if user is None:
        user = User(
            username=name,
            password_hash=hash_password("Emergency@2026"),
            real_name="应急治理账号",
            status="disabled",  # 默认禁用，需显式启用
            is_superuser=False,
            email="emergency@example.local",
        )
        db.add(user)
        await db.flush()
        return "created"
    return "exists"


async def main() -> int:
    async with AsyncSessionLocal() as db:
        print("=" * 64)
        print("权限体系 v2 重建（真实业务场景修订）")
        print("=" * 64)

        # 1) 新增权限点
        added = await ensure_permissions(db)
        print(f"\n[1] 新增权限点：{added} 个")
        for code, *_ in NEW_PERMISSIONS:
            print(f"    + {code}")

        # 2) 角色权限映射
        perms = {p.code: p.id for p in (await db.execute(select(Permission))).scalars().all()}
        missing = sorted({c for cs in TARGET.values() for c in cs if c not in perms})
        if missing:
            print(f"\n[✗] 缺少权限点，无法继续：{missing}")
            return 1

        print("\n[2] 角色权限重建")
        for code, want in TARGET.items():
            role = await ensure_role(db, code)
            # data_scope 同步
            role.data_scope = DATA_SCOPE[code]

            current = set(
                (await db.execute(
                    select(role_permissions.c.permission_id).where(role_permissions.c.role_id == role.id)
                )).scalars().all()
            )
            want_ids = {perms[c] for c in want}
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
                # 关联表用 Core insert（db.add 只接受 ORM 实例）
                await db.execute(
                    insert(role_permissions).values(role_id=role.id, permission_id=pid)
                )

            inv = {v: k for k, v in perms.items()}
            print(f"  {code:9s} scope={role.data_scope:5s} 保留 {len(want)} 项"
                  + (f"  移除 {sorted(inv[p] for p in to_del)}" if to_del else "")
                  + (f"  新增 {sorted(inv[p] for p in to_add)}" if to_add else ""))

        # 3) 应急账号
        act = await ensure_emergency_account(db)
        print(f"\n[3] 应急账号 emergency：{act}（默认 status=disabled，需显式启用）")

        await db.commit()

        # 回读校验
        print("\n" + "=" * 64)
        print("重建后校验")
        print("=" * 64)
        roles = (await db.execute(select(Role).where(Role.code.in_(list(TARGET))))).scalars().all()
        inv = {v: k for k, v in perms.items()}
        for r in sorted(roles, key=lambda x: list(TARGET).index(x.code)):
            ids = (await db.execute(
                select(role_permissions.c.permission_id).where(role_permissions.c.role_id == r.id)
            )).scalars().all()
            names = sorted(inv[i] for i in ids)
            print(f"  {r.code:9s} ({r.data_scope:4s}) {len(names):>2} 项")
            print(f"      {', '.join(names)}")

        print("\n完成。")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
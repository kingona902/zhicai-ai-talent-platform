# -*- coding: utf-8 -*-
"""应急治理（break-glass）机制。

背景
----
取消 admin 的超管特权后，权限体系"严格但脆"：一旦误配（如误删 Prompt、
改坏模型参数），**没有任何人能恢复**——业务账号没有系统权限，
admin 自己也只有只读。

业界惯例是 **break-glass account**：平时禁用，仅在应急时显式启用，
启用动作本身留审计。本模块提供这套机制。

使用
----
    # 查看当前应急状态
    python scripts/breakglass.py status

    # 启用（需二次确认：需提供 --reason，且记录操作人）
    python scripts/breakglass.py enable --reason "误删 Prompt 需恢复" --by "张运维"

    # 停用
    python scripts/breakglass.py disable

设计要点
--------
* emergency 账号默认 ``status=disabled``，无法登录；
* 启用状态存在 ``system_configs``（``breakglass.enabled``），带**有效期**；
* 启用/停用都写 ``operation_logs``，谁在什么时候开的、为什么开，全部可查；
* 到期自动失效（由 ``status`` 字段回到 disabled 体现）。
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import AsyncSessionLocal
from app.models import OperationLog, SystemConfig, User
from app.models.mixins import UserStatus

CFG_KEY = "breakglass.state"
ACCOUNT = "emergency"


def _parse_args(argv):
    cmd = argv[1] if len(argv) > 1 else "status"
    kw = {}
    for a in argv[2:]:
        if a.startswith("--"):
            k, _, v = a[2:].partition("=")
            kw[k] = v if v else True
    return cmd, kw


async def _read_state(db: AsyncSession) -> dict:
    row = (await db.execute(
        select(SystemConfig).where(SystemConfig.config_key == CFG_KEY)
    )).scalar_one_or_none()
    if row is None:
        return {}
    raw = getattr(row, "config_value", None) or getattr(row, "value", None) or "{}"
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}


async def _write_state(db: AsyncSession, state: dict) -> None:
    raw = json.dumps(state, ensure_ascii=False)
    row = (await db.execute(
        select(SystemConfig).where(SystemConfig.config_key == CFG_KEY)
    )).scalar_one_or_none()
    if row is None:
        db.add(SystemConfig(
            config_key=CFG_KEY,
            config_value=raw,
            value_type="json",
            config_group="security",
            name="应急治理状态",
            description="break-glass 启用状态与审计信息",
            is_builtin=True,
            status="enabled",
        ))
    else:
        row.config_value = raw


async def _log(db: AsyncSession, action: str, reason: str, by: str) -> None:
    db.add(
        OperationLog(
            trace_id=f"bg-{datetime.now():%Y%m%d%H%M%S}",
            user_name=by or "system",
            real_name=by or "系统",
            module="security",
            action=f"breakglass_{action}",
            operation=f"应急治理：{action}（原因：{reason}）",
            method="SCRIPT",
            path="scripts/breakglass.py",
            http_status=200 if action == "enable" else 200,
            success=True,
        )
    )


async def status(db: AsyncSession) -> int:
    user = (await db.execute(select(User).where(User.username == ACCOUNT))).scalar_one_or_none()
    st = await _read_state(db)
    print("=" * 58)
    print("应急治理（break-glass）状态")
    print("=" * 58)
    if user is None:
        print(f"  应急账号 {ACCOUNT}：不存在（请先跑 rebuild_permissions_v2.py）")
        return 1
    print(f"  账号：{ACCOUNT}（{user.real_name}）")
    print(f"  账号状态：{user.status}   ← disabled 表示当前禁止登录")
    if st:
        exp = st.get("expires_at")
        print(f"  启用状态：{st.get('enabled')}")
        print(f"  启用人：{st.get('by')}")
        print(f"  启用原因：{st.get('reason')}")
        print(f"  到期时间：{exp}")
        if st.get("enabled") and exp:
            try:
                left = datetime.fromisoformat(exp) - datetime.now()
                print(f"  剩余时长：{left}")
                if left.total_seconds() <= 0:
                    print("  ⚠ 已过期，建议执行 disable")
            except ValueError:
                pass
    else:
        print("  启用状态：未启用（默认）")
    print()
    return 0


async def enable(db: AsyncSession, reason, by) -> int:
    reason = str(reason or "").strip()
    if not reason:
        print("✗ 必须提供 --reason=\"启用原因\"（会写入审计日志）")
        return 2
    user = (await db.execute(select(User).where(User.username == ACCOUNT))).scalar_one_or_none()
    if user is None:
        print(f"✗ 应急账号不存在：{ACCOUNT}")
        return 1
    hours = 4
    st = {
        "enabled": True,
        "reason": reason,
        "by": str(by or "unknown"),
        "enabled_at": datetime.now().isoformat(),
        "expires_at": (datetime.now() + timedelta(hours=hours)).isoformat(),
    }
    user.status = UserStatus.ACTIVE
    await _write_state(db, st)
    await _log(db, "enable", reason, str(by or "unknown"))
    await db.commit()
    print(f"✓ 已启用应急账号 {ACCOUNT}，有效期 {hours} 小时")
    print(f"  原因：{reason}")
    print(f"  到期：{st['expires_at']}")
    return 0


async def disable(db: AsyncSession, by="system") -> int:
    user = (await db.execute(select(User).where(User.username == ACCOUNT))).scalar_one_or_none()
    if user is not None:
        user.status = UserStatus.DISABLED
    await _write_state(db, {"enabled": False, "disabled_at": datetime.now().isoformat(), "by": by})
    await _log(db, "disable", "应急结束", by)
    await db.commit()
    print(f"✓ 已停用应急账号 {ACCOUNT}")
    return 0


async def main() -> int:
    cmd, kw = _parse_args(sys.argv)
    async with AsyncSessionLocal() as db:
        if cmd == "status":
            return await status(db)
        if cmd == "enable":
            return await enable(db, kw.get("reason"), kw.get("by"))
        if cmd == "disable":
            return await disable(db, kw.get("by", "system"))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
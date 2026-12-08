# -*- coding: utf-8 -*-
"""权限体系 v2 验收：按真实业务场景验证四项修订。

    python scripts/verify_permissions_v2.py
"""

from __future__ import annotations

import asyncio
import io
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import httpx

BASE = "http://127.0.0.1:8000/api/v1"
ACCOUNTS = {
    "admin": "Admin@2026",
    "hr": "Hr@2026",
    "hrbp": "Hrbp@2026",
    "manager": "Manager@2026",
    "employee": "Employee@2026",
    "emergency": "Emergency@2026",
}
PASS, FAIL = 0, 0


def chk(name: str, ok: bool, extra: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ✅ {name} {extra}")
    else:
        FAIL += 1
        print(f"  ❌ {name} {extra}")


async def main() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=40) as c:
        H: dict[str, dict] = {}
        for u, p in ACCOUNTS.items():
            r = await c.post("/auth/login", json={"username": u, "password": p})
            d = r.json().get("data") or {}
            if u == "emergency":
                chk("emergency 账号默认禁用，无法登录", r.status_code != 200, f"status={r.status_code}")
                continue
            H[u] = {"Authorization": f"Bearer " + d.get("access_token", "")}
            H[u + "_body"] = d  # type: ignore[assignment]

        # ------------------------------------------------------------------
        print("\n[1] manager 能管兵（本部门范围内可写）")
        me = H["manager_body"]
        chk("manager 登录成功", bool(H["manager"].get("Authorization")),
            f"role={me.get('role')} perms={len(me.get('perms', []))}")

        # 本部门人数
        r = await c.get("/talents", headers=H["manager"], params={"page": 1, "page_size": 100})
        mlist = (r.json().get("data") or {}).get("items", [])
        mtotal = (r.json().get("data") or {}).get("total", 0)
        chk("manager 仍只看本部门", mtotal > 0 and mtotal < 53,
            f"total={mtotal}")

        if mlist:
            tid = mlist[0]["talent_id"]
            r = await c.post(f"/talents/{tid}/profile/refresh", headers=H["manager"])
            chk("manager 可更新本部门人才画像 (talent:write)", r.status_code == 200, f"status={r.status_code}")

        # 跨部门写入必须被拒
        r = await c.get("/talents", headers=H["hr"], params={"page": 1, "page_size": 100})
        all_items = (r.json().get("data") or {}).get("items", [])
        mgr_dept = mlist[0]["dept_name"] if mlist else None
        other = next((i for i in all_items if i["dept_name"] != mgr_dept), None)
        if other:
            r = await c.post(f"/talents/{other['talent_id']}/profile/refresh", headers=H["manager"])
            chk("manager 改跨部门人才被拒", r.status_code == 403, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[2] 人才池（跨部门只读 · 脱敏）")
        r = await c.get("/talents/pool", headers=H["manager"], params={"page": 1, "page_size": 100})
        pdata = r.json().get("data") or {}
        ptot = pdata.get("total", 0)
        chk("manager 可查全公司人才池", r.status_code == 200 and ptot > mtotal,
            f"pool={ptot} vs 本部门={mtotal}")
        depts = {i["dept_name"] for i in pdata.get("items", [])}
        chk("人才池跨多部门", len(depts) > 1, f"{len(depts)} 个部门")

        if pdata.get("items"):
            it = pdata["items"][0]
            masked_ok = (
                it.get("salary") is None
                and it.get("performance") is None
                and it.get("potential") is None
                and not it.get("tags")
            )
            chk("人才池敏感字段已脱敏", masked_ok,
                f"salary/perf/potential=None tags=[]")
            chk("人才池保留找人必需字段",
                bool(it.get("name")) and bool(it.get("level")) and "skills" in it,
                f"{it.get('name')} / {it.get('level')} / {len(it.get('skills') or [])} 项技能")

        r = await c.get("/talents/pool", headers=H["employee"])
        chk("employee 无人才池权限", r.status_code == 403, f"status={r.status_code}")
        r = await c.get("/talents/pool", headers=H["admin"])
        chk("admin 无人才池权限（只管系统）", r.status_code == 403, f"status={r.status_code}")
        r = await c.get("/talents/pool", headers=H["hrbp"])
        chk("hrbp 可查人才池", r.status_code == 200, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[3] break-glass 应急机制")
        r = await c.post("/auth/login", json={"username": "emergency", "password": "Emergency@2026"})
        chk("emergency 默认禁用，无法登录", r.status_code != 200, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[4] hrbp 角色（有业务权，限本部门）")
        hb = H["hrbp_body"]
        chk("hrbp 登录成功", bool(H["hrbp"].get("Authorization")),
            f"role={hb.get('role')} perms={len(hb.get('perms', []))}")
        r = await c.get("/talents", headers=H["hrbp"], params={"page": 1, "page_size": 100})
        htotal = (r.json().get("data") or {}).get("total", 0)
        chk("hrbp 只见本部门（data_scope=dept）", htotal > 0 and htotal < 53, f"total={htotal}")
        r = await c.post("/analytics/query", headers=H["hrbp"], json={"question": "各部门人才数量分布"})
        chk("hrbp 可问数（有 data:query）", r.status_code == 200, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[5] employee v3 收敛（只做答题/学课/查制度/看自己）")
        r = await c.get("/users/departments", headers=H["employee"])
        chk("employee 不能看组织架构（v3 已移除 org:read）", r.status_code == 403, f"status={r.status_code}")
        r = await c.get("/users", headers=H["employee"])
        chk("employee 不能看用户列表", r.status_code == 403, f"status={r.status_code}")
        r = await c.post("/knowledge/query", headers=H["employee"],
                         json={"question": "晋升年限要求是什么？"})
        chk("employee 可问 AI 查制度（保留 kb:read + ai:use）", r.status_code == 200, f"status={r.status_code}")
        r = await c.get("/assessments/tasks", headers=H["employee"])
        chk("employee 可看自己的测评任务", r.status_code == 200, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[6] admin 只管系统+AI")
        r = await c.post("/ai/models", headers=H["admin"],
                         json={"name": "probe", "provider": "openai", "model_name": "x"})
        chk("admin 可改模型配置 (ai:admin)", r.status_code == 200, f"status={r.status_code}")
        r = await c.post("/knowledge/docs/upload", headers=H["admin"],
                         files={"file": ("a.txt", b"x")}, data={"kb_id": "1"})
        chk("admin 不能上传知识库文档", r.status_code == 403, f"status={r.status_code}")
        r = await c.post("/analytics/query", headers=H["admin"],
                         json={"question": "各部门人才数量分布"})
        chk("admin 不能问数（无 data:query）", r.status_code == 403, f"status={r.status_code}")

    print("\n" + "=" * 62)
    print(f"结果：{PASS} 通过 / {FAIL} 失败")
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
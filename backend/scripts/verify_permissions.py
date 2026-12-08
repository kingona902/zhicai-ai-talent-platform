# -*- coding: utf-8 -*-
"""四角色权限边界实测（决策落地验收）。

每个用例都是真实的 HTTP 请求，断言返回码与数据量。
    python scripts/verify_permissions.py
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
    "manager": "Manager@2026",
    "employee": "Employee@2026",
}

PASS, FAIL = 0, 0


def chk(name: str, ok: bool, extra: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"    ✅ {name} {extra}")
    else:
        FAIL += 1
        print(f"    ❌ {name} {extra}")


async def login(c: httpx.AsyncClient, username: str) -> str:
    r = await c.post("/auth/login", json={"username": username, "password": ACCOUNTS[username]})
    return (r.json().get("data") or {}).get("access_token", "")


async def main() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=40) as c:
        tokens = {u: await login(c, u) for u in ACCOUNTS}
        H = {u: {"Authorization": f"Bearer {t}"} for u, t in tokens.items()}

        # ------------------------------------------------------------------
        print("\n[1] 决策1：admin 只管系统 + AI（业务权限已收回）")
        # admin 应能改模型 / Prompt / 应用（ai:admin）
        r = await c.post("/ai/models", headers=H["admin"],
                         json={"name": "probe", "provider": "openai", "model_name": "x"})
        chk("admin 可改模型接入 (ai:admin)", r.status_code == 200, f"status={r.status_code}")
        # admin 不应能写业务（talent:write 已收回）
        r = await c.post("/ai/agents/decision/run", headers=H["admin"],
                         json={"payload": {"question": "各部门人才数量分布"}})
        chk("admin 跑 decision Agent 被拒 (无 data:query)",
            r.status_code == 403, f"status={r.status_code}")
        r = await c.post("/knowledge/docs/upload", headers=H["admin"], files={"file": ("a.txt", b"x")},
                         data={"kb_id": "1"})
        chk("admin 上传知识库文档被拒 (无 kb:manage)", r.status_code == 403, f"status={r.status_code}")

        # hr 是业务执行者，应能
        r = await c.post("/knowledge/docs/upload", headers=H["hr"], files={"file": ("a.txt", b"x")},
                         data={"kb_id": "1"})
        chk("hr 上传知识库文档成功 (有 kb:manage)", r.status_code == 200, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[2] 决策2：manager 安全优先（无 data:query / report:export）")
        r = await c.post("/analytics/query", headers=H["manager"],
                         json={"question": "各部门人才数量分布"})
        chk("manager 问数被拒 (无 data:query)", r.status_code == 403, f"status={r.status_code}")
        r = await c.post("/analytics/report", headers=H["manager"],
                         json={"question": "各部门人才数量分布", "format": "docx"})
        chk("manager 生成报告被拒 (无 report:export)", r.status_code == 403, f"status={r.status_code}")
        r = await c.post("/analytics/query", headers=H["hr"], json={"question": "各部门人才数量分布"})
        chk("hr 问数成功 (有 data:query)", r.status_code == 200, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[3] 决策3：employee 无 data:query")
        r = await c.post("/analytics/query", headers=H["employee"],
                         json={"question": "各部门人才数量分布"})
        chk("employee 问数被拒", r.status_code == 403, f"status={r.status_code}")
        r = await c.get("/knowledge/bases", headers=H["employee"])
        chk("employee 可读知识库 (有 kb:read)", r.status_code == 200, f"status={r.status_code}")

        # ------------------------------------------------------------------
        print("\n[4] 决策4：行级数据范围铺开")
        expect = {"admin": 53, "hr": 53}  # all
        for u in ("admin", "hr"):
            r = await c.get("/talents", headers=H[u], params={"page": 1, "page_size": 1})
            total = (r.json().get("data") or {}).get("total", 0)
            chk(f"{u} 看全量人才 (data_scope=all)", total == expect[u], f"total={total}")

        r = await c.get("/talents", headers=H["manager"], params={"page": 1, "page_size": 100})
        mdata = r.json().get("data") or {}
        mtotal = mdata.get("total", 0)
        mdepts = {i["dept_name"] for i in mdata.get("items", [])}
        chk("manager 只看本部门 (data_scope=dept)", mtotal < 53 and len(mdepts) == 1,
            f"total={mtotal} 部门={mdepts}")

        r = await c.get("/talents", headers=H["employee"], params={"page": 1, "page_size": 100})
        edata = r.json().get("data") or {}
        etotal = edata.get("total", 0)
        chk("employee 只看自己 (data_scope=self)", etotal == 1, f"total={etotal}")

        # 测评任务同样受限
        for u, label in (("manager", "manager"), ("employee", "employee")):
            r = await c.get("/assessments/tasks", headers=H[u], params={"page": 1, "page_size": 100})
            t = (r.json().get("data") or {}).get("total", 0)
            chk(f"{label} 测评任务受行级限制", t < 135, f"total={t}")

        # ------------------------------------------------------------------
        print("\n[5] 按 ID 直取也必须校验归属")
        # 找一个 manager 部门外的人才 ID
        r = await c.get("/talents", headers=H["hr"], params={"page": 1, "page_size": 100})
        all_items = (r.json().get("data") or {}).get("items", [])
        mgr_dept = next((i["dept_name"] for i in (await c.get("/talents", headers=H["manager"],
                     params={"page": 1, "page_size": 1})).json().get("data", {}).get("items", [])), None)
        other = next((i["talent_id"] for i in all_items if i["dept_name"] != mgr_dept), None)
        if other:
            r = await c.get(f"/talents/{other}/profile", headers=H["manager"])
            chk("manager 查他人画像被拒 (跨部门)", r.status_code == 403, f"status={r.status_code}")
            r = await c.get(f"/talents/{other}/profile", headers=H["hr"])
            chk("hr 查他人画像成功 (全量)", r.status_code == 200, f"status={r.status_code}")
        r = await c.get("/talents/1/profile", headers=H["employee"])
        chk("employee 查非本人画像被拒", r.status_code == 403, f"status={r.status_code}")

    print("\n" + "=" * 62)
    print(f"结果：{PASS} 通过 / {FAIL} 失败")
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
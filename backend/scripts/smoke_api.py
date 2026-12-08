# -*- coding: utf-8 -*-
"""后端端到端冒烟测试：登录 → 鉴权 → 核心接口 → AI 能力。"""
import asyncio
import json
import os
import sys
import time

# Windows GBK 控制台兼容
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

import httpx

BASE = "http://127.0.0.1:8000/api/v1"
OK = 0
FAIL = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  ✅ {name} {extra}")
    else:
        FAIL += 1
        print(f"  ❌ {name} {extra}")


async def main() -> int:
    # trust_env=False：忽略 HTTP_PROXY / http_proxy 环境变量。
    # 本机设了代理（127.0.0.1:57066）时，httpx 会把发往 127.0.0.1:8000 的请求
    # 也交给代理，URL 被拼成 `/http://127.0.0.1:8000/...`  → 404，
    # 表现是第二个登录请求偶发拿不到 token、后续全链条报 `Illegal header value`。
    async with httpx.AsyncClient(base_url=BASE, timeout=60.0, trust_env=False) as c:
        print("\n[1] 登录与鉴权")
        r = await c.post("/auth/login", json={"username": "admin", "password": "Admin@2026"})
        check("登录 admin", r.status_code == 200 and r.json().get("code") == 0,
              f"status={r.status_code}")
        body = r.json().get("data") or {}
        token = body.get("access_token")
        check("获取 token", bool(token))
        H = {"Authorization": f"Bearer {token}"}
        # 业务能力用 hr 账号：admin 按决策1 只管系统+AI，业务权限已收回
        r_hr = await c.post("/auth/login", json={"username": "hr", "password": "Hr@2026"})
        H_HR = {"Authorization": f"Bearer " + (r_hr.json().get("data") or {}).get("access_token", "")}

        r = await c.get("/auth/me", headers=H)
        check("当前用户 /auth/me", r.status_code == 200 and r.json().get("code") == 0)

        r = await c.get("/talents", headers=H, params={"page": 1, "page_size": 5})
        data = r.json().get("data") or {}
        check("人才列表 /talents", r.status_code == 200 and len(data.get("items", [])) > 0,
              f"total={data.get('total')}")
        first = (data.get("items") or [{}])[0]
        check("人才字段含 talent_id/dept_name",
              "talent_id" in first and "dept_name" in first and "level" in first)
        tid = first.get("talent_id") or first.get("id")

        print("\n[2] 业务接口")
        for path, name in [
            ("/users", "用户列表"),
            ("/users/roles", "角色列表"),
            ("/users/departments", "部门列表"),
            ("/assessments", "测评列表"),
            ("/assessments/tasks", "测评任务"),
            ("/matches/jobs", "岗位需求"),
            ("/matches/gap-warning", "空缺预警"),
            ("/training/courses", "课程列表"),
            ("/training/plans", "学习计划"),
            ("/knowledge/bases", "知识库"),
            ("/knowledge/docs", "知识文档"),
            ("/ai/agents", "Agent 清单"),
            ("/ai/skills", "Skills 清单"),
            ("/ai/flows", "编排流程"),
            ("/ai/models", "模型配置"),
            ("/ai/prompts", "Prompt 模板"),
            ("/ai/apps", "Dify 应用"),
            ("/ai/logs", "AI 日志"),
            ("/analytics/examples", "NL2SQL 示例"),
            ("/ops/notifications", "通知"),
            ("/ops/system", "系统健康"),
        ]:
            try:
                r = await c.get(path, headers=H)
                ok = r.status_code == 200 and r.json().get("code") == 0
                n = len(r.json().get("data") or []) if ok else 0
                check(f"{name} {path}", ok, f"items={n}")
            except Exception as e:  # noqa: BLE001
                check(f"{name} {path}", False, f"异常 {e}")

        print("\n[3] 人才画像 / 详情")
        r = await c.get(f"/talents/{tid}", headers=H)
        check("人才详情", r.status_code == 200 and r.json().get("code") == 0)
        r = await c.get(f"/talents/{tid}/profile", headers=H)
        pdata = r.json().get("data") or {}
        check("人才画像（雷达/标签）",
              r.status_code == 200 and len(pdata.get("radar", [])) > 0,
              f"radar={len(pdata.get('radar', []))}")

        print("\n[4] AI 能力 —— 自然语言问数")
        for q in ["各部门人才数量分布", "本科及以上人才占比", "各部门平均测评得分排名", "近12个月人才流失趋势"]:
            t0 = time.perf_counter()
            r = await c.post("/analytics/query", headers=H_HR, json={"question": q})
            dt = int((time.perf_counter() - t0) * 1000)
            d = r.json().get("data") or {}
            ok = r.status_code == 200 and r.json().get("code") == 0
            check(f"问数「{q}」", ok and len(d.get("data", [])) > 0,
                  f"rows={len(d.get('data', []))} chart={d.get('chart', {}).get('type')} {dt}ms")
            if ok:
                ins = (d.get("insight") or "")[:70].replace("\n", " ")
                print(f"       insight: {ins}")

        print("\n[5] AI 能力 —— 总览")
        r = await c.get("/analytics/overview", headers=H_HR)
        ov = r.json().get("data") or {}
        check("平台总览", r.status_code == 200 and len(ov.get("kpis", [])) >= 5,
              f"kpis={len(ov.get('kpis', []))} depts={len(ov.get('talent_by_dept', []))} alerts={len(ov.get('alerts', []))}")

        print("\n[6] AI 能力 —— RAG 问答")
        for q, expect_cites in [
            ("晋升年限要求是什么？", True),
            ("培训学时标准是多少？", True),
            ("绩效考核等级如何划分？", True),
            ("公司食堂几点开饭？", False),  # 无关问题必须拒答（防幻觉）
        ]:
            t0 = time.perf_counter()
            r = await c.post("/knowledge/query", headers=H, json={"question": q})
            dt = int((time.perf_counter() - t0) * 1000)
            d = r.json().get("data") or {}
            cites = d.get("citations") or []
            ok = r.status_code == 200 and r.json().get("code") == 0
            # 命中/拒答都要符合预期
            check(f"RAG「{q}」", ok and (len(cites) > 0) == expect_cites,
                  f"citations={len(cites)} {dt}ms mode={d.get('mode')}")
            if cites:
                print(f"       引用: {cites[0].get('doc_title')} score={cites[0].get('score')}")

        print("\n[7] AI 能力 —— Agent 运行")
        r = await c.get("/ai/agents", headers=H_HR)
        agents = r.json().get("data") or []
        check("Agent 清单 5 个", len(agents) == 5, f"n={len(agents)}")
        r = await c.post("/ai/agents/talent_parse/run", headers=H_HR,
                         json={"payload": {"text": "姓名：张明\n性别：男\n年龄：32\n电话：13800138000\n学历：本科\n院校：华中科技大学\n专业：计算机科学与技术\n8年工作经验，擅长机器学习、深度学习、Python、数据治理。"}})
        d = r.json().get("data") or {}
        steps = d.get("steps") or []
        check("talent_parse Agent", r.status_code == 200 and len(steps) > 0,
              f"steps={len(steps)} status={d.get('status')} {d.get('duration_ms')}ms")
        for s in steps:
            print(f"       · {s.get('name')} [{s.get('node_type')}] {s.get('duration_ms')}ms {s.get('summary', '')[:50]}")

        print("\n[8] AI 能力 —— 中台统计")
        # /ai/stats 属 AI 中台治理面（ai:admin），hr 没有该权限，
        # 用 admin 账号验证；employee 越权已被 [9] 覆盖
        r = await c.get("/ai/stats", headers=H)
        st = r.json().get("data") or {}
        check("AI 调用统计", r.status_code == 200 and "total_calls" in st,
              f"calls={st.get('total_calls')} success={st.get('success_rate')}")

        print("\n[9] 权限隔离（employee 角色）")
        r = await c.post("/auth/login", json={"username": "employee", "password": "Employee@2026"})
        tok2 = (r.json().get("data") or {}).get("access_token")
        H2 = {"Authorization": f"Bearer {tok2}"}
        r = await c.get("/talents", headers=H2)
        check("employee 可读人才", r.status_code == 200)
        r = await c.post("/knowledge/query", headers=H2, json={"question": "晋升年限要求是什么？"})
        d = r.json().get("data") or {}
        check("employee RAG 受权限约束", r.status_code == 200,
              f"citations={len(d.get('citations') or [])}")

        # 收口回归：employee 直接调这些管理面接口必须 403（前端隐藏不是安全边界）
        for path, name in [
            ("/ops/system", "系统配置"),
            ("/ops/logs", "操作日志"),
            ("/ai/stats", "中台统计"),
            ("/ai/models", "模型配置"),
            ("/ai/logs", "AI 日志"),
        ]:
            r = await c.get(path, headers=H2)
            check(f"employee 禁入 {name}", r.status_code == 403, f"status={r.status_code}")
        r = await c.post("/ai/agents/assessment/run", headers=H2, json={"payload": {}})
        check("employee 禁跑 assessment Agent", r.status_code == 403, f"status={r.status_code}")

        # 反向：hr 有 assess:manage，必须还能跑（证明没被一刀切误伤）
        r = await c.post("/ai/agents/assessment/run", headers=H_HR, json={"payload": {}})
        check("hr 仍可跑 assessment Agent（未被误伤）", r.status_code == 200,
              f"status={r.status_code}")

    print(f"\n{'=' * 60}\n结果：{OK} 通过 / {FAIL} 失败\n{'=' * 60}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

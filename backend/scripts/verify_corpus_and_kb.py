# -*- coding: utf-8 -*-
"""A+C 改造验收：语料外置 + 知识库版本管理 + 在线调优。

    python scripts/verify_corpus_and_kb.py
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
    # ---------- A. 语料外置 ----------
    print("\n[A] 语料外置（data/seed_docs/）")
    from app.db import seed_docs as sd

    st = sd.stats()
    chk("制度文档从文件读取", st["policy"] == 12, f"{st['policy']} 篇")
    chk("岗位说明书从文件读取", st["position"] == 12, f"{st['position']} 篇")
    chk("培训讲义从文件读取", st["training"] == 4, f"{st['training']} 篇")
    chk("测评题库从文件读取",
        st["assessment_papers"] == 6 and st["assessment_questions"] == 30,
        f"{st['assessment_papers']} 卷 / {st['assessment_questions']} 题")
    first = sd.policy_docs()[0]
    chk("文件内容完整（含正文）", len(first["content"]) > 800, f"{len(first['content'])} 字")

    async with httpx.AsyncClient(base_url=BASE, timeout=40) as c:
        r = await c.post("/auth/login", json={"username": "hr", "password": "Hr@2026"})
        tok = (r.json().get("data") or {}).get("access_token", "")
        H = {"Authorization": f"Bearer {tok}"}

        r = await c.get("/knowledge/docs", headers=H, params={"page": 1, "page_size": 100})
        docs = (r.json().get("data") or {}).get("items", [])
        real = [d for d in docs if not d["title"].endswith(".txt")]
        chk("知识库文档已从语料文件入库", len(real) >= 20, f"{len(real)} 篇（过滤测试文件）")

        # ---------- C. 版本管理 ----------
        print("\n[C1] 文档版本链（同一 doc_code 自动升版）")
        kb_id = docs[0]["kb_id"]
        v1 = "第一章 总则\n第一条 为测试版本管理功能，特制定本规则。\n\n第二章 职责\n第二条 人力资源部负责制度解释与执行。\n\n第三章 附则\n第三条 本办法自发布之日起施行。"
        v2 = v1 + "\n\n第四章 修订记录\n第四条 本办法于第二版修订，新增修订记录章节。\n"

        r = await c.post("/knowledge/docs/upload", headers=H,
                         files={"file": ("test_policy.md", v1.encode("utf-8"), "text/markdown")},
                         data={"kb_id": str(kb_id), "doc_code": "TEST-001", "supersede": "true"})
        d1 = r.json().get("data") or {}
        chk("首次上传 → V1.0 且 is_latest", d1.get("version") == "V1.0" and d1.get("is_latest") is True,
            f"version={d1.get('version')} latest={d1.get('is_latest')}")

        r = await c.post("/knowledge/docs/upload", headers=H,
                         files={"file": ("test_policy.md", v2.encode("utf-8"), "text/markdown")},
                         data={"kb_id": str(kb_id), "doc_code": "TEST-001", "supersede": "true"})
        d2 = r.json().get("data") or {}
        chk("同文号再上传 → 自动升 V2.0", d2.get("version") == "V2.0", f"version={d2.get('version')}")

        r = await c.get(f"/knowledge/docs/{d1['id']}/versions", headers=H)
        versions = r.json().get("data") or []
        latest_flags = {v["version"]: v["is_latest"] for v in versions}
        chk("版本链返回 2 个版本", len(versions) == 2, f"n={len(versions)}")
        chk("旧版本自动下线 (V1.0 is_latest=False)",
            latest_flags.get("V1.0") is False and latest_flags.get("V2.0") is True,
            f"{latest_flags}")

        # ---------- C. 在线调优 ----------
        print("\n[C2] 检索参数在线调优")
        r = await c.post(f"/knowledge/bases/{kb_id}/tuning", headers=H,
                         json={"chunk_size": 500, "chunk_overlap": 100, "top_k": 8,
                               "score_threshold": 0.3, "retrieval_mode": "hybrid"})
        t = r.json().get("data") or {}
        chk("调优生效（chunk_size=500/top_k=8）",
            t.get("chunk_size") == 500 and t.get("top_k") == 8 and t.get("chunk_overlap") == 100,
            f"size={t.get('chunk_size')} top_k={t.get('top_k')} thr={t.get('score_threshold')}")

        r = await c.post(f"/knowledge/bases/{kb_id}/reindex", headers=H)
        ri = r.json().get("data") or {}
        chk("按新参数重建索引", ri.get("chunks", 0) > 0,
            f"docs={ri.get('docs')} chunks={ri.get('chunks')} stale={ri.get('stale_removed')}")

        r = await c.get("/knowledge/bases", headers=H)
        kb = next((k for k in (r.json().get("data") or []) if k["id"] == kb_id), {})
        chk("调优结果持久化（库配置已更新）", kb.get("top_k") == 8, f"top_k={kb.get('top_k')}")

        # 权限：manager 无 kb:manage
        r = await c.post("/auth/login", json={"username": "manager", "password": "Manager@2026"})
        mh = {"Authorization": f"Bearer " + (r.json().get("data") or {}).get("access_token", "")}
        r = await c.post(f"/knowledge/bases/{kb_id}/tuning", headers=mh, json={"top_k": 3})
        chk("manager 调优被拒（无 kb:manage）", r.status_code == 403, f"status={r.status_code}")

        # 清理测试文档
        for d in (d1, d2):
            if d.get("id"):
                await c.delete(f"/knowledge/docs/{d['id']}", headers=H)

    print("\n" + "=" * 62)
    print(f"结果：{PASS} 通过 / {FAIL} 失败")
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
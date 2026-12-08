# -*- coding: utf-8 -*-
"""企业级整改回归：失败即拒绝、最小权限、就绪检查、迁移。"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

GOOD_SECRET = "prod-test-secret-key-0123456789abcdef"
MYSQL_URL = "mysql+aiomysql://user:pass@127.0.0.1:3306/talent"


def test_unknown_question_is_not_a_headcount_query():
    from app.ai.nl2sql import parse_intent

    unknown = parse_intent("公司食堂几点开饭")
    assert unknown["recognized"] is False
    known = parse_intent("各部门人才数量分布及占比")
    assert known["recognized"] is True


def test_resume_parse_does_not_invent_fields():
    from app.api.utils import _trusted_major
    from app.api.v1.talents import _local_parse_resume

    parsed = _local_parse_resume("张明 男｜23岁\n电话：13800138000")
    assert parsed["education"] == ""
    assert "综合管理" not in parsed["skills"]
    assert "education" in parsed["missing_fields"]
    assert _trusted_major("打造专业团队") == ""
    assert _trusted_major("软件工程") == "软件工程"


def test_policy_answer_leads_with_the_clause():
    from app.ai.rag import _compose_answer

    text, mode = _compose_answer(
        "晋升年限",
        [{
            "text": "工作满三年方可申请。",
            "doc_title": "职级晋升管理办法",
            "section_title": "第三条",
            "doc_no": "HR-01",
            "score": 1,
        }],
    )
    assert mode == "extractive"
    assert text.startswith("未使用模型")
    assert "[1] 职级晋升管理办法（HR-01） · 第三条" in text


def test_dept_scoped_hrbp_cannot_search_other_department_pay(client):
    from app.core.security import hash_password
    from app.db.base import AsyncSessionLocal
    from app.models import Department, Employee, Role, User

    async def seed():
        async with AsyncSessionLocal() as db:
            dept_a = Department(code="D-SCOPE-A", name="范围甲部")
            dept_b = Department(code="D-SCOPE-B", name="范围乙部")
            db.add_all([dept_a, dept_b])
            await db.flush()
            mine = Employee(
                employee_no="E-SCOPE-A",
                name="范围甲专员",
                dept_id=dept_a.id,
                dept_name=dept_a.name,
                phone="13900001111",
                email="scope-a@example.com",
                salary=11111,
            )
            other = Employee(
                employee_no="E-SCOPE-B",
                name="范围乙专员",
                dept_id=dept_b.id,
                dept_name=dept_b.name,
                phone="13900002222",
                email="scope-b@example.com",
                salary=22222,
            )
            role = Role(code="hrbp", name="部门HRBP", data_scope="dept")
            db.add_all([mine, other, role])
            await db.flush()
            account = User(
                username="hrbp-scope",
                password_hash=hash_password("Hrbp@2026"),
                real_name="部门HRBP",
                dept_id=dept_a.id,
                employee_id=mine.id,
            )
            account.roles = [role]
            db.add(account)
            await db.commit()

    asyncio.run(seed())
    logged = client.post("/api/v1/auth/login", json={"username": "hrbp-scope", "password": "Hrbp@2026"})
    assert logged.status_code == 200, logged.text
    token = logged.json()["data"]["access_token"]
    found = client.post(
        "/api/v1/talents/search/semantic",
        json={"query": "范围乙专员", "top_k": 5},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert found.status_code == 200, found.text
    names = [item.get("name") for item in found.json()["data"]["items"]]
    assert "范围乙专员" not in names


def test_prod_migration_keeps_async_driver_and_separate_analytics():
    from app.db.base import migration_targets

    main = "mysql+aiomysql://user:pass@db/talent"
    analytics = "postgresql+asyncpg://user:pass@db/talent_analytics"
    assert migration_targets(main, analytics) == [main, analytics]
    assert migration_targets(main, main) == [main]
    assert "pymysql" not in main
    assert "psycopg" not in analytics


def test_followup_courses_match_the_weak_dimension():
    from types import SimpleNamespace

    from app.api.v1.assessments import _gap_dimensions, pick_courses_for_gaps

    gaps = _gap_dimensions({"skill": 30, "ethics": 90}, {"skill": 100, "ethics": 100}, passed=False)
    assert gaps == ["skill"]
    courses = [
        SimpleNamespace(id=1, title="无关的合规课", dimension="ethics"),
        SimpleNamespace(id=2, title="大模型应用开发", dimension="skill"),
        SimpleNamespace(id=3, title="另一门技能课", dimension="skill"),
    ]
    picked = pick_courses_for_gaps(courses, gaps)
    assert [c.title for c in picked] == ["大模型应用开发"]
    assert pick_courses_for_gaps(courses, ["digital"]) == []


def test_nl2sql_anonymous_is_least_privilege():
    from app.ai.nl2sql import _mask_fields, _roles_of, _scope_filters, permission_scope

    assert _roles_of(None) == ["employee"]
    assert permission_scope(None) == "self"
    scope, conds = _scope_filters(None)
    assert scope == "self"
    assert conds, "空用户必须带过滤条件，不能扫全表薪酬"
    assert "salary" in _mask_fields(None)
    assert "phone" in _mask_fields(None)


def test_load_document_async_leaves_event_loop():
    from app.ai import rag

    called = {}

    def slow(raw, filename=""):
        called["thread"] = threading.get_ident()
        called["raw"] = raw
        return "parsed-off-thread"

    original = rag.load_document
    rag.load_document = slow
    try:
        text = asyncio.run(rag.load_document_async(b"hello talent", "note.txt"))
    finally:
        rag.load_document = original
    assert text == "parsed-off-thread"
    assert called["thread"] != threading.get_ident()


def test_llm_budget_skips_remote(monkeypatch):
    from app.ai import llm

    async def _no_log(**kwargs):
        called["log"] = kwargs

    async def _remote(*args, **kwargs):
        raise AssertionError("预算耗尽后不应该再打远程模型")

    called = {}
    monkeypatch.setattr(llm, "_request_budget", lambda: 0.0)
    monkeypatch.setattr(llm, "llm_configured", lambda: True)
    monkeypatch.setattr(llm, "_remote_chat", _remote)
    monkeypatch.setattr(llm, "_write_call_log", _no_log)
    text = asyncio.run(llm.chat([{"role": "user", "content": "薪酬"}], scene="nl2sql"))
    assert isinstance(text, str)
    assert called["log"]["is_fallback"] is True
    assert called["log"]["provider"] == "local"
    assert "mode=local" in (called["log"].get("error_message") or "")


def test_redact_salary_and_phone_for_non_hr():
    from app.api.v1.talents import redact_talent_for_viewer

    employee = SimpleNamespace(is_superuser=False, employee_id=9)
    employee.__dict__["_role_codes"] = ["employee"]
    data = {
        "id": 1,
        "talent_id": 1,
        "phone": "13800000000",
        "email": "a@b.c",
        "salary": 18000,
    }
    out = redact_talent_for_viewer(dict(data), employee)
    assert out["phone"] == ""
    assert out["email"] == ""
    assert out["salary"] is None
    assert "salary" in out["_masked"]
    assert "phone" in out["_masked"]

    own = SimpleNamespace(is_superuser=False, employee_id=1)
    own.__dict__["_role_codes"] = ["employee"]
    self_view = redact_talent_for_viewer(dict(data), own)
    assert self_view["phone"] == "13800000000"
    assert self_view["salary"] is None

    hr = SimpleNamespace(is_superuser=False, employee_id=None)
    hr.__dict__["_role_codes"] = ["hr"]
    visible = redact_talent_for_viewer(dict(data), hr)
    assert visible["salary"] == 18000
    assert visible["phone"] == "13800000000"
    assert "_masked" not in visible


def test_prod_config_rejects_weak_secret_cors_and_sqlite():
    from app.core.config import assert_runtime_config

    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        assert_runtime_config(
            SimpleNamespace(
                ENV="prod",
                SECRET_KEY="short",
                CORS_ORIGINS="https://hr.example.com",
                SEED_ENABLED=False,
                DATABASE_URL_MAIN=MYSQL_URL,
            )
        )
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        assert_runtime_config(
            SimpleNamespace(
                ENV="prod",
                SECRET_KEY=GOOD_SECRET,
                CORS_ORIGINS="*",
                SEED_ENABLED=False,
                DATABASE_URL_MAIN=MYSQL_URL,
            )
        )
    with pytest.raises(RuntimeError, match="DATABASE_URL_MAIN"):
        assert_runtime_config(
            SimpleNamespace(
                ENV="prod",
                SECRET_KEY=GOOD_SECRET,
                CORS_ORIGINS="https://hr.example.com",
                SEED_ENABLED=False,
                DATABASE_URL_MAIN="",
            )
        )
    with pytest.raises(RuntimeError, match="SEED_ENABLED"):
        assert_runtime_config(
            SimpleNamespace(
                ENV="prod",
                SECRET_KEY=GOOD_SECRET,
                CORS_ORIGINS="https://hr.example.com",
                SEED_ENABLED=True,
                DATABASE_URL_MAIN=MYSQL_URL,
            )
        )


def _prod_boot(extra: dict) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env.update(
        {
            "ENV": "prod",
            "SECRET_KEY": GOOD_SECRET,
            "CORS_ORIGINS": "https://hr.example.com",
            "SEED_ENABLED": "false",
            # 用临时 SQLite，避免子进程在导入阶段去连 MySQL。
            # 生产闸门仍会因为 sqlite 拒绝启动；各用例再覆盖自己要验的那一项。
            "DATABASE_URL_MAIN": "sqlite+aiosqlite:////tmp/zhicai-prod-gate.db",
            "SCHEDULER_ENABLED": "0",
        }
    )
    env.update(extra)
    code = (
        "import asyncio\n"
        "from app.main import create_app, lifespan\n"
        "app = create_app()\n"
        "async def main():\n"
        "    async with lifespan(app):\n"
        "        pass\n"
        "asyncio.run(main())\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        env=env,
        capture_output=True,
        text=True,
    )


def test_prod_startup_refuses_three_bad_configs():
    secret = _prod_boot({"SECRET_KEY": ""})
    assert secret.returncode != 0
    assert "SECRET_KEY" in (secret.stderr + secret.stdout)

    cors = _prod_boot({"CORS_ORIGINS": "*"})
    assert cors.returncode != 0
    assert "CORS_ORIGINS" in (cors.stderr + cors.stdout)

    database = _prod_boot({"DATABASE_URL_MAIN": ""})
    assert database.returncode != 0
    assert "DATABASE_URL_MAIN" in (database.stderr + database.stdout)


def test_prod_hides_openapi(monkeypatch):
    from app.core.config import settings
    from app.main import create_app

    monkeypatch.setattr(settings, "ENV", "prod", raising=False)
    app = create_app()
    assert app.docs_url is None
    assert app.redoc_url is None
    assert app.openapi_url is None


@pytest.fixture(scope="module")
def client():
    from app.main import app

    with TestClient(app) as http:
        yield http


def test_readyz_503_when_database_down(client, monkeypatch):
    async def down():
        return False

    monkeypatch.setattr("app.db.base.healthcheck", down)
    ready = client.get("/readyz")
    assert ready.status_code == 503
    assert ready.json()["data"]["db"] == "down"
    live = client.get("/health")
    assert live.status_code == 200
    assert live.json()["data"]["status"] == "ok"


def test_login_lock_is_committed(client):
    from sqlalchemy import select

    from app.core.config import settings
    from app.core.security import hash_password
    from app.db.base import AsyncSessionLocal
    from app.models import User

    settings.LOGIN_MAX_FAIL_TIMES = 1

    async def seed_user():
        async with AsyncSessionLocal() as db:
            db.add(
                User(
                    username="lockme",
                    password_hash=hash_password("Correct@2026"),
                    real_name="锁测",
                )
            )
            await db.commit()

    asyncio.run(seed_user())
    failed = client.post("/api/v1/auth/login", json={"username": "lockme", "password": "wrong-pass"})
    assert failed.status_code == 423

    async def locked_status():
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(User).where(User.username == "lockme"))).scalar_one()
            return row.status, row.locked_until

    status, until = asyncio.run(locked_status())
    assert status == "locked"
    assert until is not None


def test_report_download_forbidden_for_other_user(client):
    from app.core.security import hash_password
    from app.db.base import AsyncSessionLocal
    from app.models import ExportJob, User

    async def seed():
        async with AsyncSessionLocal() as db:
            owner = User(username="owner-a", password_hash=hash_password("Owner@2026"), real_name="甲")
            other = User(username="owner-b", password_hash=hash_password("Other@2026"), real_name="乙")
            db.add_all([owner, other])
            await db.flush()
            db.add(
                ExportJob(
                    job_no="EXP-IDOR-1",
                    name="薪酬报表",
                    export_type="excel",
                    biz_type="talent",
                    user_id=owner.id,
                    status="success",
                    file_name="pay.xlsx",
                )
            )
            await db.commit()
            return other.id

    asyncio.run(seed())
    logged = client.post("/api/v1/auth/login", json={"username": "owner-b", "password": "Other@2026"})
    assert logged.status_code == 200, logged.text
    token = logged.json()["data"]["access_token"]
    denied = client.get("/api/v1/analytics/download/1", headers={"Authorization": f"Bearer {token}"})
    assert denied.status_code == 403


def test_scheduler_lease_is_exclusive():
    from app.db.base import init_db
    from app.services.scheduler import acquire_scheduler_lease

    asyncio.run(init_db())
    assert asyncio.run(acquire_scheduler_lease("worker-a")) is True
    assert asyncio.run(acquire_scheduler_lease("worker-b")) is False
    assert asyncio.run(acquire_scheduler_lease("worker-a")) is True


def test_alembic_baseline_upgrades_empty_sqlite(tmp_path, monkeypatch):
    from app.core.config import settings
    from app.db.base import alembic_upgrade

    url = f"sqlite+aiosqlite:///{tmp_path / 'migrate.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL_MAIN", url, raising=False)
    alembic_upgrade()
    assert (tmp_path / "migrate.db").exists()

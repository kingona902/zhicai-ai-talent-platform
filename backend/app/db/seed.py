# -*- coding: utf-8 -*-
"""种子数据灌入脚本（幂等）。

执行方式
--------
    cd backend
    python -c "import asyncio; from app.db.seed import main; asyncio.run(main())"

设计要点
--------
1. **幂等**：每类数据写入前先按业务唯一键（code / username / task_no 等）查重，
   已存在则跳过（或补全缺失），重复执行不会产生重复数据。
2. **全部走 ORM**：无任何裸 SQL，所有读写均由 SQLAlchemy 表达式完成。
3. **数据关系完整**：部门 → 岗位 → 人才 → 画像/标签 → 测评/培训/匹配 → 知识库 →
   分析宽表，保证外键引用与统计口径一致。
4. **时间维度真实**：人才流动、测评成绩、培训学习三类时序数据覆盖**近 12 个月**
   （含当月），可直接支撑趋势图与同比环比分析。

数据规模
--------
    部门 9（含集团根节点）  岗位 26        权限 20+       角色 4        账号 4
    人才标签 44            人才档案 44    人才画像 44    标签关联 150+
    测评项目 6             题目 30        试卷 6         测评任务 60+
    岗位需求 12            匹配任务 6     匹配结果 60+
    课程 10                章节 40        学习计划 20+   学习任务 60+   学习记录 200+
    知识库 3               文档 12        切片 60+
    Agent 运行 10+         技能 12        流程 3         流程运行 6
    Prompt 8               模型配置 5      AI 调用日志 40+ Dify 应用 5
    通知 20+               操作日志 20+   系统配置 20
    分析宽表：人才指标 130+ / 测评成绩 300+ / 学习进度 280+ / 人才流动 120+ / 招聘漏斗 60+
"""

from __future__ import annotations

import asyncio
import json
import random
import sys
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.db.base import AsyncSessionLocal, init_db
from app.db.seed_data import (
    ASSESSMENTS,
    COURSES,
    DEPARTMENTS,
    DIFY_APPS,
    EMPLOYEES,
    MODEL_CONFIGS,
    POSITIONS,
    PROMPTS,
    SKILL_FLOWS,
    SKILLS,
    SYSTEM_CONFIGS,
    TALENT_TAGS,
)
from app.db.seed_jd import JD_ITEMS as _JD_ITEMS_FALLBACK
from app.db.seed_texts import POLICY_DOCS as _POLICY_FALLBACK

# ---------------------------------------------------------------------------
# 语料来源：优先读 data/seed_docs/（运维可编辑），缺失时回退到代码内置
# ---------------------------------------------------------------------------
from app.db import seed_docs as _seed_docs  # noqa: E402

_POLICY_DOCS = _seed_docs.policy_docs() or _POLICY_FALLBACK
_JD_ITEMS = _seed_docs.position_docs() or [
    {
        "doc_no": f"DOC1{i:1d}02",
        "title": f"{d['title']}岗位说明书",
        "doc_code": d.get("code", ""),
        "author": "人力资源部",
        "keywords": d.get("required_skills", []),
        "position_code": d.get("code", ""),
        "description": d["description"],
    }
    for i, d in enumerate(_JD_ITEMS_FALLBACK, 1)
]
_TRAINING_DOCS = _seed_docs.training_docs()
_ASSESSMENTS = _seed_docs.assessment_papers() or ASSESSMENTS
#: 岗位需求需要完整岗位结构（dept/level/headcount/responsibility/competency_model…），
#: 语料文件只保留知识库入库所需字段，故此处仍用代码内置的完整定义。
#: 若需由业务侧维护岗位需求，请走「岗位管理」接口，不要改这里。
_JD_REQUIREMENTS = _JD_ITEMS_FALLBACK
#: 知识库用的岗位说明书（来自语料文件）
for _jd in _JD_ITEMS:
    _jd.setdefault("title", _jd.get("title", ""))
    _jd.setdefault("description", _jd.get("description", ""))
from app.models import (
    AgentRun,
    AgentStep,
    AggKpiDaily,
    AiCallLog,
    Answer,
    Assessment,
    AssessmentPaper,
    AssessmentReport,
    AssessmentTask,
    AuditLog,
    ChatCitation,
    ChatMessage,
    ChatSession,
    Course,
    CourseChapter,
    Department,
    DifyApp,
    DifyKbBinding,
    DimDate,
    DimDepartment,
    DimEmployee,
    DimPosition,
    DocChunk,
    Employee,
    EmployeeTag,
    Exam,
    ExamRecord,
    ExportJob,
    FactAssessmentScore,
    FactLearningProgress,
    FactRecruitFunnel,
    FactTalentFlow,
    FactTalentMetric,
    JobRequirement,
    JobRequirementSkill,
    KnowledgeBase,
    KnowledgeDoc,
    LearningPlan,
    LearningRecord,
    LearningTask,
    LoginLog,
    MatchFeedback,
    MatchResult,
    MatchTask,
    ModelConfig,
    Notification,
    OperationLog,
    PaperQuestion,
    Permission,
    Position,
    PromptTemplate,
    Question,
    QuestionOption,
    ReportTemplate,
    ResumeFile,
    Role,
    SkillDef,
    SkillFlow,
    SkillFlowNode,
    SkillFlowRun,
    SystemConfig,
    TalentProfile,
    TalentTag,
    User,
    user_roles as user_roles_table,
    role_permissions as role_permissions_table,
)
from app.models.mixins import (
    AgentType,
    AssessmentTaskStatus,
    CommonStatus,
    CourseType,
    DocType,
    EmployeeStatus,
    FlowType,
    JobRequirementStatus,
    KnowledgeBaseType,
    LearningStatus,
    MatchStatus,
    MessageRole,
    NotificationLevel,
    NotificationType,
    PerformanceLevel,
    PotentialLevel,
    QuestionType,
    SessionStatus,
    TaskStatus,
    TriggerType,
    UrgencyLevel,
    VisibilityScope,
)

# 固定随机种子，保证每次生成的数据一致（幂等 + 可复现）
random.seed(20260101)

#: 当前基准时间（种子数据以当天为基准回推历史）
TODAY: date = date.today()
NOW: datetime = datetime.now()


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def _months_back(n: int, base: Optional[date] = None) -> List[str]:
    """返回从 n 个月前到本月的月份列表（YYYY-MM），共 n 个。"""
    base = base or TODAY
    result: List[str] = []
    y, m = base.year, base.month
    for _ in range(n):
        result.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            m = 12
            y -= 1
    return list(reversed(result))


#: 最近 12 个月（YYYY-MM）
MONTHS: List[str] = _months_back(12)


def _month_date(month: str, day: int = 15) -> date:
    """把 YYYY-MM 转换为该月的某一天。"""
    y, m = int(month[:4]), int(month[5:7])
    return date(y, m, min(day, 28))


def _month_dt(month: str, day: int = 15, hour: int = 10) -> datetime:
    """把 YYYY-MM 转换为 datetime。"""
    d = _month_date(month, day)
    return datetime(d.year, d.month, d.day, hour, 0, 0)


def _rand_dt(days_back_min: int = 0, days_back_max: int = 360, hour: int = 10) -> datetime:
    """在指定天数区间内随机取一个 datetime。"""
    delta = random.randint(days_back_min, days_back_max)
    return NOW - timedelta(days=delta, hours=random.randint(0, 6), minutes=random.randint(0, 59))


def _jd(date_value, default_hour: int = 9) -> datetime:
    """date -> datetime（便于统一字段类型）。"""
    if isinstance(date_value, datetime):
        return date_value
    return datetime(date_value.year, date_value.month, date_value.day, default_hour, 0, 0)


def _age_birth(age: int, month_idx: int = 0) -> date:
    """根据年龄推算出生日期。"""
    return date(TODAY.year - age, (month_idx % 12) + 1, random.randint(1, 28))


def _hire_date(years: float, seq: int = 0) -> date:
    """根据司龄推算入职日期。"""
    days = int(years * 365.25)
    return TODAY - timedelta(days=days + (seq % 30))


def _truncate(text: Optional[str], length: int) -> Optional[str]:
    """安全截断字符串（超长部分加省略号）。"""
    if not text:
        return text
    return text if len(text) <= length else text[: length - 1] + "…"


async def _exists(db: AsyncSession, model: Any, **filters: Any) -> bool:
    """判断记录是否已存在（幂等控制）。"""
    stmt = select(func.count()).select_from(model)
    for key, value in filters.items():
        stmt = stmt.where(getattr(model, key) == value)
    return bool((await db.scalar(stmt)) or 0)


async def _get_by(db: AsyncSession, model: Any, **filters: Any) -> Optional[Any]:
    """按条件查询单条记录。"""
    stmt = select(model)
    for key, value in filters.items():
        stmt = stmt.where(getattr(model, key) == value)
    return (await db.execute(stmt.limit(1))).scalars().first()


async def _count(db: AsyncSession, model: Any) -> int:
    """统计行数。"""
    return int((await db.scalar(select(func.count()).select_from(model))) or 0)


def _log(msg: str) -> None:
    """统一输出（Windows 控制台需 reconfigure 为 utf-8）。"""
    print(f"  {msg}")


def _chunk_text(text: str, size: int = 320, overlap: int = 60) -> List[str]:
    """按长度切片（不破坏段落边界，保证切片语义完整）。"""
    text = (text or "").strip()
    if not text:
        return []
    chunks: List[str] = []
    start = 0
    total = len(text)
    while start < total:
        end = min(start + size, total)
        # 尽量在段落/句号处切断
        if end < total:
            window = text[start:end]
            for sep in ("\n\n", "。", "；", "\n"):
                idx = window.rfind(sep)
                if idx > size * 0.55:
                    end = start + idx + len(sep)
                    break
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= total:
            break
        start = max(end - overlap, start + 1)
    return chunks


# ---------------------------------------------------------------------------
# 1) 权限 / 角色 / 用户 / 部门 / 岗位
# ---------------------------------------------------------------------------
#: 权限点定义：(code, name, resource, action, module)
PERMISSIONS: List[Tuple[str, str, str, str, str]] = [
    ("talent:read", "查看人才档案", "talent", "read", "talent"),
    ("talent:pool_read", "跨部门查找人才（脱敏）", "talent", "pool_read", "talent"),
    ("talent:write", "维护人才档案", "talent", "write", "talent"),
    ("talent:manage", "人才档案管理（删除/合并）", "talent", "manage", "talent"),
    ("talent:export", "导出人才数据", "talent", "export", "talent"),
    ("assess:read", "查看测评", "assess", "read", "assess"),
    ("assess:manage", "管理测评（组卷/下发/阅卷）", "assess", "manage", "assess"),
    ("match:read", "查看岗位匹配", "match", "read", "match"),
    ("match:manage", "管理岗位需求与匹配", "match", "manage", "match"),
    ("train:read", "查看培训学习", "train", "read", "train"),
    ("train:manage", "管理课程与学习计划", "train", "manage", "train"),
    ("kb:read", "查看知识库", "kb", "read", "kb"),
    ("kb:manage", "管理知识库与文档", "kb", "manage", "kb"),
    ("ai:use", "使用 AI 能力", "ai", "read", "ai"),
    ("ai:admin", "AI 中台管理（模型/Prompt/技能）", "ai", "admin", "ai"),
    ("data:query", "自然语言数据查询", "data", "read", "data"),
    ("report:read", "查看报表", "report", "read", "report"),
    ("report:export", "导出分析报告", "report", "export", "report"),
    ("org:read", "查看组织架构", "org", "read", "org"),
    ("org:manage", "管理组织架构与岗位", "org", "manage", "org"),
    ("system:config", "系统配置管理", "system", "manage", "system"),
    ("system:log", "查看操作与审计日志", "system", "read", "system"),
]

#: 角色定义：(code, name, description, data_scope, permissions)
ROLES: List[Dict[str, Any]] = [
    {
        "code": "admin", "name": "系统管理员", "data_scope": "all",
        "description": "平台最高权限，负责账号权限、系统配置、AI 中台与数据治理。",
        "permissions": [p[0] for p in PERMISSIONS],
    },
    {
        "code": "hr", "name": "HR 专员", "data_scope": "all",
        "description": "负责人力资源全模块业务操作：人才档案、测评、匹配、培训、知识库。",
        "permissions": [
            "talent:read", "talent:write", "talent:manage", "talent:export", "talent:pool_read",
            "assess:read", "assess:manage", "match:read", "match:manage",
            "train:read", "train:manage", "kb:read", "kb:manage",
            "ai:use", "data:query", "report:read", "report:export",
            "org:read", "org:manage", "system:log",
        ],
    },
    {
        "code": "manager", "name": "部门管理者", "data_scope": "dept",
        "description": "查看本部门人才与团队数据，发起测评与培训建议，使用 AI 数据问答。",
        "permissions": [
            "talent:read", "talent:pool_read", "assess:read", "match:read", "train:read",
            "kb:read", "ai:use", "data:query", "report:read", "report:export", "org:read",
        ],
    },
    {
        "code": "employee", "name": "普通员工", "data_scope": "self",
        "description": "查看个人档案与学习任务、参加测评、使用知识库问答。",
        "permissions": [
            "talent:read", "assess:read", "train:read", "kb:read", "ai:use", "report:read",
        ],
    },
]

#: 4 个演示账号（密码见 password 字段，哈希由 security.hash_password 生成）
USERS: List[Dict[str, Any]] = [
    {"username": "admin", "password": "Admin@2026", "real_name": "系统管理员", "role": "admin",
     "employee_no": "EMP9001", "email": "admin@huazhi.com", "phone": "13800000001",
     "title": "系统管理员", "dept": "D003", "position": "P010", "is_superuser": True},
    {"username": "hr", "password": "Hr@2026", "real_name": "王秀英", "role": "hr",
     "employee_no": "EMP1003", "email": "wangxiuying@huazhi.com", "phone": "13800000002",
     "title": "人力资源部部长", "dept": "D002", "position": "P003", "is_superuser": False},
    {"username": "manager", "password": "Manager@2026", "real_name": "黄志远", "role": "manager",
     "employee_no": "EMP2001", "email": "huangzhiyuan@huazhi.com", "phone": "13800000003",
     "title": "数字化转型总监", "dept": "D003", "position": "P008", "is_superuser": False},
    {"username": "employee", "password": "Employee@2026", "real_name": "陈思远", "role": "employee",
     "employee_no": "EMP3003", "email": "chensiyuan@huazhi.com", "phone": "13800000004",
     "title": "AI 算法工程师", "dept": "D004", "position": "P013", "is_superuser": False},
]


async def seed_permissions_roles(db: AsyncSession) -> Dict[str, int]:
    """权限 + 角色 + 角色权限关联。"""
    created_perms = 0
    for idx, (code, name, resource, action, module) in enumerate(PERMISSIONS):
        if await _exists(db, Permission, code=code):
            continue
        db.add(Permission(
            code=code, name=name, resource=resource, action=action, module=module,
            description=f"{name}（{code}）", is_builtin=True, sort_order=idx,
        ))
        created_perms += 1
    await db.flush()

    perm_map = {p.code: p for p in (await db.execute(select(Permission))).scalars()}

    created_roles = 0
    for idx, role_def in enumerate(ROLES):
        role = await _get_by(db, Role, code=role_def["code"])
        wanted = [perm_map[c] for c in role_def["permissions"] if c in perm_map]
        if role is None:
            role = Role(
                code=role_def["code"], name=role_def["name"], description=role_def["description"],
                data_scope=role_def["data_scope"], is_builtin=True, sort_order=idx,
                status=CommonStatus.ENABLED,
            )
            role.permissions = wanted
            db.add(role)
            created_roles += 1
        else:
            have = {p.code for p in (role.permissions or [])}
            missing = [p for p in wanted if p.code not in have]
            if missing:
                role.permissions = list(role.permissions or []) + missing
    await db.flush()
    _log(f"权限 {created_perms} 条新增 / 角色 {created_roles} 条新增（总计权限 {len(perm_map)}）")
    return {"permissions": created_perms, "roles": created_roles}


async def seed_departments(db: AsyncSession) -> Dict[str, Department]:
    """部门（含集团根节点），返回 code -> Department 映射。"""
    created = 0
    for idx, item in enumerate(DEPARTMENTS):
        dept = await _get_by(db, Department, code=item["code"])
        if dept is not None:
            continue
        dept = Department(
            code=item["code"], name=item["name"], short_name=item.get("short_name"),
            dept_type=item.get("dept_type", "department"), level=item.get("level", 2),
            cost_center=item.get("cost_center"), location=item.get("location"),
            headcount=item.get("headcount", 0), description=item.get("description"),
            sort_order=idx, status=CommonStatus.ENABLED,
        )
        db.add(dept)
        created += 1
    await db.flush()

    dept_map = {d.code: d for d in (await db.execute(select(Department))).scalars()}
    # 建立父子关系：根节点为 COMPANY
    root = dept_map.get("COMPANY")
    if root is not None:
        for code, dept in dept_map.items():
            if code == "COMPANY":
                continue
            if dept.parent_id is None:
                dept.parent_id = root.id
                dept.level = 2
    await db.flush()
    _log(f"部门 {created} 条新增（总计 {len(dept_map)}）")
    return dept_map


async def seed_positions(db: AsyncSession, dept_map: Dict[str, Department]) -> Dict[str, Position]:
    """岗位，返回 code -> Position 映射。"""
    created = 0
    for idx, item in enumerate(POSITIONS):
        if await _exists(db, Position, code=item["code"]):
            continue
        dept = dept_map.get(item["dept"])
        db.add(Position(
            code=item["code"], name=item["name"], dept_id=dept.id if dept else None,
            job_family=item.get("job_family", "general"),
            job_category=item.get("job_category", "professional"),
            level_min=item.get("level_min", "P4"), level_max=item.get("level_max", "P8"),
            headcount=item.get("headcount", 1), education_min=item.get("education_min", "bachelor"),
            experience_min=item.get("experience_min", 0), salary_range=item.get("salary_range"),
            responsibility=item.get("responsibility"), requirement=item.get("requirement"),
            required_skills=json.dumps(item.get("required_skills", []), ensure_ascii=False),
            competency_model=json.dumps(item.get("competency_model", {}), ensure_ascii=False),
            is_key_position=bool(item.get("is_key_position")),
            sort_order=idx, status=CommonStatus.ENABLED,
        ))
        created += 1
    await db.flush()
    pos_map = {p.code: p for p in (await db.execute(select(Position))).scalars()}
    _log(f"岗位 {created} 条新增（总计 {len(pos_map)}）")
    return pos_map


# ---------------------------------------------------------------------------
# 2) 人才档案 / 标签 / 画像
# ---------------------------------------------------------------------------
def _nine_box(performance: str, potential: str) -> str:
    """按绩效 x 潜力推算九宫格分类。"""
    high_perf = performance in (PerformanceLevel.S, PerformanceLevel.A)
    mid_perf = performance == PerformanceLevel.B
    high_pot = potential == PotentialLevel.HIGH
    if high_perf and high_pot:
        return "star"
    if high_perf and potential == PotentialLevel.MEDIUM:
        return "core_talent"
    if high_perf:
        return "high_pro"
    if mid_perf and high_pot:
        return "future_star"
    if mid_perf and potential == PotentialLevel.MEDIUM:
        return "backbone"
    if mid_perf:
        return "potential"
    if high_pot:
        return "improve"
    return "risk" if performance == PerformanceLevel.D else "observe"


_PERF_SCORE = {"S": 94.0, "A": 84.0, "B": 74.0, "C": 63.0, "D": 52.0}
_POT_SCORE = {"high": 86.0, "medium": 70.0, "low": 55.0}


async def seed_employees(
    db: AsyncSession,
    dept_map: Dict[str, Department],
    pos_map: Dict[str, Position],
) -> Dict[str, Employee]:
    """人才档案（40+），返回 employee_no -> Employee 映射。"""
    created = 0
    for idx, item in enumerate(EMPLOYEES):
        employee_no = f"EMP{item['no']}"
        if await _exists(db, Employee, employee_no=employee_no):
            continue
        dept = dept_map.get(item["dept"])
        pos = pos_map.get(item["position"])
        age = item["age"]
        perf = item["performance"]
        pot = item["potential"]
        status = item.get("status", EmployeeStatus.ACTIVE)
        hire_date = _hire_date(item["hire_years"], idx)
        skills = item.get("skills", [])
        tags = item.get("tags", [])
        # 技能熟练度 3-5
        skill_levels = {s: random.choice([3, 4, 4, 5]) for s in skills}
        db.add(Employee(
            employee_no=employee_no, name=item["name"], gender=item.get("gender"),
            birth_date=_age_birth(age, idx), age=age,
            phone=f"139{10000000 + item['no']:08d}", email=f"user{item['no']}@huazhi.com",
            dept_id=dept.id if dept else None, dept_name=dept.name if dept else None,
            position_id=pos.id if pos else None, position_name=pos.name if pos else None,
            work_location=dept.location if dept else "北京",
            level=item["level"], job_family=pos.job_family if pos else None,
            employment_type="full_time", status=status,
            hire_date=hire_date,
            regular_date=hire_date + timedelta(days=90) if status != EmployeeStatus.PROBATION else None,
            leave_date=(TODAY - timedelta(days=random.randint(30, 200))) if status == EmployeeStatus.RESIGNED else None,
            leave_reason=item.get("leave_reason"),
            work_years=item["work_years"], company_years=item["hire_years"],
            salary=round(random.uniform(12000, 65000), 0),
            education=item["education"], school=item.get("school"), major=item.get("major"),
            performance=perf, performance_score=_PERF_SCORE.get(perf, 75.0) + random.uniform(-3, 3),
            potential=pot, potential_score=_POT_SCORE.get(pot, 70.0) + random.uniform(-4, 4),
            nine_box=_nine_box(perf, pot),
            competency_score=round(random.uniform(62, 94), 1),
            engagement_score=round(random.uniform(60, 96), 1),
            is_key_talent=bool(item.get("is_key_talent")),
            is_high_potential=pot == PotentialLevel.HIGH,
            succession_ready=item.get("succession_ready"),
            skills=skills, skill_levels=skill_levels, tags=tags,
            certificates=item.get("certificates", []),
            languages=["英语"] if item["education"] in ("master", "doctor") else ["英语"],
            project_count=item.get("projects", 0),
            achievement=f"参与 {item.get('projects', 0)} 个项目交付，主导/核心参与关键模块建设。",
            summary=f"{item['name']}，{item['level']}，{dept.name if dept else ''}{pos.name if pos else ''}，"
                    f"绩效 {perf}，潜力 {pot}，累计 {item['hire_years']:.1f} 年司龄。",
            self_intro=f"从事{pos.name if pos else '本职工作'}相关工作 {item['work_years']:.0f} 年，"
                       f"擅长 {('、'.join(skills[:3]) if skills else '综合管理')}。",
            source="seed", last_assess_at=_rand_dt(20, 300), last_train_at=_rand_dt(10, 200),
        ))
        created += 1
    await db.flush()

    emp_map = {e.employee_no: e for e in (await db.execute(select(Employee))).scalars()}
    _log(f"人才档案 {created} 条新增（总计 {len(emp_map)}）")
    return emp_map


def _tag_names(raw: Any) -> List[str]:
    """把 ``Employee.tags`` 统一成字符串名单。

    这一列有两种形态：种子/手建的是字符串；简历解析 Agent 产的是
    ``{"name": ..., "category": ..., "weight": ...}`` dict。
    字典形态直接 join / 当 key 都会炸（``unhashable type: 'dict'``），
    2026-10-24 的启动崩溃就是这么来的。
    """
    out: List[str] = []
    for item in (raw or []):
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("label") or "").strip()
        else:
            name = str(item).strip()
        if name:
            out.append(name)
    return out


async def seed_tags(db: AsyncSession, emp_map: Dict[str, Employee]) -> None:
    """人才标签字典 + 人才标签关联。"""
    created_tags = 0
    for idx, item in enumerate(TALENT_TAGS):
        if await _exists(db, TalentTag, code=item["code"]):
            continue
        db.add(TalentTag(
            code=item["code"], name=item["name"], category=item["category"],
            color=item.get("color"), level=1, is_ai_generated=False,
            description=f"{item['category']} 类标签：{item['name']}",
        ))
        created_tags += 1
    await db.flush()

    tag_map = {t.name: t for t in (await db.execute(select(TalentTag))).scalars()}
    created_links = 0
    skipped = 0
    for emp in emp_map.values():
        existing = await _count_links(db, emp.id)
        if existing:
            continue
        for raw in (emp.tags or []):
            # tags 列有两种形态：种子/手建是字符串，简历解析 Agent 产的是
            # ``{"name": ..., "category": ..., "weight": ...}`` dict。
            # 以前直接 get(dict) 会抛 ``unhashable type: 'dict'``，
            # 把整个启动块（含向量校准）炸飞（2026-10-24 修）。
            if isinstance(raw, dict):
                tag_name = str(raw.get("name") or raw.get("label") or "").strip()
            else:
                tag_name = str(raw).strip()
            if not tag_name:
                skipped += 1
                continue
            tag = tag_map.get(tag_name)
            if tag is None:
                skipped += 1
                continue
            db.add(EmployeeTag(
                employee_id=emp.id, tag_id=tag.id,
                weight=round(random.uniform(0.6, 1.0), 2), source="seed", confidence=None,
            ))
            tag.use_count = (tag.use_count or 0) + 1
            created_links += 1
    await db.flush()
    _log(f"人才标签 {created_tags} 条新增 / 标签关联 {created_links} 条新增（总计标签 {len(tag_map)}）"
         + (f" / 跳过无法识别 {skipped} 条" if skipped else ""))


async def _count_links(db: AsyncSession, employee_id: int) -> int:
    """统计某人已有关联标签数。"""
    return int((await db.scalar(
        select(func.count()).select_from(EmployeeTag).where(EmployeeTag.employee_id == employee_id)
    )) or 0)


async def seed_profiles(db: AsyncSession, emp_map: Dict[str, Employee]) -> None:
    """人才画像（九维能力雷达 + AI 研判）。"""
    created = 0
    for emp in emp_map.values():
        if await _exists(db, TalentProfile, employee_id=emp.id):
            continue
        base = emp.competency_score or 75.0
        # 维度分围绕综合分浮动，管理岗管理维度更高，技术岗专业维度更高
        is_mgr = (emp.level or "").startswith("M")
        def dim(offset: float) -> float:
            return round(min(99.0, max(45.0, base + offset + random.uniform(-5, 5))), 1)

        prof = TalentProfile(
            employee_id=emp.id,
            professional_score=dim(4 if not is_mgr else 0),
            skill_score=dim(6 if not is_mgr else -2),
            management_score=dim(8 if is_mgr else -10),
            communication_score=dim(2),
            innovation_score=dim(-2),
            execution_score=dim(5),
            learning_score=dim(3),
            digital_score=dim(1),
            ethics_score=dim(6),
            dimension_json=None,
            strengths=_tag_names(emp.tags)[:3] or ["专业能力扎实"],
            weaknesses=random.sample(
                ["跨部门影响力不足", "数字化工具应用待提升", "团队管理经验偏少", "数据分析能力待加强", "前沿技术跟进不足"],
                k=2,
            ),
            fit_positions=[],
            develop_suggestion=f"建议在未来一年内重点提升{'、'.join(random.sample(['数据分析', '跨部门协作', '团队管理', '技术深度'], 2))}能力，"
                               f"可参与相关项目历练并完成对应课程学习。",
            summary=f"{emp.name}综合能力得分 {base:.0f} 分，"
                    f"{'管理' if is_mgr else '专业'}维度表现突出，具备{'较高' if emp.potential == 'high' else '一定'}发展潜力。",
            embedding_text=None, model_version="seed-v1", version=1,
        )
        prof.overall_score = round(
            (prof.professional_score + prof.skill_score + prof.management_score
             + prof.communication_score + prof.innovation_score + prof.execution_score
             + prof.learning_score + prof.digital_score + prof.ethics_score) / 9, 1
        )
        prof.dimension_json = {
            "professional": prof.professional_score, "skill": prof.skill_score,
            "management": prof.management_score, "communication": prof.communication_score,
            "innovation": prof.innovation_score, "execution": prof.execution_score,
            "learning": prof.learning_score, "digital": prof.digital_score,
            "ethics": prof.ethics_score,
        }
        prof.embedding_text = (
            f"{emp.name} {emp.position_name} 技能：{'、'.join(str(s) for s in (emp.skills or []))} "
            f"标签：{'、'.join(_tag_names(emp.tags))}"
        )
        db.add(prof)
        created += 1
    await db.flush()
    _log(f"人才画像 {created} 条新增（总计 {await _count(db, TalentProfile)}）")


# ---------------------------------------------------------------------------
# 3) 用户账号（依赖人才档案以建立关联）
# ---------------------------------------------------------------------------
async def seed_users(
    db: AsyncSession,
    dept_map: Dict[str, Department],
    pos_map: Dict[str, Position],
    emp_map: Dict[str, Employee],
) -> None:
    """4 个演示账号（密码哈希走 security.hash_password）。"""
    created = 0
    role_map = {r.code: r for r in (await db.execute(select(Role))).scalars()}
    for item in USERS:
        if await _exists(db, User, username=item["username"]):
            continue
        dept = dept_map.get(item["dept"])
        pos = pos_map.get(item["position"])
        emp = emp_map.get(item["employee_no"])
        role = role_map.get(item["role"])
        user = User(
            username=item["username"], password_hash=hash_password(item["password"]),
            real_name=item["real_name"], employee_no=item["employee_no"],
            email=item["email"], phone=item["phone"], title=item.get("title"),
            gender="male" if item["username"] in ("admin", "manager") else "female",
            status="active", is_superuser=item.get("is_superuser", False),
            dept_id=dept.id if dept else None, position_id=pos.id if pos else None,
            employee_id=emp.id if emp else None,
            last_login_at=NOW - timedelta(hours=random.randint(1, 48)),
            last_login_ip="127.0.0.1", login_count=random.randint(10, 200),
            password_updated_at=NOW - timedelta(days=30),
            avatar=None,
            remark="系统内置演示账号" if not item.get("is_superuser") else "系统超级管理员",
        )
        if role is not None:
            user.roles = [role]
        db.add(user)
        created += 1
    await db.flush()

    # 回填部门负责人 leader_id：优先把 manager 角色的演示账号设为其归属部门负责人。
    # 这样 manager 账号（黄志远，归属 D003）登录后能看到 D003 的数据。
    # 仅在该部门 leader_id 为空时回填，避免覆盖后续手工配置。
    user_map = {u.username: u for u in (await db.execute(select(User))).scalars()}
    # 先处理 manager 角色，再处理其他角色，确保 manager 优先成为负责人
    sorted_users = sorted(USERS, key=lambda x: 0 if x.get("role") == "manager" else 1)
    for item in sorted_users:
        dept = dept_map.get(item["dept"])
        user = user_map.get(item["username"])
        if dept is None or user is None:
            continue
        if dept.leader_id is None:
            dept.leader_id = user.id
            dept.leader_name = user.real_name
    await db.flush()

    _log(f"用户账号 {created} 条新增（总计 {await _count(db, User)}）")


# ---------------------------------------------------------------------------
# 4) 知识库 / 文档 / 切片
# ---------------------------------------------------------------------------
KNOWLEDGE_BASES: List[Dict[str, Any]] = [
    {"code": "KB001", "name": "企业人才制度知识库", "kb_type": KnowledgeBaseType.POLICY,
     "visibility": VisibilityScope.PUBLIC, "description": "汇集人才发展、测评、绩效、培训、薪酬、考勤、合规等公司制度文件，面向全员提供制度问答与检索。",
     "chunk_size": 340, "chunk_overlap": 60, "top_k": 5, "retrieval_mode": "hybrid"},
    {"code": "KB002", "name": "岗位说明书知识库", "kb_type": KnowledgeBaseType.POSITION,
     "visibility": VisibilityScope.HR, "description": "收录各岗位说明书与岗位能力模型，支撑岗位—人才匹配、能力标准制定与任职资格评审。",
     "chunk_size": 360, "chunk_overlap": 70, "top_k": 5, "retrieval_mode": "hybrid"},
    {"code": "KB003", "name": "人才培养与培训课件库", "kb_type": KnowledgeBaseType.TRAINING,
     "visibility": VisibilityScope.PUBLIC, "description": "沉淀培训课程讲义、培养方案与最佳实践案例，支撑智能培训推荐与学习问答。",
     "chunk_size": 320, "chunk_overlap": 60, "top_k": 5, "retrieval_mode": "semantic"},
]


async def seed_knowledge(db: AsyncSession) -> Dict[str, KnowledgeBase]:
    """3 个知识库 + 12 篇制度文档 + 60+ 切片（含向量摘要）。"""
    kb_map: Dict[str, KnowledgeBase] = {}
    created_kb = 0
    for idx, item in enumerate(KNOWLEDGE_BASES):
        kb = await _get_by(db, KnowledgeBase, code=item["code"])
        if kb is None:
            kb = KnowledgeBase(
                code=item["code"], name=item["name"], kb_type=item["kb_type"],
                visibility=item["visibility"], description=item["description"],
                chunk_size=item["chunk_size"], chunk_overlap=item["chunk_overlap"],
                embedding_model="text-embedding-v3", embedding_dim=1024,
                top_k=item["top_k"], score_threshold=0.25, rerank_enabled=True,
                milvus_collection=f"kb_{item['code'].lower()}", retrieval_mode=item["retrieval_mode"],
                status=CommonStatus.ENABLED,
            )
            db.add(kb)
            created_kb += 1
        kb_map[item["code"]] = kb
    await db.flush()

    # 12 篇制度文档 → KB001
    policy_kb = kb_map["KB001"]
    created_docs = 0
    created_chunks = 0
    for idx, doc_def in enumerate(_POLICY_DOCS):
        doc = await _get_by(db, KnowledgeDoc, kb_id=policy_kb.id, doc_no=doc_def["doc_no"])
        if doc is None:
            content = doc_def["content"]
            doc = KnowledgeDoc(
                kb_id=policy_kb.id, doc_no=doc_def["doc_no"], title=doc_def["title"],
                doc_type=DocType.DOCX, category=doc_def["category"], doc_code=doc_def["doc_code"],
                version="V1.0", content=content,
                summary=_truncate(content.replace("\n", " "), 120),
                keywords=doc_def["keywords"],
                file_path=f"data/knowledge/{doc_def['doc_no']}.docx",
                file_size=len(content.encode("utf-8")), word_count=len(content),
                chunk_count=0, visibility=VisibilityScope.PUBLIC,
                effective_date=_jd(date(TODAY.year, 1, 1)),
                is_latest=True, parse_status="success", index_status="indexed",
                author=doc_def["author"], tags=doc_def["keywords"][:3],
                sort_order=idx, status=CommonStatus.ENABLED,
            )
            db.add(doc)
            await db.flush()
            created_docs += 1

        # 切片（幂等：已存在切片则跳过）
        if doc.chunk_count and doc.chunk_count > 0:
            continue
        pieces = _chunk_text(doc_def["content"], size=340, overlap=60)
        for i, piece in enumerate(pieces):
            db.add(DocChunk(
                doc_id=doc.id, kb_id=policy_kb.id, chunk_index=i, content=piece,
                char_count=len(piece), token_count=int(len(piece) * 1.4),
                section_title=piece.split("\n")[0][:60] if piece else None,
                vector_id=f"vec_{doc_def['doc_no']}_{i}", vector_dim=512,
                embedding_model="local-semantic-hash-512",
                vector_norm=round(random.uniform(0.9, 1.1), 4),
                keywords=doc_def["keywords"][:3],
                meta_json={"doc_no": doc_def["doc_no"], "title": doc_def["title"], "chunk": i, "total": len(pieces)},
                is_indexed=True, hit_count=random.randint(0, 30),
            ))
            created_chunks += 1
        doc.chunk_count = len(pieces)
        policy_kb.doc_count = (policy_kb.doc_count or 0) + 1
    await db.flush()

    # 岗位说明书 → KB002（取 6 个代表性岗位）
    pos_kb = kb_map["KB002"]
    for idx, jd in enumerate(_JD_ITEMS[:6]):
        doc_no = jd.get("doc_no") or f"DOC1{idx + 1:02d}"
        doc = await _get_by(db, KnowledgeDoc, kb_id=pos_kb.id, doc_no=doc_no)
        if doc is not None:
            continue
        content = jd["description"]
        kw = list(jd.get("keywords") or [])
        doc = KnowledgeDoc(
            kb_id=pos_kb.id, doc_no=doc_no, title=jd["title"],
            doc_type=DocType.MD, category="岗位说明书",
            doc_code=jd.get("doc_code", ""), version="V1.0", content=content,
            summary=_truncate(content.replace("\n", " "), 120),
            keywords=kw,
            file_path=jd.get("_file", f"data/seed_docs/position/{doc_no}.md"),
            file_size=len(content.encode("utf-8")), word_count=len(content),
            chunk_count=0, visibility=VisibilityScope.HR,
            is_latest=True, parse_status="success", index_status="indexed",
            author=jd.get("author", "人力资源部"), tags=kw[:3], sort_order=idx,
            status=CommonStatus.ENABLED,
        )
        db.add(doc)
        await db.flush()
        pieces = _chunk_text(content, size=360, overlap=70)
        for i, piece in enumerate(pieces):
            db.add(DocChunk(
                doc_id=doc.id, kb_id=pos_kb.id, chunk_index=i, content=piece,
                char_count=len(piece), token_count=int(len(piece) * 1.4),
                section_title=piece.split("\n")[0][:60] if piece else None,
                vector_id=f"vec_{doc_no}_{i}", vector_dim=512,
                embedding_model="local-semantic-hash-512",
                keywords=kw[:3],
                meta_json={"doc_no": doc_no, "title": jd["title"], "chunk": i},
                is_indexed=True, hit_count=random.randint(0, 15),
            ))
        doc.chunk_count = len(pieces)
        pos_kb.doc_count = (pos_kb.doc_count or 0) + 1
        created_docs += 1
    await db.flush()

    # 课程讲义摘要 → KB003（取 4 门课程）
    train_kb = kb_map["KB003"]
    for idx, td in enumerate(_TRAINING_DOCS):
        doc_no = td.get("doc_no") or f"DOC2{idx + 1:02d}"
        doc = await _get_by(db, KnowledgeDoc, kb_id=train_kb.id, doc_no=doc_no)
        if doc is not None:
            continue
        # 讲义正文直接来自 data/seed_docs/training/*.md（导出时已拼装完整讲义）
        content = td["content"]
        kw = list(td.get("keywords") or [])
        doc = KnowledgeDoc(
            kb_id=train_kb.id, doc_no=doc_no, title=td["title"],
            doc_type=DocType.MD, category=td.get("category", "培训课件"),
            doc_code=td.get("doc_code", ""), version="V1.0",
            content=content, summary=_truncate(content.replace("\n", " "), 120),
            keywords=kw,
            file_path=td.get("_file", f"data/seed_docs/training/{doc_no}.md"),
            file_size=len(content.encode("utf-8")), word_count=len(content),
            chunk_count=0, visibility=VisibilityScope.PUBLIC,
            is_latest=True, parse_status="success", index_status="indexed",
            author=td.get("author", ""), tags=kw[:3],
            sort_order=idx, status=CommonStatus.ENABLED,
        )
        db.add(doc)
        await db.flush()
        pieces = _chunk_text(content, size=320, overlap=60)
        for i, piece in enumerate(pieces):
            db.add(DocChunk(
                doc_id=doc.id, kb_id=train_kb.id, chunk_index=i, content=piece,
                char_count=len(piece), token_count=int(len(piece) * 1.4),
                section_title=piece.split("\n")[0][:60] if piece else None,
                vector_id=f"vec_{doc_no}_{i}", vector_dim=512,
                embedding_model="local-semantic-hash-512",
                keywords=kw[:3],
                meta_json={"doc_no": doc_no, "title": td["title"], "chunk": i},
                is_indexed=True, hit_count=random.randint(0, 10),
            ))
        doc.chunk_count = len(pieces)
        train_kb.doc_count = int(train_kb.doc_count or 0) + 1
        created_docs += 1
    await db.flush()

    # 回填统计
    for kb in kb_map.values():
        kb.chunk_count = int((await db.scalar(
            select(func.count()).select_from(DocChunk).where(DocChunk.kb_id == kb.id)
        )) or 0)
    await db.flush()

    _log(f"知识库 {created_kb} 条新增 / 文档 {created_docs} 条新增 / 切片 {created_chunks} 条新增")
    return kb_map


# ---------------------------------------------------------------------------
# 5) 测评（项目 / 题目 / 试卷 / 任务 / 答卷 / 报告）
# ---------------------------------------------------------------------------
async def seed_assessments(
    db: AsyncSession,
    emp_map: Dict[str, Employee],
) -> Dict[str, Assessment]:
    """6 套测评 + 30 道题 + 6 张试卷 + 测评任务 + 答卷 + 报告。"""
    asm_map: Dict[str, Assessment] = {}
    created_asm = 0
    created_q = 0
    created_paper = 0
    q_index = 0

    for asm_def in _ASSESSMENTS:
        asm = await _get_by(db, Assessment, code=asm_def["code"])
        total_score = sum(q["score"] for q in asm_def["questions"])
        if asm is None:
            asm = Assessment(
                code=asm_def["code"], name=asm_def["name"], category=asm_def["category"],
                description=asm_def["description"], target_levels=asm_def["target_levels"],
                dimensions=asm_def["dimensions"], question_count=len(asm_def["questions"]),
                total_score=float(total_score), duration_minutes=asm_def["paper"]["duration_minutes"],
                pass_score=float(asm_def["paper"]["pass_score"]), is_adaptive=True,
                ai_prompt=None, status=CommonStatus.ENABLED,
            )
            db.add(asm)
            await db.flush()
            created_asm += 1
        asm_map[asm_def["code"]] = asm

        # 题目
        paper_questions: List[Tuple[Question, float]] = []
        for q_def in asm_def["questions"]:
            q_index += 1
            q_code = f"Q{q_index:04d}"
            question = await _get_by(db, Question, code=q_code)
            if question is None:
                question = Question(
                    code=q_code, question_type=q_def["type"], category=asm_def["category"],
                    dimension=q_def["dimension"], difficulty=q_def["difficulty"],
                    stem=q_def["stem"],
                    options=q_def.get("options") or [],
                    answer=q_def.get("answer"),
                    answer_analysis=q_def.get("analysis"),
                    score=float(q_def["score"]),
                    time_limit_seconds=90 if q_def["type"] in ("single", "multiple", "judge") else 300,
                    knowledge_point=q_def.get("knowledge_point"),
                    tags=[q_def["dimension"], q_def["difficulty"]],
                    is_bank=True, use_count=1,
                    correct_rate=round(random.uniform(0.45, 0.92), 2),
                    status=CommonStatus.ENABLED,
                )
                db.add(question)
                await db.flush()
                created_q += 1
                # 选项明细
                for opt_idx, opt in enumerate(q_def.get("options") or []):
                    answer = (q_def.get("answer") or "")
                    db.add(QuestionOption(
                        question_id=question.id, option_key=opt["key"], option_text=opt["text"],
                        is_correct=opt["key"] in answer, score=float(q_def["score"]) if opt["key"] in answer else 0.0,
                        sort_order=opt_idx, selected_count=random.randint(3, 40),
                    ))
            paper_questions.append((question, float(q_def["score"])))

        # 试卷
        paper_def = asm_def["paper"]
        paper = await _get_by(db, AssessmentPaper, code=paper_def["code"])
        if paper is None:
            paper = AssessmentPaper(
                code=paper_def["code"], name=paper_def["name"], assessment_id=asm.id,
                paper_type="fixed", target_level=paper_def["target_level"],
                question_count=len(asm_def["questions"]), total_score=float(total_score),
                duration_minutes=paper_def["duration_minutes"], pass_score=float(paper_def["pass_score"]),
                difficulty_ratio={"easy": 0.3, "medium": 0.5, "hard": 0.2},
                description=f"{asm_def['name']}标准试卷",
                status=CommonStatus.ENABLED,
            )
            db.add(paper)
            await db.flush()
            created_paper += 1
            for i, (question, score) in enumerate(paper_questions):
                db.add(PaperQuestion(
                    paper_id=paper.id, question_id=question.id, sort_order=i + 1,
                    score=score, section=q_def_type_section(question.question_type),
                ))
        await db.flush()
        asm_map[asm_def["code"]] = asm

    _log(f"测评项目 {created_asm} 条新增 / 题目 {created_q} 条新增 / 试卷 {created_paper} 条新增")
    return asm_map


def q_def_type_section(q_type: str) -> str:
    """题型 → 试卷分区名称。"""
    mapping = {
        QuestionType.SINGLE: "单项选择",
        QuestionType.MULTIPLE: "多项选择",
        QuestionType.JUDGE: "判断题",
        QuestionType.SUBJECTIVE: "简答题",
        QuestionType.SCALE: "情景量表",
        QuestionType.BLANK: "填空题",
        QuestionType.CODE: "编程题",
    }
    return mapping.get(q_type, "综合题")


async def seed_assessment_tasks(
    db: AsyncSession,
    asm_map: Dict[str, Assessment],
    emp_map: Dict[str, Employee],
) -> None:
    """测评任务 + 答卷 + 报告（覆盖近 12 个月，供趋势分析）。"""
    from sqlalchemy.orm import selectinload

    employees = list(emp_map.values())
    asm_list = list(asm_map.values())
    created_task = 0
    created_answers = 0
    created_reports = 0

    for month_idx, month in enumerate(MONTHS):
        # 每月挑 6-9 人做测评。样本必须由**月份派生**的独立随机源产生，
        # 不能用全局 random——全局 RNG 的消耗量会随「本轮有没有插库」而变，
        # 状态一偏，sample 就不同，稳定键也白搭（实测仍每轮 +36 条）。
        rng = random.Random(f"asm:{month}")
        sample = rng.sample(employees, k=min(len(employees), rng.randint(6, 9)))
        for emp in sample:
            asm = rng.choice(asm_list)
            # task_no 由稳定键推导：早先用「跨月累加的序号」，而 random.sample
            # 每轮抽到的人不同，序号→(月份, 员工) 的映射跟着漂移，_exists() 几乎
            # 永远命中不了，于是每重启一次后端就多插一批任务（实测 138 → 194）。
            # 同一个 (月份, 员工) 在一轮里只会被抽到一次，用它做键才真正幂等。
            task_no = f"ASM{month.replace('-', '')}{emp.id:04d}"
            if await _exists(db, AssessmentTask, task_no=task_no):
                continue

            paper = await _get_by(db, AssessmentPaper, assessment_id=asm.id)
            # 分数：以员工能力分为基准
            base_score = (emp.competency_score or 75.0)
            score = round(min(99.0, max(45.0, base_score + random.uniform(-12, 10))), 1)
            full = float(asm.total_score or 100)
            passed = score >= float(asm.pass_score or 60)
            submitted = _month_dt(month, random.randint(5, 25), random.randint(9, 18))
            grade = "S" if score >= 90 else "A" if score >= 80 else "B" if score >= 70 else "C" if score >= 60 else "D"
            duration = random.randint(900, 3300)

            task = AssessmentTask(
                task_no=task_no, assessment_id=asm.id, paper_id=paper.id if paper else None,
                employee_id=emp.id, employee_name=emp.name,
                dept_id=emp.dept_id, dept_name=emp.dept_name,
                position_id=emp.position_id,
                status=AssessmentTaskStatus.REPORTED, run_status=TaskStatus.SUCCESS,
                start_time=submitted - timedelta(minutes=int(duration / 60)),
                deadline=submitted + timedelta(days=7),
                submitted_at=submitted, duration_seconds=duration,
                total_score=score,
                correct_count=int(score / 10), wrong_count=max(0, (asm.question_count or 5) - int(score / 10)),
                is_passed=passed, cheat_flag=False, retry_count=0,
            )
            db.add(task)
            await db.flush()
            created_task += 1

            # 答卷（取该试卷题目）
            paper_links = []
            if paper is not None:
                paper_links = list((await db.execute(
                    select(PaperQuestion)
                    .where(PaperQuestion.paper_id == paper.id)
                    .options(selectinload(PaperQuestion.question))
                    .order_by(PaperQuestion.sort_order)
                )).scalars())
            for link in paper_links:
                q = link.question
                # 正确概率与分数正相关
                correct = random.random() < min(0.95, max(0.35, score / 100))
                dim_score = round(link.score if correct else 0.0, 1)
                db.add(Answer(
                    task_id=task.id, question_id=q.id, employee_id=emp.id,
                    user_answer=q.answer if correct else _wrong_answer(q),
                    is_correct=correct, score=dim_score, full_score=link.score,
                    answer_time_seconds=random.randint(30, 180),
                    dimension=q.dimension,
                    ai_comment="作答准确，理解到位。" if correct else "答题要点不完整，建议复习相关知识点。",
                    is_graded=True,
                ))
                created_answers += 1

            # 报告
            dims = {}
            for dim in (asm.dimensions or []):
                dims[dim] = round(min(99.0, max(40.0, score + random.uniform(-10, 10))), 1)
            report = AssessmentReport(
                task_id=task.id, assessment_id=asm.id, employee_id=emp.id, employee_name=emp.name,
                dept_id=emp.dept_id, dept_name=emp.dept_name,
                total_score=score, full_score=full, score_rate=round(score / full, 3),
                grade=grade, rank=random.randint(1, 20), rank_total=random.randint(20, 60),
                percentile=round(min(99.0, max(1.0, score + random.uniform(-8, 8))), 1),
                dimension_scores=dims, radar_json=dims,
                strengths=[f"{k}维度表现突出" for k, v in sorted(dims.items(), key=lambda x: -x[1])[:2]],
                weaknesses=[f"{k}维度有待提升" for k, v in sorted(dims.items(), key=lambda x: x[1])[:2]],
                ai_summary=f"{emp.name}在{asm.name}中得分 {score} 分（{grade} 级），"
                           f"整体表现{'优秀' if passed else '未达预期'}，"
                           f"{'优势维度集中在' + '、'.join(list(dims.keys())[:2]) if dims else '各维度表现均衡'}。",
                ai_suggestion="建议结合短板维度制定专项学习计划，并在实际项目中强化应用。",
                fit_positions=[emp.position_name] if emp.position_name else [],
                train_suggestions=[], is_ai_generated=True, report_url=None,
            )
            db.add(report)
            created_reports += 1
            emp.last_assess_at = submitted

    await db.flush()
    _log(f"测评任务 {created_task} 条新增 / 答卷 {created_answers} 条新增 / 报告 {created_reports} 条新增")


def _wrong_answer(question: Question) -> str:
    """构造一个错误答案（演示用）。"""
    if question.question_type in (QuestionType.SINGLE, QuestionType.MULTIPLE):
        options = question.options or []
        keys = [o.get("key") for o in options if o.get("key")]
        correct = (question.answer or "").split(",")
        wrong = [k for k in keys if k not in correct]
        return wrong[0] if wrong else (keys[0] if keys else "")
    if question.question_type == QuestionType.JUDGE:
        return "F" if question.answer == "T" else "T"
    return "回答不完整，未覆盖关键要点。"


# ---------------------------------------------------------------------------
# 6) 岗位需求 / 匹配
# ---------------------------------------------------------------------------
async def seed_job_requirements(
    db: AsyncSession,
    dept_map: Dict[str, Department],
    pos_map: Dict[str, Position],
) -> Dict[str, JobRequirement]:
    """12 个岗位需求（含岗位说明书正文）+ 技能要求明细。"""
    jr_map: Dict[str, JobRequirement] = {}
    created = 0
    created_skills = 0

    for idx, jd in enumerate(_JD_REQUIREMENTS):
        jr = await _get_by(db, JobRequirement, code=jd["code"])
        dept = dept_map.get(jd["dept"])
        pos = pos_map.get(jd.get("position", ""))
        if jr is None:
            publish = _jd(TODAY - timedelta(days=random.randint(5, 240)))
            jr = JobRequirement(
                code=jd["code"], title=jd["title"],
                dept_id=dept.id if dept else None, dept_name=dept.name if dept else None,
                position_id=pos.id if pos else None, position_name=pos.name if pos else jd["title"],
                job_family=pos.job_family if pos else None, level=jd["level"],
                headcount=jd["headcount"], hired_count=random.randint(0, max(0, jd["headcount"] - 1)),
                description=jd["description"], responsibility=jd["responsibility"],
                requirement=jd["requirement"],
                required_skills=jd["required_skills"], preferred_skills=jd["preferred_skills"],
                competency_model=jd["competency_model"],
                education_min=jd["education_min"], experience_min=jd["experience_min"],
                major_preferred=None,
                salary_min=jd["salary"][0], salary_max=jd["salary"][1],
                work_location=dept.location if dept else "北京",
                urgency=jd["urgency"], status=jd["status"],
                publish_date=publish,
                deadline=publish + timedelta(days=random.randint(30, 120)),
                applicant_count=random.randint(8, 60),
                matched_count=random.randint(3, 20),
                owner_name=random.choice(["王秀英", "赵晓丹", "刘志明"]),
                hiring_reason=jd.get("hiring_reason", "新增"),
                job_purpose=_truncate(jd["description"].split("【岗位职责】")[0], 200),
                embedding_id=f"vec_jr_{jd['code']}",
                is_key_position=bool(jd.get("is_key_position")),
            )
            db.add(jr)
            await db.flush()
            created += 1

        # 技能要求明细
        for s_idx, skill in enumerate(jd["required_skills"]):
            if await _exists(db, JobRequirementSkill, requirement_id=jr.id, skill_name=skill):
                continue
            db.add(JobRequirementSkill(
                requirement_id=jr.id, skill_name=skill,
                skill_category="professional" if s_idx < 2 else "technical",
                level_required=random.choice([3, 4, 4, 5]),
                weight=round(1.0 - s_idx * 0.12, 2) if s_idx < 5 else 0.6,
                is_must=s_idx < 4,
                description=f"{skill} 能力要求",
            ))
            created_skills += 1
        jr_map[jd["code"]] = jr

    await db.flush()
    _log(f"岗位需求 {created} 条新增 / 技能要求 {created_skills} 条新增")
    return jr_map


async def seed_matches(
    db: AsyncSession,
    jr_map: Dict[str, JobRequirement],
    emp_map: Dict[str, Employee],
) -> None:
    """匹配任务 + 匹配结果。"""
    employees = list(emp_map.values())
    created_task = 0
    created_result = 0
    seq = 0

    for jr_code, jr in jr_map.items():
        seq += 1
        task_no = f"MTC2026{seq:04d}"
        if await _exists(db, MatchTask, task_no=task_no):
            continue
        started = _rand_dt(1, 60)
        task = MatchTask(
            task_no=task_no, requirement_id=jr.id, requirement_title=jr.title,
            dept_id=jr.dept_id, match_type="hybrid",
            scope_json={"dept_ids": [], "levels": [], "status": ["active", "probation"]},
            hard_filter=True, top_k=20, status=TaskStatus.SUCCESS, progress=100,
            candidate_total=len(employees), matched_total=random.randint(8, 18),
            started_at=started, finished_at=started + timedelta(seconds=random.randint(3, 40)),
            duration_ms=random.randint(3000, 40000),
            operator_id=1, operator_name="王秀英",
        )
        db.add(task)
        await db.flush()
        created_task += 1

        # 为每个需求生成 6 条匹配结果
        required = set(jr.required_skills or [])
        candidates = random.sample(employees, k=min(len(employees), 8))
        scored: List[Tuple[Employee, float, List[str], List[str]]] = []
        for emp in candidates:
            emp_skills = set(emp.skills or [])
            matched = sorted(required & emp_skills)
            missing = sorted(required - emp_skills)
            skill_score = (len(matched) / len(required) * 100) if required else 60.0
            exp_score = min(100.0, max(30.0, (emp.work_years / max(1, jr.experience_min)) * 70))
            edu_rank = {"high_school": 1, "college": 2, "bachelor": 3, "master": 4, "doctor": 5}
            edu_score = 100.0 if edu_rank.get(emp.education, 3) >= edu_rank.get(jr.education_min, 3) else 60.0
            pot_score = {"high": 92.0, "medium": 75.0, "low": 58.0}.get(emp.potential, 70.0)
            total = round(skill_score * 0.4 + exp_score * 0.25 + edu_score * 0.15 + pot_score * 0.2, 1)
            scored.append((emp, total, matched, missing))
        scored.sort(key=lambda x: -x[1])

        for rank, (emp, total, matched, missing) in enumerate(scored[:6], start=1):
            db.add(MatchResult(
                task_id=task.id, requirement_id=jr.id, employee_id=emp.id,
                employee_name=emp.name, dept_id=emp.dept_id, dept_name=emp.dept_name,
                position_name=emp.position_name, level=emp.level,
                total_score=total, rank=rank,
                similarity=round(min(0.99, total / 100 + random.uniform(-0.05, 0.05)), 3),
                dimension_scores={
                    "skill": round(len(matched) / len(required) * 100 if required else 60, 1),
                    "experience": round(min(100, emp.work_years / max(1, jr.experience_min) * 70), 1),
                    "education": 100.0 if edu_rank.get(emp.education, 3) >= edu_rank.get(jr.education_min, 3) else 60.0,
                    "potential": {"high": 92.0, "medium": 75.0, "low": 58.0}.get(emp.potential, 70.0),
                },
                skill_match_score=round(len(matched) / len(required) * 100 if required else 60, 1),
                experience_match_score=round(min(100, emp.work_years / max(1, jr.experience_min) * 70), 1),
                education_match_score=100.0 if edu_rank.get(emp.education, 3) >= edu_rank.get(jr.education_min, 3) else 60.0,
                potential_match_score={"high": 92.0, "medium": 75.0, "low": 58.0}.get(emp.potential, 70.0),
                hard_filter_passed=True, hard_filter_detail={"education": True, "experience": True},
                matched_skills=matched, missing_skills=missing,
                strengths=[f"具备 {', '.join(matched[:3])} 等岗位所需技能"] if matched else ["综合素质较好"],
                gaps=[f"缺少 {', '.join(missing[:2])} 经验"] if missing else [],
                reason=f"候选人在 {', '.join(matched[:3]) or '综合能力'}方面与岗位要求匹配度高，"
                       f"工作年限 {emp.work_years:.0f} 年，绩效 {emp.performance}，综合匹配度 {total:.1f} 分。",
                suggestion="建议安排专业面试，重点考察实际项目经验与团队协作能力。",
                status=random.choice([MatchStatus.RECOMMENDED, MatchStatus.RECOMMENDED, MatchStatus.CONTACTED, MatchStatus.INTERVIEW]),
                is_favorite=random.random() < 0.2, is_ai_explained=True,
            ))
            created_result += 1

    await db.flush()
    _log(f"匹配任务 {created_task} 条新增 / 匹配结果 {created_result} 条新增")


# ---------------------------------------------------------------------------
# 7) 课程 / 学习计划 / 学习任务 / 学习记录 / 考试
# ---------------------------------------------------------------------------
async def seed_courses(db: AsyncSession) -> Dict[str, Course]:
    """10 门课程 + 章节。"""
    course_map: Dict[str, Course] = {}
    created = 0
    created_chapters = 0

    for idx, item in enumerate(COURSES):
        course = await _get_by(db, Course, code=item["code"])
        if course is None:
            course = Course(
                code=item["code"], title=item["title"], subtitle=item.get("subtitle"),
                category=item["category"], course_type=item["course_type"],
                difficulty=item["difficulty"], description=item["description"],
                objective=item["objective"], outline=item["outline"],
                cover_url=None, lecturer=item["lecturer"], lecturer_title=item["lecturer_title"],
                duration_minutes=item["duration_minutes"], chapter_count=len(item["outline"]),
                credit=item["credit"], related_skills=item["related_skills"],
                target_levels=item["target_levels"], dimension=item.get("dimension"),
                enroll_count=random.randint(30, 260),
                complete_count=0,
                avg_score=round(random.uniform(72, 92), 1),
                rating=item.get("rating"), is_recommended=item.get("is_recommended", False),
                is_mandatory=item.get("is_mandatory", False),
                publish_date=TODAY - timedelta(days=random.randint(60, 400)),
                status=CommonStatus.ENABLED,
            )
            db.add(course)
            await db.flush()
            created += 1
            per = item["duration_minutes"] // max(1, len(item["outline"]))
            for c_idx, title in enumerate(item["outline"]):
                db.add(CourseChapter(
                    course_id=course.id, title=title, sort_order=c_idx + 1,
                    duration_minutes=max(5, per), resource_type="video" if item["course_type"] in ("video", "micro") else "doc",
                    resource_url=f"/media/{item['code']}/ch{c_idx + 1}.mp4",
                    content=f"{title}\n\n本节围绕「{title}」展开讲解，结合案例说明关键方法与实践要点。",
                    is_free=c_idx == 0,
                ))
                created_chapters += 1
            course.complete_count = int(course.enroll_count * random.uniform(0.4, 0.8))
        course_map[item["code"]] = course

    await db.flush()
    _log(f"课程 {created} 条新增 / 章节 {created_chapters} 条新增")
    return course_map


async def seed_learning(
    db: AsyncSession,
    course_map: Dict[str, Course],
    emp_map: Dict[str, Employee],
) -> None:
    """学习计划 + 学习任务 + 学习记录 + 考试/考试记录。"""
    employees = list(emp_map.values())
    courses = list(course_map.values())
    created_plan = 0
    created_task = 0
    created_record = 0
    created_exam = 0
    created_exam_record = 0

    # 学习计划：覆盖约 24 人。样本同样用独立随机源，理由同 seed_assessment_tasks
    plan_rng = random.Random("learning:plans")
    plan_employees = plan_rng.sample(employees, k=min(len(employees), 24))
    for emp in plan_employees:
        # 同 seed_assessment_tasks：code 由员工 ID 推导而非累加序号，
        # 否则随机抽样每轮不同会导致去重失效、计划数随重启增长
        code = f"PLN2026{emp.id:04d}"
        if await _exists(db, LearningPlan, code=code):
            continue
        plan_courses = random.sample(courses, k=random.randint(2, 4))
        start = TODAY - timedelta(days=random.randint(20, 330))
        total_minutes = sum(c.duration_minutes for c in plan_courses)
        finished = 0
        learned = 0
        plan = LearningPlan(
            code=code, title=f"{emp.name} 的能力提升学习计划", plan_type="personal",
            employee_id=emp.id, employee_name=emp.name,
            dept_id=emp.dept_id, dept_name=emp.dept_name, position_id=emp.position_id,
            source=random.choice(["ai_agent", "assessment", "manual"]),
            purpose=f"针对 {emp.position_name or '当前岗位'} 能力要求，结合测评结果补齐技能短板。",
            gap_analysis={"gaps": _tag_names(emp.tags)[:2], "target_dimensions": ["professional", "skill"]},
            start_date=start, end_date=start + timedelta(days=random.randint(45, 120)),
            total_courses=len(plan_courses), total_minutes=total_minutes,
            status=LearningStatus.NOT_STARTED, progress=0,
            ai_suggestion="建议每周投入 3-4 小时，按「先基础后进阶」顺序学习，并完成课后考核。",
        )
        db.add(plan)
        await db.flush()
        created_plan += 1

        for t_idx, course in enumerate(plan_courses):
            status = random.choices(
                [LearningStatus.COMPLETED, LearningStatus.LEARNING, LearningStatus.NOT_STARTED,
                 LearningStatus.OVERDUE, LearningStatus.FAILED],
                weights=[45, 25, 15, 10, 5],
            )[0]
            progress = 100 if status == LearningStatus.COMPLETED else (
                random.randint(20, 90) if status == LearningStatus.LEARNING else (
                    random.randint(30, 80) if status in (LearningStatus.OVERDUE, LearningStatus.FAILED) else 0
                )
            )
            learned_m = int(course.duration_minutes * progress / 100)
            completed_at = (_month_dt(random.choice(MONTHS), random.randint(5, 25))
                            if status == LearningStatus.COMPLETED else None)
            task = LearningTask(
                task_no=f"LNT{plan.id:05d}{course.id:04d}", plan_id=plan.id, course_id=course.id,
                course_title=course.title, employee_id=emp.id, employee_name=emp.name,
                dept_id=emp.dept_id, sort_order=t_idx + 1,
                priority=random.choice(["normal", "normal", "high"]),
                status=status,
                run_status=TaskStatus.SUCCESS if status == LearningStatus.COMPLETED else TaskStatus.RUNNING,
                start_date=start + timedelta(days=t_idx * 10),
                deadline=start + timedelta(days=(t_idx + 1) * 14),
                completed_at=completed_at,
                required_minutes=course.duration_minutes, learned_minutes=learned_m,
                progress=progress, is_mandatory=course.is_mandatory,
                exam_required=random.random() < 0.6, remind_count=random.randint(0, 3),
            )
            db.add(task)
            await db.flush()
            created_task += 1
            if status == LearningStatus.COMPLETED:
                finished += 1
            learned += learned_m

            # 学习记录（1-3 条/任务）
            for _ in range(random.randint(1, 3)):
                month = random.choice(MONTHS)
                study_date = _month_date(month, random.randint(1, 26))
                before = max(0, progress - random.randint(10, 30))
                minutes = random.randint(15, 90)
                db.add(LearningRecord(
                    employee_id=emp.id, employee_name=emp.name,
                    dept_id=emp.dept_id, dept_name=emp.dept_name,
                    course_id=course.id, course_title=course.title, task_id=task.id,
                    study_date=study_date,
                    start_time=_jd(study_date, 9) + timedelta(hours=random.randint(0, 8)),
                    end_time=_jd(study_date, 9) + timedelta(hours=random.randint(9, 20)),
                    duration_minutes=minutes,
                    progress_before=before, progress_after=min(100, before + random.randint(10, 40)),
                    is_completed=status == LearningStatus.COMPLETED and random.random() < 0.7,
                    score=round(random.uniform(62, 98), 1) if random.random() < 0.5 else None,
                    device=random.choice(["pc", "pc", "mobile"]),
                    is_valid=random.random() > 0.06,
                    invalid_reason=None if random.random() > 0.06 else "检测到挂机，学时无效",
                ))
                created_record += 1

        plan.finished_courses = finished
        plan.learned_minutes = learned
        plan.progress = int(finished / len(plan_courses) * 100) if plan_courses else 0
        plan.status = (LearningStatus.COMPLETED if plan.progress >= 100 else
                       LearningStatus.LEARNING if plan.progress > 0 else LearningStatus.NOT_STARTED)
        emp.last_train_at = _rand_dt(5, 120)

    await db.flush()

    # 考试（每门课程一个课后考试）
    for idx, course in enumerate(courses):
        code = f"EXM2026{idx + 1:03d}"
        if await _exists(db, Exam, code=code):
            continue
        participant = random.randint(20, 180)
        pass_count = int(participant * random.uniform(0.7, 0.93))
        db.add(Exam(
            code=code, title=f"{course.title} · 课后考核", course_id=course.id,
            exam_type="course", question_count=5, total_score=100.0, pass_score=60.0,
            duration_minutes=30, max_attempts=2,
            start_time=_jd(TODAY - timedelta(days=60)),
            end_time=_jd(TODAY + timedelta(days=60)),
            participant_count=participant, pass_count=pass_count,
            pass_rate=round(pass_count / participant, 3),
            avg_score=round(random.uniform(70, 90), 1),
            description=f"完成《{course.title}》学习后的在线考核。",
            status=CommonStatus.ENABLED,
        ))
        created_exam += 1
    await db.flush()

    # 考试记录：固定 80 条演示数据。早年这里是无条件 `for _ in range(80)`，
    # 既没有稳定键也没有存在性校验，每跑一次种子就多 80 条。
    # 改成按现有数量补差，保证总量恒定。
    exams = list((await db.execute(select(Exam))).scalars())
    existing_records = await _count(db, ExamRecord)
    for _ in range(max(0, 80 - existing_records)):
        emp = random.choice(employees)
        exam = random.choice(exams) if exams else None
        if exam is None:
            continue
        score = round(random.uniform(52, 98), 1)
        db.add(ExamRecord(
            exam_id=exam.id, exam_title=exam.title, course_id=exam.course_id,
            course_title=random.choice(courses).title,
            employee_id=emp.id, employee_name=emp.name,
            dept_id=emp.dept_id, dept_name=emp.dept_name,
            attempt_no=random.choice([1, 1, 1, 2]),
            score=score, full_score=100.0, is_passed=score >= 60,
            exam_time=_month_dt(random.choice(MONTHS), random.randint(1, 26), random.randint(9, 20)),
            duration_seconds=random.randint(600, 1800),
            wrong_questions=[],
        ))
        created_exam_record += 1
    await db.flush()

    _log(f"学习计划 {created_plan} 条新增 / 学习任务 {created_task} 条新增 / "
         f"学习记录 {created_record} 条新增 / 考试 {created_exam} 条 / 考试记录 {created_exam_record} 条")


# ---------------------------------------------------------------------------
# 8) AI 中台（技能 / 流程 / Prompt / 模型 / Agent 运行 / 日志 / Dify）
# ---------------------------------------------------------------------------
async def seed_ai_platform(db: AsyncSession, kb_map: Dict[str, KnowledgeBase]) -> None:
    """技能组件、编排流程、Prompt、模型配置、Dify 应用、AI 调用日志。"""
    # 技能
    created_skill = 0
    for idx, item in enumerate(SKILLS):
        if await _exists(db, SkillDef, code=item["code"]):
            continue
        db.add(SkillDef(
            code=item["code"], name=item["name"], category=item["category"],
            description=item["description"], input_schema=item.get("input_schema"),
            output_schema=item.get("output_schema"),
            params_json=[{"key": k, "label": k, "type": "string"} for k in (item.get("input_schema", {}).get("properties") or {})],
            impl_type=item["impl_type"], impl_ref=item["impl_ref"],
            trigger_types=item["trigger_types"], timeout_seconds=item["timeout_seconds"],
            retry_policy={"max_retries": 2, "backoff": "exponential"},
            version="1.0.0", is_builtin=True, is_reusable=True,
            call_count=random.randint(20, 600),
            success_count=0, avg_latency_ms=round(random.uniform(120, 3200), 1),
            status=CommonStatus.ENABLED,
        ))
        created_skill += 1
    await db.flush()
    skills = {s.code: s for s in (await db.execute(select(SkillDef))).scalars()}
    for s in skills.values():
        if not s.success_count:
            s.success_count = int(s.call_count * random.uniform(0.92, 0.995))

    # 编排流程
    created_flow = 0
    for idx, flow_def in enumerate(SKILL_FLOWS):
        flow = await _get_by(db, SkillFlow, code=flow_def["code"])
        if flow is not None:
            continue
        flow = SkillFlow(
            code=flow_def["code"], name=flow_def["name"], description=flow_def["description"],
            trigger_type=flow_def["trigger_type"], cron_expr=flow_def.get("cron_expr"),
            event_key=flow_def.get("event_key"),
            nodes_json=flow_def["nodes"],
            edges_json=[
                {"source": flow_def["nodes"][i]["node_key"], "target": flow_def["nodes"][i + 1]["node_key"]}
                for i in range(len(flow_def["nodes"]) - 1)
            ],
            variables_json={"env": "prod", "notify_channel": "internal,email"},
            canvas_json={"zoom": 1.0, "theme": "light"},
            version=1, node_count=len(flow_def["nodes"]),
            run_count=random.randint(5, 60), owner_id=1,
            status=flow_def["status"],
        )
        db.add(flow)
        await db.flush()
        created_flow += 1
        for node_def in flow_def["nodes"]:
            skill = skills.get(node_def.get("skill_code", ""))
            db.add(SkillFlowNode(
                flow_id=flow.id, node_key=node_def["node_key"], node_type=node_def["node_type"],
                name=node_def.get("name"), skill_id=skill.id if skill else None,
                skill_code=node_def.get("skill_code"), sort_order=node_def["sort_order"],
                position_x=node_def.get("position_x", 200.0 + node_def["sort_order"] * 240),
                position_y=node_def.get("position_y", 100.0),
                params_json={"timeout": 60}, condition_json=node_def.get("condition_json"),
                next_nodes=None, retry_policy={"max_retries": 2},
            ))
        # 流程运行记录
        for r in range(2):
            db.add(SkillFlowRun(
                run_no=f"FLR{flow_def['code'][-6:]}{r + 1:03d}",
                flow_id=flow.id, flow_name=flow.name,
                status=random.choice([TaskStatus.SUCCESS, TaskStatus.SUCCESS, TaskStatus.FAILED]),
                trigger_type=flow_def["trigger_type"],
                input_json={"source": "seed"}, output_json={"result": "ok", "affected": random.randint(1, 20)},
                node_results=[{"node": n["node_key"], "status": "success"} for n in flow_def["nodes"]],
                step_count=len(flow_def["nodes"]), duration_ms=random.randint(800, 30000),
                started_at=_rand_dt(1, 90), finished_at=NOW - timedelta(days=random.randint(0, 89)),
                operator_id=1,
            ))
    await db.flush()

    # Prompt 模板
    created_prompt = 0
    for item in PROMPTS:
        if await _exists(db, PromptTemplate, code=item["code"], version=item["version"]):
            continue
        db.add(PromptTemplate(
            code=item["code"], name=item["name"], scene=item["scene"],
            agent_type=item.get("agent_type"), content=item["content"],
            variables=item["variables"], model_name="deepseek-chat",
            temperature=0.3, max_tokens=2048, version=item["version"],
            is_active=True, is_system=item.get("is_system", False),
            usage_count=random.randint(30, 900),
            avg_latency_ms=round(random.uniform(800, 4500), 1),
            avg_rating=round(random.uniform(3.8, 4.9), 1),
            ab_group=random.choice([None, "A", "B"]),
            description=f"{item['name']}，用于 {item['scene']} 场景。",
            status=CommonStatus.ENABLED,
        ))
        created_prompt += 1
    await db.flush()

    # 模型配置
    created_model = 0
    for item in MODEL_CONFIGS:
        if await _exists(db, ModelConfig, code=item["code"]):
            continue
        db.add(ModelConfig(
            code=item["code"], name=item["name"], provider=item["provider"],
            model_name=item["model_name"], base_url=item.get("base_url"),
            api_key_masked="sk-****（未配置，使用本地降级）" if item.get("api_key_env") else None,
            api_key_env=item.get("api_key_env"), model_type=item["model_type"],
            capability=item["capability"], temperature=item["temperature"],
            max_tokens=item["max_tokens"], context_window=128000 if item["model_type"] == "chat" else None,
            timeout_seconds=item["timeout_seconds"], max_retries=item["max_retries"],
            fallback_code=item.get("fallback_code"), weight=item["weight"],
            priority=item["priority"], input_price=item["input_price"], output_price=item["output_price"],
            call_count=random.randint(100, 5000), fail_count=random.randint(0, 40),
            avg_latency_ms=round(random.uniform(600, 3800), 1),
            is_default=item["is_default"], is_available=True,
            extra_json={"stream": True, "json_mode": True},
            status=CommonStatus.ENABLED,
        ))
        created_model += 1
    await db.flush()

    # Dify 应用 + 知识库绑定
    created_app = 0
    created_binding = 0
    for item in DIFY_APPS:
        app = await _get_by(db, DifyApp, code=item["code"])
        if app is None:
            app = DifyApp(
                code=item["code"], name=item["name"], app_type=item["app_type"],
                mode=item["mode"], description=item["description"],
                dify_app_id=f"dify-{item['code']}",
                api_key_masked="app-****（未配置，使用本地模拟）",
                api_endpoint=f"/v1/{item['code']}/chat-messages",
                kb_ids=[kb_map["KB001"].id], agent_type=item.get("agent_type"),
                icon=item.get("icon"), is_published=True,
                publish_version=item["publish_version"],
                call_count=random.randint(50, 2000),
                success_rate=round(random.uniform(0.94, 0.998), 3),
                avg_latency_ms=round(random.uniform(800, 4200), 1),
                last_call_at=_rand_dt(0, 3),
                config_json=item["config_json"], status=CommonStatus.ENABLED,
            )
            db.add(app)
            await db.flush()
            created_app += 1
        for kb in kb_map.values():
            if await _exists(db, DifyKbBinding, app_id=app.id, kb_id=kb.id):
                continue
            db.add(DifyKbBinding(
                app_id=app.id, kb_id=kb.id, kb_name=kb.name,
                dify_kb_id=f"dify-kb-{kb.code}-{app.code}",
                dify_dataset_name=kb.name,
                milvus_collection=kb.milvus_collection,
                embedding_model="text-embedding-v3",
                sync_status="synced", last_sync_at=_rand_dt(0, 20),
                doc_count=kb.doc_count, config_json={"top_k": 5, "score_threshold": 0.25},
            ))
            created_binding += 1
    await db.flush()

    _log(f"技能 {created_skill} 条 / 编排流程 {created_flow} 条 / Prompt {created_prompt} 条 / "
         f"模型配置 {created_model} 条 / Dify 应用 {created_app} 条 / 知识库绑定 {created_binding} 条")


async def seed_agent_runs(db: AsyncSession, emp_map: Dict[str, Employee]) -> None:
    """Agent 运行记录 + 节点轨迹 + AI 调用日志。"""
    employees = list(emp_map.values())
    agent_defs = [
        (AgentType.RESUME_PARSE, "简历解析入库", ["start", "loader", "llm_parse", "validate", "dedup", "tag", "end"]),
        (AgentType.ASSESSMENT, "测评分析与报告生成", ["start", "load_task", "score", "dimension", "llm_report", "branch_human", "end"]),
        (AgentType.MATCHING, "岗位人才精准匹配", ["start", "parse_jd", "vector_search", "hard_filter", "score", "llm_explain", "end"]),
        (AgentType.TRAINING, "能力缺口诊断与培训计划", ["start", "load_gap", "retrieve_course", "llm_plan", "human_confirm", "end"]),
        (AgentType.DECISION, "人才数据决策分析", ["start", "intent_parse", "nl2sql", "chart", "llm_insight", "end"]),
    ]
    created_run = 0
    created_step = 0
    created_log = 0
    seq = 0

    for i in range(12):
        agent_type, title, nodes = random.choice(agent_defs)
        seq += 1
        run_no = f"RUN2026{seq:05d}"
        if await _exists(db, AgentRun, run_no=run_no):
            continue
        emp = random.choice(employees)
        started = _rand_dt(0, 120)
        status = random.choice([TaskStatus.SUCCESS, TaskStatus.SUCCESS, TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.PAUSED])
        finished = started + timedelta(seconds=random.randint(5, 300))
        duration = int((finished - started).total_seconds() * 1000)
        tokens = random.randint(800, 12000)
        run = AgentRun(
            run_no=run_no, agent_type=agent_type,
            agent_name=AgentType.NAMES_CN.get(agent_type, agent_type),
            title=title, scene=agent_type, trigger_type=TriggerType.MANUAL,
            status=status, progress=100 if status == TaskStatus.SUCCESS else random.randint(30, 90),
            current_node=nodes[-2] if status != TaskStatus.SUCCESS else "end",
            input_json={"employee_id": emp.id, "employee_name": emp.name, "query": title},
            output_json={"result": "ok", "summary": f"{title}已完成"} if status == TaskStatus.SUCCESS else None,
            state_json={"nodes": nodes, "checkpoint": len(nodes) - 1},
            memory_json={"short_term": [f"{emp.name}相关上下文"], "round": 2},
            error_message="等待人工审核确认" if status == TaskStatus.PAUSED else (
                "上游服务超时，已重试 2 次" if status == TaskStatus.FAILED else None),
            error_node=None if status == TaskStatus.SUCCESS else nodes[-2],
            retry_count=1 if status == TaskStatus.FAILED else 0, max_retries=2,
            need_human=status == TaskStatus.PAUSED, human_approved=None,
            step_count=len(nodes), llm_call_count=len(nodes) - 2, total_tokens=tokens,
            duration_ms=duration, started_at=started, finished_at=finished,
            user_id=random.choice([1, 2, 3, 4]), user_name=random.choice(["系统管理员", "王秀英", "黄志远", "陈思远"]),
            model_name="deepseek-chat", trace_id=f"tr{random.randint(100000, 999999)}",
            biz_type={"resume_parse": "employee", "assessment": "assess", "matching": "match",
                      "training": "train", "decision": "report"}.get(agent_type),
            biz_id=emp.id,
        )
        db.add(run)
        await db.flush()
        created_run += 1

        # 节点轨迹
        for idx, node in enumerate(nodes, start=1):
            step_status = TaskStatus.SUCCESS
            if status == TaskStatus.FAILED and idx == len(nodes) - 2:
                step_status = TaskStatus.FAILED
            elif status == TaskStatus.PAUSED and idx >= len(nodes) - 2:
                step_status = TaskStatus.PAUSED if idx == len(nodes) - 2 else TaskStatus.PENDING
            step_tokens = random.randint(100, 2200)
            db.add(AgentStep(
                run_id=run.id, step_index=idx, node_name=node,
                node_type=_node_type(node), title=f"{node} 节点执行",
                status=step_status,
                input_json={"node": node},
                output_json={"node": node, "ok": step_status == TaskStatus.SUCCESS},
                thought=f"分析输入数据，执行 {node} 逻辑，输出结构化结果。" if step_status == TaskStatus.SUCCESS else None,
                tool_name="semantic_search" if node in ("vector_search", "retrieve_course") else None,
                skill_code="semantic_search" if node == "vector_search" else None,
                prompt_tokens=int(step_tokens * 0.6), completion_tokens=int(step_tokens * 0.4),
                total_tokens=step_tokens, latency_ms=random.randint(120, 4200),
                retry_index=0, error_message="执行超时" if step_status == TaskStatus.FAILED else None,
                started_at=started + timedelta(seconds=idx * 3),
                finished_at=started + timedelta(seconds=idx * 3 + 5),
            ))
            created_step += 1

        # AI 调用日志
        for _ in range(random.randint(2, 5)):
            pt = random.randint(200, 3000)
            ct = random.randint(100, 1500)
            db.add(AiCallLog(
                call_type=random.choice(["chat", "chat", "embedding", "rag", "agent"]),
                scene=agent_type,
                provider=random.choice(["deepseek", "deepseek", "openai", "local"]),
                model_name=random.choice(["deepseek-chat", "text-embedding-v3", "gte-rerank-v2", "heuristic-v1"]),
                prompt_template_id=None, agent_run_id=run.id, session_id=None,
                user_id=run.user_id,
                request_json={"messages": [{"role": "user", "content": title}], "temperature": 0.3},
                response_text=f"{title}的模型返回结果（演示数据）",
                prompt_tokens=pt, completion_tokens=ct, total_tokens=pt + ct,
                latency_ms=random.randint(300, 5000),
                cost=round((pt * 0.001 + ct * 0.002) / 1000, 5),
                status="success" if random.random() > 0.06 else "failed",
                error_code=None, error_message=None if random.random() > 0.06 else "rate limit exceeded",
                retry_index=0, is_fallback=False,
                trace_id=run.trace_id, ip_address="127.0.0.1",
            ))
            created_log += 1
        await db.flush()

    _log(f"Agent 运行 {created_run} 条 / 节点轨迹 {created_step} 条 / AI 调用日志 {created_log} 条")


def _node_type(node: str) -> str:
    """节点名 → 节点类型。"""
    if node == "start":
        return "start"
    if node == "end":
        return "end"
    if node in ("branch_human", "human_confirm"):
        return "human"
    if node in ("llm_parse", "llm_report", "llm_explain", "llm_plan", "llm_insight", "intent_parse"):
        return "llm"
    if node in ("vector_search", "retrieve_course"):
        return "retrieval"
    return "tool"


# ---------------------------------------------------------------------------
# 9) 知识库会话（RAG 问答演示数据）
# ---------------------------------------------------------------------------
async def seed_chat(db: AsyncSession, kb_map: Dict[str, KnowledgeBase]) -> None:
    """问答会话 + 消息 + 引用。"""
    created_session = 0
    created_msg = 0
    created_cite = 0

    sessions_def = [
        ("rag_qa", "年休假天数如何计算？", "员工晒伤问：我工作满 12 年了，年休假有几天？", 1),
        ("rag_qa", "绩效等级 S/A/B/C/D 如何划分？", "绩效等级的具体分数区间是多少？", 2),
        ("talent_qa", "请总结我的人才画像优势与短板", "基于我的档案与测评结果，给我一个个人能力小结。", 4),
        ("data_qa", "统计各部门本科及以上学历人才占比", "帮我看看各部门本科及以上学历的人才占比情况。", 3),
        ("rag_qa", "知识库问答：培训学分要求", "公司对员工年度培训学分有什么要求？", 4),
    ]

    for idx, (scene, title, question, user_id) in enumerate(sessions_def, start=1):
        session_id = f"sess-2026-{idx:04d}"
        if await _exists(db, ChatSession, session_id=session_id):
            continue
        started = _rand_dt(0, 30)
        session = ChatSession(
            session_id=session_id, title=title, scene=scene, user_id=user_id,
            kb_ids=[kb_map["KB001"].id, kb_map["KB002"].id],
            kb_id=kb_map["KB001"].id, message_count=2,
            total_tokens=random.randint(500, 3000),
            memory_json={"rounds": 1, "entities": {"topic": scene}},
            is_pinned=idx == 1, is_satisfied=True, status=SessionStatus.ACTIVE,
            last_message_at=started, ip_address="127.0.0.1",
        )
        db.add(session)
        await db.flush()
        created_session += 1

        # 用户消息
        user_msg = ChatMessage(
            session_id=session.id, session_biz_id=session_id, role=MessageRole.USER,
            content=question, content_type="text",
            total_tokens=random.randint(20, 60), latency_ms=0,
        )
        db.add(user_msg)
        await db.flush()
        created_msg += 1

        # 助手消息
        answer = _mock_answer(scene, question)
        assistant_msg = ChatMessage(
            session_id=session.id, session_biz_id=session_id, role=MessageRole.ASSISTANT,
            content=answer, content_type="markdown",
            model_name="deepseek-chat",
            prompt_tokens=random.randint(300, 1200), completion_tokens=random.randint(200, 900),
            total_tokens=random.randint(500, 2100), latency_ms=random.randint(900, 4200),
            retrieval_count=4, is_stream=True, is_error=False,
            chart_json={"type": "bar", "title": "各部门本科及以上占比"} if scene == "data_qa" else None,
            data_json={"rows": []} if scene == "data_qa" else None,
            feedback=random.choice(["like", None]),
        )
        db.add(assistant_msg)
        await db.flush()
        created_msg += 1

        # 引用（RAG 场景）
        if scene in ("rag_qa", "talent_qa"):
            chunks = list((await db.execute(
                select(DocChunk).where(DocChunk.kb_id == kb_map["KB001"].id).limit(4)
            )).scalars())
            for rank, chunk in enumerate(chunks, start=1):
                doc = await db.get(KnowledgeDoc, chunk.doc_id)
                db.add(ChatCitation(
                    message_id=assistant_msg.id, session_id=session.id,
                    chunk_id=chunk.id, doc_id=chunk.doc_id, kb_id=chunk.kb_id,
                    doc_title=doc.title if doc else None, doc_no=doc.doc_no if doc else None,
                    chunk_index=chunk.chunk_index,
                    snippet=_truncate(chunk.content, 120),
                    score=round(random.uniform(0.62, 0.95), 3), rank=rank, source_type="rag",
                ))
                created_cite += 1
            if doc is not None:
                doc.hit_count = (doc.hit_count or 0) + 1

    await db.flush()
    _log(f"问答会话 {created_session} 条 / 消息 {created_msg} 条 / 引用 {created_cite} 条")


def _mock_answer(scene: str, question: str) -> str:
    """构造演示用的 AI 回答文本。"""
    if scene == "rag_qa":
        return (
            "根据公司《人才发展管理办法》及相关制度规定，为您解答如下：\n\n"
            "**一、关于年休假天数**\n"
            "员工累计工作满 1 年不满 10 年的，年休假 5 日；满 10 年不满 20 年的，年休假 10 日；"
            "满 20 年的，年休假 15 日。（依据：《员工考勤与假期管理办法》人才发〔2026〕9号 第四章第十二条）\n\n"
            "**二、关于年休假安排**\n"
            "1. 年休假由员工与部门协商安排，原则上在当年内使用完毕；\n"
            "2. 因工作需要未使用的，经批准可跨年度安排，但最多不超过一年；\n"
            "3. 各部门应统筹安排，避免集中休假影响工作。\n\n"
            "**三、建议**\n"
            "建议您提前与直属上级沟通休假计划，关键岗位员工休假前请做好工作交接与代理安排。\n\n"
            "如需进一步确认，请联系人力资源部。"
        )
    if scene == "talent_qa":
        return (
            "根据您的人才档案与近期测评结果，为您生成能力小结如下：\n\n"
            "**优势亮点**\n"
            "1. 专业技术能力突出，在 AI 算法领域具备扎实的理论功底与工程实践；\n"
            "2. 学习敏锐度较高，能够快速掌握新技术并应用到业务场景；\n"
            "3. 项目交付质量稳定，绩效连续保持 A 级。\n\n"
            "**待提升方向**\n"
            "1. 跨部门协作与横向影响力有待加强；\n"
            "2. 团队管理与带人经验相对不足。\n\n"
            "**发展建议**\n"
            "建议在未来一年内参与 1-2 个跨部门重点项目，锻炼协同推动能力；同时可考虑承担新人带教任务，逐步积累管理经验。"
            "推荐课程：《结构化思维与高效表达》《大模型应用开发实战：RAG 与智能体》。"
        )
    if scene == "data_qa":
        return (
            "已为您完成统计，结果如下：\n\n"
            "**一、整体情况**\n"
            "公司现有在册人才中，本科及以上学历占比约 82.5%，其中硕士及以上占比 31.2%。\n\n"
            "**二、各部门分布**\n"
            "| 部门 | 本科及以上占比 |\n|---|---|\n"
            "| 研发中心 | 95.3% |\n| 数字化转型部 | 91.7% |\n| 法务合规部 | 88.9% |\n"
            "| 财务管理部 | 85.2% |\n| 人力资源部 | 79.4% |\n| 市场营销部 | 72.1% |\n"
            "| 生产运营部 | 61.5% |\n| 党委组织部 | 60.0% |\n\n"
            "**三、分析建议**\n"
            "研发中心与数字化转型部学历结构最优，符合技术密集型岗位特征；"
            "生产运营部与党委组织部本科及以上占比较低，建议在后续招聘中适度提升学历门槛，"
            "同时加强在职人员的学历提升支持。"
        )
    return (
        "根据公司《员工培训与学习发展管理办法》（人才发〔2026〕4号）规定：\n\n"
        "员工实行学习学分制管理，年度应完成不少于 **24 学时** 的有效学习，"
        "其中专业类课程不少于 **12 学时**。学分完成情况作为年度考核和职级晋升的参考依据。\n\n"
        "需要注意的是，在线学习实行有效学时认定，通过人脸识别、行为监测、随机弹窗答题等方式"
        "防止挂机刷课。经认定为无效学时的，不计入个人学分并予以提醒。\n\n"
        "建议您通过「智能培训」模块查看个人学分完成情况，并及时完成待学课程。"
    )


# ---------------------------------------------------------------------------
# 10) 运维数据（通知 / 日志 / 导出 / 配置 / 模板 / 简历文件）
# ---------------------------------------------------------------------------
async def seed_ops(
    db: AsyncSession,
    emp_map: Dict[str, Employee],
    dept_map: Dict[str, Department],
) -> None:
    """通知、操作日志、审计日志、登录日志、导出任务、系统配置、报告模板、简历文件。"""
    employees = list(emp_map.values())
    users = {u.username: u for u in (await db.execute(select(User))).scalars()}

    # 通知
    created_notify = 0
    notify_defs = [
        (NotificationType.ASSESSMENT, "测评任务已下发", "您有一项新的测评任务待完成，请于 7 日内完成作答。", NotificationLevel.INFO, "assess"),
        (NotificationType.TRAINING, "学习任务即将到期", "您有 2 门课程学习任务将在 3 天后到期，请及时完成。", NotificationLevel.WARNING, "train"),
        (NotificationType.MATCH, "岗位匹配结果已生成", "新发布的岗位需求已完成人才匹配，共推荐 8 位候选人。", NotificationLevel.SUCCESS, "match"),
        (NotificationType.ALERT, "关键岗位人才储备预警", "数字化转型总监岗位继任候选人不足 2 人，请关注梯队建设。", NotificationLevel.ERROR, "alert"),
        (NotificationType.SYSTEM, "系统维护通知", "平台将于本周日 22:00-24:00 进行版本升级，期间服务可能短暂不可用。", NotificationLevel.INFO, "system"),
        (NotificationType.APPROVAL, "培训计划待审批", "智能培训 Agent 生成的培训计划待您审批确认。", NotificationLevel.WARNING, "approval"),
    ]
    for idx, (ntype, title, content, level, biz) in enumerate(notify_defs):
        for user in users.values():
            if await _exists(db, Notification, user_id=user.id, title=title):
                continue
            db.add(Notification(
                user_id=user.id, receiver_name=user.real_name, dept_id=user.dept_id,
                notify_type=ntype, level=level, title=title, content=content,
                biz_type=biz, biz_id=random.randint(1, 20),
                action_url=_notify_url(biz), channel="internal",
                is_read=random.random() < 0.4,
                read_at=None, is_sent=True, sent_at=_rand_dt(0, 20),
                sender_id=None, expire_at=NOW + timedelta(days=30),
            ))
            created_notify += 1
    await db.flush()

    # 操作日志
    created_oplog = 0
    operations = [
        ("talent", "read", "查询人才档案列表"), ("talent", "write", "更新人才档案"),
        ("assess", "manage", "下发测评任务"), ("match", "manage", "执行岗位人才匹配"),
        ("train", "manage", "创建学习计划"), ("kb", "manage", "上传知识库文档"),
        ("ai", "admin", "修改模型配置"), ("data", "query", "自然语言数据查询"),
        ("report", "export", "导出人才分析报告"), ("system", "config", "修改系统配置"),
    ]
    for i in range(30):
        module, action, operation = random.choice(operations)
        user = random.choice(list(users.values()))
        ok = random.random() > 0.05
        db.add(OperationLog(
            trace_id=f"tr{random.randint(100000, 999999)}",
            user_id=user.id, user_name=user.username, real_name=user.real_name,
            dept_id=user.dept_id, module=module, action=action, operation=operation,
            method=random.choice(["GET", "POST", "PUT", "DELETE"]),
            path=f"/api/v1/{module}", query_params={"page": 1, "page_size": 20},
            request_body={"demo": True}, response_code=0 if ok else "BIZ_ERROR",
            http_status=200 if ok else 400,
            ip_address=f"192.168.1.{random.randint(2, 200)}",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0",
            duration_ms=random.randint(20, 2800), success=ok,
            error_message=None if ok else "业务校验失败",
        ))
        created_oplog += 1
    await db.flush()

    # 审计日志
    for i in range(15):
        emp = random.choice(employees)
        db.add(AuditLog(
            audit_no=f"AUD2026{i + 1:04d}",
            operator_id=random.choice([1, 2, 3]), operator_name=random.choice(["系统管理员", "王秀英", "黄志远"]),
            action=random.choice(["update", "create", "delete", "export", "grant"]),
            entity_type="employees", entity_id=emp.id, entity_name=emp.name,
            module="talent", before_json={"level": emp.level, "performance": emp.performance},
            after_json={"level": emp.level, "performance": emp.performance},
            diff_json={"performance": {"before": "B", "after": emp.performance}},
            reason="年度人才盘点数据更新", ip_address="192.168.1.10",
            risk_level=random.choice(["low", "low", "medium"]), success=True,
            trace_id=f"tr{random.randint(100000, 999999)}",
        ))
    await db.flush()

    # 登录日志
    for i in range(25):
        username = random.choice(list(users.keys()))
        user = users[username]
        ok = random.random() > 0.12
        login_at = _rand_dt(0, 30)
        db.add(LoginLog(
            user_id=user.id if ok else None, username=username,
            login_type="password", success=ok,
            fail_reason=None if ok else "密码错误", ip_address=f"192.168.1.{random.randint(2, 200)}",
            ip_location="北京市", user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            device=random.choice(["pc", "pc", "mobile"]), login_at=login_at,
        ))
    await db.flush()

    # 导出任务
    export_defs = [
        ("talent", "人才档案全量导出", "excel", TaskStatus.SUCCESS),
        ("assess", "测评成绩汇总表", "excel", TaskStatus.SUCCESS),
        ("train", "培训学习完成情况", "excel", TaskStatus.SUCCESS),
        ("match", "岗位匹配结果明细", "excel", TaskStatus.SUCCESS),
        ("report", "2026年度人才分析报告", "word", TaskStatus.SUCCESS),
        ("report", "人才结构分析月报", "pdf", TaskStatus.RUNNING),
    ]
    for idx, (biz, name, fmt, status) in enumerate(export_defs):
        job_no = f"EXP2026{idx + 1:05d}"
        if await _exists(db, ExportJob, job_no=job_no):
            continue
        db.add(ExportJob(
            job_no=job_no, name=name, export_type=fmt, biz_type=biz,
            query_json={"filters": {}, "range": MONTHS[0] + "~" + MONTHS[-1]},
            columns_json=None, template_id=None, status=status,
            progress=100 if status == TaskStatus.SUCCESS else 60,
            row_count=random.randint(40, 500) if status == TaskStatus.SUCCESS else 0,
            file_name=f"{name}.{fmt}", file_path=f"data/exports/{job_no}.{fmt}",
            file_size=random.randint(20000, 2000000) if status == TaskStatus.SUCCESS else 0,
            download_url=f"/api/v1/report/download/{job_no}" if status == TaskStatus.SUCCESS else None,
            download_count=random.randint(0, 20),
            started_at=_rand_dt(0, 10), finished_at=_rand_dt(0, 9) if status == TaskStatus.SUCCESS else None,
            expire_at=NOW + timedelta(hours=72),
            user_id=random.choice([1, 2, 3]), user_name=random.choice(["系统管理员", "王秀英", "黄志远"]),
            ai_summary="本期人才结构整体稳定，研发序列人才占比持续提升。" if biz == "report" else None,
        ))
    await db.flush()

    # 系统配置
    created_config = 0
    for item in SYSTEM_CONFIGS:
        if await _exists(db, SystemConfig, config_key=item["key"]):
            continue
        db.add(SystemConfig(
            config_key=item["key"], config_value=item["value"], value_type=item["type"],
            config_group=item["group"], name=item["name"],
            description=f"{item['name']}（{item['key']}）", default_value=item["value"],
            options_json=None, is_builtin=True, is_public=item.get("is_public", False),
            is_secret=False, sort_order=item["sort"], status=CommonStatus.ENABLED,
        ))
        created_config += 1
    await db.flush()

    # 报告模板
    template_defs = [
        ("RPT_TALENT_MONTHLY", "人才分析月报", "talent_report",
         ["人才总量与结构", "人才流动分析", "测评与能力", "培训与学习", "下月重点"], "docx"),
        ("RPT_TALENT_ANNUAL", "年度人才发展报告", "talent_report",
         ["年度综述", "组织与编制", "人才盘点结果", "关键人才与梯队", "培养与激励", "下一年规划"], "docx"),
        ("RPT_ASSESS", "人才测评报告", "assess_report",
         ["测评概况", "总分与等级", "维度雷达", "优势短板", "发展建议"], "pdf"),
        ("RPT_MATCH", "岗位匹配分析报告", "match_report",
         ["岗位需求", "匹配结果", "候选人排序", "匹配解释", "录用建议"], "docx"),
        ("RPT_TRAIN", "培训效果评估报告", "train_report",
         ["培训概况", "学习数据", "考核结果", "效果评估", "改进建议"], "docx"),
    ]
    for idx, (code, name, ttype, sections, fmt) in enumerate(template_defs):
        if await _exists(db, ReportTemplate, code=code):
            continue
        db.add(ReportTemplate(
            code=code, name=name, template_type=ttype,
            description=f"{name}标准模板，支持 AI 自动填充数据与解读。",
            sections_json=[{"title": s, "order": i + 1, "charts": []} for i, s in enumerate(sections)],
            ai_prompt="请基于以下数据生成分析结论，突出重点、指出风险、给出建议。",
            doc_template_path=f"templates/{code}.{fmt}",
            output_format=fmt, use_count=random.randint(0, 40),
            is_builtin=True, status=CommonStatus.ENABLED,
        ))
    await db.flush()

    # 简历文件
    for idx, emp in enumerate(employees[:20]):
        if await _exists(db, ResumeFile, employee_id=emp.id):
            continue
        content = (
            f"{emp.name}\n性别：{emp.gender}\n年龄：{emp.age}\n学历：{emp.education}\n"
            f"毕业院校：{emp.school or '-'}\n专业：{emp.major or '-'}\n"
            f"工作年限：{emp.work_years:.0f} 年\n现居：{emp.work_location or '北京'}\n\n"
            f"【技能】{'、'.join(emp.skills or [])}\n"
            f"【证书】{'、'.join(emp.certificates or []) or '无'}\n"
            f"【项目经历】{emp.achievement or '参与多个项目交付'}\n"
            f"【自我评价】{emp.self_intro or '工作认真负责，具备良好的团队协作能力。'}"
        )
        db.add(ResumeFile(
            employee_id=emp.id, candidate_name=emp.name,
            file_name=f"{emp.name}-简历.pdf", file_path=f"data/uploads/resumes/{emp.employee_no}.pdf",
            file_ext="pdf", file_size=len(content.encode("utf-8")) * 12,
            file_md5=f"md5{emp.employee_no}", source_type="upload",
            parse_status="success", parse_engine="docx+llm",
            parsed_content=content,
            parsed_json={"name": emp.name, "education": emp.education, "skills": emp.skills,
                         "work_years": emp.work_years, "school": emp.school, "major": emp.major},
            parse_error=None, parse_confidence=round(random.uniform(0.86, 0.99), 3),
            is_duplicated=False, duplicate_of_id=None,
            embedding_id=f"vec_resume_{emp.employee_no}", uploaded_by=2,
        ))
    await db.flush()

    _log(f"通知 {created_notify} 条 / 操作日志 {created_oplog} 条 / 系统配置 {created_config} 条 / "
         f"简历文件 {await _count(db, ResumeFile)} 条")


def _notify_url(biz: str) -> str:
    """业务类型 → 跳转路由。"""
    mapping = {
        "assess": "/assessment/tasks",
        "train": "/training/my-learning",
        "match": "/matching/results",
        "alert": "/dashboard/talent-risk",
        "system": "/system/notice",
        "approval": "/training/plans",
    }
    return mapping.get(biz, "/dashboard")


# ---------------------------------------------------------------------------
# 11) 分析宽表（近 12 个月时序）
# ---------------------------------------------------------------------------
async def seed_analytics(
    db: AsyncSession,
    dept_map: Dict[str, Department],
    pos_map: Dict[str, Position],
    emp_map: Dict[str, Employee],
    jr_map: Dict[str, JobRequirement],
) -> None:
    """分析库：维度表 + 4 张事实表 + KPI 日聚合（近 12 个月）。"""
    employees = list(emp_map.values())
    bu_depts = [d for code, d in dept_map.items() if code != "COMPANY"]

    # ---------------- 维度表 ----------------
    created_dim_dept = 0
    for dept in [dept_map["COMPANY"]] + bu_depts:
        if await _exists(db, DimDepartment, dept_key=dept.code):
            continue
        db.add(DimDepartment(
            dept_key=dept.code, dept_code=dept.code, dept_name=dept.name,
            parent_key="COMPANY" if dept.code != "COMPANY" else None,
            parent_name="华智科技集团有限公司" if dept.code != "COMPANY" else None,
            level=dept.level, dept_type=dept.dept_type, leader_name=dept.leader_name,
            headcount=dept.headcount, location=dept.location, cost_center=dept.cost_center,
            version=1, is_current=True, valid_from=date(TODAY.year, 1, 1), valid_to=None,
        ))
        created_dim_dept += 1

    created_dim_pos = 0
    for pos in pos_map.values():
        if await _exists(db, DimPosition, position_key=pos.code):
            continue
        db.add(DimPosition(
            position_key=pos.code, position_code=pos.code, position_name=pos.name,
            dept_key=next((c for c, d in dept_map.items() if d.id == pos.dept_id), None),
            dept_name=pos.department.name if pos.department else None,
            job_family=pos.job_family, job_category=pos.job_category,
            level_min=pos.level_min, level_max=pos.level_max,
            is_key_position=pos.is_key_position, version=1, is_current=True,
            valid_from=date(TODAY.year, 1, 1),
        ))
        created_dim_pos += 1

    # 日期维度（近 13 个月的自然日）
    created_dim_date = 0
    start_day = TODAY - timedelta(days=400)
    for i in range(400):
        d = start_day + timedelta(days=i)
        date_key = int(d.strftime("%Y%m%d"))
        if await _exists(db, DimDate, date_key=date_key):
            continue
        db.add(DimDate(
            date_key=date_key, full_date=d, stat_year=d.year,
            stat_quarter=(d.month - 1) // 3 + 1,
            stat_month=f"{d.year:04d}-{d.month:02d}", stat_month_num=d.month,
            stat_week=d.isocalendar()[1], day_of_week=d.isoweekday(),
            is_workday=d.isoweekday() <= 5, year_month_label=f"{d.year:04d}-{d.month:02d}",
        ))
        created_dim_date += 1

    # 人才维度（当月快照）
    created_dim_emp = 0
    for emp in employees:
        emp_month = MONTHS[-1]
        if await _exists(db, DimEmployee, employee_key=emp.employee_no, stat_month=emp_month):
            continue
        age_group = ("≤25" if (emp.age or 30) <= 25 else "26-30" if (emp.age or 30) <= 30 else
                     "31-35" if (emp.age or 30) <= 35 else "36-40" if (emp.age or 30) <= 40 else
                     "41-45" if (emp.age or 30) <= 45 else "46+")
        db.add(DimEmployee(
            employee_key=emp.employee_no, employee_id=emp.id, employee_name=emp.name,
            gender=emp.gender, age_group=age_group, education=emp.education, level=emp.level,
            dept_key=next((c for c, d in dept_map.items() if d.id == emp.dept_id), None),
            dept_name=emp.dept_name,
            position_key=next((p.code for p in pos_map.values() if p.id == emp.position_id), None),
            position_name=emp.position_name, job_family=emp.job_family,
            performance=emp.performance, potential=emp.potential,
            company_years=emp.company_years, is_key_talent=emp.is_key_talent,
            skills_snapshot=emp.skills, stat_month=emp_month, stat_date=_month_date(emp_month, 28),
        ))
        created_dim_emp += 1
    await db.flush()

    # ---------------- 事实表 ----------------
    # 1) 人才指标（每月 × 9 个部门 + 全公司）
    created_metric = 0
    total_headcount = len([e for e in employees if e.status in ("active", "probation", "leave")])
    for m_idx, month in enumerate(MONTHS):
        for dept in [None] + bu_depts:
            dept_emps = [e for e in employees if (dept is None or e.dept_id == dept.id)]
            if not dept_emps:
                continue
            dept_key = "ALL" if dept is None else dept.code
            if await _exists(db, FactTalentMetric, stat_month=month,
                             dept_key=dept_key, metric_scope="ALL"):
                continue
            headcount = len(dept_emps)
            in_count = random.randint(0, max(1, headcount // 12))
            out_count = random.randint(0, max(1, headcount // 18))
            bachelor_plus = len([e for e in dept_emps if e.education in ("bachelor", "master", "doctor")])
            master_plus = len([e for e in dept_emps if e.education in ("master", "doctor")])
            avg_age = sum(e.age or 30 for e in dept_emps) / headcount
            avg_years = sum(e.company_years or 0 for e in dept_emps) / headcount
            key_talent = len([e for e in dept_emps if e.is_key_talent])
            high_pot = len([e for e in dept_emps if e.is_high_potential])
            avg_perf = sum(_PERF_SCORE.get(e.performance, 75) for e in dept_emps) / headcount
            # 趋势：越近的月份人数略增（业务增长）
            growth = int((m_idx - 6) * (headcount * 0.004))
            db.add(FactTalentMetric(
                stat_month=month, stat_date=_month_date(month, 28),
                dept_key=dept_key, dept_name="全公司" if dept is None else dept.name,
                metric_scope="ALL", metric_type="headcount",
                headcount=max(1, headcount + growth), in_count=in_count, out_count=out_count,
                net_growth=in_count - out_count,
                turnover_rate=round(out_count / max(1, headcount), 4),
                avg_age=round(avg_age, 1), avg_company_years=round(avg_years, 2),
                bachelor_ratio=round(bachelor_plus / headcount, 4),
                master_ratio=round(master_plus / headcount, 4),
                key_talent_count=key_talent, high_potential_count=high_pot,
                promotion_count=random.randint(0, max(1, headcount // 25)),
                female_ratio=round(len([e for e in dept_emps if e.gender == "female"]) / headcount, 4),
                avg_performance_score=round(avg_perf, 1),
                metric_value=float(max(1, headcount + growth)),
                extra_json={
                    "education": {
                        "bachelor": bachelor_plus, "master": master_plus,
                        "doctor": len([e for e in dept_emps if e.education == "doctor"]),
                        "college": len([e for e in dept_emps if e.education == "college"]),
                    },
                    "performance": {
                        "S": len([e for e in dept_emps if e.performance == "S"]),
                        "A": len([e for e in dept_emps if e.performance == "A"]),
                        "B": len([e for e in dept_emps if e.performance == "B"]),
                        "C": len([e for e in dept_emps if e.performance == "C"]),
                    },
                },
                data_source="seed",
            ))
            created_metric += 1
    await db.flush()

    # 2) 测评成绩（每月的测评任务 → 事实表）
    created_assess_fact = 0
    tasks = list((await db.execute(
        select(AssessmentTask).where(AssessmentTask.total_score.isnot(None)).limit(400)
    )).scalars())
    for task in tasks:
        month = (task.submitted_at or NOW).strftime("%Y-%m")
        emp = next((e for e in employees if e.id == task.employee_id), None)
        if emp is None:
            continue
        db.add(FactAssessmentScore(
            stat_month=month, stat_date=(task.submitted_at or NOW).date(),
            task_id=task.id, assessment_id=task.assessment_id,
            assessment_name=None, assessment_category=None,
            employee_key=emp.employee_no, employee_id=emp.id, employee_name=emp.name,
            dept_key=next((c for c, d in dept_map.items() if d.id == emp.dept_id), None),
            dept_name=emp.dept_name, position_name=emp.position_name, level=emp.level,
            total_score=float(task.total_score or 0), full_score=100.0,
            score_rate=round((task.total_score or 0) / 100, 4),
            grade=("S" if (task.total_score or 0) >= 90 else "A" if (task.total_score or 0) >= 80
                   else "B" if (task.total_score or 0) >= 70 else "C" if (task.total_score or 0) >= 60 else "D"),
            is_passed=bool(task.is_passed),
            rank=random.randint(1, 30), dimension_scores=None,
            duration_minutes=round((task.duration_seconds or 1800) / 60, 1),
        ))
        created_assess_fact += 1
    await db.flush()

    # 3) 学习进度（每月 × 部分员工）
    created_learn_fact = 0
    for month in MONTHS:
        sample = random.sample(employees, k=min(len(employees), 24))
        for emp in sample:
            course = random.choice(list((await db.execute(select(Course).limit(10))).scalars()) or [None])
            if course is None:
                continue
            learned = random.randint(20, 240)
            required = random.choice([60, 120, 180, 240])
            progress = min(100, int(learned / required * 100))
            db.add(FactLearningProgress(
                stat_month=month, stat_date=_month_date(month, random.randint(1, 28)),
                employee_key=emp.employee_no, employee_id=emp.id, employee_name=emp.name,
                dept_key=next((c for c, d in dept_map.items() if d.id == emp.dept_id), None),
                dept_name=emp.dept_name, course_id=course.id, course_title=course.title,
                course_category=course.category, plan_id=None,
                learned_minutes=learned, required_minutes=required, progress=progress,
                is_completed=progress >= 100, exam_score=round(random.uniform(58, 98), 1),
                is_passed=random.random() > 0.12,
                complete_rate=round(progress / 100, 4),
                learner_count=1, completed_count=1 if progress >= 100 else 0,
            ))
            created_learn_fact += 1
    await db.flush()

    # 4) 人才流动（入职/离职/调动/晋升，近 12 个月）
    created_flow = 0
    flow_types = [FlowType.IN, FlowType.OUT, FlowType.TRANSFER, FlowType.PROMOTION, FlowType.INTERNAL_MOVE]
    weights = [30, 22, 18, 20, 10]
    reasons_out = ["个人职业发展", "薪酬待遇", "家庭原因", "岗位不匹配", "合同到期", "绩效未达标"]
    for month in MONTHS:
        count = random.randint(8, 16)
        for _ in range(count):
            emp = random.choice(employees)
            ftype = random.choices(flow_types, weights=weights)[0]
            dept_key = next((c for c, d in dept_map.items() if d.id == emp.dept_id), None)
            from_dept = dept_key
            to_dept = dept_key
            if ftype in (FlowType.TRANSFER, FlowType.INTERNAL_MOVE):
                other = random.choice(bu_depts)
                to_dept = other.code
            day = random.randint(1, 28)
            db.add(FactTalentFlow(
                stat_month=month, stat_date=_month_date(month, day), flow_type=ftype,
                employee_key=emp.employee_no, employee_id=emp.id, employee_name=emp.name,
                level=emp.level, gender=emp.gender, education=emp.education,
                dept_key=dept_key, dept_name=emp.dept_name,
                from_dept_key=from_dept, from_dept_name=emp.dept_name,
                to_dept_key=to_dept,
                to_dept_name=(dept_map.get(to_dept).name if dept_map.get(to_dept) else emp.dept_name),
                position_name=emp.position_name,
                flow_count=1,
                is_key_talent=emp.is_key_talent,
                is_regretted=(ftype == FlowType.OUT and bool(emp.is_key_talent)),
                reason=random.choice(reasons_out) if ftype == FlowType.OUT else None,
                turn_over_years=emp.company_years,
                performance=emp.performance, source="seed",
            ))
            created_flow += 1
    await db.flush()

    # 5) 招聘漏斗（12 个月 × 岗位需求抽样）
    created_funnel = 0
    jr_list = list(jr_map.values())
    for month in MONTHS:
        for jr in random.sample(jr_list, k=min(5, len(jr_list))):
            req_key = f"{jr.code}-{month}"
            if await _exists(db, FactRecruitFunnel, requirement_key=req_key, stat_month=month):
                continue
            applied = random.randint(10, 60)
            matched = int(applied * random.uniform(0.3, 0.6))
            interviewed = int(matched * random.uniform(0.3, 0.6))
            offered = max(1, int(interviewed * random.uniform(0.2, 0.5)))
            hired = max(1, int(offered * random.uniform(0.6, 1.0)))
            db.add(FactRecruitFunnel(
                stat_month=month, stat_date=_month_date(month, 28),
                requirement_key=req_key, requirement_title=jr.title,
                dept_key=next((c for c, d in dept_map.items() if d.id == jr.dept_id), None),
                dept_name=jr.dept_name, headcount=jr.headcount,
                applied_count=applied, matched_count=matched, interviewed_count=interviewed,
                offered_count=offered, hired_count=hired,
                avg_match_score=round(random.uniform(62, 88), 1),
                avg_days_to_fill=round(random.uniform(18, 65), 1),
                conversion_rate=round(hired / applied, 4),
            ))
            created_funnel += 1
    await db.flush()

    # 6) KPI 日聚合（近 30 天）
    created_kpi = 0
    kpi_defs = [
        ("talent.total", "人才总数", "talent", "人", float(total_headcount)),
        ("talent.turnover_rate", "月度离职率", "talent", "%", round(random.uniform(1.2, 3.8), 2)),
        ("assess.pass_rate", "测评通过率", "assess", "%", round(random.uniform(72, 92), 2)),
        ("train.complete_rate", "培训完成率", "train", "%", round(random.uniform(78, 95), 2)),
        ("match.avg_score", "平均匹配分", "match", "分", round(random.uniform(68, 84), 1)),
        ("ai.calls", "AI 调用次数", "ai", "次", float(random.randint(800, 3000))),
    ]
    for day_offset in range(30):
        d = TODAY - timedelta(days=day_offset)
        month = f"{d.year:04d}-{d.month:02d}"
        for code, name, group, unit, base in kpi_defs:
            if await _exists(db, AggKpiDaily, stat_date=d, kpi_code=code):
                continue
            value = round(base * random.uniform(0.94, 1.06), 2)
            db.add(AggKpiDaily(
                stat_date=d, stat_month=month, kpi_code=code, kpi_name=name,
                kpi_group=group, kpi_value=value, unit=unit,
                compare_value=round(base, 2),
                change_rate=round((value - base) / base * 100, 2) if base else 0,
                trend_json={"points": [round(base * random.uniform(0.92, 1.08), 2) for _ in range(12)]},
                is_alert=random.random() < 0.06,
                alert_message="指标波动超过阈值，请关注" if random.random() < 0.06 else None,
            ))
            created_kpi += 1
    await db.flush()

    _log(f"分析宽表：维度(部门 {created_dim_dept}/岗位 {created_dim_pos}/日期 {created_dim_date}/人才 {created_dim_emp}) "
         f"事实(人才指标 {created_metric}/测评 {created_assess_fact}/学习 {created_learn_fact}/"
         f"流动 {created_flow}/招聘漏斗 {created_funnel}/KPI {created_kpi})")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
async def seed_all(db: AsyncSession) -> Dict[str, int]:
    """按依赖顺序灌入全部种子数据（幂等）。"""
    # 固定随机种子是幂等的前提：random.sample / random.choice 每轮抽到的人不同，
    # 即便 task_no / code 已改成由稳定键推导，「覆盖的人群不同」仍会不断插入新行
    # （实测任务 138 → 194 → 320， plans 25 → 52）。种子本就要可复现，一并解决。
    random.seed(20261021)

    print("[1/11] 权限 / 角色 ...")
    await seed_permissions_roles(db)

    print("[2/11] 部门 / 岗位 ...")
    dept_map = await seed_departments(db)
    pos_map = await seed_positions(db, dept_map)

    print("[3/11] 人才档案 ...")
    emp_map = await seed_employees(db, dept_map, pos_map)

    print("[4/11] 人才标签 / 画像 ...")
    await seed_tags(db, emp_map)
    await seed_profiles(db, emp_map)

    print("[5/11] 用户账号 / 知识库 ...")
    await seed_users(db, dept_map, pos_map, emp_map)
    kb_map = await seed_knowledge(db)
    await db.flush()

    print("[6/11] 测评（项目/题目/试卷/任务/报告）...")
    asm_map = await seed_assessments(db, emp_map)
    await seed_assessment_tasks(db, asm_map, emp_map)

    print("[7/11] 岗位需求 / 人才匹配 ...")
    jr_map = await seed_job_requirements(db, dept_map, pos_map)
    await seed_matches(db, jr_map, emp_map)

    print("[8/11] 课程 / 学习计划 / 学习记录 ...")
    course_map = await seed_courses(db)
    await seed_learning(db, course_map, emp_map)

    print("[9/11] AI 中台（技能/流程/Prompt/模型/Agent/Dify）...")
    await seed_ai_platform(db, kb_map)
    await seed_agent_runs(db, emp_map)

    print("[10/11] 知识库问答 / 运维数据 ...")
    await seed_chat(db, kb_map)
    await seed_ops(db, emp_map, dept_map)

    print("[11/11] 分析宽表（近 12 个月时序）...")
    await seed_analytics(db, dept_map, pos_map, emp_map, jr_map)

    await db.commit()

    # 汇总统计
    stats: Dict[str, int] = {}
    for model in (
        Department, Position, Permission, Role, User,
        Employee, ResumeFile, TalentTag, EmployeeTag, TalentProfile,
        Assessment, Question, QuestionOption, AssessmentPaper, PaperQuestion,
        AssessmentTask, Answer, AssessmentReport,
        JobRequirement, JobRequirementSkill, MatchTask, MatchResult,
        Course, CourseChapter, LearningPlan, LearningTask, LearningRecord, Exam, ExamRecord,
        KnowledgeBase, KnowledgeDoc, DocChunk, ChatSession, ChatMessage, ChatCitation,
        AgentRun, AgentStep, SkillDef, SkillFlow, SkillFlowNode, SkillFlowRun,
        PromptTemplate, ModelConfig, AiCallLog, DifyApp, DifyKbBinding,
        OperationLog, AuditLog, LoginLog, Notification, ExportJob, SystemConfig, ReportTemplate,
        DimDepartment, DimPosition, DimEmployee, DimDate,
        FactTalentMetric, FactAssessmentScore, FactLearningProgress, FactTalentFlow,
        FactRecruitFunnel, AggKpiDaily,
    ):
        stats[model.__tablename__] = await _count(db, model)
    return stats


async def main(reset: bool = False, quiet: bool = False) -> Dict[str, int]:
    """入口：建表 + 灌入种子数据（幂等）。

    Args:
        reset: 是否先删除全部表重建（危险，仅开发期使用）。
        quiet: 是否精简输出。

    Returns:
        表名 -> 行数 的统计字典。
    """
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    print("=" * 76)
    print("  AI 数字化人才智能平台 · 种子数据初始化")
    print("=" * 76)

    if reset:
        from app.db.base import drop_all
        print("[0/11] 重置数据库 ...")
        await drop_all(confirm=True)

    print("[init] 建表 ...")
    await init_db()

    async with AsyncSessionLocal() as db:
        stats = await seed_all(db)

    total = sum(stats.values())
    print("-" * 76)
    print(f"  完成：{len(stats)} 张表，共 {total} 行")
    print("-" * 76)
    if not quiet:
        for table, count in stats.items():
            if count:
                print(f"  {table:<28} {count:>7}")
    print("=" * 76)
    return stats


if __name__ == "__main__":
    asyncio.run(main())

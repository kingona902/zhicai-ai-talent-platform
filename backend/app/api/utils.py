# -*- coding: utf-8 -*-
"""API 层公共工具：ORM → 契约字段 序列化、编号生成、操作审计、分页装配。

**契约对齐原则**（见 docs/CONTRACT.md 与 frontend/src/types/index.ts）
--------------------------------------------------------------
* 实体内部是 ``Employee``，对外一律叫 ``talent``，字段名用 ``talent_id`` / ``talent_name``。
* 出参尽量同时覆盖契约字段与前端 TypeScript 类型中的别名（如 ``work_years`` 与
  ``tenure_years``、``duration_min`` 与 ``duration_minutes``），避免前后端对不齐。
* 时间统一 ISO8601 字符串；枚举透出英文码值，由前端做中文映射。
* 分页统一 ``{"items": [...], "total": n, "page": p, "page_size": ps}``。
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_client_ip, get_user_agent, user_perms, user_roles
from app.core.response import ok_page
from app.models import (
    Department,
    Employee,
    EmployeeTag,
    OperationLog,
    Position,
    Role,
    TalentProfile,
    TalentTag,
    User,
)
from app.models.mixins import label_of

logger = logging.getLogger("app.api.utils")

#: 能力维度中文标签（九维雷达）
DIMENSION_LABELS: Dict[str, str] = {
    "professional": "专业知识",
    "skill": "专业技能",
    "management": "管理能力",
    "communication": "沟通协作",
    "innovation": "创新思维",
    "execution": "执行落地",
    "learning": "学习成长",
    "digital": "数字化素养",
    "ethics": "职业素养",
}

#: 契约中的画像维度顺序
DIMENSION_ORDER: Sequence[str] = (
    "professional",
    "skill",
    "management",
    "communication",
    "innovation",
    "execution",
    "learning",
    "digital",
    "ethics",
)


# ---------------------------------------------------------------------------
# 基础类型转换
# ---------------------------------------------------------------------------
def iso(value: Any) -> Optional[str]:
    """把 date/datetime 转成 ISO8601 字符串（其余原样返回）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        try:
            return value.astimezone().isoformat()
        except Exception:  # noqa: BLE001
            return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def fnum(value: Any, nd: int = 2) -> Optional[float]:
    """安全数字（None 透传，其余 round）。"""
    if value is None:
        return None
    try:
        return round(float(value), nd)
    except (TypeError, ValueError):
        return None


def inum(value: Any) -> Optional[int]:
    """安全整数。"""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def as_list(value: Any) -> List[Any]:
    """JSON 字段兜底为列表。"""
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    if isinstance(value, (tuple, set)):
        return list(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        # 兼容 "a,b" / '["a","b"]' 两种历史格式
        if text.startswith("[") or text.startswith("{"):
            import json

            try:
                parsed = json.loads(text)
                return parsed if isinstance(parsed, list) else [parsed]
            except Exception:  # noqa: BLE001
                return [text]
        return [item.strip() for item in text.split(",") if item.strip()]
    return [value]


def as_dict(value: Any) -> Dict[str, Any]:
    """JSON 字段兜底为 dict。"""
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        import json

        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:  # noqa: BLE001
            return {}
    return {}


def code_of(prefix: str, width: int = 4) -> str:
    """生成业务单号：``前缀 + 年月日 + 4 位随机十六进制``（唯一性足够演示使用）。"""
    return f"{prefix}{datetime.now():%Y%m%d}{uuid.uuid4().hex[:width].upper()}"


def tag_item(name: str, category: str = "skill", weight: Optional[float] = None, tag_id: Optional[int] = None) -> Dict[str, Any]:
    """统一标签结构 ``{id, name, category, weight}``。"""
    return {
        "id": tag_id,
        "name": str(name),
        "category": category,
        "weight": fnum(weight, 2) if weight is not None else None,
    }


# ---------------------------------------------------------------------------
# 用户 / 角色 / 权限序列化
# ---------------------------------------------------------------------------
def user_out(user: User, dept_name: Optional[str] = None) -> Dict[str, Any]:
    """当前用户结构（契约 §2：id/username/name/role/role_name/dept_name/avatar/perms）。"""
    roles = user_roles(user)
    role_code = roles[0] if roles else ""
    role_obj = None
    try:
        role_obj = user.roles[0] if user.roles else None
    except Exception:  # noqa: BLE001
        role_obj = None
    if dept_name is None:
        try:
            dept_name = user.department.name if user.department else ""
        except Exception:  # noqa: BLE001
            dept_name = ""
    return {
        "id": user.id,
        "username": user.username,
        "name": user.real_name,
        "real_name": user.real_name,
        "employee_no": user.employee_no,
        "email": user.email,
        "phone": user.phone,
        "role": role_code,
        "role_code": role_code,
        "role_name": (role_obj.name if role_obj else "") or role_code,
        "roles": roles,
        "dept_id": user.dept_id,
        "dept_name": dept_name,
        "position_id": user.position_id,
        "employee_id": user.employee_id,
        "avatar": user.avatar or "",
        "title": user.title or "",
        "is_superuser": bool(user.is_superuser),
        "must_change_password": bool(getattr(user, "must_change_password", False)),
        "perms": user_perms(user),
        "last_login_at": iso(user.last_login_at),
    }


def user_list_item(user: User) -> Dict[str, Any]:
    """用户列表项。"""
    data = user_out(user)
    data.update(
        {
            "status": user.status,
            "login_count": user.login_count or 0,
            "created_at": iso(user.created_at),
        }
    )
    return data


def role_out(role: Role, perm_count: Optional[int] = None) -> Dict[str, Any]:
    """角色结构（契约 §2：id/code/name/description/perm_count）。"""
    count = perm_count
    if count is None:
        try:
            count = len(role.permissions or [])
        except Exception:  # noqa: BLE001
            count = 0
    return {
        "id": role.id,
        "code": role.code,
        "name": role.name,
        "description": role.description or "",
        "data_scope": role.data_scope,
        "is_builtin": bool(role.is_builtin),
        "status": role.status,
        "perm_count": count,
    }


def permission_out(perm: Any) -> Dict[str, Any]:
    """权限点结构（契约 §2：id/code/name/module）。"""
    return {
        "id": perm.id,
        "code": perm.code,
        "name": perm.name,
        "module": perm.module,
        "resource": getattr(perm, "resource", ""),
        "action": getattr(perm, "action", ""),
        "description": getattr(perm, "description", "") or "",
    }


def department_out(dept: Department, staff_count: Optional[int] = None) -> Dict[str, Any]:
    """部门结构。"""
    return {
        "id": dept.id,
        "code": dept.code,
        "name": dept.name,
        "short_name": dept.short_name or "",
        "parent_id": dept.parent_id,
        "level": dept.level,
        "dept_type": dept.dept_type or "department",
        "leader_id": dept.leader_id,
        "leader_name": dept.leader_name or "",
        "headcount": dept.headcount or 0,
        "staff_count": staff_count if staff_count is not None else (dept.staff_count or 0),
        "cost_center": dept.cost_center or "",
        "location": dept.location or "",
        "description": dept.description or "",
        "sort_order": dept.sort_order or 0,
        "status": dept.status,
    }


def position_out(pos: Position, dept_name: Optional[str] = None) -> Dict[str, Any]:
    """岗位结构。"""
    name = dept_name
    if name is None:
        try:
            name = pos.department.name if pos.department else ""
        except Exception:  # noqa: BLE001
            name = ""
    return {
        "id": pos.id,
        "code": pos.code,
        "name": pos.name,
        "dept_id": pos.dept_id,
        "dept_name": name,
        "job_family": pos.job_family,
        "job_category": pos.job_category,
        "level_min": pos.level_min,
        "level_max": pos.level_max,
        "headcount": pos.headcount or 0,
        "incumbent_count": pos.incumbent_count or 0,
        "education_min": pos.education_min,
        "experience_min": pos.experience_min or 0,
        "is_key_position": bool(pos.is_key_position),
        "salary_range": pos.salary_range or "",
        "status": pos.status,
    }


# ---------------------------------------------------------------------------
# 人才（Employee）序列化 —— 对外一律 talent
# ---------------------------------------------------------------------------
def _tag_name_of(raw: Any) -> str:
    """从标签元素里取名字：兼容字符串与 ``{name, category, weight}`` 字典两种形态。

    简历解析 Agent 产出的 tags 是字典列表，早期渲染直接 ``str(dict)``，
    前端就出现 ``{'name': 'BIM', 'category': 'skill', ...}`` 这种
    JSON 字符串当标签名的事故。顺带过滤掉历史脏数据（名字以 ``{`` 开头的
    旧 _sync_tags 产物），让存量垃圾在读取时自愈。
    """
    if isinstance(raw, dict):
        name = str(raw.get("name") or raw.get("label") or "").strip()
    else:
        name = str(raw).strip()
    if name.startswith("{"):
        return ""
    return name


def employee_tags(emp: Employee, extra_links: Optional[Iterable[Any]] = None) -> List[Dict[str, Any]]:
    """人才标签：优先 EmployeeTag 关联（含分类/权重），退化到 Employee.tags JSON。"""
    result: List[Dict[str, Any]] = []
    seen: set[str] = set()
    links = list(extra_links or [])
    for link in links:
        tag = getattr(link, "tag", None)
        if tag is None:
            continue
        item = tag_item(tag.name, tag.category, getattr(link, "weight", None), tag.id)
        if item["name"] in seen:
            continue
        seen.add(item["name"])
        result.append(item)
    for raw in as_list(emp.tags):
        item = raw if isinstance(raw, dict) else None
        name = _tag_name_of(raw)
        if not name or name in seen:
            continue
        seen.add(name)
        category = str(item.get("category") or "skill") if item else "skill"
        weight = item.get("weight") if item else None
        result.append(tag_item(name, category, weight))
    return result


def _trusted_major(value: Optional[str]) -> str:
    """抽错的专业不当成事实。对不上专业名规则就留空。"""
    text = (value or "").strip()
    if not text:
        return ""
    try:
        from app.ai.resume_parser import _plausible_major
    except Exception:  # noqa: BLE001
        return text
    return text if _plausible_major(text) else ""


def talent_brief(emp: Employee, links: Optional[Iterable[Any]] = None) -> Dict[str, Any]:
    """人才列表项 / 简要结构（契约 §3 + 前端 Talent 类型）。"""
    dept_name = ""
    try:
        dept_name = emp.department.name if emp.department else ""
    except Exception:  # noqa: BLE001
        dept_name = emp.dept_name or ""
    if not dept_name:
        dept_name = emp.dept_name or ""
    position_name = ""
    try:
        position_name = emp.position.name if emp.position else ""
    except Exception:  # noqa: BLE001
        position_name = emp.position_name or ""
    if not position_name:
        position_name = emp.position_name or ""

    # 司龄未知（没填过司龄、也没有入职日期）时给 None 让前端显示「–」，
    # 而不是误导性的 0.0 年——简历解析经常两个字段都抽不到，
    # 显示 0.0 年会被当成「今年刚入职」的真实数据。
    tenure = fnum(emp.company_years, 2) or 0.0
    if not tenure and not emp.hire_date:
        tenure = None
    return {
        # -------- 契约字段 --------
        "talent_id": emp.id,
        "employee_id": emp.id,
        "id": emp.id,
        "employee_no": emp.employee_no,
        "name": emp.name,
        "gender": emp.gender or "",
        "age": emp.age,
        "dept_id": emp.dept_id,
        "dept_name": dept_name,
        "position_id": emp.position_id,
        "position_name": position_name,
        "level": emp.level,
        "education": emp.education,
        "education_label": label_of(emp.education),
        "hire_date": iso(emp.hire_date),
        "work_years": fnum(emp.work_years, 1),
        "tenure_years": tenure,
        "company_years": tenure,
        "performance": emp.performance,
        "performance_label": label_of(emp.performance),
        "potential": emp.potential,
        "potential_label": label_of(emp.potential),
        "status": emp.status,
        "status_label": label_of(emp.status),
        "skills": [str(s) for s in as_list(emp.skills)],
        "tags": employee_tags(emp, links),
        # -------- 附加字段（前端可选消费） --------
        "avatar": emp.avatar or "",
        "title": position_name,
        "phone": emp.phone or "",
        "email": emp.email or "",
        "salary": None if emp.salary is None else fnum(emp.salary, 2),
        "birth_date": iso(emp.birth_date),
        "school": emp.school or "",
        "major": _trusted_major(emp.major),
        "job_family": emp.job_family or "",
        "nine_box": emp.nine_box or "",
        "is_key_talent": bool(emp.is_key_talent),
        "is_high_potential": bool(emp.is_high_potential),
        "succession_ready": emp.succession_ready or "",
        "competency_score": fnum(emp.competency_score, 1),
        "potential_score": fnum(emp.potential_score, 1),
        "performance_score": fnum(emp.performance_score, 1),
        "summary": emp.summary or "",
        "updated_at": iso(emp.updated_at),
        "created_at": iso(emp.created_at),
    }


def profile_radar(profile: Optional[TalentProfile]) -> List[Dict[str, Any]]:
    """画像雷达：九维 + 基准分（benchmark）。"""
    scores: Dict[str, float] = {}
    if profile is not None:
        extra = as_dict(profile.dimension_json)
        for key in DIMENSION_ORDER:
            raw = getattr(profile, f"{key}_score", None)
            if raw is None:
                raw = extra.get(key)
            scores[key] = fnum(raw, 1) or 0.0
        # 自定义维度（dimension_json 里 key 不在标准九维内的）
        for key, value in extra.items():
            if key in scores:
                continue
            scores[key] = fnum(value, 1) or 0.0
    radar: List[Dict[str, Any]] = []
    for key, score in scores.items():
        label = DIMENSION_LABELS.get(key, key)
        radar.append(
            {
                "key": key,
                "dim": key,
                "label": label,
                "name": label,
                "score": score,
                # 基准线：统一 70 分（行业/岗位均值演示口径）
                "benchmark": 70.0,
            }
        )
    return radar


def talent_profile_out(emp: Employee, profile: Optional[TalentProfile], links: Optional[Iterable[Any]] = None) -> Dict[str, Any]:
    """人才数字画像（契约 §3：radar/tags/potential/level/highlights/risks）。"""
    radar = profile_radar(profile)
    overall = 0.0
    strengths: List[str] = []
    weaknesses: List[str] = []
    fit_positions: List[Dict[str, Any]] = []
    summary = ""
    generated_at = None
    if profile is not None:
        overall = fnum(profile.overall_score, 1) or 0.0
        strengths = [str(x) for x in as_list(profile.strengths)]
        weaknesses = [str(x) for x in as_list(profile.weaknesses)]
        for item in as_list(profile.fit_positions):
            if isinstance(item, dict):
                fit_positions.append(
                    {
                        "name": item.get("name") or item.get("position") or "",
                        "score": fnum(item.get("score"), 1),
                    }
                )
            else:
                fit_positions.append({"name": str(item), "score": None})
        summary = profile.summary or ""
        generated_at = iso(profile.updated_at or profile.created_at)
    if not overall:
        overall = fnum(emp.competency_score, 1) or 0.0
    if not strengths:
        strengths = [f"绩效等级 {emp.performance}", f"熟悉 {', '.join([str(s) for s in as_list(emp.skills)[:3]])}"] if emp.skills else []
    if not weaknesses:
        weaknesses = ["暂无测评数据，建议完成一次能力测评"]
    if not summary:
        summary = emp.summary or f"{emp.name}，{emp.level}，现任{emp.position_name or '岗位待补充'}。"
    fit_positions = [p for p in fit_positions if p.get("name")]

    dept_name = ""
    try:
        dept_name = emp.department.name if emp.department else ""
    except Exception:  # noqa: BLE001
        dept_name = emp.dept_name or ""

    return {
        "talent_id": emp.id,
        "employee_id": emp.id,
        "id": emp.id,
        "name": emp.name,
        "level": emp.level,
        "potential": emp.potential,
        "potential_label": label_of(emp.potential),
        "status": emp.status,
        "dept_name": dept_name,
        "position_name": emp.position_name or "",
        "overall_score": overall,
        "radar": radar,
        "tags": employee_tags(emp, links),
        "highlights": strengths,
        "risks": weaknesses,
        "fit_positions": fit_positions,
        "summary": summary,
        "generated_at": generated_at,
        "benchmark": 70.0,
    }


# ---------------------------------------------------------------------------
# 操作审计
# ---------------------------------------------------------------------------
async def write_op_log(
    db: AsyncSession,
    module: str,
    action: str,
    user: Optional[User] = None,
    operation: Optional[str] = None,
    path: Optional[str] = None,
    method: Optional[str] = None,
    biz_id: Optional[Any] = None,
    request_body: Optional[Any] = None,
    success: bool = True,
    error_message: Optional[str] = None,
    request: Any = None,
    trace_id: Optional[str] = None,
) -> None:
    """写操作日志（失败不阻断主流程，仅记录告警）。"""
    try:
        from app.core.response import get_trace_id

        log = OperationLog(
            trace_id=trace_id or get_trace_id(),
            user_id=getattr(user, "id", None),
            user_name=getattr(user, "username", None),
            real_name=getattr(user, "real_name", None),
            dept_id=getattr(user, "dept_id", None),
            module=module,
            action=action,
            operation=(operation or action)[:255],
            method=(method or "")[:16],
            path=(path or "")[:500],
            query_params={"biz_id": str(biz_id)} if biz_id is not None else None,
            request_body=_truncate_json(request_body),
            success=bool(success),
            error_message=(error_message or "")[:500] if error_message else None,
            ip_address=get_client_ip(request),
            user_agent=get_user_agent(request),
        )
        db.add(log)
        await db.flush()
    except Exception as exc:  # noqa: BLE001 - 审计失败不影响业务
        logger.warning("写操作日志失败：%s", exc)


def _truncate_json(value: Any, limit: int = 4000) -> Optional[str]:
    """把请求体压缩成字符串（超长截断）。"""
    if value is None:
        return None
    import json

    try:
        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False, default=str)
        else:
            text = str(value)
    except Exception:  # noqa: BLE001
        text = str(value)
    return text[:limit]


# ---------------------------------------------------------------------------
# 分页
# ---------------------------------------------------------------------------
async def count_of(db: AsyncSession, stmt: Select) -> int:
    """统计 select 结果行数（包一层 count(*)）。"""
    sub = stmt.subquery()
    return int((await db.execute(select(func.count()).select_from(sub))).scalar_one() or 0)


def paged(items: Sequence[Any], total: int, page: int, page_size: int) -> Dict[str, Any]:
    """统一分页返回包。"""
    return ok_page(items, total, page, page_size)


async def fetch_all(db: AsyncSession, stmt: Select) -> List[Any]:
    """执行查询并返回 scalars 列表。"""
    return list((await db.execute(stmt)).scalars().all())


def page_args(page: int, page_size: int, max_size: int = 200) -> tuple[int, int, int]:
    """规范化分页参数 -> (page, page_size, offset)。"""
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 20), max_size))
    return page, page_size, (page - 1) * page_size


__all__ = [
    "DIMENSION_LABELS",
    "DIMENSION_ORDER",
    "iso",
    "fnum",
    "inum",
    "as_list",
    "as_dict",
    "code_of",
    "tag_item",
    "user_out",
    "user_list_item",
    "role_out",
    "permission_out",
    "department_out",
    "position_out",
    "employee_tags",
    "talent_brief",
    "talent_profile_out",
    "profile_radar",
    "write_op_log",
    "count_of",
    "paged",
    "fetch_all",
    "page_args",
]

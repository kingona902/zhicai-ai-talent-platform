# -*- coding: utf-8 -*-
"""SQLAlchemy 2.0 声明式基类（供全部 ORM 模型继承）。

为什么单独放在 ``app/models/base.py``
------------------------------------
``app/db/base.py`` 需要导入全部模型才能完成 ``create_all``，而模型又需要 ``Base``；
把 ``Base`` 定义在 models 包内、由 ``app.db.base`` 再导出，可彻底避免循环导入：

    app.models.base  ──(定义 Base)──> 各业务模型
    app.db.base      ──(import Base + import app.models)──> 建表

命名规范
--------
统一使用命名约定生成索引/约束名，保证 SQLite / MySQL / PgSQL 三库迁移时对象名可预测。
"""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

#: 统一元数据（含命名约定，便于 Alembic 迁移与多库 DDL 对齐）
NAMING_CONVENTION: Dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata_obj = MetaData(naming_convention=NAMING_CONVENTION)


class Base(DeclarativeBase):
    """全局 ORM 基类（SQLAlchemy 2.0 推荐写法，替代已弃用的 ``declarative_base()``）。"""

    metadata = metadata_obj

    # 允许在 ORM 对象上附加非持久化属性（如临时计算字段）
    __abstract__ = True

    def to_dict(self, exclude: set[str] | None = None, include: set[str] | None = None) -> Dict[str, Any]:
        """将 ORM 实例转换为 dict（仅取数据库列，不含关系与私有属性）。

        Args:
            exclude: 需要排除的字段名集合。
            include: 若提供，则只返回这些字段。

        Returns:
            列名 -> 值 的字典。
        """
        exclude = exclude or set()
        result: Dict[str, Any] = {}
        for column in self.__table__.columns:  # type: ignore[attr-defined]
            name = column.name
            if name in exclude:
                continue
            if include is not None and name not in include:
                continue
            value = getattr(self, name, None)
            if hasattr(value, "isoformat"):
                value = value.isoformat()
            result[name] = value
        return result

    def __repr__(self) -> str:  # pragma: no cover - 调试友好
        pk = getattr(self, "id", None)
        return f"<{type(self).__name__} id={pk}>"


__all__ = ["Base", "metadata_obj", "NAMING_CONVENTION"]

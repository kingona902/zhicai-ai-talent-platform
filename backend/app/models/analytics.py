# -*- coding: utf-8 -*-
"""分析库（PgSQL）宽表 / 维度表 / 时序事实表。

设计说明
--------
生产环境本模块对应 **PgSQL 分析库**（``DATABASE_URL_ANALYTICS``），通过
``postgresql+asyncpg://...`` 连接；本地演示环境用 SQLite 承载同一套表结构。

分区与索引建议（PgSQL 生产落地）
--------------------------------
1. ``fact_assessment_scores`` / ``fact_learning_progress`` / ``fact_talent_flow``
   按月 RANGE 分区（``PARTITION BY RANGE (stat_month)``），单分区保留 36 个月，
   历史分区归档到冷存储；SQLite 下无分区概念，退化为普通表 + 复合索引。
2. 事实表一律使用 ``(stat_month, dept_id)`` 复合索引支撑「按部门 + 按月」的
   NL2SQL 高频查询；``(stat_date)`` 单列索引支撑日粒度趋势。
3. 维度表使用 ``is_current`` + ``version`` 做 SCD2 缓慢变化维，保留历史组织架构，
   保证跨月组织调整后的同比/环比口径一致。
4. 所有金额/比率字段使用 ``NUMERIC(14,4)`` 精度（本实现以 Float 落地以示兼容，
   生产 DDL 建议改为 Numeric），避免浮点累计误差。
5. 建议对事实表启用列存扩展（``citus_columnar``）或物化视图预聚合，
   支撑千人级并发下的秒级多维分析。

表清单
------
* ``dim_department``        部门维度（SCD2）
* ``dim_position``          岗位维度（SCD2）
* ``dim_employee``          人才维度（简化版，含画像标签快照）
* ``dim_date``              日期维度（自然日/周/月/季/年）
* ``fact_talent_metric``    人才指标事实表（月末快照：人数/结构/学历/年龄分布）
* ``fact_assessment_score`` 测评成绩事实表（时序）
* ``fact_learning_progress``培训学习进度事实表（时序）
* ``fact_talent_flow``      人才流动事实表（入职/离职/调动/晋升，时序）
* ``fact_recruit_funnel``   招聘漏斗事实表（投递/匹配/面试/录用）
* ``agg_kpi_daily``         KPI 日聚合表（预计算，供看板秒开）
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.mixins import TimestampMixin


class DimDepartment(Base, TimestampMixin):
    """部门维度表（SCD2：组织架构历史版本）。"""

    __tablename__ = "dim_department"
    __table_args__ = (
        UniqueConstraint("dept_key", name="uq_dim_department_dept_key"),
        Index("ix_dim_department_code", "dept_code"),
        Index("ix_dim_department_current", "is_current"),
        {"comment": "部门维度表（SCD2）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="维度代理键")
    dept_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="部门业务键（跨版本唯一标识）")
    dept_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门编码")
    dept_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="部门名称")
    parent_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="上级部门业务键")
    parent_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="上级部门名称")
    level: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="层级")
    dept_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="部门类型")
    leader_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="负责人姓名")
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="编制人数")
    location: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="办公地点")
    cost_center: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="成本中心")
    # SCD2
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="版本号")
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否当前版本")
    valid_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="生效日期")
    valid_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="失效日期（NULL 表示当前有效）")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DimDepartment {self.dept_name}>"


class DimPosition(Base, TimestampMixin):
    """岗位维度表（SCD2）。"""

    __tablename__ = "dim_position"
    __table_args__ = (
        UniqueConstraint("position_key", name="uq_dim_position_position_key"),
        Index("ix_dim_position_family", "job_family"),
        Index("ix_dim_position_current", "is_current"),
        {"comment": "岗位维度表（SCD2）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="维度代理键")
    position_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="岗位业务键")
    position_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="岗位编码")
    position_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="岗位名称")
    dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="所属部门业务键")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="所属部门名称")
    job_family: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="职位族")
    job_category: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="职位类别")
    level_min: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="最低职级")
    level_max: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="最高职级")
    is_key_position: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否关键岗位")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="版本号")
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否当前版本")
    valid_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="生效日期")
    valid_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="失效日期")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DimPosition {self.position_name}>"


class DimEmployee(Base, TimestampMixin):
    """人才维度表（月度快照，含画像标签，供多维下钻）。"""

    __tablename__ = "dim_employee"
    __table_args__ = (
        UniqueConstraint("employee_key", "stat_month", name="uq_dim_employee_key_month"),
        Index("ix_dim_employee_month", "stat_month"),
        Index("ix_dim_employee_dept", "dept_key"),
        {"comment": "人才维度表（月度快照）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="维度代理键")
    employee_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="人才业务键（工号）")
    employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="业务库人才档案 ID")
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="姓名")
    gender: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="性别")
    age_group: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="年龄段：≤25/26-30/31-35/36-40/41-45/46+")
    education: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="学历")
    level: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="职级")
    dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门业务键")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称")
    position_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="岗位业务键")
    position_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="岗位名称")
    job_family: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="职位族")
    performance: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="绩效等级")
    potential: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="潜力评级")
    company_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="司龄（年）")
    is_key_talent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否关键人才")
    skills_snapshot: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, comment="技能快照 JSON 数组")
    stat_month: Mapped[str] = mapped_column(String(7), nullable=False, comment="统计月份 YYYY-MM")
    stat_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="统计日期")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DimEmployee {self.employee_key}@{self.stat_month}>"


class DimDate(Base, TimestampMixin):
    """日期维度表（自然日/周/月/季/年，支撑同比环比）。"""

    __tablename__ = "dim_date"
    __table_args__ = (
        UniqueConstraint("date_key", name="uq_dim_date_date_key"),
        Index("ix_dim_date_month", "stat_month"),
        Index("ix_dim_date_year", "stat_year"),
        {"comment": "日期维度表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="维度代理键")
    date_key: Mapped[int] = mapped_column(Integer, nullable=False, comment="日期键 YYYYMMDD")
    full_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="自然日期")
    stat_year: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="年")
    stat_quarter: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="季度 1-4")
    stat_month: Mapped[Optional[str]] = mapped_column(String(7), nullable=True, comment="月份 YYYY-MM")
    stat_month_num: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="月份序号 1-12")
    stat_week: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="ISO 周序号")
    day_of_week: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="星期几 1-7")
    is_workday: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否工作日")
    year_month_label: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="展示标签，如 2026-01")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<DimDate {self.stat_month}>"


class FactTalentMetric(Base, TimestampMixin):
    """人才指标事实表（月末快照：总量 / 结构 / 学历 / 年龄 / 绩效分布）。"""

    __tablename__ = "fact_talent_metric"
    __table_args__ = (
        UniqueConstraint("stat_month", "dept_key", "metric_scope", name="uq_fact_talent_metric_month_scope"),
        Index("ix_fact_talent_metric_month", "stat_month"),
        Index("ix_fact_talent_metric_dept", "dept_key"),
        Index("ix_fact_talent_metric_type", "metric_type"),
        {"comment": "人才指标事实表（月末快照）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="事实 ID")
    stat_month: Mapped[str] = mapped_column(String(7), nullable=False, comment="统计月份 YYYY-MM（分区键）")
    stat_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="统计日期")
    dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门业务键（ALL 表示全公司）")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称")
    metric_scope: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ALL", server_default="ALL", comment="统计口径：ALL/关键岗位/管理岗/高潜"
    )
    metric_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="headcount", server_default="headcount",
        comment="指标类型：headcount/turnover_rate/bachelor_ratio/avg_age/key_talent_count/promotion_rate",
    )
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="在册人数")
    in_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="当月入职人数")
    out_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="当月离职人数")
    net_growth: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="净增人数")
    turnover_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="离职率（0-1）")
    avg_age: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均年龄")
    avg_company_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均司龄")
    bachelor_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="本科及以上占比（0-1）")
    master_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="硕士及以上占比（0-1）")
    key_talent_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="关键人才数")
    high_potential_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="高潜人数")
    promotion_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="晋升人数")
    female_ratio: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="女性占比（0-1）")
    avg_performance_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均绩效分")
    metric_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="通用指标值（用于扩展指标）")
    extra_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="扩展分布 JSON（学历/年龄/绩效分布明细）")
    data_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="etl", server_default="etl", comment="数据来源：etl/seed/manual/ai"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FactTalentMetric {self.stat_month} {self.dept_key}>"


class FactAssessmentScore(Base, TimestampMixin):
    """测评成绩事实表（时序：按人/部门/月度，支撑趋势与分布分析）。"""

    __tablename__ = "fact_assessment_score"
    __table_args__ = (
        Index("ix_fact_assessment_score_month", "stat_month"),
        Index("ix_fact_assessment_score_dept_month", "dept_key", "stat_month"),
        Index("ix_fact_assessment_score_employee", "employee_key"),
        Index("ix_fact_assessment_score_date", "stat_date"),
        {"comment": "测评成绩事实表（时序分析）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="事实 ID")
    stat_month: Mapped[str] = mapped_column(String(7), nullable=False, comment="统计月份 YYYY-MM（分区键）")
    stat_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="测评日期")
    task_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="测评任务 ID")
    assessment_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="测评项目 ID")
    assessment_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="测评名称")
    assessment_category: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="测评类别")
    employee_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="人才业务键（工号）")
    employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="人才档案 ID")
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="姓名")
    dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门业务键")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称")
    position_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="岗位名称")
    level: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="职级")
    total_score: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="总分")
    full_score: Mapped[float] = mapped_column(Float, nullable=False, default=100, server_default="100", comment="满分")
    score_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="得分率（0-1）")
    grade: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="等级 S/A/B/C/D")
    is_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1", comment="是否通过")
    rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="排名")
    dimension_scores: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="维度分 JSON")
    duration_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="作答时长（分钟）")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FactAssessmentScore {self.employee_key}@{self.stat_month} {self.total_score}>"


class FactLearningProgress(Base, TimestampMixin):
    """培训学习进度事实表（时序：学时 / 完成率 / 通过率）。"""

    __tablename__ = "fact_learning_progress"
    __table_args__ = (
        Index("ix_fact_learning_progress_month", "stat_month"),
        Index("ix_fact_learning_progress_dept_month", "dept_key", "stat_month"),
        Index("ix_fact_learning_progress_employee", "employee_key"),
        Index("ix_fact_learning_progress_date", "stat_date"),
        {"comment": "培训学习进度事实表（时序分析）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="事实 ID")
    stat_month: Mapped[str] = mapped_column(String(7), nullable=False, comment="统计月份 YYYY-MM（分区键）")
    stat_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="统计日期")
    employee_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="人才业务键（工号）")
    employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="人才档案 ID")
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="姓名")
    dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门业务键")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称")
    course_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="课程 ID")
    course_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="课程名称")
    course_category: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="课程分类")
    plan_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="学习计划 ID")
    learned_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="当月学时（分钟）")
    required_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="要求学时")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="进度 0-100")
    is_completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否完成")
    exam_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="考核得分")
    is_passed: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, comment="考核是否通过")
    complete_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="完成率（0-1，部门/公司级）")
    learner_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="学习人数（聚合口径）")
    completed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="完成人数（聚合口径）")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FactLearningProgress {self.employee_key}@{self.stat_month}>"


class FactTalentFlow(Base, TimestampMixin):
    """人才流动事实表（入职/离职/调动/晋升，时序趋势核心数据源）。"""

    __tablename__ = "fact_talent_flow"
    __table_args__ = (
        Index("ix_fact_talent_flow_month", "stat_month"),
        Index("ix_fact_talent_flow_dept_month", "dept_key", "stat_month"),
        Index("ix_fact_talent_flow_type", "flow_type"),
        Index("ix_fact_talent_flow_date", "stat_date"),
        {"comment": "人才流动事实表（时序趋势）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="事实 ID")
    stat_month: Mapped[str] = mapped_column(String(7), nullable=False, comment="统计月份 YYYY-MM（分区键）")
    stat_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="发生日期")
    flow_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="in", server_default="in",
        comment="流动类型：in(入职)/out(离职)/transfer(调动)/promotion(晋升)/demotion(降级)/internal_move(换岗)",
    )
    employee_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="人才业务键（工号）")
    employee_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="人才档案 ID")
    employee_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="姓名")
    level: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="流动时职级")
    gender: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="性别")
    education: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="学历")
    dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门业务键")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称")
    from_dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="来源部门（调动）")
    from_dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="来源部门名称")
    to_dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="目标部门（调动）")
    to_dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="目标部门名称")
    position_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="岗位名称")
    flow_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1", comment="流动人数（聚合口径）")
    is_key_talent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否关键人才")
    is_regretted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否遗憾流失")
    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="流动原因")
    turn_over_years: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="司龄（离职时）")
    performance: Mapped[Optional[str]] = mapped_column(String(8), nullable=True, comment="绩效等级")
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="etl", server_default="etl", comment="数据来源：etl/seed/manual"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FactTalentFlow {self.flow_type} {self.stat_month} {self.dept_key}>"


class FactRecruitFunnel(Base, TimestampMixin):
    """招聘漏斗事实表（需求 → 投递 → 匹配 → 面试 → Offer → 入职）。"""

    __tablename__ = "fact_recruit_funnel"
    __table_args__ = (
        UniqueConstraint("stat_month", "requirement_key", name="uq_fact_recruit_funnel_month_req"),
        Index("ix_fact_recruit_funnel_month", "stat_month"),
        Index("ix_fact_recruit_funnel_dept", "dept_key"),
        {"comment": "招聘漏斗事实表"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="事实 ID")
    stat_month: Mapped[str] = mapped_column(String(7), nullable=False, comment="统计月份 YYYY-MM（分区键）")
    stat_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, comment="统计日期")
    requirement_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="岗位需求业务键")
    requirement_title: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="岗位名称")
    dept_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="部门业务键")
    dept_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, comment="部门名称")
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="需求人数")
    applied_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="投递人数")
    matched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="匹配命中人数")
    interviewed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="面试人数")
    offered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="Offer 人数")
    hired_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0", comment="入职人数")
    avg_match_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均匹配分")
    avg_days_to_fill: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="平均招聘周期（天）")
    conversion_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="投递到入职转化率（0-1）")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FactRecruitFunnel {self.requirement_key}@{self.stat_month}>"


class AggKpiDaily(Base, TimestampMixin):
    """KPI 日聚合表（预计算看板指标，供首页与决策大屏秒开）。"""

    __tablename__ = "agg_kpi_daily"
    __table_args__ = (
        UniqueConstraint("stat_date", "kpi_code", name="uq_agg_kpi_daily_date_kpi"),
        Index("ix_agg_kpi_daily_date", "stat_date"),
        Index("ix_agg_kpi_daily_code", "kpi_code"),
        {"comment": "KPI 日聚合表（预计算）"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="聚合 ID")
    stat_date: Mapped[date] = mapped_column(Date, nullable=False, comment="统计日期")
    stat_month: Mapped[Optional[str]] = mapped_column(String(7), nullable=True, comment="统计月份 YYYY-MM")
    kpi_code: Mapped[str] = mapped_column(String(64), nullable=False, comment="指标编码，如 talent.total/assess.pass_rate")
    kpi_name: Mapped[str] = mapped_column(String(128), nullable=False, comment="指标名称（中文）")
    kpi_group: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, comment="指标分组：talent/assess/train/match/ai")
    kpi_value: Mapped[float] = mapped_column(Float, nullable=False, default=0, server_default="0", comment="指标值")
    unit: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, comment="单位：人/%/分/次")
    compare_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="对比值（昨日/上月）")
    change_rate: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="环比变化率")
    trend_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="趋势数据 JSON（近 N 点）")
    is_alert: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0", comment="是否异常预警")
    alert_message: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, comment="预警信息")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AggKpiDaily {self.kpi_code}@{self.stat_date}>"


__all__ = [
    "DimDepartment",
    "DimPosition",
    "DimEmployee",
    "DimDate",
    "FactTalentMetric",
    "FactAssessmentScore",
    "FactLearningProgress",
    "FactTalentFlow",
    "FactRecruitFunnel",
    "AggKpiDaily",
]

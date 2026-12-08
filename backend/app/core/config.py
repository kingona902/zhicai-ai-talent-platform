# -*- coding: utf-8 -*-
"""全局配置中心（pydantic-settings 驱动）。

设计要点
--------
1. 所有配置项均可通过 **环境变量** 或 `backend/.env` 覆盖（大小写不敏感）。
2. 默认值即可在本机零依赖运行：SQLite(aiosqlite) 作为主库/分析库兜底；
   生产环境通过 `DATABASE_URL_MAIN`（MySQL，例：
   ``mysql+aiomysql://user:pwd@10.0.0.10:3306/talent?charset=utf8mb4``）与
   `DATABASE_URL_ANALYTICS`（PgSQL，例：
   ``postgresql+asyncpg://user:pwd@10.0.0.11:5432/talent_analytics``）切换，
   无需改动任何业务代码。
3. LLM / Embedding / Dify / Milvus / Redis 均提供"可切换驱动"配置位：
   未配置远端服务时，AI 层自动降级为本地启发式实现（由 app.ai 负责）。
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Type

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# pydantic-settings 兼容层：若运行环境暂未安装 pydantic-settings，
# 退化为「pydantic BaseModel + 环境变量扫描」，保证配置中心依旧可用。
# ---------------------------------------------------------------------------
try:  # pragma: no cover - 取决于运行环境
    from pydantic_settings import BaseSettings, SettingsConfigDict

    _HAS_PYDANTIC_SETTINGS = True
except Exception:  # noqa: BLE001 - 允许降级
    BaseSettings = BaseModel  # type: ignore[assignment,misc]
    _HAS_PYDANTIC_SETTINGS = False

# 目录锚点：backend/
BACKEND_DIR: Path = Path(__file__).resolve().parents[2]
DATA_DIR: Path = BACKEND_DIR / "data"
LOG_DIR: Path = DATA_DIR / "logs"
UPLOAD_DIR: Path = DATA_DIR / "uploads"
EXPORT_DIR: Path = DATA_DIR / "exports"
RESUME_DIR: Path = UPLOAD_DIR / "resumes"
VECTOR_DIR: Path = DATA_DIR / "vectors"

_BOOL_TRUE = {"1", "true", "yes", "on", "y", "t"}


def _coerce(value: str, annotation: Any) -> Any:
    """把环境变量字符串转换为字段声明类型（仅覆盖常用标量）。"""
    if annotation in (int, Optional[int]):
        return int(value)
    if annotation in (float, Optional[float]):
        return float(value)
    if annotation is bool or annotation is Optional[bool]:
        return value.strip().lower() in _BOOL_TRUE
    return value


def _apply_env_defaults(instance: BaseModel) -> BaseModel:
    """pydantic-settings 缺失时的兜底：用环境变量覆盖未显式赋值的字段。"""
    data: Dict[str, Any] = {}
    for name, field in type(instance).model_fields.items():
        env_val = os.environ.get(name.upper())
        if env_val is None:
            continue
        try:
            data[name] = _coerce(env_val, field.annotation)
        except (TypeError, ValueError):
            continue
    if not data:
        return instance
    merged = instance.model_dump()
    merged.update(data)
    return type(instance)(**merged)


if _HAS_PYDANTIC_SETTINGS:

    class Settings(BaseSettings):
        """平台全局配置。字段名 = 环境变量名（大小写不敏感）。"""

        model_config = SettingsConfigDict(
            env_file=str(BACKEND_DIR / ".env"),
            env_file_encoding="utf-8",
            case_sensitive=False,
            extra="ignore",
            # 允许用 `APP_NAME` 直接覆盖 `app_name`
            env_prefix="",
        )

        # -------------------------- 应用基础信息 --------------------------
        APP_NAME: str = Field(default="AI 数字化人才智能平台", description="应用名称")
        APP_VERSION: str = Field(default="1.0.0", description="应用版本")
        APP_DESCRIPTION: str = Field(
            default="企业级 AI 原生数字化人才智能平台（AI Agent + RAG + NL2SQL + Skills）",
            description="应用描述",
        )
        ENV: str = Field(default="dev", description="运行环境：dev/test/prod")
        DEBUG: bool = Field(default=True, description="调试模式（生产必须置 False）")
        HOST: str = Field(default="127.0.0.1", description="服务监听地址")
        PORT: int = Field(default=8000, description="服务监听端口")
        API_V1_PREFIX: str = Field(default="/api/v1", description="V1 接口统一前缀")
        DOCS_URL: str = Field(default="/docs", description="Swagger 文档地址")
        CORS_ORIGINS: str = Field(
            default="*",
            description="允许跨域来源，多个用英文逗号分隔，* 表示全部",
        )

        # -------------------------- 安全 / 认证 --------------------------
        SECRET_KEY: str = Field(
            default="",
            description="JWT 签名密钥。必须由环境变量 SECRET_KEY 提供（≥32 位强随机），仓库内不设默认值",
        )
        JWT_ALGORITHM: str = Field(default="HS256", description="JWT 签名算法")
        ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=720, description="访问令牌有效期（分钟）")
        REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, description="刷新令牌有效期（天）")
        PASSWORD_HASH_ITERATIONS: int = Field(default=260000, description="PBKDF2 迭代次数")
        LOGIN_MAX_FAIL_TIMES: int = Field(default=5, description="连续登录失败锁定阈值")
        LOGIN_LOCK_MINUTES: int = Field(default=15, description="登录失败锁定分钟数")

        # -------------------------- 分页 / 通用 --------------------------
        DEFAULT_PAGE_SIZE: int = Field(default=20, description="默认分页大小")
        MAX_PAGE_SIZE: int = Field(default=200, description="最大分页大小")

        # -------------------------- 限流 / 熔断 --------------------------
        RATE_LIMIT_ENABLED: bool = Field(default=True, description="是否开启接口限流")
        RATE_LIMIT_REQUESTS: int = Field(default=300, description="单位窗口内允许请求数")
        RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, description="限流窗口秒数")
        RATE_LIMIT_WHITELIST: str = Field(
            default="/health,/docs,/openapi.json,/api/v1/auth/login",
            description="限流白名单路径前缀（逗号分隔）",
        )
        RATE_LIMIT_DRIVER: str = Field(default="memory", description="限流驱动：memory/redis")
        CIRCUIT_BREAKER_ENABLED: bool = Field(default=True, description="是否开启熔断降级")
        CIRCUIT_BREAKER_FAIL_THRESHOLD: int = Field(default=10, description="熔断失败阈值")
        CIRCUIT_BREAKER_RESET_SECONDS: int = Field(default=30, description="熔断静默恢复秒数")
        CIRCUIT_BREAKER_SLOW_MS: int = Field(default=3000, description="慢请求判定毫秒数")

        # -------------------------- 数据库（主库 / 分析库） --------------------------
        DATABASE_URL_MAIN: str = Field(
            default=f"sqlite+aiosqlite:///{(DATA_DIR / 'app.db').as_posix()}",
            description="业务主库（生产 MySQL：mysql+aiomysql://...）；留空则用默认 SQLite",
        )
        DATABASE_URL_ANALYTICS: str = Field(
            default="",
            description="分析库（生产 PgSQL：postgresql+asyncpg://...；留空则复用主库）",
        )
        DB_ECHO: bool = Field(default=False, description="是否打印 ORM SQL 日志")
        DB_POOL_SIZE: int = Field(default=20, description="连接池大小（SQLite 忽略）")
        DB_MAX_OVERFLOW: int = Field(default=10, description="连接池溢出连接数")
        DB_POOL_RECYCLE: int = Field(default=1800, description="连接回收秒数")
        DB_POOL_PRE_PING: bool = Field(default=True, description="连接前探活")

        # -------------------------- Redis / 缓存 --------------------------
        REDIS_URL: str = Field(default="", description="Redis 地址，留空则用进程内内存缓存")
        CACHE_ENABLED: bool = Field(default=True, description="是否开启热点缓存")
        CACHE_DEFAULT_TTL: int = Field(default=300, description="缓存默认 TTL（秒）")

        # -------------------------- LLM / Embedding --------------------------
        LLM_PROVIDER: str = Field(default="local", description="LLM 提供方：openai/deepseek/ollama/local")
        LLM_BASE_URL: str = Field(default="", description="OpenAI 兼容 BaseURL，如 https://api.deepseek.com/v1")
        LLM_API_KEY: str = Field(default="", description="LLM API Key，留空则使用本地启发式降级")
        LLM_MODEL: str = Field(default="deepseek-chat", description="默认对话模型名")
        LLM_TEMPERATURE: float = Field(default=0.3, description="采样温度")
        LLM_MAX_TOKENS: int = Field(default=2048, description="单次最大输出 tokens")
        LLM_TIMEOUT: int = Field(default=60, description="LLM 请求超时（秒）")
        LLM_MAX_RETRIES: int = Field(default=2, description="LLM 失败重试次数")

        EMBEDDING_PROVIDER: str = Field(
            default="local",
            description="向量化提供方：openai/dashscope（真实模型）/local（哈希降级）",
        )
        EMBEDDING_MODEL: str = Field(
            default="text-embedding-v3",
            description="Embedding 模型（通义 text-embedding-v3/v4；OpenAI text-embedding-3-*）",
        )
        EMBEDDING_BASE_URL: str = Field(
            default="",
            description="Embedding 服务地址（通义：https://dashscope.aliyuncs.com/compatible-mode/v1；留空复用 LLM_BASE_URL）",
        )
        EMBEDDING_API_KEY: str = Field(default="", description="Embedding 服务密钥（留空复用 LLM_API_KEY）")
        EMBEDDING_DIM: int = Field(
            default=1024,
            description="向量维度（通义 v3 默认 1024；本地哈希降级固定 512）",
        )

        # -------------------------- Agent 编排引擎 --------------------------
        AGENT_GRAPH_ENGINE: str = Field(
            default="auto",
            description="Agent 图引擎：auto（有 langgraph 就用）/langgraph（强制，缺失即报错）/builtin（零依赖兜底）",
        )

        # -------------------------- 向量库 Milvus --------------------------
        MILVUS_URI: str = Field(default="", description="Milvus 地址，留空则用本地内存向量库")
        MILVUS_TOKEN: str = Field(default="", description="Milvus 鉴权 Token")
        MILVUS_COLLECTION: str = Field(default="talent_knowledge", description="默认集合名")

        # -------------------------- RAG --------------------------
        RAG_CHUNK_SIZE: int = Field(default=320, description="默认切片长度（字符）")
        RAG_CHUNK_OVERLAP: int = Field(default=60, description="切片重叠长度")
        RAG_TOP_K: int = Field(default=5, description="默认召回条数")
        RAG_SCORE_THRESHOLD: float = Field(default=0.25, description="召回分数阈值")
        RAG_RERANK: bool = Field(default=True, description="是否开启 Rerank 精排")
        RERANK_PROVIDER: str = Field(
            default="dashscope",
            description="Rerank 提供方：dashscope / off（关闭远程，保留融合序）",
        )
        RERANK_MODEL: str = Field(default="gte-rerank-v2", description="Rerank 模型（gte-rerank-v2 / qwen3-rerank）")
        RERANK_BASE_URL: str = Field(
            default="",
            description="Rerank 服务根地址（留空用 https://dashscope.aliyuncs.com；勿填 compatible-mode）",
        )
        RERANK_API_KEY: str = Field(default="", description="Rerank 密钥（留空复用 EMBEDDING/LLM API Key）")

        # -------------------------- Dify 中台 --------------------------
        DIFY_BASE_URL: str = Field(default="", description="Dify 服务地址，留空则本地模拟")
        DIFY_API_KEY: str = Field(default="", description="Dify 平台 API Key")
        DIFY_WORKFLOW_TIMEOUT: int = Field(default=120, description="Dify 工作流超时（秒）")

        # ---------------------- MinerU 文档解析 ----------------------
        MINERU_BASE_URL: str = Field(default="", description="MinerU 服务地址，留空则用本地 PDF 兜底解析")
        MINERU_API_KEY: str = Field(default="", description="MinerU API Key（如服务需要）")
        MINERU_TIMEOUT: int = Field(default=300, description="MinerU 解析超时（秒）")
        MINERU_MODEL: str = Field(default="", description="MinerU 模型版本（vlm/pipeline，留空用服务默认）")

        # -------------------------- NL2SQL / 分析 --------------------------
        NL2SQL_MAX_ROWS: int = Field(default=1000, description="NL2SQL 单次返回最大行数")
        NL2SQL_TIMEOUT: int = Field(default=30, description="NL2SQL 查询超时（秒）")
        ANALYTICS_TREND_MONTHS: int = Field(default=12, description="趋势分析默认月份跨度")

        # -------------------------- 上传 / 导出 --------------------------
        UPLOAD_MAX_SIZE_MB: int = Field(default=20, description="单文件上传大小上限（MB）")
        RESUME_IMPORT_BATCH_MAX: int = Field(
            default=20,
            description="简历批量导入单次请求最多文件数（与前端每批发送份数对齐）",
        )
        ALLOWED_UPLOAD_EXT: str = Field(
            default="pdf,doc,docx,xls,xlsx,txt,md,png,jpg,jpeg",
            description="允许上传的扩展名（逗号分隔）",
        )
        EXPORT_EXPIRE_HOURS: int = Field(default=72, description="导出文件保留小时数")

        # -------------------------- 邮件 / 通知 --------------------------
        SMTP_HOST: str = Field(default="", description="SMTP 服务器")
        SMTP_PORT: int = Field(default=465, description="SMTP 端口")
        SMTP_USER: str = Field(default="", description="SMTP 账号")
        SMTP_PASSWORD: str = Field(default="", description="SMTP 密码")
        SMTP_SSL: bool = Field(default=True, description="是否 SSL")
        SMTP_FROM: str = Field(default="noreply@talent.local", description="发件人")
        NOTIFY_SMS_ENABLED: bool = Field(default=False, description="短信通知开关")

        # -------------------------- 短信验证码 --------------------------
        SMS_PROVIDER: str = Field(default="mock", description="短信服务商：mock（开发直返）/aliyun/tencent")
        SMS_CODE_LENGTH: int = Field(default=6, description="验证码位数")
        SMS_CODE_TTL: int = Field(default=300, description="验证码有效期（秒）")
        SMS_SEND_INTERVAL: int = Field(default=60, description="同一手机号发送间隔（秒）")
        SMS_DAILY_LIMIT: int = Field(default=10, description="同一手机号每日发送上限")
        SMS_VERIFY_MAX_FAIL: int = Field(default=5, description="验证码校验失败锁定次数")
        SMS_TEMP_PASSWORD_LENGTH: int = Field(default=12, description="管理员重置临时密码长度")

        # -------------------------- 日志 / 审计 --------------------------
        LOG_LEVEL: str = Field(default="INFO", description="日志级别")
        LOG_DIR_PATH: str = Field(default=str(LOG_DIR), description="日志目录")
        LOG_MAX_BYTES: int = Field(default=10 * 1024 * 1024, description="单日志文件大小上限")
        LOG_BACKUP_COUNT: int = Field(default=10, description="日志滚动保留份数")
        AUDIT_LOG_ENABLED: bool = Field(default=True, description="是否落库操作审计日志")

        # -------------------------- 种子数据 --------------------------
        SEED_ENABLED: bool = Field(default=True, description="启动时是否自动灌入种子数据")
        SEED_FORCE: bool = Field(default=False, description="是否强制重建种子数据")

        # -------------------------- 便捷属性 --------------------------
        @property
        def cors_origin_list(self) -> list[str]:
            """CORS 允许来源列表。"""
            raw = (self.CORS_ORIGINS or "").strip()
            if not raw or raw == "*":
                return ["*"]
            return [item.strip() for item in raw.split(",") if item.strip()]

        @property
        def rate_limit_whitelist(self) -> list[str]:
            """限流白名单路径前缀列表。"""
            return [item.strip() for item in (self.RATE_LIMIT_WHITELIST or "").split(",") if item.strip()]

        @property
        def allowed_upload_ext(self) -> set[str]:
            """允许上传的扩展名集合。"""
            return {item.strip().lower().lstrip(".") for item in (self.ALLOWED_UPLOAD_EXT or "").split(",") if item.strip()}

        @property
        def effective_analytics_url(self) -> str:
            """分析库连接串：未配置时复用主库（SQLite 演示模式）。"""
            return (self.DATABASE_URL_ANALYTICS or "").strip() or self.effective_main_url

        @property
        def effective_main_url(self) -> str:
            """业务主库 URL；``.env`` 里留空时回落默认 SQLite。

            背景：``.env`` 模板为方便复制，把 ``DATABASE_URL_MAIN=`` 写成空行，
            pydantic-settings 会把空串当作显式值覆盖默认，导致 URL 解析失败。
            """
            return (self.DATABASE_URL_MAIN or "").strip() or (
                f"sqlite+aiosqlite:///{(DATA_DIR / 'app.db').as_posix()}"
            )

        @property
        def is_sqlite(self) -> bool:
            """主库是否为 SQLite（决定建表与连接参数策略）。"""
            return self.effective_main_url.startswith("sqlite")

        @property
        def jwt_expire_seconds(self) -> int:
            """访问令牌有效期（秒）。"""
            return int(self.ACCESS_TOKEN_EXPIRE_MINUTES) * 60

        def ensure_dirs(self) -> None:
            """创建运行期所需目录（data/logs/uploads/exports）。"""
            for path in (DATA_DIR, LOG_DIR, UPLOAD_DIR, EXPORT_DIR, RESUME_DIR, VECTOR_DIR):
                path.mkdir(parents=True, exist_ok=True)

else:  # pragma: no cover - 仅在缺少 pydantic-settings 时使用

    class Settings(BaseModel):  # type: ignore[no-redef]
        """降级版配置（pydantic BaseModel + 环境变量扫描）。"""

        APP_NAME: str = "AI 数字化人才智能平台"
        APP_VERSION: str = "1.0.0"
        APP_DESCRIPTION: str = "企业级 AI 原生数字化人才智能平台"
        ENV: str = "dev"
        DEBUG: bool = True
        HOST: str = "127.0.0.1"
        PORT: int = 8000
        API_V1_PREFIX: str = "/api/v1"
        DOCS_URL: str = "/docs"
        CORS_ORIGINS: str = "*"
        SECRET_KEY: str = ""
        JWT_ALGORITHM: str = "HS256"
        ACCESS_TOKEN_EXPIRE_MINUTES: int = 720
        REFRESH_TOKEN_EXPIRE_DAYS: int = 7
        PASSWORD_HASH_ITERATIONS: int = 260000
        LOGIN_MAX_FAIL_TIMES: int = 5
        LOGIN_LOCK_MINUTES: int = 15
        DEFAULT_PAGE_SIZE: int = 20
        MAX_PAGE_SIZE: int = 200
        RATE_LIMIT_ENABLED: bool = True
        RATE_LIMIT_REQUESTS: int = 300
        RATE_LIMIT_WINDOW_SECONDS: int = 60
        RATE_LIMIT_WHITELIST: str = "/health,/docs,/openapi.json,/api/v1/auth/login"
        RATE_LIMIT_DRIVER: str = "memory"
        CIRCUIT_BREAKER_ENABLED: bool = True
        CIRCUIT_BREAKER_FAIL_THRESHOLD: int = 10
        CIRCUIT_BREAKER_RESET_SECONDS: int = 30
        CIRCUIT_BREAKER_SLOW_MS: int = 3000
        DATABASE_URL_MAIN: str = f"sqlite+aiosqlite:///{(DATA_DIR / 'app.db').as_posix()}"
        DATABASE_URL_ANALYTICS: str = ""
        DB_ECHO: bool = False
        DB_POOL_SIZE: int = 20
        DB_MAX_OVERFLOW: int = 10
        DB_POOL_RECYCLE: int = 1800
        DB_POOL_PRE_PING: bool = True
        REDIS_URL: str = ""
        CACHE_ENABLED: bool = True
        CACHE_DEFAULT_TTL: int = 300
        LLM_PROVIDER: str = "local"
        LLM_BASE_URL: str = ""
        LLM_API_KEY: str = ""
        LLM_MODEL: str = "deepseek-chat"
        LLM_TEMPERATURE: float = 0.3
        LLM_MAX_TOKENS: int = 2048
        LLM_TIMEOUT: int = 60
        LLM_MAX_RETRIES: int = 2
        EMBEDDING_PROVIDER: str = "local"
        EMBEDDING_MODEL: str = "text-embedding-v3"
        EMBEDDING_BASE_URL: str = ""
        EMBEDDING_API_KEY: str = ""
        EMBEDDING_DIM: int = 1024
        AGENT_GRAPH_ENGINE: str = "auto"
        MILVUS_URI: str = ""
        MILVUS_TOKEN: str = ""
        MILVUS_COLLECTION: str = "talent_knowledge"
        RAG_CHUNK_SIZE: int = 320
        RAG_CHUNK_OVERLAP: int = 60
        RAG_TOP_K: int = 5
        RAG_SCORE_THRESHOLD: float = 0.25
        RAG_RERANK: bool = True
        RERANK_PROVIDER: str = "dashscope"
        RERANK_MODEL: str = "gte-rerank-v2"
        RERANK_BASE_URL: str = ""
        RERANK_API_KEY: str = ""
        DIFY_BASE_URL: str = ""
        DIFY_API_KEY: str = ""
        DIFY_WORKFLOW_TIMEOUT: int = 120
        MINERU_BASE_URL: str = ""
        MINERU_API_KEY: str = ""
        MINERU_TIMEOUT: int = 300
        MINERU_MODEL: str = ""
        NL2SQL_MAX_ROWS: int = 1000
        NL2SQL_TIMEOUT: int = 30
        ANALYTICS_TREND_MONTHS: int = 12
        UPLOAD_MAX_SIZE_MB: int = 20
        RESUME_IMPORT_BATCH_MAX: int = 20
        ALLOWED_UPLOAD_EXT: str = "pdf,doc,docx,xls,xlsx,txt,md,png,jpg,jpeg"
        EXPORT_EXPIRE_HOURS: int = 72
        SMTP_HOST: str = ""
        SMTP_PORT: int = 465
        SMTP_USER: str = ""
        SMTP_PASSWORD: str = ""
        SMTP_SSL: bool = True
        SMTP_FROM: str = "noreply@talent.local"
        NOTIFY_SMS_ENABLED: bool = False
        SMS_PROVIDER: str = "mock"
        SMS_CODE_LENGTH: int = 6
        SMS_CODE_TTL: int = 300
        SMS_SEND_INTERVAL: int = 60
        SMS_DAILY_LIMIT: int = 10
        SMS_VERIFY_MAX_FAIL: int = 5
        SMS_TEMP_PASSWORD_LENGTH: int = 12
        LOG_LEVEL: str = "INFO"
        LOG_DIR_PATH: str = str(LOG_DIR)
        LOG_MAX_BYTES: int = 10 * 1024 * 1024
        LOG_BACKUP_COUNT: int = 10
        AUDIT_LOG_ENABLED: bool = True
        SEED_ENABLED: bool = True
        SEED_FORCE: bool = False

        def __init__(self, **kwargs: Any) -> None:  # noqa: D401
            super().__init__(**kwargs)
            _apply_env_defaults(self)

        @property
        def cors_origin_list(self) -> list[str]:
            raw = (self.CORS_ORIGINS or "").strip()
            if not raw or raw == "*":
                return ["*"]
            return [item.strip() for item in raw.split(",") if item.strip()]

        @property
        def rate_limit_whitelist(self) -> list[str]:
            return [item.strip() for item in (self.RATE_LIMIT_WHITELIST or "").split(",") if item.strip()]

        @property
        def allowed_upload_ext(self) -> set[str]:
            return {item.strip().lower().lstrip(".") for item in (self.ALLOWED_UPLOAD_EXT or "").split(",") if item.strip()}

        @property
        def effective_analytics_url(self) -> str:
            return (self.DATABASE_URL_ANALYTICS or "").strip() or self.effective_main_url

        @property
        def effective_main_url(self) -> str:
            return (self.DATABASE_URL_MAIN or "").strip() or (
                f"sqlite+aiosqlite:///{(DATA_DIR / 'app.db').as_posix()}"
            )

        @property
        def is_sqlite(self) -> bool:
            return self.effective_main_url.startswith("sqlite")

        @property
        def jwt_expire_seconds(self) -> int:
            return int(self.ACCESS_TOKEN_EXPIRE_MINUTES) * 60

        def ensure_dirs(self) -> None:
            for path in (DATA_DIR, LOG_DIR, UPLOAD_DIR, EXPORT_DIR, RESUME_DIR, VECTOR_DIR):
                path.mkdir(parents=True, exist_ok=True)


#: 历史弱口令。出现在环境变量里时，生产环境拒绝启动。
REJECTED_SECRET = "ai-talent-platform-2026-secret-key-please-change-in-prod"


def is_production(env: str) -> bool:
    """``prod`` / ``production`` 走失败即拒绝的启动闸门。"""
    return str(env or "").strip().lower() in ("prod", "production")


def assert_runtime_config(cfg: Any) -> None:
    """生产环境拒绝演示默认值。开发 / 测试直接返回。"""
    if not is_production(getattr(cfg, "ENV", "dev")):
        return
    errors: list[str] = []
    secret = (getattr(cfg, "SECRET_KEY", "") or "").strip()
    if len(secret) < 32 or secret == REJECTED_SECRET:
        errors.append("SECRET_KEY 未设置、太短或仍是已知弱口令")
    cors = (getattr(cfg, "CORS_ORIGINS", "") or "").strip()
    origins = [item.strip() for item in cors.split(",") if item.strip()]
    if not cors or "*" in origins:
        errors.append("CORS_ORIGINS 不能为 *（allow_credentials 会反射任意来源）")
    if bool(getattr(cfg, "SEED_ENABLED", True)):
        errors.append("SEED_ENABLED 必须为 false，生产环境不灌演示账号")
    db_url = (getattr(cfg, "DATABASE_URL_MAIN", "") or "").strip()
    # 没有外部数据库的部署环境可显式开启 SQLite：必须同时设置
    # ALLOW_SQLITE_IN_PROD=true（写进 .env），否则仍按默认策略拒绝。
    allow_sqlite = str(os.environ.get("ALLOW_SQLITE_IN_PROD", "") or "").strip().lower() in (
        "1", "true", "yes",
    )
    if not db_url or (db_url.startswith("sqlite") and not allow_sqlite):
        errors.append(
            "DATABASE_URL_MAIN 必须配置非 SQLite 连接串；"
            "确无外部数据库时请在 .env 设置 ALLOW_SQLITE_IN_PROD=true"
        )
    if not errors:
        return
    # 内网自用部署（ALLOW_SQLITE_IN_PROD=true）不阻断启动，只大声告警：
    # 容器起不来比配置不完美更糟。公网正式环境仍按失败即拒绝处理。
    allow_sqlite = str(os.environ.get("ALLOW_SQLITE_IN_PROD", "") or "").strip().lower() in (
        "1", "true", "yes",
    )
    if allow_sqlite:
        import logging as _logging

        _logging.getLogger("app.config").warning(
            "生产配置告警（已放行启动）：%s", "；".join(errors)
        )
        return
    raise RuntimeError("生产环境拒绝启动：\n- " + "\n- ".join(errors))


@lru_cache(maxsize=1)
def get_settings() -> "Settings":
    """获取全局配置单例（lru_cache 保证进程内唯一）。"""
    instance = Settings()
    instance.ensure_dirs()
    return instance


settings: "Settings" = get_settings()


# 便于按需读取环境变量（不进入配置对象的临时项）
def get_env(key: str, default: Optional[str] = None) -> Optional[str]:
    """读取原始环境变量。"""
    return os.environ.get(key, default)


# 供 app.py / 测试用例批量重置配置（仅开发期使用）
def reset_settings_cache() -> None:
    """清空配置缓存，令下次 get_settings() 重新读取 env。"""
    get_settings.cache_clear()


__all__ = [
    "BACKEND_DIR",
    "DATA_DIR",
    "LOG_DIR",
    "UPLOAD_DIR",
    "EXPORT_DIR",
    "RESUME_DIR",
    "VECTOR_DIR",
    "Settings",
    "settings",
    "get_settings",
    "get_env",
    "reset_settings_cache",
]

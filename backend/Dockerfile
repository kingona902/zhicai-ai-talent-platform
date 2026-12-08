# -*- coding: utf-8 -*-
# 智才 · AI 数字化人才平台 —— 后端镜像（FastAPI + Python 3.12）
# 构建：docker build -t ai-talent-backend:latest -f backend/Dockerfile backend/
# 与 CI、requirements.txt 里锁住的 numpy 一致：2.5.x 需要 3.12。
FROM python:3.12-slim

# 防止 Python 输出缓冲 + 不生成 .pyc
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 安装系统依赖：仅保留 curl（健康检查）和 tzdata。
# gcc/libffi-dev/libssl-dev 仅在「编译」纯源包时才需要；
# 本项目依赖（fastapi / sqlalchemy / pydantic / cryptography 等）
# 在 PyPI 均有预编译 wheel，直接 pip 安装即可，省去 apt 装 gcc 的长时间下载。
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        tzdata \
    && ln -sf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

# 先拷依赖清单，利用 Docker 层缓存
COPY requirements.txt .
# 主源用阿里云镜像（国内下载快），官方 PyPI 作为兜底。
# requirements.txt 里的版本都锁定，两个源上的同名同版本内容一致，
# 兜底源只在阿里云缺包时才生效，不会引入版本漂移。
RUN pip install --no-cache-dir \
    -i https://mirrors.aliyun.com/pypi/simple/ \
    --extra-index-url https://pypi.org/simple \
    -r requirements.txt

# 拷业务代码
COPY . .

# 创建运行期目录（data/logs/uploads/exports/vectors）
RUN mkdir -p /app/data/logs /app/data/uploads/resumes /app/data/exports /app/data/vectors

# 健康检查
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

EXPOSE 8000

# 启动：生产环境用 uvicorn 多 worker
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${UVICORN_WORKERS:-2} --log-level info"]

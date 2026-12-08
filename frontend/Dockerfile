# -*- coding: utf-8 -*-
# 智才 · AI 数字化人才平台 —— 前端镜像（Vite 构建 + Nginx）
# 构建：docker build -t ai-talent-frontend:latest -f frontend/Dockerfile frontend/

# ---------- 阶段 1：构建 ----------
FROM node:20-alpine AS builder
WORKDIR /app

# 先拷依赖清单
COPY package.json package-lock.json* ./
RUN npm ci --registry=https://registry.npmmirror.com || npm install --registry=https://registry.npmmirror.com

# 拷源码并构建
COPY . .
RUN npm run build

# ---------- 阶段 2：运行 ----------
FROM nginx:alpine
ENV TZ=Asia/Shanghai

# 时区
RUN apk add --no-cache tzdata \
    && ln -sf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone

# 拷贝构建产物
COPY --from=builder /app/dist /usr/share/nginx/html

# 拷贝 Nginx 配置（支持 SPA 路由 + gzip）
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1

CMD ["nginx", "-g", "daemon off;"]

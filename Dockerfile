# 使用轻量的 Python 3.12 官方 slim 镜像（体积小、启动快）
FROM python:3.12-slim

# 设置容器内工作目录
WORKDIR /app

# 防止 Python 生成 .pyc 缓存文件，并让日志实时刷新到终端（方便 docker logs 排错）
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 安装 uv 包管理器（比 pip 快很多）
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# 先只复制依赖清单并安装：这样以后改业务代码时，Docker 可以复用缓存层，不用重装依赖！
COPY pyproject.toml uv.lock* ./
RUN uv sync --no-dev --frozen || uv sync --no-dev

# 再复制业务代码
COPY app ./app

# 声明容器监听端口（云平台如 Render/Railway 会注入 PORT 环境变量，默认 8000）
EXPOSE 8000

# 必须监听 0.0.0.0（而不能是 127.0.0.1），容器外部才能访问到！
CMD ["sh", "-c", "uv run uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

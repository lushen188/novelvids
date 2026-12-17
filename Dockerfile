# 后端镜像：FastAPI + Tortoise ORM（Python 3.12 + uv）
# 构建：docker build -t novelvids-backend .
# 基础镜像可经 --build-arg 覆盖：UV_IMAGE / PYTHON_IMAGE
ARG UV_IMAGE=ghcr.io/astral-sh/uv:python3.12-bookworm-slim
ARG PYTHON_IMAGE=python:3.12-slim

FROM ${UV_IMAGE} AS builder

WORKDIR /app

# 先只复制依赖清单，利用 Docker 层缓存
# PyPI 镜像源默认阿里云（二开：部署服务器在国内；海外构建可
# --build-arg UV_INDEX_URL=https://pypi.org/simple）。
# 二开：uv.lock 固定了 files.pythonhosted.org 的下载地址，`uv sync --frozen` 下 UV_INDEX_URL
# 不生效，改为先导出锁文件中的精确版本清单，再经镜像源安装；版本仍由 uv.lock 锁定。
ARG UV_INDEX_URL=https://mirrors.aliyun.com/pypi/simple
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_INDEX_URL=${UV_INDEX_URL}
COPY pyproject.toml uv.lock ./
# 只安装运行时依赖，不安装本项目自身（代码在仓库根目录，运行时直接 import）
ENV UV_HTTP_TIMEOUT=600
RUN uv export --frozen --no-dev --no-emit-project --no-hashes -o /tmp/req.txt \
    && uv venv /app/.venv \
    && uv pip sync --python /app/.venv/bin/python /tmp/req.txt

FROM ${PYTHON_IMAGE} AS runtime

# 二开：apt 镜像站点默认阿里云（deb.debian.org 在国内服务器很慢或卡死）；
# 留空则使用官方源，如 --build-arg APT_MIRROR=
ARG APT_MIRROR=mirrors.aliyun.com
RUN if [ -n "${APT_MIRROR}" ]; then \
        sed -i "s@deb.debian.org@${APT_MIRROR}@g; s@security.debian.org@${APT_MIRROR}@g" /etc/apt/sources.list.d/debian.sources 2>/dev/null || true; \
        sed -i "s@deb.debian.org@${APT_MIRROR}@g; s@security.debian.org@${APT_MIRROR}@g" /etc/apt/sources.list 2>/dev/null || true; \
    fi \
    && apt-get update && apt-get install -y --no-install-recommends ffmpeg fontconfig fonts-noto-cjk openssh-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV CREATION_AGENT_OPTIONAL_SKILLS_PATH=/app/prompts/skills/video-optimizers \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

# 复制虚拟环境与应用代码
COPY --from=builder /app/.venv /app/.venv
COPY . .

# 数据与媒体目录（生产环境通过 docker-compose 挂载卷持久化）
RUN mkdir -p /app/data /app/media

EXPOSE 8000

# 注：SQLite 直接写入挂载卷，故容器以 root 运行以保证写权限；
# 若需加固，可改用命名卷并创建非 root 用户。
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

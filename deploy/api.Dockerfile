# API 服务镜像：统一入口（FastAPI + 钉钉 Stream + 飞书长连接）。
# 不声明 syntax 指令：该指令会让构建器额外从 Docker Hub 拉取前端镜像，无法直连 Docker Hub 的环境会构建失败。
# 镜像内不含任何凭据；平台凭据与管理员口令只通过 compose 的 env_file（本地 .env）注入。
# 本机若无法直连 Docker Hub，可先经镜像站拉取 python:3.12-slim 再重标记为官方名。
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system um \
    && useradd --system --gid um --home-dir /app --no-create-home --shell /usr/sbin/nologin um

WORKDIR /app

# 先装依赖再拷源码：源码变动时命中层缓存，依赖清单变动时才重新安装
COPY deploy/requirements.txt ./deploy/requirements.txt
RUN pip install --no-cache-dir -r deploy/requirements.txt

COPY src ./src
COPY connectors ./connectors

RUN mkdir -p /app/.runtime && chown -R um:um /app

USER um

EXPOSE 8000

# 健康检查走应用自己的 /api/v1/health（无需会话）；镜像为 slim，无 curl，改用标准库探测
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"]

CMD ["python", "-m", "src.runtime.serve", "--host", "0.0.0.0", "--port", "8000"]

# worker 服务镜像：与 API 同一份代码和依赖，只换入口（周期执行回执超时补偿）。
# 与 api.Dockerfile 的依赖安装步骤保持一致，依赖清单只在 deploy/requirements.txt 维护。
# 本机若无法直连 Docker Hub，可先经镜像站拉取 python:3.12-slim 再重标记为官方名。
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN groupadd --system um \
    && useradd --system --gid um --home-dir /app --no-create-home --shell /usr/sbin/nologin um

WORKDIR /app

COPY deploy/requirements.txt ./deploy/requirements.txt
RUN pip install --no-cache-dir -r deploy/requirements.txt

COPY src ./src
COPY connectors ./connectors

RUN mkdir -p /app/.runtime && chown -R um:um /app

USER um

CMD ["python", "-m", "src.runtime.worker"]

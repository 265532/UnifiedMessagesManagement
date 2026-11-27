"""统一消息管理后端入口（IM-01 脚手架最小实现）。

目前只提供健康检查端点；消息接收、统一转换、幂等去重、状态机、回复与状态回流
由 IM-02 及后续任务实现。凭据只从环境变量读取，不在源码中保存。
"""

from fastapi import FastAPI

app = FastAPI(title="Unified Messages Management", version="0.1.0")


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """供容器健康检查与部署演练使用的最小探针。"""
    return {"status": "ok"}

"""PROD-06 供应商/模型注册表与运行时激活项（纯标准库，不发起网络请求）。

密钥只从环境变量读取，注册表本身不含任何凭据值；未配置密钥的供应商在界面上标注
「未配置」，调用时由服务层降级为规则式。真实供应商为**候选登记**，未评测、未申请账号。
"""
from __future__ import annotations

import os

PROVIDERS = {
    "mock": {
        "label": "Mock（离线演示）",
        "kind": "mock",
        "key_env": "",
        "endpoint": "",
    },
    "deepseek": {
        "label": "DeepSeek（候选，待评测授权）",
        "kind": "openai_compatible",
        "key_env": "DEEPSEEK_API_KEY",
        "endpoint": "https://api.deepseek.com/chat/completions",
    },
    "doubao": {
        "label": "豆包（候选，待评测授权）",
        "kind": "openai_compatible",
        "key_env": "DOUBAO_API_KEY",
        "endpoint": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
    },
}

MODELS = {
    "mock/fast": {"provider": "mock", "label": "Mock 快速", "api_model": "mock-fast", "max_chars": 4000},
    "mock/pro": {"provider": "mock", "label": "Mock 精细", "api_model": "mock-pro", "max_chars": 8000},
    "deepseek/deepseek-chat": {
        "provider": "deepseek", "label": "DeepSeek Chat", "api_model": "deepseek-chat", "max_chars": 8000,
    },
    "doubao/doubao-pro": {
        "provider": "doubao", "label": "豆包 Pro", "api_model": "doubao-pro", "max_chars": 8000,
    },
}

SCENE_DEFAULTS = {"summary": "mock/fast"}
BUDGET_LIMIT = 200


class Registry:
    """激活项只存内存：切换同进程立即生效，不重启、不重部署。"""

    def __init__(self, env=None, budget_limit: int = BUDGET_LIMIT):
        self.env = os.environ if env is None else env
        self.budget_limit = budget_limit
        self.used = 0
        self.scene = dict(SCENE_DEFAULTS)
        self.active = self.scene["summary"]

    def key_present(self, provider_id: str) -> bool:
        spec = PROVIDERS.get(provider_id)
        if spec is None:
            return False
        if spec["kind"] == "mock":
            return True
        return bool(self.env.get(spec["key_env"], ""))

    def provider_options(self) -> list[dict]:
        options = []
        for provider_id, spec in PROVIDERS.items():
            options.append({
                "id": provider_id,
                "label": spec["label"],
                "kind": spec["kind"],
                "key_present": self.key_present(provider_id),
                "models": [
                    {"id": model_id, "label": model["label"], "max_chars": model["max_chars"]}
                    for model_id, model in MODELS.items() if model["provider"] == provider_id
                ],
            })
        return options

    def set_active(self, model_id: str, scene: str = "summary") -> str:
        if model_id not in MODELS:
            raise KeyError(f"未注册的模型: {model_id}")
        if scene not in self.scene:
            raise KeyError(f"未登记的场景: {scene}")
        self.scene[scene] = model_id
        self.active = model_id
        return self.active

    def resolve(self, scene: str = "summary") -> str:
        return self.scene.get(scene, self.active)

    def budget_exceeded(self) -> bool:
        return self.used >= self.budget_limit

    def consume(self) -> None:
        self.used += 1

    def state(self) -> dict:
        return {
            "active": self.active,
            "scene_defaults": dict(self.scene),
            "budget": {"limit": self.budget_limit, "used": self.used, "exceeded": self.budget_exceeded()},
            "restarted": False,
        }
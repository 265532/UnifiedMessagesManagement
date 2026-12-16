"""PROD-06 AI 供应商管理模块（ADR-0004，Owner 2026-12-16 批准契约增量）。

- ``registry``：供应商/模型注册表、运行时激活项与按场景默认、预算护栏；
- ``service``：摘要生成、异常自动降级为规则式、``ai_calls`` 指标入库；
- ``transport``：Mock 供应商与 OpenAI 兼容真实供应商通道（密钥只从环境变量读取）。

真实供应商账号申请与选型评测须 Owner 另行授权；未配置密钥的供应商一律降级，不阻断主闭环。
"""
from .registry import MODELS, PROVIDERS, Registry
from .service import AiService, rule_based

__all__ = ["MODELS", "PROVIDERS", "Registry", "AiService", "rule_based"]
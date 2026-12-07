"""实时运行装配：把 connectors/ 的 Adapter 接到真实平台与统一入口。

本包只做装配（凭证加载、HTTP transport、Stream 入口、outbox 发送、API/WS），
平台格式转换与发送载荷构造全部委托给 `connectors/dingtalk_adapter.py` 与
`connectors/feishu_adapter.py`，核心状态与幂等仍由 `src/core` 负责。
"""

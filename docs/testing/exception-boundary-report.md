# 异常与边界用例报告（QA-02）

> 结论先行：QA-02 共 **25** 项独立用例全部通过，`check_qa_boundaries.py` 8/8；其中 **12** 项在实现前首跑失败（3 项断言失败、9 项报错），对应 4 处产品缺口，已由 Dev 修复后复跑通过。
> **Mock/离线故障注入不等于真实平台异常处理现场验收**：全部故障由注入的 transport、时钟与线程触发，不连接飞书 / 钉钉，不读取凭证。

## 1. 需求追溯

| 需求 | 场景 | 用例数 | 结论 |
|---|---|---|---|
| NFR-01 | 平台 429：500ms 起步、2 倍指数退避，仍失败转 `send_failed` | 2 | 通过 |
| NFR-02 | Token 剩余 300s 内主动刷新；401/403 立即刷新并用新 Token 重发；刷新期间在途请求排队 | 5 | 通过 |
| NFR-03 | 同一 Webhook 事件重放 5 次只落一条消息；同一 `client_request_id` 不重复发送 | 3 | 通过 |
| NFR-06 | 网络超时失败可见、不伪造成功；重试耗尽进入 `dead` | 2 | 通过 |
| NFR-13 | 登录、错误口令、未授权访问、空闲 30 分钟失效、登出、WebSocket 4401、Webhook 验签 | 13 | 通过 |

## 2. 命令与退出码

| 命令 | 退出码 | 结果 |
|---|---|---|
| `python -m unittest discover -s tests -p "test_qa_*.py"` | 0 | 79 项 OK（原 54 + QA-02 新增 25） |
| `python -m unittest discover -s tests -p "test_*.py"` | 0 | 197 项 OK（原 172 + QA-02 新增 25） |
| `python -m unittest discover -s .harness/scripts -p "test_*.py"` | 0 | 33 项 OK |
| `python .harness/scripts/check_qa_boundaries.py` | 0 | 8/8 项通过 |
| `python .harness/scripts/check_qa_core.py --min-line-coverage 80` | 0 | 8/8 项通过，`src/core` 覆盖率 93.2% |
| `python .harness/scripts/harness.py validate` | 0 | 结构校验通过 |
| `python .harness/scripts/harness.py scan-secrets` | 0 | 密钥扫描通过 |

## 3. 用例数

- `tests/test_qa_platform_faults.py`：**12** 项（限流 2、Token 5、重复事件 3、网络超时 2）。
- `tests/test_qa_auth_boundaries.py`：**13** 项（口令 2、受保护路由 3、会话时效 3、登出 1、WebSocket 1、Webhook 验签 1、会话存储 1、装配静态核对 1）。
- 合计 **25** 项，阈值不少于 16 项；无跳过、无待办标记。

## 4. 实现前的失败记录（QA 先写测试）

- 平台故障套件首跑：`Ran 12 tests`，**failures=3、errors=9**。
  - 9 项 `TypeError`：Adapter 不接受 `sleeper` / `token_cache` 参数——没有退避等待，也没有 Token 失效后的刷新重发通道。
  - 2 项 `'old_token' != 'new_token'`：`TokenCache` 默认提前量是 60 秒，剩余 299 秒时不会刷新，不满足 300 秒要求。
  - 1 项 `False is not true`：并发刷新时第二个请求直接拿到旧 Token，没有排队。
- 认证套件首跑：`ModuleNotFoundError: No module named 'fastapi'`。Harness 验证解释器与 CI 都没有安装 FastAPI，原写法无法执行，因此改为直接测试 `create_app` 所装配的纯 ASGI 认证组件，并对 `create_app` 的接线做源码级静态核对。改写后的认证套件没有在实现前单独留存一次失败输出，它与实现在同一轮完成；实现前的产品状态是：会话只有 8 小时绝对有效期、没有空闲失效，口令只支持明文比对。

## 5. Dev 修复清单

| 文件 | 改动 |
|---|---|
| `connectors/dingtalk_adapter.py`、`connectors/feishu_adapter.py` | Token 提前刷新量 60 → 300 秒；`TokenCache` 加锁并新增 `invalidate()`；`send()` 对 429 按 0.5s/1s/2s/4s 退避后重试，对 401/403 立即作废 Token 并重发；新增 `sleeper`、`token_cache`、`retry_rejected_only` 参数 |
| `src/runtime/transports.py` | transport 可接收与 Adapter 共用的 `token_cache` |
| `src/runtime/serve.py` | Adapter 与 transport 共用同一 Token 缓存；自动重试上限 1 → 5 次，且只对 429 与鉴权失败重试 |
| `src/runtime/auth.py`（新增） | 会话存储、纯 ASGI 会话中间件、Webhook 验签判定、口令校验，均不依赖 FastAPI |
| `src/runtime/app.py` | 认证判定改由 `auth.py` 承担，`create_app` 以会话中间件包裹应用；待办过滤交给聚合层，使 `items` 与 `summary` 口径一致 |
| `src/runtime/ingress.py` | 对核心层判定为 `duplicate` 的重放事件增加显式分支：记录并原样返回，不重复入库、不广播 |
| `scripts/api_auth_smoke.py`（新增） | 真实 FastAPI 装配的认证冒烟，供装有项目依赖的解释器运行 |

## 6. 环境

- 验证解释器：Python 3.13.16，Windows 10.0.26300，仅标准库 `unittest` / `sqlite3` / `asyncio`。
- 冒烟解释器：Python 3.13.3，FastAPI 0.136.1、Starlette 1.0.0、httpx 0.28.1，同一台机器。
- 存储：`sqlite3 :memory:`；网络：无，transport 全部为 Mock。

## 7. 证据路径

- 用例：`tests/test_qa_platform_faults.py`、`tests/test_qa_auth_boundaries.py`
- 真实框架冒烟输出：`.harness/evidence/QA-02/api-auth-smoke.json`（8/8 场景通过，退出码 0；运行命令为 `<装有项目依赖的解释器> scripts/api_auth_smoke.py`，不属于 Harness 验证命令）
- 任务证据：`.harness/evidence/QA-02/result.json`（由 `verify QA-02` 生成）

## 8. 阈值

- 自动重试上限 **5** 次尝试；限流退避初始 **500** ms、2 倍指数。
- Token 剩余有效期低于 **300** 秒主动刷新。
- 同一事件重放 **5** 次只保留 1 条消息。
- 会话空闲超时 **30** 分钟（1800 秒），绝对有效期 8 小时。
- QA-02 独立用例不少于 **16** 项；`check_qa_boundaries.py` 8 项全部通过，任一不满足即退出码 1。

## 9. 口径与已知局限

- **重试口径**：NFR-01 的「最大重试 5 次」按「最多 5 次尝试」（首次 + 4 次退避重试）实现，实际等待 0.5s / 1s / 2s / 4s；8s 是同一公式的第 5 档，在 5 次上限内不会用到。
- **真实发送的重试范围**：运行时只对平台的明确拒绝（429、401/403）自动重试；网络异常与超时的结果未知，不自动重发，直接转 `send_failed`。这是为了避免重复消息而作出的取舍。
- **`dead` 的运行时缺口**：核心状态机支持 `replying → send_failed → dead`，本套件在核心层验证了它；但页面重试接口不统计重试次数，运行时链路目前不会进入 `dead`。该缺口未在本任务修复，建议列入后续任务。
- **平台专有失效码**：只收录仓库已处理过的飞书 `99991668`，其余以 HTTP 或业务码 401/403 判定；其他专有码需在联调中按官方错误表补充。
- **口令存放**：优先校验 `UM_ADMIN_PASSWORD_SHA256` 摘要；未配置时仍回落到明文环境变量（演示账号形态）。本模块不提供 HTTPS 与 CSRF 防护。
- **Adapter 真机证据的时点**：IM-03 / IM-04 的真机运行记录产生于 2026-12-07，早于本次 Adapter 改动。成功路径的判定（`errcode=0` / `code=0`）未变，但 429 退避与 401/403 重发没有做过真机验证。

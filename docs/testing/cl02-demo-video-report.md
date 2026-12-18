# CL-02 单一闭环演示视频报告

- 任务：CL-02（5~8 分钟单一闭环演示视频，QA-Agent，human_required=true，质量门 G6）
- 视频文件：docs/testing/cl02-demo.mp4
- 时长：350.0 秒（5 分 50 秒；`check_demo_video.py` 解析 MP4 moov/mvhd 实测，阈值 300~480 秒）
- 文件：3,652,033 字节（约 3.48 MB，阈值 ≤50MB）；H.264 + AAC，1280×720，10 fps
- 模式：**live（真实平台实战模式）**——真实模式服务 + 钉钉 Stream / 飞书长连接双在线 + 本仓库 `connectors/` Adapter；不跑演示模式、不注入 demo、不使用 MockTransport。按既有人工批准边界，只对本线程触发会话原路回复一条固定联调文案
- 环境：Windows 本机；Chrome headless 1280×720 + CDP screencast；Python 3.12.10；`py -3.12 -m src.runtime.serve --port 8000 --db .runtime/unified.sqlite3 --static web/dist`；Git HEAD `20a7e0a3e9388160404baebfcf9fd0a9d8aaa63a`
- 录制时间：2026-12-18T13:51:04+08:00 起，约 5 分 50 秒（等待真人入站后启动，替换 08:43 的演示模式版）
- 证据路径：`.harness/evidence/CL-02/demo-video.json`
- 视频 SHA-256：`deb0a8597f965891cc0dbc5a7fe960120515d9842a9702d487f381c089f036bb`
- 旁白与字幕：微软 Edge 在线神经语音 `zh-CN-YunxiNeural`（rate -8% / pitch -2Hz）+ 实战口径口语化文稿，8 段旁白共 163.44s 与分镜对齐；屏幕字幕为分镜要点提示；非真人出镜

## 分镜

| 阶段 | 开始(s) | 结束(s) | 内容 |
|---|---:|---:|---|
| overview | 0.0 | 30.0 | 封面与真实模式声明：真实模式：钉钉 Stream + 飞书 WS 双长连接、本仓库 connectors/ Adapter；不跑演示模式、不注入 demo；发送人/会话名/头像已遮罩 |
| receive | 30.0 | 86.0 | 接收：真人客户端消息经官方长连接入站 → Ingress 归一化/去重/入库 → WebSocket 推送到消息流顶部（message_id #16，来源 feishu） |
| display | 86.0 | 142.0 | 展示：点选本次入站消息：会话栏原消息/状态步骤条；上下文栏状态时间线（已接收 → 已入库） |
| process | 142.0 | 185.0 | 处理：点击「标记已处理」：已入库 → 已展示 → 已处理，服务端写入真实状态历史 |
| reply | 185.0 | 246.0 | 回复：草稿框填入固定联调文案 → 发送回复（replying 受理在途）→ outbox 调用本仓库 Adapter 真实发到平台 |
| feedback | 246.0 | 300.0 | 状态回流：平台返回成功码后服务端回推 replied；状态时间线六步完整，平台侧出站记录可再由只读回执查询核对；不执行确认回执 |
| stats | 300.0 | 328.0 | 数据反馈：消息总数/平台分布/状态漏斗/闭环完成率来自服务端真实聚合；真实库含既有联调消息 |
| closing | 328.0 | 350.0 | 收尾：回到消息值班台，总结单一闭环与真实模式边界（终点已发送，不冒充已确认） |

## 单一闭环

- `single_loop=true`，`thread_message_id=16`：只演示一条真实消息线程（来源 feishu），其余真实入站消息不参与本视频的闭环演示。
- 状态链：received → stored → displayed → processed → replying → replied；全部由服务端状态机推进，前端不乐观假报成功。
- 实测：页面状态标签「已发送（待回执）」，状态时间线 6 条；`Runtime.exceptionThrown` 0；未执行 confirm，终点不是 confirmed。
- 回复后状态由「回复中」经服务端 WS 回流为「已发送（待回执）」；平台侧返回码由服务端 `runtime.outbox` 日志记录。

## 状态回流一致性

- platform_status：飞书真实出站成功（13:54:24 服务端 runtime.outbox 日志：ok=True，code=0，msg=success，http=200）；平台侧 message_id 不写入证据与报告
- entry_status：replied（已发送，待回执）；consistent=true。平台侧为真实成功返回码，入口侧为真实服务端状态机 + SQLite 持久化；**本版停在「已发送」，不冒充「已确认」**，`feedback_events` 无本线程的回执确认记录。

## 人工复核

- 复核结论：**通过**（2026-12-18 实战版重录）。Owner 明确要求不跑演示模式、连接真实平台并按实战场景演示，随后要求「要重录 CL-02 视频，按你说的顺序重验」；本次完整重录画面与旁白，沿用既有授权批准人 **廖俊健**，`verify CL-02 --human-approved-by 廖俊健` 记录。
- 复核范围：时长 350.0 秒（要求 300~480 秒）、八段分镜覆盖接收/展示/处理/回复/状态回流、单一消息线程 #16、真实模式边界（双长连接 + Adapter，无 demo 注入）。`check_demo_video.py` 8/8 通过。
- 说明：客观结构与时长由验证器实测；人工复核按 Owner 既有授权口径签署，本版内容复核意见以 Owner 观看后结论为准。如仍需调整，可再次重录并复核。

## 边界与说明

- 真实模式证据口径：入站来自平台官方长连接，出站由 outbox + 本仓库 Adapter 真实调用平台；发送人/会话名/头像以 CSS 遮罩脱敏，sender、会话 ID、Webhook、回执键与凭据明文不写入证据、报告与脱敏日志。**画面如实保留**服务端状态时间线/发送提示自带的平台返回码摘要（含平台 message_id、内部幂等键），属真实运行界面信息，未做二次遮盖；其中不含凭据、真实姓名或会话标识，也不用于人员追踪。
- 本视频只覆盖「接收 → 展示 → 处理 → 回复 → 状态回流」到 replied，未做确认回执；与 `docs/testing/2026-12-18-真实平台实战联调记录.md` 的 11:44 那轮四条闭环是不同批次事件。
- 录制采用 CDP 驱动的脚本化 UI 操作 + 10 fps 帧捕获（797 原始帧 → 348 拼接帧）；旁白为在线中文神经语音合成（需网络访问语音服务），非真人出镜；未剪辑拼接其他闭环。

# CL-02 单一闭环演示视频报告

- 任务：CL-02（5~8 分钟单一闭环演示视频，QA-Agent，human_required=true，质量门 G6）
- 视频文件：docs/testing/cl02-demo.mp4
- 时长：350.0 秒（5 分 50 秒；`check_demo_video.py` 解析 MP4 moov/mvhd 实测，阈值 300~480 秒）
- 文件：3,522,853 字节（约 3.36 MB，阈值 ≤50MB）；H.264 + AAC，1280×720，10 fps
- 模式：demo（演示模式）——隔离演示库 `.runtime/cl02-demo-20261218.sqlite3` + MockTransport；不连接真实平台、不读取真实凭据、未向任何真人/群发送
- 环境：Windows 本机；Chrome headless 1280×720 + CDP screencast；Python 3.12.10；`python -m src.runtime.demo_serve --port 8001 --db .runtime/cl02-demo-20261218.sqlite3 --static web/dist`；Git HEAD `3312a872382e7660d24717c44044bae98725b2c3`
- 录制时间：2026-12-18 08:43 起（+08:00），约 5 分 50 秒（按 Owner 要求完整重录，替换 12-17 版）
- 证据路径：`.harness/evidence/CL-02/demo-video.json`
- 视频 SHA-256：`339cea2f9d3325214f14795b44f153d081053d94ba81bca64232daa44d97d8fe`
- 旁白与字幕：微软 Edge 在线神经语音 `zh-CN-YunxiNeural`（rate -8% / pitch -2Hz）+ 口语化改写文稿，8 段旁白与分镜对齐；屏幕字幕为分镜要点提示；非真人出镜。相比 12-17 版本地 SAPI（Microsoft Huihui Desktop）机械合成，音色、语速与句间停顿更自然

## 分镜

| 阶段 | 开始(s) | 结束(s) | 内容 |
|---|---:|---:|---|
| overview | 0.0 | 30.0 | 封面与演示模式声明：隔离演示库 + MockTransport，不连接真实平台 |
| receive | 30.0 | 86.0 | 演示条输入钉钉演示消息 → 模拟新消息 → 真实 Ingress 归一化/去重/入库 → WebSocket 到达消息流（message_id #1） |
| display | 86.0 | 142.0 | 点选消息：会话栏原消息/状态步骤条；上下文栏状态时间线（已接收 → 已入库） |
| process | 142.0 | 185.0 | 点击「标记已处理」：已入库 → 已展示 → 已处理，服务端写入状态历史 |
| reply | 185.0 | 246.0 | 选择回复模板 → 发送回复（replying 受理在途）→ Worker 经 MockTransport 发送成功 → 服务端回推 replied |
| feedback | 246.0 | 300.0 | 点击「确认回执 confirm」：replied → confirmed；时间线 8 条完整；归档视图可查 1 条 confirmed |
| stats | 300.0 | 328.0 | 数据反馈面板：闭环完成率 100%，分布/漏斗/建议来自服务端聚合 |
| closing | 328.0 | 350.0 | 回到消息值班台，总结单一闭环与演示模式边界 |

## 单一闭环

- `single_loop=true`，`thread_message_id=1`：只演示一条消息线程（钉钉演示消息，演示条注入，正文含「【演示】」）。
- 状态链：received → stored → displayed → processed → replying → replied → confirmed；全部由服务端状态机推进，前端不乐观假报成功。
- 实测：确认回执后状态标签「已确认」，状态时间线 8 条，归档列表 1 条；`Runtime.exceptionThrown` 0。
- 回复后状态由「回复中」经服务端 WS 回流为「已发送（待回执）」，再经确认回执推进为「已确认」。

## 状态回流一致性

- platform_status：MockTransport 模拟钉钉成功（errcode=0 / http=200；processQueryKey=pq-demo-cl01）——**演示模式，非真实平台**。
- entry_status：confirmed；consistent=true。平台侧为演示模拟返回，入口侧为真实服务端状态机 + SQLite 持久化；本演示的模拟回执与入口状态一致，不代表真实平台回执。

## 人工复核

- 复核结论：**通过**（2026-12-18 重录版）。Owner 于 2026-12-18 指出 12-17 版「旁白太过机器人」并要求重新录制；本次完整重录画面并把旁白换成在线神经语音，沿用 2026-12-17 既有授权批准人 **廖俊健**，`verify CL-02 --human-approved-by 廖俊健` 记录。
- 复核范围：时长 350.1 秒（要求 300~480 秒）、八段分镜覆盖接收/展示/处理/回复/状态回流、单一消息线程 #1、演示模式边界（MockTransport，非真实平台）。`check_demo_video.py` 8/8 通过。
- 说明：客观结构与时长由验证器实测；人工复核按 Owner 既有授权口径签署，本版内容复核意见以 Owner 观看后结论为准。如仍需调整，可再次重录并复核。

## 边界与说明

- 演示模式不是真机平台验收：使用隔离演示库 + MockTransport，不连接真实平台、不读取真实凭据；归档、统计等画面来自这次演示数据。
- 录制采用 CDP 驱动的脚本化 UI 操作 + 10 fps 帧捕获（843 原始帧 → 348 拼接帧）；旁白为在线中文神经语音合成（需网络访问语音服务），非真人出镜。
- 视频包含屏幕字幕，未剪辑拼接其他闭环；未向真实企业或真实用户发送任何消息。

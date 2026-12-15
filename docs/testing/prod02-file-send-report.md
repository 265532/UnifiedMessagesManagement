# PROD-02 文件发送双 Adapter 实测报告

命令：python .harness/scripts/check_prod_file_send.py；python -m unittest discover -s tests -p "test_*.py"；python scripts/live_file_probe.py --approved-by "廖俊健"
退出码：check_prod_file_send=0（8/8）；产品单测=0（248/248，含新增 13）；探针首跑=2（飞书图片腿瞬时 SSL 超时），--only feishu:image 重跑=0（4/4 腿成功）
用例数：离线单测 13（载荷 8 + 上传 4 + outbox 失败/retry 1）；真机 4 腿（钉钉 file/image、飞书 file/image）
环境：JJBOOK Windows / Python 3.12 / 本仓库 Adapter + 本地 .env 凭据；服务进程无关（探针直装 Adapter）
证据路径：.harness/evidence/PROD-02/file-send.json（绑定 live-file-probe.json 同目录）
阈值：check_prod_file_send 8 项（交付物/双Adapter载荷/上传通道/失败语义/真机/绑定/红线/Mock分离）

实测与批准：Owner 廖俊健 于 2026-12-15 批准真实发送 4 条测试消息（interaction_ask 留痕「批准发送」）。
钉钉单聊：sampleFile errcode=0、sampleImageMsg errcode=0；飞书群 reply：msg_type=file code=0、msg_type=image code=0（重跑腿）。
失败语义：outbox 媒体回复一次失败落 send_failed、mark_retrying 后重试 replied（Mock 单测断言）。
边界声明：单测绿与本报告实测仅覆盖上述 4 腿与离线语义；webhook 发文件失败关闭为设计行为未真机触发。

证据 JSON SHA-256：823216a4964e07375736f8f63ba5dd19a0ba32aa4844a4472e7d3ff0c20f9066

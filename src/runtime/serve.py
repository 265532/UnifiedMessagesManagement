"""实时运行入口：一个进程同时提供统一入口 API/页面与两条平台长连接。

启动示例（本机）：
    python -m src.runtime.serve --port 8000

凭据只从 ``docs/多平台连接器-信息.txt``（已 gitignore）或环境变量读取；
未配置某平台凭证时该平台入口明确跳过并打印原因，不伪造连接。
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.core.db import resolve_database_url  # noqa: E402
from src.runtime.credentials import DEFAULT_CREDENTIALS_FILE, load_credentials, presence  # noqa: E402
from src.runtime.evidence import EvidenceRecorder  # noqa: E402
from src.runtime.hub import EventHub  # noqa: E402
from src.runtime.ingress import Ingress  # noqa: E402
from src.runtime.outbox import OutboxSender  # noqa: E402
from src.runtime.repo import RuntimeRepo  # noqa: E402
from src.runtime.transports import (  # noqa: E402
    make_dingtalk_transport,
    make_feishu_transport,
)


def build_adapters(creds: dict) -> dict:
    """装配 connectors/ 下的 Adapter；缺凭证的平台直接缺席（失败关闭）。"""
    from connectors.dingtalk_adapter import DingTalkAdapter, TokenCache as DingTalkTokenCache
    from connectors.feishu_adapter import FeishuAdapter, TokenCache as FeishuTokenCache

    from src.runtime.transports import DingTalkToken, FeishuToken

    adapters: dict = {}
    if creds.get("dingtalk_app_key") and creds.get("dingtalk_app_secret"):
        # Adapter 与 transport 共用同一 Token 缓存：平台判定失效后 Adapter 作废缓存，
        # transport 的下一次调用即携带新 Token（NFR-02 的重发路径）。
        tokens = DingTalkTokenCache(DingTalkToken(creds["dingtalk_app_key"], creds["dingtalk_app_secret"]))
        adapters["dingtalk"] = DingTalkAdapter(
            credentials={
                "client_id": creds["dingtalk_app_key"],
                # 长连接入站与 sessionWebhook 出站都不需要加签密钥；留空避免误用。
                "signing_key": "",
            },
            transport=make_dingtalk_transport(
                creds["dingtalk_app_key"], creds["dingtalk_app_secret"], token_cache=tokens
            ),
            # NFR-01 / NFR-02：仅对平台明确拒绝的 429 限流与 401/403 鉴权失败自动重试
            # （退避 / 换 Token，最多 5 次）；其余失败一次即转 send_failed，由页面 retry 处理，
            # 避免结果未知的请求被自动重发造成重复消息。
            max_attempts=5,
            retry_rejected_only=True,
            token_cache=tokens,
        )
    if creds.get("feishu_app_id") and creds.get("feishu_app_secret"):
        tokens = FeishuTokenCache(FeishuToken(creds["feishu_app_id"], creds["feishu_app_secret"]))
        adapters["feishu"] = FeishuAdapter(
            credentials={"app_id": creds["feishu_app_id"], "webhook_sign_key": ""},
            transport=make_feishu_transport(
                creds["feishu_app_id"], creds["feishu_app_secret"], token_cache=tokens
            ),
            max_attempts=5,
            retry_rejected_only=True,
            token_cache=tokens,
        )
    return adapters


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="统一消息管理 · 实时运行入口")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default=str(ROOT / ".runtime" / "unified.sqlite3"),
                        help="未配置 MySQL 时使用的 SQLite 文件")
    parser.add_argument("--database-url", default=None,
                        help="MySQL 连接地址；缺省读 UM_DATABASE_URL / UM_DB_BACKEND=mysql + MYSQL_*")
    parser.add_argument("--evidence-dir", default=str(ROOT / ".runtime" / "evidence"))
    parser.add_argument("--static", default=str(ROOT / "web" / "dist"))
    parser.add_argument("--credentials-file", default=str(DEFAULT_CREDENTIALS_FILE))
    parser.add_argument("--platforms", default="dingtalk,feishu")
    parser.add_argument("--no-ingress", action="store_true", help="只启动 API，不连平台长连接")
    parser.add_argument("--check", action="store_true", help="只检查凭证与依赖，不启动服务")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logger = logging.getLogger("runtime.serve")

    creds = load_credentials(args.credentials_file)
    info = presence(creds)
    logger.info("凭证检查: %s", info)

    if args.check:
        adapters = build_adapters(creds)
        logger.info("已装配 Adapter: %s", sorted(adapters))
        print(f"ADAPTERS={','.join(sorted(adapters)) or 'none'}")
        return 0

    database_url = resolve_database_url(args.database_url)
    if database_url:
        repo = RuntimeRepo(database_url=database_url)
        logger.info("数据库后端: mysql")
    else:
        Path(args.db).parent.mkdir(parents=True, exist_ok=True)
        repo = RuntimeRepo(args.db)
        logger.info("数据库后端: sqlite (%s)", args.db)
    recovered = repo.recover_interrupted()
    if recovered:
        logger.warning("启动恢复：%s 条 replying 消息因上次进程中断转为 send_failed", recovered)
    hub = EventHub()
    evidence = EvidenceRecorder(args.evidence_dir)
    adapters = build_adapters(creds)
    ingress = Ingress(repo, hub, adapters, evidence)
    outbox = OutboxSender(repo, adapters, hub, evidence)

    wanted = {item.strip() for item in args.platforms.split(",") if item.strip()}
    if not args.no_ingress:
        from src.runtime.clients import start_dingtalk_stream, start_feishu_ws

        if "dingtalk" in wanted:
            if "dingtalk" in adapters:
                start_dingtalk_stream(
                    creds["dingtalk_app_key"], creds["dingtalk_app_secret"], ingress
                )
            else:
                logger.warning("钉钉凭证缺失，跳过钉钉长连接")
        if "feishu" in wanted:
            if "feishu" in adapters:
                start_feishu_ws(creds["feishu_app_id"], creds["feishu_app_secret"], ingress)
            else:
                logger.warning("飞书凭证缺失，跳过飞书长连接")

    from src.runtime.app import create_app

    app = create_app(repo, hub, outbox, adapters, static_dir=args.static, ingress=ingress)

    import uvicorn

    print(f"RUNTIME_READY url=http://{args.host}:{args.port}/ adapters={','.join(sorted(adapters))}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info", access_log=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

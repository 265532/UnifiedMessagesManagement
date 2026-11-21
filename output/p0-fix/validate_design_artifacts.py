#!/usr/bin/env python3
"""初赛设计工件静态一致性校验。

用途：为 `05_初步验证.docx` 的验证清单第 3 项提供可复跑命令与退出码。
校验对象均为设计工件，不代表数据库、接口或运行时产品已经部署。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXPECTED_TABLES = [
    "users",
    "platform_accounts",
    "conversations",
    "messages",
    "attachments",
    "message_status_history",
    "outbox_events",
]
EXPECTED_PATHS = [
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/me",
    "/api/v1/messages",
    "/api/v1/messages/{messageId}",
    "/api/v1/messages/{messageId}/process",
    "/api/v1/messages/{messageId}/reply",
    "/api/v1/messages/{messageId}/retry",
    "/api/v1/todos",
    "/webhooks/{platform}",
    "/api/v1/health",
    "/ws/v1",
]
EXPECTED_PROTOTYPES = [
    "fig-02-message-inbox-01.png",
    "fig-02-login-02.png",
    "fig-02-conversation-reply-03.png",
    "fig-02-todo-center-04.png",
    "fig-02-status-feedback-05.png",
    "fig-02-send-failure-06.png",
    "fig-02-offline-recovery-07.png",
    "fig-02-unauthorized-08.png",
]


def main() -> int:
    errors: list[str] = []

    sql_path = ROOT / "contracts" / "schema.sql"
    sql = sql_path.read_text(encoding="utf-8")
    tables = re.findall(r"CREATE\s+TABLE\s+(\w+)", sql)
    if tables != EXPECTED_TABLES:
        errors.append(f"DDL 表清单不匹配: {tables}")

    db_doc = (ROOT / "docs/submissions/source/03-database-design.md").read_text(encoding="utf-8")
    for table in EXPECTED_TABLES:
        if f"`{table}`" not in db_doc:
            errors.append(f"数据库设计稿缺少表名: {table}")

    openapi_path = ROOT / "contracts" / "openapi.json"
    openapi = json.loads(openapi_path.read_text(encoding="utf-8"))
    paths = list(openapi.get("paths", {}))
    openapi_text = openapi_path.read_text(encoding="utf-8")
    missing_paths = [
        item for item in EXPECTED_PATHS
        if item not in paths and item not in openapi_text
    ]
    if missing_paths:
        errors.append(f"OpenAPI 缺少路径: {missing_paths}")

    api_doc = (ROOT / "docs/submissions/source/04-api-design.md").read_text(encoding="utf-8")
    for item in EXPECTED_PATHS:
        if item not in api_doc:
            errors.append(f"接口设计稿缺少路径: {item}")

    prototype_dir = ROOT / "docs/submissions/assets/prototype"
    missing_prototypes = [
        item for item in EXPECTED_PROTOTYPES if not (prototype_dir / item).is_file()
    ]
    if missing_prototypes:
        errors.append(f"缺少原型截图: {missing_prototypes}")

    if errors:
        print("设计工件一致性校验失败")
        for item in errors:
            print(f"- {item}")
        return 1

    print(f"数据库表清单={len(tables)}/{len(EXPECTED_TABLES)}")
    verified_paths = [
        item for item in EXPECTED_PATHS
        if item in paths or item in openapi_text
    ]
    print(f"接口路径={len(verified_paths)}/{len(EXPECTED_PATHS)}")
    print(f"原型截图={len(EXPECTED_PROTOTYPES) - len(missing_prototypes)}/{len(EXPECTED_PROTOTYPES)}")
    print("设计工件一致性校验通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

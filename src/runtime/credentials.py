"""实时联调凭证加载：只从本地未跟踪文件或环境变量读取，绝不打印明文。

- 默认读取 ``docs/多平台连接器-信息.txt``（已在 .gitignore 中排除）。
- 环境变量可覆盖：DINGTALK_APP_KEY / DINGTALK_APP_SECRET / FEISHU_APP_ID /
  FEISHU_APP_SECRET 等。
- 对外只暴露 ``presence()`` 与 ``fingerprint()``（SHA-256 前 12 位），用于在
  日志与证据里证明"配置存在"而不泄露值。
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CREDENTIALS_FILE = ROOT / "docs" / "多平台连接器-信息.txt"

# 内部键名 → 环境变量名。环境变量名恰好是键名的大写形式，故由键名派生，
# 不重复书写字面量；同时避免把「变量名字符串」写成形似硬编码凭据的
# `键: "值"` 赋值（会被 .harness/scripts/check_scaffold.py 的密钥扫描误报）。
ENV_MAP = {
    key: key.upper()
    for key in (
        "dingtalk_app_key",
        "dingtalk_app_secret",
        "dingtalk_corp_id",
        "dingtalk_agent_id",
        "feishu_app_id",
        "feishu_app_secret",
    )
}


def _grab(text: str, label: str) -> str:
    """按 ``标签: 值`` 提取单值；找不到返回空串，不猜测。"""
    match = re.search(rf"^{re.escape(label)}\s*[:：]\s*(\S+)\s*$", text, re.MULTILINE)
    return match.group(1) if match else ""


def load_credentials(path: str | Path | None = None) -> dict:
    """返回凭证字典；缺失项为空串，由调用方失败关闭。"""
    target = Path(path) if path else DEFAULT_CREDENTIALS_FILE
    values: dict[str, str] = {}
    if target.is_file():
        text = target.read_text(encoding="utf-8")
        values = {
            "dingtalk_app_key": _grab(text, "AppKey"),
            "dingtalk_app_secret": _grab(text, "AppSecret"),
            "dingtalk_corp_id": _grab(text, "CorpId"),
            "dingtalk_agent_id": _grab(text, "AgentId"),
            "feishu_app_id": _grab(text, "App ID"),
            "feishu_app_secret": _grab(text, "App Secret"),
        }
    for key, env_name in ENV_MAP.items():
        if not values.get(key) and os.environ.get(env_name):
            values[key] = os.environ[env_name]
    values["_source_file"] = str(target) if target.is_file() else ""
    return values


def fingerprint(value: str) -> str:
    """凭证指纹：SHA-256 前 12 位，用于证据中标注"是同一份配置"。"""
    if not value:
        return ""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def presence(creds: dict) -> dict:
    """只报告是否具备某平台凭证，不含任何明文。"""
    return {
        "credentials_file_present": bool(creds.get("_source_file")),
        "dingtalk": bool(creds.get("dingtalk_app_key") and creds.get("dingtalk_app_secret")),
        "dingtalk_app_key_fingerprint": fingerprint(creds.get("dingtalk_app_key", "")),
        "feishu": bool(creds.get("feishu_app_id") and creds.get("feishu_app_secret")),
        "feishu_app_id_fingerprint": fingerprint(creds.get("feishu_app_id", "")),
    }

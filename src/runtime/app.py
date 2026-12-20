"""统一入口 API：对齐 ``contracts/openapi.json`` 的路由集合。

与契约示例的呈现差异（为了本页面可用，已在交接文档说明）：
1. 列表/详情按 openapi 示例的扁平字段返回（``sender_name`` / ``content_text``），
   而不是 ``UnifiedMessageBase`` 的嵌套投影；契约示例本身即此形态。
2. 列表项附带 ``cursor``（该消息最大状态历史 id），供前端断线轮询补拉去重。

CL-01（ADR-0003，Owner 2026-12-14 批准）新增两条契约内路由：
``POST /api/v1/messages/{messageId}/confirm``（回执确认，闭合 QA-03 缺口①）与
``GET /api/v1/stats``（处理统计与分类建议）。demo 系列端点不进契约，仅当
``create_app`` 传入 ``demo`` 时由独立演示入口挂载；真实入口 serve.py 不挂载。

PROD-06（ADR-0004，Owner 2026-12-16 批准）新增四条契约内 AI 路由：供应商/模型注册表、
运行时切换激活模型、按 message_id 生成摘要（异常降级为规则式）、AI 指标。摘要只读消息，
不改状态与版本、不向平台发送，主闭环不阻断。

DEF-01（2026-12-18 登记并修复，见 docs/testing/defect-register.md）：login / process /
reply / confirm / ai-active 五个写端点对合法 JSON 但非对象的请求体统一返回 422；
retry 设计上容忍非对象体，不受影响。

认证判定（会话时效、受保护范围、验签、口令校验）在纯 ASGI 的 ``auth.py`` 中实现并在
这里装配：``create_app`` 返回被 ``SessionAuthMiddleware`` 包裹的 ASGI 应用。

PROD-09（ADR-0007）新增用户管理路由（``GET/POST /api/v1/users``、``PATCH /api/v1/users/{user_id}``）
与 admin / agent 两角色：``require_admin`` 对用户管理与系统配置写操作（AI 激活模型切换）
做 403 越权拦截；登录兼容既有 ``UM_ADMIN_*`` 引导账号（users 表无同名行时首次登录落库）。

PROD-10（ADR-0007）接入追加式 ``audit_log``：登录/登出、消息处理/回复/重试/确认、模型切换、
用户变更各写一条审计（时间/操作者/动作/对象 id/结果，不含消息正文与口令）；审计查询
``GET /api/v1/audit`` 仅 admin 可读，支持按动作与日期过滤。

PROD-12（ADR-0007）新增回复模板库路由 ``GET/POST /api/v1/reply-templates``、
``PUT /api/v1/reply-templates/order``、``PATCH /api/v1/reply-templates/{templateId}``：
读取任意已登录用户可读，写操作仅 admin；回复框下拉改用服务端模板（含 ``{sender}`` /
``{message_id}`` 占位符渲染，前端纯逻辑在 ``web/src/reply/templates.js``）。

PROD-13（ADR-0007）待办字段增量：``GET /api/v1/todos`` 新增 ``overdue`` 筛选、items 附带
``due_at`` / ``assignee`` / ``note`` / ``overdue``；新增 ``PATCH /api/v1/todos/{messageId}``
设置这三个字段（任意已登录用户可写，负责人须为已启用账号）。字段只存 ``todo_extensions``
侧表，消息 status / version 不变，内部备注不进 outbox、不发往平台；到期待办由
``stats.suggestions`` 的 ``todo_due`` 进入站内与桌面提醒共用的事件源。

PROD-15（ADR-0007）入站附件：附件清单与下载路由，平台 file_key / downloadCode 经
``download_media`` 下载，白名单 / 8 MiB 上限 / SHA-256 内容寻址复核后落盘；GET 下载地址
在未落地时自动下载校验，成功写 ``attachment.download`` 审计。

PROD-16（ADR-0007 导出路由与留存配置）新增 ``GET /api/v1/export``（导出清单）、
``GET /api/v1/export/{kind}``（messages / todos / stats 三类 CSV）、
``GET/PUT /api/v1/retention``（保留天数配置）与 ``POST /api/v1/retention/cleanup``
（只删超期归档消息）。导出只读且中和 CSV 公式注入；配置变更与清理仅 admin，
并分别写 ``retention.update`` / ``retention.cleanup`` 审计；导出写 ``export.csv`` 审计。
"""

from __future__ import annotations

import json
import re
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from urllib.parse import quote

from ..core.feedback import ReceiptError, todo_status
from ..core.state_machine import TransitionError
from ..core.store import DuplicateReply, VersionConflict
from .audit import (
    ACTION_AI_ACTIVE,
    ACTION_ATTACHMENT_DOWNLOAD,
    ACTION_EXPORT_CSV,
    ACTION_RETENTION_CLEANUP,
    ACTION_RETENTION_UPDATE,
    ACTION_LOGIN,
    ACTION_LOGOUT,
    ACTION_MESSAGE_BATCH,
    ACTION_MESSAGE_CONFIRM,
    ACTION_MESSAGE_PROCESS,
    ACTION_MESSAGE_REPLY,
    ACTION_MESSAGE_RETRY,
    ACTION_RULE_CREATE,
    ACTION_RULE_RUN,
    ACTION_RULE_UPDATE,
    ACTION_TEMPLATE_CREATE,
    ACTION_TEMPLATE_REORDER,
    ACTION_TEMPLATE_UPDATE,
    ACTION_TODO_UPDATE,
    ACTION_USER_CREATE,
    ACTION_USER_UPDATE,
    ACTIONS,
    AuditLog,
)
from .ai import MODELS, AiService
from .advisor import AdviceError, AdviceNotFound, AdvisorService
from .ask import AskError, AskService
from .attachments import (
    AttachmentError,
    AttachmentStore,
    default_blob_dir,
    download_attachment,
    list_message_attachments,
)
from .auth import (
    FORBIDDEN_MESSAGE,
    ForbiddenError,
    SESSION_COOKIE,
    SESSION_TTL,
    SessionAuthMiddleware,
    SessionStore,
    verify_admin_password,
    verify_webhook,
)
from .batch import WRITE_ACTIONS, BatchError, IgnoreStore, clean_request, run_batch
from .briefing import BriefingError, BriefingNotFound, BriefingService, export_briefing_file
from .demo import register_demo_routes
from .events import DEFAULT_WINDOW_HOURS, EventError, EventNotFound, EventStore
from .export import EXPORT_KINDS, ExportError, export_catalog, export_csv, export_file_name
from .heartbeat import heartbeat_path, read_worker_heartbeat
from .repo import RuntimeRepo, flatten
from .retention import RetentionError, RetentionStore, cutoff_date
from .rules import RuleError, RuleNotFound, RuleStore
from .stats import build_stats
from .templates import TemplateError, TemplateNotFound, TemplateStore
from .todo_ext import TodoExtError, clean_patch
from .users import UserConflict, UserError, UserNotFound, UserStore, hash_password

__all__ = ["SESSION_COOKIE", "SessionStore", "create_app"]


def _error(status: int, code: str, message: str, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "retryable": retryable},
    )


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


def _is_date(value: str) -> bool:
    if not _DATE_PATTERN.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def create_app(
    repo: RuntimeRepo,
    hub,
    outbox,
    adapters: dict,
    static_dir: str | Path | None = None,
    ingress=None,
    clock=None,
    demo=None,
    ai=None,
    attachment_dir=None,
    attachment_downloader=None,
):
    sessions = SessionStore(clock=clock)
    ai = ai if ai is not None else AiService(repo)
    # PROD-20 AI 值班参谋（ADR-0008）：只读建议 + 采纳记录，不触碰消息状态机。
    advisor = AdvisorService(repo, ai)
    # PROD-21 交班简报（ADR-0009）：按时间窗实算 + 快照落库 + 人工交班确认；只统计。
    briefings = BriefingService(repo, ai)
    # PROD-23 规则自动化中心（ADR-0011）：无代码规则只在内部标记/待办条目/通知条目；不改消息状态。
    rules = RuleStore(repo)
    # PROD-24 问消息（ADR-0012）：自然语言→结构化筛选→只读摘要；无新表、不写数据。
    ask = AskService(repo, ai)
    # PROD-25 跨平台同事件合并（ADR-0013）：统一事件分组、联动处理、拆分与撤销（event 三侧表）。
    events = EventStore(repo)
    users = UserStore(repo.store.conn, lock=getattr(repo, "lock", None))
    audit = AuditLog(repo.store.conn, lock=getattr(repo, "lock", None))
    templates = TemplateStore(repo.store.conn, lock=getattr(repo, "lock", None))
    ignores = IgnoreStore(repo.store.conn, lock=getattr(repo, "lock", None))
    attachments = AttachmentStore(
        repo.store.conn, blob_dir=attachment_dir or default_blob_dir(),
        lock=getattr(repo, "lock", None),
    )
    retention = RetentionStore(repo.store.conn, lock=getattr(repo, "lock", None))

    def _platform_downloader(platform, file_id, message):
        """默认下载通道：Adapters[platform].download_media(file_id, platform_message_id)。"""
        adapter = adapters.get(platform)
        if adapter is None:
            raise AttachmentError(502, "platform_unavailable", f"平台未装配: {platform}")
        method = getattr(adapter, "download_media", None)
        if method is None:
            raise AttachmentError(502, "download_unavailable", "该平台未提供附件下载能力")
        try:
            return method(file_id, message.get("platform_message_id"))
        except AttachmentError:
            raise
        except Exception as exc:  # noqa: BLE001 - 平台下载异常统一 502 失败关闭
            raise AttachmentError(502, "download_failed", f"平台附件下载失败: {exc}") from exc

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        import asyncio

        hub.bind_loop(asyncio.get_running_loop())
        yield

    app = FastAPI(title="Unified Messages Management", version="0.2.0", lifespan=lifespan)

    def current_user(request: Request) -> dict | None:
        return sessions.get(request.cookies.get(SESSION_COOKIE))

    def require(request: Request) -> dict:
        user = current_user(request)
        if user is None:
            raise PermissionError("unauthorized")
        return user

    def require_admin(request: Request) -> dict:
        """用户管理与系统配置写操作：仅 admin 角色；agent 越权由异常处理器返回 403。"""
        user = require(request)
        if user.get("role") != "admin":
            raise ForbiddenError(FORBIDDEN_MESSAGE)
        return user

    async def _json_object(request: Request):
        """解析写端点 JSON 对象请求体；非法 JSON / 非对象统一 422（沿用 DEF-01 口径）。"""
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return None, _error(422, "validation_error", "请求体不是合法 JSON")
        if not isinstance(body, dict):
            return None, _error(422, "validation_error", "请求体必须是 JSON 对象")
        return body, None

    @app.exception_handler(PermissionError)
    async def _unauthorized(_request: Request, _exc: PermissionError):
        return _error(401, "unauthorized", "未认证或会话失效")

    @app.exception_handler(ForbiddenError)
    async def _forbidden(_request: Request, _exc: ForbiddenError):
        return _error(403, "forbidden", FORBIDDEN_MESSAGE)

    # --- Auth ---------------------------------------------------------
    @app.post("/api/v1/auth/login")
    async def login(request: Request):
        body, error = await _json_object(request)
        if error is not None:
            return error
        username = str(body.get("username") or "").strip()
        password = str(body.get("password") or "")
        if not (username and password):
            return _error(422, "validation_error", "用户名与密码必填")
        user = users.authenticate(username, password)
        if (
            user is None
            and users.get_by_username(username) is None
            and verify_admin_password(username, password)
        ):
            # 引导账号兼容：users 表尚无同名用户时，沿用既有 UM_ADMIN_* 环境变量口令并落库。
            user = users.provision_bootstrap_admin(username, hash_password(password))
        if user is None:
            audit.record(actor=username, action=ACTION_LOGIN, result="failed")
            return _error(401, "unauthorized", "用户名或密码错误")
        audit.record(actor=user["username"], action=ACTION_LOGIN,
                     object_id=user["user_id"], result="ok")
        token, expires = sessions.create(
            user["username"], user["display_name"], role=user["role"], user_id=user["user_id"]
        )
        response = JSONResponse({
            "user_id": user["user_id"],
            "username": user["username"],
            "display_name": user["display_name"],
            "role": user["role"],
            "session_expires_at": expires,
        })
        response.set_cookie(
            SESSION_COOKIE, token, httponly=True, samesite="lax", max_age=int(SESSION_TTL.total_seconds())
        )
        return response

    @app.post("/api/v1/auth/logout")
    async def logout(request: Request):
        user = require(request)
        audit.record(actor=user["username"], action=ACTION_LOGOUT,
                     object_id=user["user_id"], result="ok")
        sessions.drop(request.cookies.get(SESSION_COOKIE))
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE)
        return response

    @app.get("/api/v1/auth/me")
    async def me(request: Request):
        return require(request)

    # --- Users（PROD-09 / ADR-0007 增量路由；仅 admin） --------------------
    @app.get("/api/v1/users")
    async def list_users(request: Request):
        require_admin(request)
        items = users.list_users()
        return {"items": items, "total": len(items)}

    @app.post("/api/v1/users")
    async def create_user(request: Request):
        actor = require_admin(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        try:
            created = users.create_user(
                username=body.get("username"),
                password=body.get("password"),
                role=body.get("role", "agent"),
                display_name=body.get("display_name"),
            )
        except UserConflict as exc:
            return _error(409, "conflict", str(exc))
        except UserError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_USER_CREATE,
                     object_id=created["user_id"], result="created")
        return JSONResponse(status_code=201, content=created)

    @app.patch("/api/v1/users/{user_id}")
    async def update_user(request: Request, user_id: int):
        actor = require_admin(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        allowed = {"display_name", "role", "active", "password"}
        unknown = sorted(set(body) - allowed)
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            updated = users.update_user(
                user_id,
                role=body.get("role"),
                active=body.get("active"),
                password=body.get("password"),
                display_name=body.get("display_name"),
            )
        except UserNotFound:
            return _error(404, "not_found", "用户不存在")
        except UserError as exc:
            return _error(422, "validation_error", str(exc))
        if any(key in body for key in ("role", "active", "password")):
            sessions.drop_user(user_id)
        audit.record(actor=actor["username"], action=ACTION_USER_UPDATE,
                     object_id=user_id, result="updated")
        return updated

    # --- Reply templates（PROD-12 / ADR-0007 增量路由：读=登录用户，写=admin） ---
    @app.get("/api/v1/reply-templates")
    async def list_reply_templates(request: Request):
        require(request)
        items = templates.list_templates()
        return {"items": items, "total": len(items)}

    @app.post("/api/v1/reply-templates")
    async def create_reply_template(request: Request):
        actor = require_admin(request)
        payload, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(payload) - {"title", "body", "position", "active"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            created = templates.create_template(
                title=payload.get("title"),
                body=payload.get("body"),
                position=payload.get("position"),
                active=payload.get("active", True),
            )
        except TemplateError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_TEMPLATE_CREATE,
                     object_id=created["id"], result="created")
        return JSONResponse(status_code=201, content=created)

    @app.put("/api/v1/reply-templates/order")
    async def reorder_reply_templates(request: Request):
        actor = require_admin(request)
        payload, error = await _json_object(request)
        if error is not None:
            return error
        if set(payload) - {"ids"}:
            return _error(422, "validation_error", "只接受 ids 字段")
        try:
            items = templates.reorder(payload.get("ids"))
        except TemplateError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_TEMPLATE_REORDER,
                     object_id=None, result="ok")
        return {"items": items, "total": len(items)}

    @app.patch("/api/v1/reply-templates/{template_id}")
    async def update_reply_template(request: Request, template_id: int):
        actor = require_admin(request)
        payload, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(payload) - {"title", "body", "position", "active"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            updated = templates.update_template(
                template_id,
                title=payload.get("title"),
                body=payload.get("body"),
                position=payload.get("position"),
                active=payload.get("active"),
            )
        except TemplateNotFound:
            return _error(404, "not_found", "模板不存在")
        except TemplateError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_TEMPLATE_UPDATE,
                     object_id=template_id, result="updated")
        return updated

    # --- Audit（PROD-10 / ADR-0007 增量路由；仅 admin 可读） ----------------
    @app.get("/api/v1/audit")
    async def list_audit(request: Request, action: str | None = None,
                         date_from: str | None = None, date_to: str | None = None,
                         limit: int = 50, offset: int = 0):
        require_admin(request)
        if action and action not in ACTIONS:
            return _error(422, "validation_error", "未登记的审计动作")
        for name, value in (("date_from", date_from), ("date_to", date_to)):
            if value and not _is_date(value):
                return _error(422, "validation_error", f"{name} 必须是 YYYY-MM-DD 格式的合法日期")
        if date_from and date_to and date_from > date_to:
            return _error(422, "validation_error", "date_from 不能晚于 date_to")
        return audit.list_entries(
            action=action, date_from=date_from, date_to=date_to, limit=limit, offset=offset
        )

    # --- Messages -----------------------------------------------------
    @app.get("/api/v1/messages")
    async def list_messages(request: Request, limit: int = 50, platform: str | None = None,
                            status: str | None = None, cursor: int | None = None,
                            q: str | None = None, date_from: str | None = None,
                            date_to: str | None = None, offset: int = 0):
        require(request)
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        if cursor is not None and cursor < 0:
            return _error(422, "validation_error", "cursor 必须是非负整数")
        for name, value in (("date_from", date_from), ("date_to", date_to)):
            if value and not _is_date(value):
                return _error(422, "validation_error", f"{name} 必须是 YYYY-MM-DD 格式的合法日期")
        if date_from and date_to and date_from > date_to:
            return _error(422, "validation_error", "date_from 不能晚于 date_to")
        return repo.list_messages(
            limit=limit, platform=platform, status=status, cursor=cursor,
            q=q, date_from=date_from, date_to=date_to, offset=offset,
        )

    @app.get("/api/v1/messages/{message_id}")
    async def get_message(request: Request, message_id: int):
        require(request)
        try:
            return repo.detail(message_id)
        except KeyError:
            return _error(404, "not_found", "消息不存在")

    @app.post("/api/v1/messages/{message_id}/process")
    async def process_message(request: Request, message_id: int):
        user = require(request)
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return _error(422, "validation_error", "请求体不是合法 JSON")
        if not isinstance(body, dict):
            return _error(422, "validation_error", "请求体必须是 JSON 对象")
        version = body.get("version")
        if not isinstance(version, int) or version < 0:
            return _error(422, "validation_error", "version 必须是非负整数")
        try:
            message = repo.process(message_id, version, body.get("note"))
        except KeyError:
            return _error(404, "not_found", "消息不存在")
        except VersionConflict as exc:
            audit.record(actor=user["username"], action=ACTION_MESSAGE_PROCESS,
                         object_id=message_id, result="conflict")
            return _error(409, "conflict", str(exc))
        audit.record(actor=user["username"], action=ACTION_MESSAGE_PROCESS,
                     object_id=message_id, result="ok")
        hub.broadcast({
            "type": "message.status_changed",
            "cursor": repo.cursor(),
            "data": {"message": message},
        })
        return message

    @app.post("/api/v1/messages/{message_id}/reply")
    async def reply_message(request: Request, message_id: int):
        user = require(request)
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return _error(422, "validation_error", "请求体不是合法 JSON")
        if not isinstance(body, dict):
            return _error(422, "validation_error", "请求体必须是 JSON 对象")
        text = body.get("text")
        request_id = str(body.get("client_request_id") or "")
        if not isinstance(text, str) or not text.strip():
            return _error(400, "bad_request", "回复内容不能为空")
        if len(request_id) < 8:
            return _error(422, "validation_error", "client_request_id 长度至少 8")
        # PROD-07 乐观锁：可选 version；提供时必须是非负整数，过期版本 409，省略保持旧行为。
        version = body.get("version")
        if version is not None and (not isinstance(version, int) or version < 0):
            return _error(422, "validation_error", "version 必须是非负整数")
        try:
            accepted = repo.accept_reply(message_id, text, request_id, media=body.get("media"),
                                         version=version)
        except KeyError:
            return _error(404, "not_found", "消息不存在")
        except VersionConflict as exc:
            audit.record(actor=user["username"], action=ACTION_MESSAGE_REPLY,
                         object_id=message_id, result="conflict")
            return _error(409, "conflict", str(exc))
        except DuplicateReply as exc:
            audit.record(actor=user["username"], action=ACTION_MESSAGE_REPLY,
                         object_id=message_id, result="duplicate")
            return _error(409, "duplicate_reply", str(exc))
        audit.record(actor=user["username"], action=ACTION_MESSAGE_REPLY,
                     object_id=message_id, result="accepted")
        hub.broadcast({
            "type": "message.reply_accepted",
            "cursor": repo.cursor(),
            "data": {"message": flatten(repo.get_message(message_id))},
        })
        threading.Thread(target=outbox.send, args=(message_id,), daemon=True).start()
        return JSONResponse(
            status_code=202,
            content={
                "message_id": message_id,
                "status": "replying",
                "accepted_at": accepted["accepted_at"],
            },
        )

    @app.post("/api/v1/messages/{message_id}/retry")
    async def retry_message(request: Request, message_id: int):
        user = require(request)
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001 - retry 允许空体
            body = {}
        try:
            message = repo.mark_retrying(message_id)
        except KeyError:
            return _error(404, "not_found", "消息不存在")
        except VersionConflict as exc:
            audit.record(actor=user["username"], action=ACTION_MESSAGE_RETRY,
                         object_id=message_id, result="conflict")
            return _error(409, "conflict", str(exc))
        audit.record(actor=user["username"], action=ACTION_MESSAGE_RETRY,
                     object_id=message_id, result="accepted")
        hub.broadcast({
            "type": "message.reply_accepted",
            "cursor": repo.cursor(),
            "data": {"message": message},
        })
        threading.Thread(target=outbox.send, args=(message_id,), daemon=True).start()
        return JSONResponse(
            status_code=202,
            content={"message_id": message_id, "status": "replying", "accepted_at": _iso_now()},
        )

    # --- 批量操作（PROD-14 / ADR-0007 契约增量） -------------------------
    @app.post("/api/v1/messages/batch")
    async def batch_messages(request: Request):
        """按条幂等的批量已处理 / 重试 / 忽略；``status`` 动作是只读批量查询。

        忽略只写 message_ignores 视图标记，不改 status / version（冻结状态机里的 ignored
        是入站去重结果，不承载用户动作）。单条不存在或非法态只让该条失败，其余照常执行。
        """
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        try:
            action, ids, note = clean_request(
                body.get("action"), body.get("message_ids"), body.get("note")
            )
        except BatchError as exc:
            return _error(422, "validation_error", str(exc))

        changes = []
        result = run_batch(
            repo, ignores, action, ids, user["username"], note=note,
            on_change=lambda kind, item, message: changes.append((kind, item, message)),
        )
        if action in WRITE_ACTIONS:
            for item in result["results"]:
                audit.record(actor=user["username"], action=ACTION_MESSAGE_BATCH,
                             object_id=item["message_id"], result=item["result"])
        retried = []
        for kind, item, message in changes:
            if kind == "process":
                hub.broadcast({
                    "type": "message.status_changed",
                    "cursor": repo.cursor(),
                    "data": {"message": message},
                })
            else:
                hub.broadcast({
                    "type": "message.reply_accepted",
                    "cursor": repo.cursor(),
                    "data": {"message": message},
                })
                retried.append(item["message_id"])
        if retried:
            def _send_retried(message_ids):
                for message_id in message_ids:
                    outbox.send(message_id)

            threading.Thread(target=_send_retried, args=(retried,), daemon=True).start()
        return result

    # --- 回执确认（CL-01 / ADR-0003 增量路由） ---------------------------
    @app.post("/api/v1/messages/{message_id}/confirm")
    async def confirm_message(request: Request, message_id: int):
        """平台回执确认：replied -> confirmed；重复回执返回 duplicate，非法态 409。

        人工确认路径：receipt.client_request_id 省略时取该消息最近一次 outbox 的
        client_request_id（即本次被确认的回复）；核心层仍校验回执与本次回复匹配。
        """
        user = require(request)
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return _error(422, "validation_error", "请求体不是合法 JSON")
        if not isinstance(body, dict):
            return _error(422, "validation_error", "请求体必须是 JSON 对象")
        receipt = body.get("receipt")
        if not isinstance(receipt, dict):
            return _error(422, "validation_error", "receipt 必须是对象")
        receipt = dict(receipt)
        if not receipt.get("client_request_id"):
            outbox_payload = repo.latest_outbox(message_id)
            if outbox_payload is None:
                audit.record(actor=user["username"], action=ACTION_MESSAGE_CONFIRM,
                             object_id=message_id, result="conflict")
                return _error(409, "conflict", "消息尚无受理的回复，无法确认回执")
            receipt["client_request_id"] = outbox_payload.get("client_request_id")
        try:
            result = repo.feedback.confirm_ack(message_id, receipt)
        except KeyError:
            return _error(404, "not_found", "消息不存在")
        except TransitionError as exc:
            audit.record(actor=user["username"], action=ACTION_MESSAGE_CONFIRM,
                         object_id=message_id, result="conflict")
            return _error(409, "conflict", str(exc))
        except ReceiptError as exc:
            audit.record(actor=user["username"], action=ACTION_MESSAGE_CONFIRM,
                         object_id=message_id, result="rejected")
            return _error(422, "validation_error", str(exc))
        audit.record(actor=user["username"], action=ACTION_MESSAGE_CONFIRM,
                     object_id=message_id, result=result["result"])
        if result["result"] == "confirmed":
            hub.broadcast({
                "type": "message.status_changed",
                "cursor": repo.cursor(),
                "data": {"message": flatten(repo.get_message(message_id))},
            })
        return {
            "result": result["result"],
            "status": result["status"],
            "message_id": message_id,
            "version": result.get("version"),
        }

    # --- 入站附件（PROD-15 / ADR-0007 增量路由） ---------------------------
    def _attachment_core(request: Request, message_id: int, attachment_index: int):
        """下载并落地一条入站附件；成功写 attachment.download 审计。"""
        user = require(request)
        try:
            message = repo.get_message(message_id)
        except KeyError:
            return None, None, _error(404, "not_found", "消息不存在")
        try:
            result = download_attachment(
                attachments, message, attachment_index,
                attachment_downloader or _platform_downloader,
            )
        except AttachmentError as exc:
            return None, None, _error(exc.status, exc.code, exc.message, exc.retryable)
        audit.record(actor=user["username"], action=ACTION_ATTACHMENT_DOWNLOAD,
                     object_id=f"{message_id}:{attachment_index}", result="ok")
        return user, result, None

    @app.get("/api/v1/messages/{message_id}/attachments")
    async def list_message_attachments_route(request: Request, message_id: int):
        require(request)
        try:
            message = repo.get_message(message_id)
        except KeyError:
            return _error(404, "not_found", "消息不存在")
        items = list_message_attachments(attachments, message)
        return {"items": items, "total": len(items)}

    @app.post("/api/v1/messages/{message_id}/attachments/{attachment_index}/download")
    async def download_message_attachment(request: Request, message_id: int, attachment_index: int):
        _user, result, error = _attachment_core(request, message_id, attachment_index)
        if error is not None:
            return error
        return result["item"]

    @app.get("/api/v1/messages/{message_id}/attachments/{attachment_index}/download")
    async def fetch_message_attachment(request: Request, message_id: int, attachment_index: int):
        _user, result, error = _attachment_core(request, message_id, attachment_index)
        if error is not None:
            return error
        item = result["item"]
        filename = item["file_name"]
        ascii_name = filename.encode("ascii", "ignore").decode("ascii").replace('"', "") or "attachment"
        headers = {
            "Content-Disposition": (
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
            ),
            "X-Content-SHA256": item["sha256"],
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        }
        return Response(content=result["content"], media_type=item["mime_type"], headers=headers)

    # --- Todos --------------------------------------------------------
    @app.get("/api/v1/todos")
    async def list_todos(request: Request, limit: int = 50, platform: str | None = None,
                         status: str | None = None, overdue: bool = False):
        require(request)
        if status not in (None, "pending", "processed"):
            return _error(422, "validation_error", "status 只能是 pending 或 processed")
        # 过滤条件交给聚合层，保证 items 与 summary 的统计口径一致
        return repo.todos(limit=max(1, min(int(limit), 100)), platform=platform, status=status,
                          overdue=overdue)

    @app.patch("/api/v1/todos/{message_id}")
    async def update_todo(message_id: int, request: Request):
        """PROD-13：设置待办截止时间 / 负责人 / 内部备注。

        只写 todo_extensions 侧表，消息 status / version 不变；内部备注不进 outbox、不发往平台。
        负责人必须是本系统已启用的账号（PROD-09），避免指派到不存在的人。
        """
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        try:
            patch = clean_patch(body)
        except TodoExtError as exc:
            return _error(422, "validation_error", str(exc))
        if patch.get("assignee"):
            assignee = users.get_by_username(patch["assignee"])
            if assignee is None or not assignee["active"]:
                return _error(422, "validation_error", "assignee 必须是已启用的账号用户名")
        try:
            message = repo.get_message(message_id)
        except KeyError:
            return _error(404, "not_found", "消息不存在")
        if todo_status(message["status"]) is None:
            return _error(422, "validation_error", "该消息不是待办，不能设置待办字段")
        fields = repo.todo_ext.apply(message_id, patch, user["username"])
        audit.record(actor=user["username"], action=ACTION_TODO_UPDATE,
                     object_id=message_id, result="ok")
        return {"message_id": message_id, **fields}

    # --- 导出与数据保留（PROD-16 / ADR-0007 增量路由） ---------------------
    @app.get("/api/v1/export")
    async def export_catalog_route(request: Request):
        """只读导出清单：种类、列定义与行数上限，前端不硬编码列。"""
        require(request)
        return export_catalog()

    @app.get("/api/v1/export/{kind}")
    async def export_csv_route(request: Request, kind: str):
        """下载消息 / 待办 / 统计 CSV；只读、中和公式注入、写 export.csv 审计。"""
        user = require(request)
        if kind not in EXPORT_KINDS:
            return _error(422, "validation_error", f"导出类型只能是 {', '.join(EXPORT_KINDS)}")
        try:
            text = export_csv(kind, repo)
        except ExportError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=user["username"], action=ACTION_EXPORT_CSV,
                     object_id=kind, result="ok")
        name = export_file_name(kind)
        return Response(
            content=text,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/v1/retention")
    async def retention_config_route(request: Request):
        """任意已登录用户可读当前保留策略与可清理条数（只读）。"""
        require(request)
        config = retention.config()
        return {
            **config,
            "cutoff": cutoff_date(days=config["retention_days"]),
            "purgeable": len(retention.candidates()),
        }

    @app.put("/api/v1/retention")
    async def update_retention_route(request: Request):
        """修改保留天数（仅 admin）；配置落 retention_config 侧表并写审计。"""
        actor = require_admin(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"retention_days"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            config = retention.set_days(body.get("retention_days"), actor["username"])
        except RetentionError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_RETENTION_UPDATE,
                     object_id=config["retention_days"], result="ok")
        return config

    @app.post("/api/v1/retention/cleanup")
    async def cleanup_retention_route(request: Request):
        """显式清理超期归档消息（仅 admin）；即便删 0 条也如实写一条审计。"""
        actor = require_admin(request)
        result = retention.purge()
        audit.record(actor=actor["username"], action=ACTION_RETENTION_CLEANUP,
                     object_id=result["cutoff"], result=f"deleted:{result['deleted']}")
        return result

    # --- 统计与分类建议（CL-01 / ADR-0003 增量路由） ---------------------
    @app.get("/api/v1/stats")
    async def stats_overview(request: Request):
        require(request)
        return build_stats(repo)

    # --- AI 供应商管理（PROD-06 / ADR-0004 增量路由） ---------------------
    @app.get("/api/v1/ai/providers")
    async def ai_providers(request: Request):
        require(request)
        return {"providers": ai.registry.provider_options(), **ai.registry.state()}

    @app.put("/api/v1/ai/active")
    async def ai_active(request: Request):
        """切换激活供应商/模型：只改内存激活项，同进程立即生效，不重启不重部署。"""
        actor = require_admin(request)
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return _error(422, "validation_error", "请求体不是合法 JSON")
        if not isinstance(body, dict):
            return _error(422, "validation_error", "请求体必须是 JSON 对象")
        model_id = str(body.get("model") or "")
        provider_id = str(body.get("provider") or "")
        scene = str(body.get("scene") or "summary")
        if model_id not in MODELS:
            return _error(422, "validation_error", "未注册的模型")
        if MODELS[model_id]["provider"] != provider_id:
            return _error(422, "validation_error", "模型与供应商不匹配")
        try:
            ai.registry.set_active(model_id, scene)
        except KeyError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_AI_ACTIVE,
                     object_id=model_id, result="ok")
        return ai.registry.state()

    @app.post("/api/v1/messages/{message_id}/summary")
    async def summarize_message(request: Request, message_id: int):
        """按 message_id 生成摘要；供应商异常/超时/缺密钥/预算超限降级为规则式。"""
        require(request)
        try:
            return ai.summarize(message_id)
        except KeyError:
            return _error(404, "not_found", "消息不存在")

    @app.get("/api/v1/ai/metrics")
    async def ai_metrics(request: Request):
        require(request)
        return ai.metrics()

    # --- AI 值班参谋（PROD-20 / ADR-0008 增量路由） ----------------------
    @app.post("/api/v1/messages/{message_id}/advice")
    async def advice_for_message(request: Request, message_id: int):
        """生成处置建议卡：规则侧建议 + 研判模型；不改消息状态/version、不发送。"""
        require(request)
        try:
            return advisor.generate(message_id)
        except KeyError:
            return _error(404, "not_found", "消息不存在")

    @app.post("/api/v1/advice/{advice_id}/adopt")
    async def adopt_advice(request: Request, advice_id: int):
        """记录人工采纳（draft=采纳草稿 / todo=转为待办备注）；只记采纳，不改消息。"""
        actor = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"kind"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            return advisor.adopt(advice_id, body.get("kind"), actor=actor.get("username", ""))
        except AdviceNotFound:
            return _error(404, "not_found", "建议不存在")
        except AdviceError as exc:
            return _error(422, "validation_error", str(exc))

    @app.get("/api/v1/ai/advice-metrics")
    async def advice_metrics(request: Request):
        require(request)
        return advisor.metrics()

    # --- 交班简报 / 值班日报（PROD-21 / ADR-0009 增量路由） -----------------
    @app.post("/api/v1/briefings")
    async def create_briefing(request: Request):
        """生成交班简报快照：按时间窗实算 + AI 摘要（失败退纯数据版）+ 落库；只统计不改状态。"""
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"window_start", "window_end", "label"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            return briefings.generate(
                actor=user.get("username", ""),
                window_start=body.get("window_start"),
                window_end=body.get("window_end"),
                label=body.get("label"),
            )
        except BriefingError as exc:
            return _error(422, "validation_error", str(exc))

    @app.get("/api/v1/briefings")
    async def list_briefings(request: Request, limit: int = 20):
        """历史简报快照列表（最新在前，limit 1..100）。"""
        require(request)
        try:
            return briefings.list(limit=limit)
        except BriefingError as exc:
            return _error(422, "validation_error", str(exc))

    @app.get("/api/v1/briefings/{briefing_id}")
    async def get_briefing(request: Request, briefing_id: int):
        require(request)
        try:
            return briefings.get(briefing_id)
        except BriefingNotFound:
            return _error(404, "not_found", "简报不存在")

    @app.get("/api/v1/briefings/{briefing_id}/export")
    async def export_briefing(request: Request, briefing_id: int, format: str = "markdown"):
        """导出 Markdown / CSV（附件、no-store）；只读，不改状态。"""
        require(request)
        if format not in ("markdown", "csv"):
            return _error(422, "validation_error", "format 只能是 markdown 或 csv")
        try:
            text, media_type, name = briefings.export_text(briefing_id, format)
        except BriefingNotFound:
            return _error(404, "not_found", "简报不存在")
        except BriefingError as exc:
            return _error(422, "validation_error", str(exc))
        return Response(
            content=text,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/v1/briefings/{briefing_id}/handover")
    async def handover_briefing(request: Request, briefing_id: int):
        """人工确认交班：只记录班次边界（by/at/note），不改消息状态、不代表回执确认。"""
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"note"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            return briefings.handover(briefing_id, actor=user.get("username", ""), note=body.get("note"))
        except BriefingNotFound:
            return _error(404, "not_found", "简报不存在")
        except BriefingError as exc:
            return _error(422, "validation_error", str(exc))

    # --- 规则自动化中心（PROD-23 / ADR-0011 增量路由） ---------------------
    @app.get("/api/v1/rules")
    async def list_rules(request: Request):
        require(request)
        return rules.list()

    @app.post("/api/v1/rules")
    async def create_rule(request: Request):
        actor = require_admin(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"name", "conditions", "actions", "enabled"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            created = rules.create(body, actor=actor.get("username", ""))
        except RuleError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_RULE_CREATE,
                     object_id=str(created["rule_id"]), result="ok")
        return created

    @app.patch("/api/v1/rules/{rule_id}")
    async def update_rule(request: Request, rule_id: int):
        actor = require_admin(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        try:
            updated = rules.update(rule_id, body, actor=actor.get("username", ""))
        except RuleNotFound:
            return _error(404, "not_found", "规则不存在")
        except RuleError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_RULE_UPDATE,
                     object_id=str(rule_id), result=f"enabled={str(updated['enabled']).lower()}")
        return updated

    @app.post("/api/v1/rules/{rule_id}/preview")
    async def preview_rule(request: Request, rule_id: int):
        """只读预览：按当前消息实算命中；不写任何数据（非 admin 也可查看）。"""
        require(request)
        try:
            return rules.preview(rule_id)
        except RuleNotFound:
            return _error(404, "not_found", "规则不存在")

    @app.post("/api/v1/rules/{rule_id}/run")
    async def run_rule(request: Request, rule_id: int):
        """执行规则：仅写命中/内部标记（打标/待办/通知/星标）；不回复、不确认、不改消息状态。"""
        actor = require_admin(request)
        try:
            result = rules.run(rule_id, actor=actor.get("username", ""))
        except RuleNotFound:
            return _error(404, "not_found", "规则不存在")
        except RuleError as exc:
            return _error(422, "validation_error", str(exc))
        audit.record(actor=actor["username"], action=ACTION_RULE_RUN, object_id=str(rule_id),
                     result=f"matched={result['matched']};new={result['new_hits']};hits={result['hit_count']}")
        return result

    @app.get("/api/v1/rules/marks")
    async def list_rule_marks(request: Request):
        require(request)
        return rules.marks()

    # --- 问消息（PROD-24 / ADR-0012 增量路由；只读） ----------------------
    @app.post("/api/v1/ask")
    async def ask_messages(request: Request):
        """自然语言 → 结构化筛选 → 只读摘要回答（每条结论附 message_id）；模型不可用退化为关键词搜索。"""
        require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"question"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            return ask.ask(body.get("question"))
        except AskError as exc:
            return _error(422, "validation_error", str(exc))

    # --- 跨平台同事件合并（PROD-25 / ADR-0013 增量路由） --------------------
    @app.get("/api/v1/events")
    async def list_events(request: Request):
        require(request)
        return events.list_events()

    @app.post("/api/v1/events/scan")
    async def scan_events(request: Request):
        """自动扫描：内容归一化 + 时间窗 + 相似度，识别跨平台近似重复并聚合为统一事件。"""
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"window_hours"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        window_hours = body.get("window_hours", DEFAULT_WINDOW_HOURS)
        try:
            return events.scan(window_hours=window_hours, actor=user.get("username", ""))
        except EventError as exc:
            return _error(422, "validation_error", str(exc))

    @app.post("/api/v1/events/merge")
    async def merge_events(request: Request):
        """手动合并：把 ≥2 条未归组消息合并为一个统一事件。"""
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"message_ids", "title"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            return events.merge(body.get("message_ids"), title=body.get("title"), actor=user.get("username", ""))
        except EventError as exc:
            return _error(422, "validation_error", str(exc))

    @app.post("/api/v1/events/undo")
    async def undo_event_op(request: Request):
        """撤销上一步结构操作（scan/merge/split，LIFO）：恢复操作前的事件分组快照。"""
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        if body:
            return _error(422, "validation_error", "undo 不接受参数")
        return events.undo(actor=user.get("username", ""))

    @app.post("/api/v1/events/{event_id}/split")
    async def split_event(request: Request, event_id: int):
        """拆分：把指定 message_ids 移出统一事件（剩余 <2 条则解散，成员回到未归组）。"""
        user = require(request)
        body, error = await _json_object(request)
        if error is not None:
            return error
        unknown = sorted(set(body) - {"message_ids"})
        if unknown:
            return _error(422, "validation_error", f"不支持的字段: {', '.join(unknown)}")
        try:
            return events.split(event_id, body.get("message_ids"), actor=user.get("username", ""))
        except EventNotFound:
            return _error(404, "not_found", "统一事件不存在")
        except EventError as exc:
            return _error(422, "validation_error", str(exc))

    @app.post("/api/v1/events/{event_id}/process")
    async def process_event(request: Request, event_id: int):
        """联动处理：成员中 stored/displayed 的走既有合法流转到 processed，其余跳过。"""
        require(request)
        try:
            return events.process(event_id)
        except EventNotFound:
            return _error(404, "not_found", "统一事件不存在")

    # --- System -------------------------------------------------------
    @app.get("/api/v1/health")
    async def health():
        backend = "mysql" if repo.store.conn.is_mysql else "sqlite"
        try:
            repo.store.conn.execute("SELECT 1").fetchone()
            database = "ok"
        except Exception:  # noqa: BLE001 - 健康检查如实报告数据库不可用
            database = "error"
        # PROD-07：worker 心跳与积压/失败计数如实报告；无 worker 的部署报告 absent，不谎称 ok。
        worker_heartbeat = read_worker_heartbeat(heartbeat_path())
        backlog = repo.outbox_backlog()
        return {
            "status": "ok" if database == "ok" else "degraded",
            "checks": {
                "database": database,
                "database_backend": backend,
                "adapters": ",".join(sorted(adapters)) or "none",
                "websocket_clients": str(hub.client_count()),
                "worker_heartbeat": worker_heartbeat["status"],
                "outbox_pending": str(backlog["pending"]),
                "send_failed": str(backlog["send_failed"]),
                "dead": str(backlog["dead"]),
            },
        }

    @app.post("/webhooks/{platform}")
    async def webhook(platform: str, request: Request):
        body = await request.body()
        _adapter, failure = verify_webhook(adapters, platform, dict(request.headers), body)
        if failure:
            return _error(*failure)
        try:
            payload = json.loads(body or b"{}")
        except json.JSONDecodeError:
            return _error(400, "bad_request", "请求体不是合法 JSON")
        result = ingress.handle(platform, payload) if ingress else {"result": "no_ingress"}
        if result.get("result") == "duplicate":
            return JSONResponse(status_code=409, content={"ok": True})
        return {"ok": True}

    # --- WebSocket ----------------------------------------------------
    @app.websocket("/ws/v1")
    async def websocket_endpoint(websocket: WebSocket):
        if sessions.get(websocket.cookies.get(SESSION_COOKIE)) is None:
            await websocket.close(code=4401)
            return
        await websocket.accept()
        hub.attach(websocket)
        try:
            await websocket.send_json({
                "type": "connection.ready",
                "cursor": repo.cursor(),
                "data": {},
            })
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            hub.detach(websocket)

    # --- Demo 端点（契约外，仅演示入口传入 demo 时挂载；真实入口不挂载） ---
    if demo is not None:
        register_demo_routes(app, demo, require)

    if static_dir:
        directory = Path(static_dir)
        if directory.is_dir():
            app.mount("/", StaticFiles(directory=str(directory), html=True), name="web")

    return SessionAuthMiddleware(app, sessions)

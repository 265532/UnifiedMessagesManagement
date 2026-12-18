/* 文件传输双向闭环原型前端：纯静态、无构建、只访问本页面后端。 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  let messages = [];
  let selected = null;

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function api(path, options) {
    const res = await fetch(path, options);
    let body = {};
    try { body = await res.json(); } catch (_) { /* 二进制或空响应 */ }
    if (!res.ok) throw new Error(body.message || `HTTP ${res.status}`);
    return body;
  }

  function showResult(ok, text) {
    const el = $("result");
    el.hidden = false;
    el.className = "result " + (ok ? "ok" : "err");
    el.textContent = (ok ? "✓ " : "✗ ") + text;
  }

  function attachmentOf(m) {
    return ((m.content || {}).attachments || [])[0] || null;
  }

  function statusTag(s) {
    return `<span class="tag status">${esc(s)}</span>`;
  }

  function renderList() {
    const el = $("message-list");
    if (!messages.length) {
      el.innerHTML = '<p class="hint" style="padding:16px">暂无消息，先在右侧注入一条入站文件消息。</p>';
      return;
    }
    el.innerHTML = messages.slice().reverse().map((m) => {
      const a = attachmentOf(m);
      const name = a ? a.file_name : "(无附件)";
      const size = a ? `${a.size_bytes} B` : "-";
      const sha = a && a.checksum_sha256 ? a.checksum_sha256.slice(0, 10) + "…" : "-";
      const dir = m.direction === "inbound" ? "inbound" : "outbound";
      const label = m.direction === "inbound" ? "入站" : "出站";
      return `<button class="msg ${selected === m.id ? "active" : ""}" data-id="${m.id}" type="button">
        <div class="msg-top">
          <span class="msg-name">${esc(name)} ${statusTag(m.status)}</span>
          <span class="tag ${dir}">${label} · ${esc(m.platform)}</span>
        </div>
        <div class="msg-meta">#${m.id} · ${esc(size)} · sha ${esc(sha)} · ${esc(a ? a.mime_type : "-")}</div>
      </button>`;
    }).join("");
    el.querySelectorAll(".msg").forEach((b) => b.addEventListener("click", () => {
      selected = Number(b.dataset.id);
      renderList();
      renderDetail();
    }));
  }

  function renderTimeline(items) {
    const el = $("timeline");
    if (!items || !items.length) {
      el.innerHTML = '<p class="hint">暂无时间线。</p>';
      return;
    }
    el.innerHTML = items.map((t) => `<div class="tl-item">
      <span class="tl-at">${esc((t.at || "").slice(11, 19))}</span>
      <span class="tl-status">${esc(t.to)}</span>
      <span class="tl-note">${esc(t.note || "")}${t.mock ? " · mock" : ""}</span>
    </div>`).join("");
  }

  function renderDetail() {
    const m = messages.find((x) => x.id === selected);
    $("current-id").textContent = m ? `#${m.id} · ${m.status}` : "未选择";
    const canReply = m && m.direction === "inbound" &&
      ["displayed", "processed", "replied", "confirmed"].includes(m.status);
    $("op-displayed").disabled = !m || m.status !== "stored";
    $("op-process").disabled = !m || m.status !== "displayed";
    $("op-download").disabled = !m || !attachmentOf(m);
    $("op-confirm").disabled = !m || m.status !== "replied" || m.direction !== "inbound";
    $("op-reply").disabled = !canReply;
    renderTimeline(m ? m.timeline : []);
  }

  async function load() {
    try {
      const [data, health] = await Promise.all([api("/api/messages"), api("/api/health")]);
      messages = data.messages || [];
      $("health").textContent = `${health.mode} · ${health.messages} 条消息 · 上限 ${health.max_file_bytes} B`;
      if (selected == null && messages.length) selected = messages[messages.length - 1].id;
      renderList();
      renderDetail();
    } catch (e) {
      $("health").textContent = "服务不可用";
      showResult(false, "加载失败：" + e.message);
    }
  }

  function newId(prefix) { return prefix + Date.now().toString(36) + Math.random().toString(36).slice(2, 6); }

  async function doInbound() {
    const file = $("in-file").files[0];
    if (!file) return showResult(false, "请先选择入站文件");
    const fd = new FormData();
    fd.append("platform", $("in-platform").value);
    fd.append("platform_event_id", $("in-event").value.trim() || newId("proto-evt-"));
    fd.append("file", file, file.name);
    try {
      const r = await api("/api/inbound", { method: "POST", body: fd });
      selected = r.message.id;
      showResult(true, `入站注入成功 #${r.message.id}${r.duplicate ? "（事件 ID 幂等命中）" : ""} · ${r.message.status}`);
      await load();
    } catch (e) { showResult(false, "入站失败：" + e.message); }
  }

  async function doPost(action, okText) {
    if (selected == null) return showResult(false, "请先选择一条消息");
    try {
      const r = await api(`/api/messages/${selected}/${action}`, { method: "POST" });
      showResult(true, okText + ` · ${r.message.status}`);
      await load();
    } catch (e) { showResult(false, "操作失败：" + e.message); }
  }

  async function doDownload() {
    if (selected == null) return;
    try {
      const res = await fetch(`/api/files/${selected}/download`);
      if (!res.ok) {
        const b = await res.json().catch(() => ({}));
        throw new Error(b.message || `HTTP ${res.status}`);
      }
      const blob = await res.blob();
      const disp = res.headers.get("Content-Disposition") || "";
      const m = /filename="([^"]*)"/.exec(disp);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = m ? m[1] : `file-${selected}`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      showResult(true, "附件下载完成，服务端已复核 SHA-256");
    } catch (e) { showResult(false, "下载失败：" + e.message); }
  }

  async function doReply() {
    const file = $("out-file").files[0];
    if (!file) return showResult(false, "请先选择要回复的文件");
    const fd = new FormData();
    fd.append("client_request_id", $("out-request").value.trim() || newId("proto-req-"));
    fd.append("file", file, file.name);
    try {
      const r = await api(`/api/messages/${selected}/reply`, { method: "POST", body: fd });
      const code = r.platform_response ? r.platform_response.platform_code : "?";
      selected = r.message.id;
      showResult(true, `上传并回复完成 #${r.message.id} · 平台码 ${code}（mock）· 通道 ${(r.platform_calls || []).map((c) => c.channel).join(" → ")}`);
      await load();
    } catch (e) { showResult(false, "回复失败：" + e.message); }
  }

  document.addEventListener("DOMContentLoaded", () => {
    $("refresh").addEventListener("click", load);
    $("in-submit").addEventListener("click", doInbound);
    $("op-displayed").addEventListener("click", () => doPost("displayed", "已展示"));
    $("op-process").addEventListener("click", () => doPost("process", "已处理"));
    $("op-confirm").addEventListener("click", () => doPost("confirm", "回执已确认（原型模拟）"));
    $("op-download").addEventListener("click", doDownload);
    $("op-reply").addEventListener("click", doReply);
    load();
  });
})();

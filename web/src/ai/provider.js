// PROD-06 AI 供应商管理前端纯逻辑：视图模型、切换载荷校验、降级与指标呈现。
// 不发起网络请求、不接触任何凭据值；密钥存在性只由后端 key_present 布尔告知。

export function modelOptions(payload) {
  const providers = (payload && payload.providers) || [];
  return providers.flatMap((provider) =>
    (provider.models || []).map((model) => ({
      value: model.id,
      provider: provider.id,
      label: `${provider.label} · ${model.label}`,
      ready: provider.key_present === true,
    })),
  );
}

export function activeLabel(payload) {
  const active = (payload && payload.active) || "";
  const found = modelOptions(payload).find((option) => option.value === active);
  return found ? found.label : active;
}

export function switchPayload(providerId, modelId, scene = "summary") {
  if (!providerId || !modelId) {
    throw new Error("供应商与模型必填");
  }
  return { provider: providerId, model: modelId, scene };
}

export function degradedLabel(item) {
  return item && item.degraded ? "已降级为规则式" : "AI 摘要";
}

const ERROR_REASONS = {
  provider_error: "供应商返回异常",
  timeout: "供应商响应超时",
  missing_key: "未配置密钥",
  budget_exceeded: "预算超限",
};

export function errorReason(kind) {
  return ERROR_REASONS[kind] || "";
}

export function formatMetrics(metrics) {
  const calls = (metrics && metrics.calls) || 0;
  const percent = (value) => `${Math.round(((value || 0) * 1000)) / 10}%`;
  return {
    calls,
    successRate: percent(metrics && metrics.success_rate),
    degradeRate: percent(metrics && metrics.degrade_rate),
    latency: `${(metrics && metrics.avg_latency_ms) || 0} ms`,
  };
}
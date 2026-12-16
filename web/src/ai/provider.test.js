import test from "node:test";
import assert from "node:assert/strict";
import {
  activeLabel,
  degradedLabel,
  errorReason,
  formatMetrics,
  modelOptions,
  switchPayload,
} from "./provider.js";

const payload = {
  active: "mock/fast",
  providers: [
    {
      id: "mock",
      label: "Mock（离线演示）",
      key_present: true,
      models: [
        { id: "mock/fast", label: "Mock 快速", max_chars: 4000 },
        { id: "mock/pro", label: "Mock 精细", max_chars: 8000 },
      ],
    },
    {
      id: "deepseek",
      label: "DeepSeek（候选）",
      key_present: false,
      models: [{ id: "deepseek/deepseek-chat", label: "DeepSeek Chat", max_chars: 8000 }],
    },
  ],
};

test("providers 展开为模型选项", () => {
  assert.equal(modelOptions(payload).length, 3);
});

test("providers 缺省容错为空列表", () => {
  assert.deepEqual(modelOptions({}), []);
  assert.deepEqual(modelOptions(null), []);
});

test("providers 的 key_present 映射为 ready", () => {
  const options = modelOptions(payload);
  assert.equal(options.find((o) => o.value === "mock/fast").ready, true);
  assert.equal(options.find((o) => o.value === "deepseek/deepseek-chat").ready, false);
});

test("active 模型解析为可读标签", () => {
  assert.equal(activeLabel(payload), "Mock（离线演示） · Mock 快速");
});

test("active 未知模型回退为原始 id", () => {
  assert.equal(activeLabel({ active: "ghost/model", providers: [] }), "ghost/model");
});

test("active 切换载荷默认场景为 summary", () => {
  assert.deepEqual(switchPayload("mock", "mock/pro"), {
    provider: "mock",
    model: "mock/pro",
    scene: "summary",
  });
});

test("active 切换载荷保留显式场景", () => {
  assert.equal(switchPayload("mock", "mock/pro", "classify").scene, "classify");
});

test("active 切换缺供应商时拒绝", () => {
  assert.throws(() => switchPayload("", "mock/pro"), /必填/);
});

test("active 切换缺模型时拒绝", () => {
  assert.throws(() => switchPayload("mock", ""), /必填/);
});

test("degraded 为真时标注规则式降级", () => {
  assert.equal(degradedLabel({ degraded: true }), "已降级为规则式");
});

test("degraded 为假时标注 AI 摘要", () => {
  assert.equal(degradedLabel({ degraded: false }), "AI 摘要");
  assert.equal(degradedLabel(null), "AI 摘要");
});

test("四类降级原因均有可读文案", () => {
  assert.equal(errorReason("provider_error"), "供应商返回异常");
  assert.equal(errorReason("timeout"), "供应商响应超时");
  assert.equal(errorReason("missing_key"), "未配置密钥");
  assert.equal(errorReason("budget_exceeded"), "预算超限");
  assert.equal(errorReason(""), "");
});

test("指标格式化为百分比与毫秒", () => {
  assert.deepEqual(formatMetrics({ calls: 4, success_rate: 0.75, degrade_rate: 0.25, avg_latency_ms: 12 }), {
    calls: 4,
    successRate: "75%",
    degradeRate: "25%",
    latency: "12 ms",
  });
});

test("零调用时指标不产生 NaN", () => {
  assert.deepEqual(formatMetrics({ calls: 0, success_rate: 0, degrade_rate: 0, avg_latency_ms: 0 }), {
    calls: 0,
    successRate: "0%",
    degradeRate: "0%",
    latency: "0 ms",
  });
});
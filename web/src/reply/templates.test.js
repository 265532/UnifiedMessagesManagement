// PROD-12 回复模板前端纯逻辑单测（node --test）。
import { test } from "node:test";
import assert from "node:assert/strict";
import { activeTemplates, renderTemplate } from "./templates.js";

test("renderTemplate 替换 {sender} 为发送人显示名", () => {
  assert.equal(
    renderTemplate("已收到，{sender}，正在处理。", { sender_name: "张三", message_id: 12 }),
    "已收到，张三，正在处理。",
  );
});

test("renderTemplate 替换 {message_id} 为消息 id", () => {
  assert.equal(
    renderTemplate("问题 #{message_id} 已定位", { sender_name: "李四", message_id: 42 }),
    "问题 #42 已定位",
  );
});

test("renderTemplate 兼容 {messageId} 别名", () => {
  assert.equal(renderTemplate("编号 {messageId}", { message_id: 7 }), "编号 7");
});

test("renderTemplate 缺少字段时占位符替换为空串", () => {
  assert.equal(renderTemplate("[{sender}][{message_id}]", {}), "[][]");
  assert.equal(renderTemplate("已收到，{sender}", null), "已收到，");
});

test("renderTemplate 不替换未知占位符，也不重复扫描已替换内容", () => {
  assert.equal(renderTemplate("你好 {unknown}，{sender}", { sender_name: "{message_id}" }), "你好 {unknown}，{message_id}");
});

test("renderTemplate 对空模板安全返回空串", () => {
  assert.equal(renderTemplate("", { message_id: 1 }), "");
  assert.equal(renderTemplate(undefined, { message_id: 1 }), "");
});

test("activeTemplates 过滤停用模板并按 position,id 升序", () => {
  const rows = [
    { id: 3, title: "C", position: 2, active: true },
    { id: 1, title: "A", position: 0, active: true },
    { id: 2, title: "B", position: 1, active: false },
    { id: 4, title: "D", position: 0, active: true },
  ];
  assert.deepEqual(activeTemplates(rows).map((item) => item.id), [1, 4, 3]);
});

test("activeTemplates 对空值/非数组安全返回空数组", () => {
  assert.deepEqual(activeTemplates(null), []);
  assert.deepEqual(activeTemplates(undefined), []);
  assert.deepEqual(activeTemplates({}), []);
});

// IM-01 最小 ESLint flat config：仅对现有静态原型 JS 做语法级检查。
// 前端工程与 Vue/TS 规则随 IM-05 实现后补齐。
export default [
  {
    files: ["**/*.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
    },
  },
];

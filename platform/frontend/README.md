# QuantAI Frontend

独立前端工程。`npm run dev`启动，`npm run build`生成`dist/`。

正式入口：`index.html`（`/`）；Mock原型：`prototype.html`（`/prototype.html#/dashboard`）；`workspace.html`仅兼容旧地址。

正式功能代码当前位于`src/identity/`，原型位于其余既有目录。本次仅整理工程边界和入口，不宣称已完成按业务分层的内部重构。

本机HTTPS与后端启动、验收流程见`../README.md`及`../backend/README.md`。前端不读取后端本地凭据，不把服务端API Key放入VITE环境变量。

# QuantAI · AI 投研中心交接与首轮验收任务

## 交接目标

接手已有正式版，先完成登录后的端到端验收，修复可复现的问题，再评估下一阶段开发。首轮以用户能够从标的发起研究、读懂报告、对比历史、安排复盘为完成标准。

先读 `platform/AGENTS.md` 和 `platform/docs/PROGRESS.md`。以下文件路径相对 `platform/`。正式前端在 `frontend/src/formal/`，不要修改同名原型来交付正式功能。旧评估文档中“仅单轮调用、仅日线”的描述已过时。

## 接手基线

- AI 投研改造提交为 `2f157ed`。交接时本地 main 和本地记录的 origin/main 均为 `669bcb0`，包含其后三次量化研究更新。以接手时的最新工作区为准，先检查 git status 和 git log，保留已有变更，切勿回退到旧提交。
- 上次部署目标为 [测试环境投研工作台](https://10.0.7.94:8443/#/ai-research/desk)。当时首页、健康检查正常，未登录访问档案接口返回 401。接手时重新核对运行版本，不从仓库 HEAD 推断测试环境版本。
- 上次本地 typecheck、build 通过，隔离环境下 15 项后端测试通过。尚未完成登录后浏览器验收、真实模型质量及真实计费验证。没有为本次交接重新运行这些测试。

## 代码入口与现有能力

| 业务 | 文件 | 当前行为 |
| --- | --- | --- |
| 导航 | frontend/src/formal/routes.tsx、nav-config.tsx（同目录） | /ai-research 默认进入 /ai-research/desk |
| 工作台、档案、跟踪 | frontend/src/formal/features/ai-research/desk.tsx | 同一组件按路由展示，跟踪计划和笔记按工作区及用户存于浏览器，页面内按北京时间提示 |
| 发起研究 | frontend/src/formal/features/ai-research/new.tsx | 内置工作流支持综合、盈利、风险、趋势四种重点，高级配置可折叠 |
| 任务与报告 | frontend/src/formal/features/ai-research/runs.tsx、run-detail.tsx（同目录），frontend/src/formal/features/reports/detail.tsx | 复用已有报告，优先展示观点、风险和不确定性 |
| 历史查询 | backend/routers/research_routes.py | GET /api/v1/research-archive，按用户及工作区查询全部历史，摘录取首条推断前 320 个字符，受 models.read 权限控制 |
| 预检与执行 | backend/analysis_prechecks.py、analyses.py、worker.py（同目录） | 研究重点影响预检及回放匹配，默认重点兼容旧记录 |
| 模型、预算、证据 | backend/engines/tradingagents_engine.mjs、backend/engines/tradingagents_multi.mjs、backend/live_model_budget.py、backend/ai_hallucination_guard.py | 多智能体共享调用次数上限。引用检查不能证明整份报告结论正确 |

## 第一轮任务清单

每项记录通过、失败或阻塞及证据。优先复现，确认缺陷后补回归测试并修复。涉及写入时使用隔离测试账号和数据。没有可用登录态时，请用户在测试站点登录，继续本地可执行检查，不在聊天中索取密码。

| 场景 | 验收标准 |
| --- | --- |
| 工作台 | 登录后从菜单和直达链接均可进入。空数据、加载失败、刷新有明确反馈。同标的多次研究在工作台只显示最新一项，在档案中保留全部。检查超过 20 条记录时仍可找到旧报告 |
| 发起研究 | 从个股详情和档案进入时标的正确。改变研究重点、截止日、模型或工作流后旧预检失效。自定义工作流不携带不兼容配置。缺少对应回放时明确提示，不自动调用付费模型 |
| 报告与档案 | 用已有记录或本地替身完成任务，检查任务、报告、档案三处关联一致。验证无摘录、核验未通过、数据不足、回放标识。跨页选两份报告后能查看摘录、打开原文、清空选择 |
| 跟踪复盘 | 添加标的、保存笔记与日期、刷新、验证到期提醒，取消跟踪前确认。检查切换用户或工作区后不串数据。当前没有后台推送或跨设备同步 |
| 权限与异常 | 用不同角色验证 401、403、报告摘要与链接权限。验证无权读取报告的用户不能通过档案或任务结果获取正文。检查取消任务、引擎失败后的状态和错误提示 |
| 多智能体预算 | 仅用本地模型替身模拟并发委派、达到上限、超时和取消。断言外部请求不超 max_calls，核对已发生用量、预留和释放，关注失败时已消费用量被释放的风险。区分已证实缺陷与待验证风险 |

## 验证与交付

- 前端在 frontend/ 下运行 `npm.cmd run typecheck` 和 `npm.cmd run build`。沿用已有浏览器测试框架补关键路径测试。
- 后端参考 backend/check.ps1 的隔离环境流程，使用临时 PostgreSQL（qa_test）、Redis、独立产物目录和本地 DeepSeek 测试替身。确认模型端点指向本机后运行 `python -m pytest -q test_research_admission.py test_research_evidence.py test_tradingagents_multi_agent.py`。不要在常驻数据库运行迁移、降级或清库。
- 更新 docs/PROGRESS.md，列出复现步骤、变更文件、测试命令与结果、未验证项及阻塞原因。提供脱敏截图或测试记录。说明本地工作区、Git 提交和测试服务器各自版本。
- 本轮不调用真实外部模型、不新增付费数据、不触发真实交易。未经用户另外指定，不推送、部署或修改共享环境配置。用户要求部署时参考 deploy/upgrade-test.ps1，先核对目标、迁移需求和回滚点。

## 后续建议，待单独排期

1. 跟踪计划服务端持久化，设计用户与工作区隔离、旧笔记导入和冲突处理。档案逐步改为服务端分页与搜索，保持全局统计和跨页对比正确。
2. 利用现有工具事件展示实际参与的专家、证据和分歧。将量化研究结果与 AI 研究联动，保留时点、版本和来源。
3. 数据覆盖核实后再扩展多股联合研究、行业研究、事件触发复研和策略验证。当前的两份摘录并排展示不代表已经实现多股联合分析。

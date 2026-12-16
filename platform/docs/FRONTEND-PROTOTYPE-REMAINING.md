# 正式前端按原型对齐清单

授权：2026-12-15 用户明确「需要按原型进行开发」，并确认两项口径：
1. 全量 16 模块逐页对齐原型：侧边栏、路由、页面布局与视觉均以原型（`src/App.tsx`、`src/layout/AppLayout.tsx`、`src/pages/*`）为基线；
2. 原型中有页面、正式后端暂无对应能力的，保留页面并明确标注「未接入」，不展示演示数据。

边界：原型 `/prototype.html#/dashboard` 保留为 Mock 交互参考；正式入口 `/`（`index.html`）改为原型结构，数据一律走真实 `/api/v1`。

## 本轮已完成（2026-12-15）

- 正式入口切换：`index.html`、`workspace.html` → `src/formal/main.tsx`（原 `src/identity/main.tsx` 保留为组件来源，不再作为入口）。
- 壳层：沿用原型 `AppLayout` 的侧边栏 16 个一级菜单、分组、折叠、路由高亮与原型设计 token；主题（浅/深）、语言（中/EN）、涨跌配色切换与偏好持久化；工作区切换、当前账号/角色、退出与退出全部设备。
- 路由：`src/formal/routes.tsx` 路径集合与原型 `src/App.tsx` 一致（含重定向与 `*`）。
- 真实业务组件按模块挂载到对应原型路由；无权限时给出「需要权限」提示而非留白。
- 未接入页面保留路由与页面头，展示「未接入」说明与相关已接入入口。
- 验证：`npm run typecheck`、`npm run build` 通过。`identity-tests` 已改为 HashRouter 路由导航（见 F-05），隔离环境完整串行运行 14 passed。

## 页面映射

| 原型路由 | 当前挂载（真实后端） | 状态 |
| --- | --- | --- |
| `/dashboard` | ResearchSummary KPI（research-summary）+ 快捷入口 + ServiceHealth | 已接入 |
| `/market/quotes` | 证券目录、最新已导入日线收盘/涨跌幅/成交量/成交额（instruments、instruments/daily-quotes） | 已接入 |
| `/market/watchlists` | DailyHistory（含自选分组与日线抽屉） | 已接入 |
| `/stocks/:instrumentId` | 六个标签、数据源映射、日线与成交量图、按证券筛选的研究报告；财务、估值和实盘资讯暂无数据 | 已接入 |
| `/screening/rules` | 条件选股表单 + 运行记录表 + KPI（screens、research-inputs） | 已接入 |
| `/screening/joint` | 预检与提交面板 + 映射版本 + 运行记录表 + 草稿表 + 候选结果/证据弹窗（joint-screens、joint-mappings、joint-drafts） | 已接入 |
| `/screening/runs/:runId` | 选股运行候选表（screens） | 已接入 |
| `/ai-research/new` | 预检与提交表单（research-inputs、model-configs、analyses/precheck、analyses） | 已接入 |
| `/ai-research/runs` | 研究任务表 + 取消 + 报告/详情链接（analyses） | 已接入 |
| `/ai-research/runs/:analysisId` | 任务详情：状态/结果/事件（tasks） | 已接入 |
| `/ai-research/workflows` | 侧栏选版本 + 只读详情（节点/提示词）与新建研究入口 | 已接入 |
| `/quant/datasets` | 数据集表 + 创建（datasets） | 已接入 |
| `/quant/factors` | 因子定义表（datasets.factor_spec） | 已接入 |
| `/quant/experiments` | 训练表单（固定分段/滚动窗口）+ 训练表 + 结果面板（trainings、datasets） | 已接入 |
| `/quant/models` | 模型登记表 + 预测登记表 + 预测回测表与报告面板（models、predictions、prediction-backtests） | 已接入 |
| `/strategies` | 策略表 + 创建（strategies） | 已接入 |
| `/strategies/:strategyId` | 策略概览 + 不可变版本表（strategies、versions） | 已接入 |
| `/backtests` | 回测运行表 + KPI + 新建/对比入口（backtests） | 已接入 |
| `/backtests/new` | 策略/引擎选择并提交（backtests） | 已接入 |
| `/backtests/compare` | 系列/版本管理与派生 + 回测运行表（勾选比较/复现/取消）+ 比较报告表 + 报告弹窗（指标表、权益/回撤曲线、溯源）（strategies、backtests、prediction-backtests、backtest-comparisons） | 已接入 |
| `/backtests/:backtestId` | KPI + 净值表 + 订单表 + 溯源（backtests/{id}） | 已接入 |
| `/portfolios` | 创建组合 + 目标权重版本表 + 再平衡建议表 + 建议弹窗（KPI、目标持仓表、确认模拟委托、导出）（portfolios、rebalance-plans、paper-accounts、joint-drafts） | 已接入 |
| `/portfolios/:portfolioId` | 组合概览 + 目标权重表 + 建议列表 | 已接入 |
| `/portfolios/:portfolioId/rebalance` | 目标版本、建议生成/导出、审核与确认模拟委托 | 已接入 |
| `/paper/accounts`、`/paper/accounts/:accountId` | 列表：创建账户 + 规则版本 + 账户表；详情：KPI、规则与推进操作、持仓表、委托表单、委托/账本/日线表（paper-rules、paper-accounts、paper-accounts/{id}/orders|ledger|steps） | 已接入 |
| `/paper/orders` | 账户选择 + 委托表（paper-accounts/{id}/orders） | 已接入 |
| `/paper/ledger` | 账户选择 + 逐笔账本表（paper-accounts/{id}/ledger） | 已接入 |
| `/news` | 资讯筛选/导入 + 资讯表 + 详情弹窗；预警规则/评估/告警/站内通知面板（news、news-imports、alert-rules、alert-evaluations、alerts、notifications） | 已接入 |
| `/news/topics` | 按证券聚合已导入合成资讯的规则情绪标签，展开相关文章 | 已接入 |
| `/alerts/rules`、`/alerts/history` | 与资讯共用页面，按路由切换页头（预警规则 / 触发历史），展示规则控制、评估、告警与站内通知 | 已接入 |
| `/reports` | 报告表 + 分页 + 下载（reports） | 已接入 |
| `/reports/:reportId` | 报告详情：输入/事实/推断/风险/不确定性（reports/{id}） | 已接入 |
| `/ai-admin/models` | 模型配置表 + 新建配置面板（model-configs） | 已接入 |
| `/ai-admin/workflows` | 侧栏选版本 + 详情（节点表/提示词）；从当前版本新建图工作流；内置版设默认 | 已接入 |
| `/ai-admin/usage` | 预算 KPI + 保存表单（budgets） | 已接入 |
| `/data/sources` | 数据源表格（启停）+ 同步操作面板（data-sources、data-syncs） | 已接入 |
| `/data/syncs` | 同步任务表 + 质量记录表（tasks、data-quality） | 已接入 |
| `/data/snapshots` | 快照表 + Parquet 下载（snapshots） | 已接入 |
| `/tasks` | 登录统计提交面板 + KPI + 任务记录表（SSE 更新、筛选、分页、重试/取消）（tasks、tasks/login-summary、tasks/{id}/events）；快照与同步质量分别见 `/data/snapshots`、`/data/syncs` | 已接入 |
| `/tasks/schedules` | UTC 日/周调度：登录统计、本地 fixture、公开资讯导入、智兔在线同步、时点数据集准备；按 kind 编辑参数 | 已接入 |
| `/tasks/:taskId` | 任务详情：状态/结果/事件（tasks/{id}） | 已接入 |
| `/settings/members` | 成员表 + 添加面板 + 角色/移除操作（members） | 已接入 |
| `/settings/preferences` | 本机偏好（主题/语言/涨跌配色） | 已接入 |
| `/settings/audit` | 审计筛选/分页表 + 服务状态面板（audit-events、health/ready） | 已接入 |
| `/settings/backups` | 能力状态 KPI + 应用备份/隔离演练（配置后可浏览器创建与恢复到新库）+ 发布升级登记清单 | 已接入 |

## 待完成

| 编号 | 内容 | 状态 |
| --- | --- | --- |
| F-01 | 已接入页面按原型页面布局重排（表格/筛选/页头/面板/KPI/图表，替换现有纵向区块） | [x] 全部已接入页面完成原型布局重排：新增 `pages3.tsx`（联合选股、回测对比、组合）与 `pages4.tsx`（模拟账户、资讯预警、任务中心），保留原真实接口、幂等键、SSE 订阅与多步确认语义；`pages.tsx` 仅保留自选、偏好与未接入占位。任务中心原内嵌的日线/快照/质量区块分别由 `/data/snapshots`、`/data/syncs` 承载 |
| F-02 | 未接入页面逐个接入真实后端（先接已有接口：行情列表、详情路由、任务/数据同步拆分、后台管理） | [x] 原型剩余三块已补：任务调度（D-051）、工作流页面对齐（D-052）、备份页可用化（D-053，配置后浏览器可操作；不默认接常驻库）。 |
| F-03 | 详情路由承载真实详情（选股运行、AI 运行、策略、回测、组合、报告、任务） | [x] 选股运行、AI 运行、策略、回测、组合、报告、任务、个股、模拟委托/账本已接入；独立再平衡页支持生成、导出、审核与确认。 |
| F-04 | 顶栏全局证券搜索（`instruments` 接口） | [x] 已接入顶栏 AutoComplete，按 code/provider symbol 搜索并跳转 `/stocks/:instrumentId`（需 `snapshots.manage`） |
| F-05 | 正式浏览器测试改为路由导航并复验（`identity-tests`、`check.ps1`） | [x] 7 个 spec 共 14 条测试全部改为 HashRouter 路由导航（`identity-tests/helpers.ts`：登录、`open(route)`、语言、面板/行、AntD Select 选择），覆盖分页导出、任务取消重放、质量/快照/映射日历/审计/自选、跨标签退出、模型配置、研究闭环（管理员/研究员）、M2 候选→研究→策略→Qlib 回测、M3-A/B/C、M4-A/B/C；隔离临时库/Redis 完整串行运行 14 passed（6.2m，`QUANTAI_RELEASE_URL=https://127.0.0.1:5191`）。为保持旧测试语义补充的最小 UI/参数传递：快照页「导入快照」按钮、同步质量报告详情弹窗、快照映射与交易日历参考面板、报告引擎信息与历史证据抽屉、报告→策略→按策略新建回测、选股候选研究入口、联合选股证据展开/草稿来源；均走真实接口 |
| F-06 | 阶段集中验收（后端回归、浏览器、容量） | [x] 已完成（容量未运行）：用便携版 PowerShell 7.5.4（`.tmp/pwsh7/pwsh.exe`，本机默认只有 5.1，不入库）执行 `backend/check.ps1 -SyntheticOnly` 单一命令退出码 0（21.6min）：alembic head→base→head，pytest 271 passed/1 skipped/2 deselected（745.66s）；备份校验、隔离恢复（77 表/8602 行）与应用读取、Redis 中断/outbox 重放、真实进程 ready；正式浏览器 14 passed（7.0m）、真实进程 stopped。`check.ps1` 只调整第 21 行 docker logs 读取（块内 `ErrorActionPreference=Continue` 收集输出，兼容 postgres initdb 的 stderr warning）。`npm run typecheck`/`build` 通过；容量测量仍按需用 `-Capacity` 显式启用，本轮未跑 |

当前已验证：`check.ps1 -SyntheticOnly` 在 PowerShell 7 下单一退出码 0（后端 271 passed/1 skipped/2 deselected、迁移、备份恢复、Redis 重放、真实进程 ready→浏览器 14 passed→stopped），`npm run typecheck`/`build` 通过。容量（`-Capacity`）未运行，需要时单独执行。

## 后续适配

- 行情使用工作区快照中的最新未复权交易日。涨跌幅基于该日收盘价和前收盘价。日线缺失时显示空值。授权供应商没有新增。
- 正式个股页提供原型六标签。行情与关联研究报告有证券级数据。AI 投研以该证券过滤可选快照。基本面、证券级量化信号和真实资讯仍缺数据源或正式关联。
- 独立再平衡路由复用组合页真实业务操作。选定目标版本后可生成、导出、审核和确认模拟委托。
- 五个原占位页已接到正式后端。资讯主题为合成资讯按关联证券聚合，离线工作流支持查看和切换已发布的默认模板。任务调度已覆盖登录统计、fixture、资讯导入、在线同步与时点准备（D-051）。备份页展示能力状态；配置环境后可浏览器创建演练/应用备份并恢复到新库（D-053）。

本轮验收：对照 8 个页面的正式版与 P0 截图，图像位于本机 `platform/.tmp/prototype-alignment/`。隔离 PostgreSQL/Redis 的正式浏览器回归 5 passed，覆盖日线行情/个股 6 标签、M2 研究、M4-B 独立再平衡确认、M4-C 合成资讯聚合与预警、工作流默认版本与调度开关。另有隔离数据库调度测试 1 passed，覆盖过期计划只补跑一次、事务内创建 outbox 和拒绝无权工作区。验证迁移上翻/回滚及前端 typecheck/build；正式版未达到像素级一致，备份页仅为发布记录读取验收。

## 2026-12-16 本轮补齐

独立再平衡路由改为页内审核，保留模拟委托二次确认、失败反馈与导出；资讯分组可查看当前统计时点的相关合成资讯和规则标签；每日登录统计允许设置 UTC 小时及分钟，默认仍为 00:00（迁移 035）。隔离 Playwright 3 项通过，覆盖页内再平衡确认与过期保护、资讯分组钻取、调度时间保存及刷新。隔离 PostgreSQL 调度测试 1 项通过，前端类型检查与生产构建通过。提示词和节点编排、浏览器备份恢复及未授权行情数据仍待补齐。

## 2026-12-16 通用任务调度扩类型（D-051）

调度表增加 `kind`/`params`（迁移 043），可调度 `news_import`、`online_sync`、`pit_prepare`；保留旧 days API，新增 by-kind。前端按 kind 编辑参数。隔离调度测试 6 passed、迁移往返与前端 typecheck 通过。

## 2026-12-16 工作流页面对齐原型（D-052）

管理端与研究端改为侧栏选版本 + 右侧详情；管理端强化提示词编辑与「从当前版本新建」。前端 typecheck 通过。

## 2026-12-16 备份页可用化（D-053）

`/settings/backups` 始终展示应用备份与演练状态/操作入口，列表回传启用原因，修正「仅 CLI」文案；不默认对接常驻库。原型剩余 #1–#3 收口。

## 每周调度和个股日线统计

登录统计可选择每日或每周指定一天，保留工作区与属主隔离，默认仍为每日。迁移 036 为旧记录补充每日默认值。个股量化标签从最近最多 20 条日线计算区间收盘涨跌幅和日涨跌幅样本标准差，并列出价格口径、来源、日期及样本数。现有模型信号、工作流编排与提示词版本、网页运维流程及外部数据接入仍各有待办。

每周调度和个股日线统计已通过隔离浏览器 2 项、调度后端测试 1 项、前端类型检查及生产构建。迁移 036 已完成隔离往返验证。

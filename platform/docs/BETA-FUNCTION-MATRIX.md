# 测试版正式功能核对矩阵

2026-12-16：B-01执行中。以下为路由与实现入口静态核对，不表示逐按钮或浏览器验收完成。每路由仍须核对布局、按钮、表单、图表、权限、双语和全部业务状态。

| 路由 | 正式组件 | 实现入口 | 功能状态 | 验收状态 |
| --- | --- | --- | --- | --- |
| `/dashboard` | `DashboardPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/market/quotes` | `MarketQuotesPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/market/watchlists` | `WatchlistsPage` | `src/formal/pages.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/stocks/:instrumentId` | `StockDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/screening/rules` | `ScreeningRulesPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/screening/joint` | `JointScreensPage` | `src/formal/pages3.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/screening/runs/:runId` | `ScreenRunDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/ai-research/new` | `AiNewPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/ai-research/runs` | `AiRunsPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/ai-research/runs/:analysisId` | `AiRunDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/ai-research/workflows` | `WorkflowsPage` | `src/formal/completion.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/quant/datasets` | `QuantDatasetsTablePage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/quant/factors` | `QuantFactorsPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/quant/experiments` | `QuantExperimentsPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/quant/models` | `QuantModelsPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/strategies` | `StrategiesListPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/strategies/:strategyId` | `StrategyDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/backtests` | `BacktestsPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/backtests/new` | `BacktestNewPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/backtests/compare` | `BacktestComparePage` | `src/formal/pages3.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/backtests/:backtestId` | `BacktestDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/portfolios` | `PortfoliosPage` | `src/formal/pages3.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/portfolios/:portfolioId` | `PortfolioDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/portfolios/:portfolioId/rebalance` | `PortfolioRebalancePage` | `src/formal/pages3.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/paper/accounts` | `PaperAccountsPage` | `src/formal/pages4.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/paper/accounts/:accountId` | `PaperAccountsPage` | `src/formal/pages4.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/paper/orders` | `PaperOrdersPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/paper/ledger` | `PaperLedgerPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/news` | `NewsAlertsPage` | `src/formal/pages4.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/news/topics` | `NewsTopicsPage` | `src/formal/completion.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/alerts/rules` | `NewsAlertsPage` | `src/formal/pages4.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/alerts/history` | `NewsAlertsPage` | `src/formal/pages4.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/reports` | `ReportsListPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/reports/:reportId` | `ReportDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/ai-admin/models` | `AiAdminModelsPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/ai-admin/workflows` | `WorkflowsPage` | `src/formal/completion.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/ai-admin/usage` | `AiAdminUsagePage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/data/sources` | `DataSourcesPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/data/syncs` | `DataSyncsPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/data/snapshots` | `DataSnapshotsPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/tasks` | `TasksPage` | `src/formal/pages4.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/tasks/schedules` | `TaskSchedulesPage` | `src/formal/completion.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/tasks/:taskId` | `TaskDetailPage` | `src/formal/extra.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/settings/members` | `SettingsMembersPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/settings/preferences` | `SettingsPreferencesPage` | `src/formal/pages.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/settings/audit` | `SettingsAuditPage` | `src/formal/pages2.tsx` | 已有实现，细项待核对 | 待本版集中验收 |
| `/settings/backups` | `SettingsBackupsPage` | `src/formal/completion.tsx` | 已有实现，细项待核对 | 待本版集中验收 |

## 已确认缺口与当前处理

| 项目 | 证据 | 处理 |
| --- | --- | --- |
| AI运行详情无自动刷新 | extra.tsx TaskDetailView 原仅useLoad | 已补非终态3秒刷新，错误停止；类型检查通过 |
| 节点过程仅在最终报告中 | workflow_versions.execute_graph 原无进度回调 | 已添加节点事件与044迁移、详情步骤表；单元3项通过，迁移/浏览器待验 |
| DeepSeek已可真实调用 | AGENTS D-049、worker run_live | 保留既有20元月预算，不误列全部离线 |
| 自定义图在线执行 | execute_graph 保留离线模式 | 本版明确限制，不扩节点类型 |
| 工作流版本不可变 | 仅有 POST 发布路由，无更新/删除；分析输入冻结完整定义 | B-04 专项测试：PUT/PATCH/DELETE 不存在，v1 发布后冻结指纹仍可复现 |
| 在线组合拒绝 | 预检对自定义图及内置 v1 的 deepseek_live 返回 ANALYSIS_MODE_MISMATCH；新建页仅内置 v2 可选在线 | 原先新建页会把在线请求偷换为 v2，已修正为提交所选版本 |
| 图发布前校验 | 编辑器镜像服务端规则（无模型节点、依赖、循环、提示词输入）并列出原因 | 服务端 422 显示具体提示；浏览器用例待 B-11 |
| 离线模型节点 | 固定离线响应，不调用 DeepSeek；页面已标注 | 不代表真实模型结论 |
| 个股财报披露 | 新增 `GET /instruments/{id}/fundamental-disclosures`：从工作区最新含该证券的时点数据集读取，按披露日期（plrq）倒序；非 A 股、无数据集、数据集不含该证券分别给出原因 | 无数据集时提示在「回测 → 新建回测」时点引擎中准备；合成证券不借用其他结果 |
| 个股资讯 | 复用 `/news?instrument=CN:SZ:代码` 精确匹配，展示资讯截止时点与合成标记 | 仅 A 股代码可匹配；无匹配时明示，不借用其他证券 |
| 个股预测关联 | 量化预测 artifact 仅由合成证券（SYNTH_*，synthetic=true）生成 | 真实证券无预测，页面明示范围，不伪造关联 |
| 个股研究报告 | 按 instrument_id 过滤；列标题由「交易日期」更正为「创建时间」，补空状态 | — |
| 日线统计口径 | 显示原始（未复权）口径提示，并标注统计窗口 | 跨除权日收益率可能失真 |
| 回测引擎与数据集参数 | 非 pit 引擎携带 pit_dataset_id 原先被静默记录；版本化路径忽略数据集；同一幂等键不比较数据集 | 后端拒绝（422 PIT_DATASET_NOT_ALLOWED / PIT_ENGINE_STRATEGY_ID_REQUIRED），幂等数据集冲突返回 409；test_backtests.py 新增边界用例 |
| PIT 回测限制展示 | 回测详情对所有结果均显示「合成探索」；PIT 限制键裸露；PIT 溯源字段读取不存在的 dataset_version_id 显示 undefined | 按 mode 切换提示；6+1 项限制中英文词条；PIT 溯源展示数据集 id、标的数、截止日、估值来源；新建页选 PIT 时显示范围说明 |
| 估值策略回测入口 | 策略详情跳转回测新建未带 engine=pit，提交必然 409 | 与策略列表一致附带 engine=pit |
| 回测回链策略 | 回测详情仅有 JSON 证据，无策略入口 | 详情页提供「查看策略」链接 |
| 委托→调仓计划反向追溯 | 调仓确认回执列出委托号（单向）；委托列表不显示来源调仓计划 | 未修复：需在 paper_orders 增加来源字段（迁移）。登记为已知限制，待 B-13 决定是否延期 |
| 预警自动评估调度 | 新增 `alert_evaluate` 调度（045 迁移）：保存时校验账户归属；派发时冻结账户状态，仅纳入启用且未静默的规则版本（每轮最多 10 条），幂等键由调度时间戳派生；每轮记录上次结果（提交/跳过原因/失败码） | 重复时点不重复告警（重复观测记为 duplicate）；待处理步骤与无规则时跳过并给出原因；B-07 专项测试 6 项 |
| 预警调度派发范围 | 派发只对 admin 成员执行（既有规则，所有调度类型共用）；researcher 可保存但不会自动派发 | 已知限制：如需研究员自动派发，需单独评估权限模型 |
| 调度回退 | 045 回退仅删除 `alert_evaluate` 调度配置，不删除评估、告警与投递历史 | 回退前需知悉调度配置丢失，发布说明记录 |
| 外部通知渠道 | 预警仅站内投递；调度页明示外部渠道未启用 | 邮件/Webhook 未实现 |
| 资讯主题文章来源 | 主题文章补来源、发布时间、使用范围与原文链接；合成来源明示无原文链接 | 原文链接仅对 http(s) 来源可点击 |
| 资讯主题→发起分析 | 原型有「发起分析」入口；正式版主题键为证券代码（CN:SZ:…），AI 研究页 `instrument` 参数按分析输入的 instrument_id 过滤，两者不一致 | 未提供入口，已知限制；需要统一证券标识后再接入 |
| 调度测试顺序依赖 | `test_tasks.py` 会留下非 legacy 调度行，若先于 populated 回退测试运行会使其失败 | `check.ps1` 已固定顺序，并加入 `test_alert_schedules.py` 于 test_tasks 之后 |
| 界面偏好四项 | 正式偏好页原先仅主题/语言/配色；缺时区、默认市场、默认区间、密度 | 已补齐并写入 `qa.formal.prefs`；密度驱动内容区 class；调度上次/下次运行按显示时区格式化，触发仍为 UTC |
| 默认市场选项 | 原型可选 CN/HK/US | 仅 CN 可选；HK/US 禁用并注明未接入，避免宣称支持 |
| 默认区间 | 偏好可存 1m/3m/6m/1y；行情/日线页仍用各自区间控件 | 已持久化；页面级默认消费可后续按需接入 |
| 本机账号创建 | 原先仅能添加已有登录名；无邮件邀请 | 新增 `POST /api/v1/users`：管理员创建本机账号并加入当前工作区，鉴权 `members.manage`，审计 `local_user_created`，密码不入库审计；无邮件邀请 |
| 邮件邀请 | 原型有邀请态成员 | 未实现；本版以本机创建替代，登记为已知限制 |
| 旧“未接入”文案与占位组件 | `formal/components.tsx` 的 `UnconnectedPage`、`pages.tsx` 的 `UnconnectedRoute` 已无调用；404 页面仍以“未接入”徽标展示 | 已删除占位组件与 `ui.badgeNone`/`ui.unconnected*` 词条；`ConnectStatus` 收窄为 live/partial；404 页面不展示徽标；路由注释同步。烟测 25 页中无“未接入”文案 |
| 依赖账户选择的页面永久转圈 | `useLoad` 在路径为空时 loading 初值为 true 且不复位；无虚拟账户时委托页停在加载态 | 已修复：路径为空即非加载态，影响所有依赖前置选择的查询。复测 `/paper/orders` 显示“暂无模拟账户”空状态 |
| 权限提示显示原始权限键 | Guard 文案为 `需要权限 members.read`，中英均直接暴露权限键 | 已修复：`messages.ts` 增加 22 个权限键的中英文业务名映射，`Guard` 优先展示可读名称 |
| 无权限页面仍发起请求 | researcher/viewer 进入受限页面（如委托、成员）时 Hook 仍调用列表接口，产生 403；界面只显示权限提示，无错误态 | 已改进：`useLoad` 支持可选 `perm` 参数，无权限时不发起请求；`completion.tsx`、`pages2.tsx` 高频受限页已接入，其余页面在 B-11 浏览器用例核对 |
| 健康就绪 503 与服务未就绪提示 | 烟测环境未启动 Worker/协调器，仪表盘与审计页显示服务未就绪 | 环境限制，非页面缺陷；常驻验收时核对 |
| 原型逐页比对未完成 | 烟测只做 25 个路由×4 组合（admin 中文浅色/英文深色、researcher 中文深色、viewer 英文浅色）的截图与文本检查，未逐像素对照原型，未核对抽屉与图表尺寸 | 转 B-11 浏览器验收；差异逐项在该阶段补充 |
| 原型对照：仪表盘 | 原型含 6 个 KPI、自选速览、涨跌分布、最新研究、近期任务、数据健康、风险摘要；正式版仅保留真实数据的 4 个 KPI、快捷入口与服务状态 | 属有意裁剪（未接真实数据的区块不展示）；是否回补需产品确认 |
| 原型对照：行情列表列 | 原型列含换手率、市盈率、市值、行业、数据源；正式版为证券目录字段（代码/市场/交易日/收盘/涨跌幅/成交量/成交额/币种/状态/映射器），测试库无快照时显示“暂无数据” | 数据缺口（需导入快照/数据源），非页面缺陷 |
| 新建回测无策略时禁用无说明 | 运行按钮禁用，页面未解释原因 | 已补 info 提示与“前往策略中心”按钮（中英文词条在 `identity/Backtests.tsx`） |
| 调度表时间列被压窄 | “上次运行/下次运行”列无宽度，表头竖排断字 | 已固定列宽（150/150/80） |
| 页面标题层级不一致 | 调度计划、备份恢复标题缺一级前缀；原型数据源标题为“数据中心”，成员页为“系统管理”，正式版更具体 | 调度与备份统一为“一级 · 二级”；数据源与成员保留正式版二级标题，登记为有意差异 |
| 抽屉与图表尺寸未逐项核对 | 正式版仅 `DailyHistory` 一处抽屉；图表为行情价格图与分布图；未逐项量取关键尺寸 | 转 B-11 浏览器验收 |

2026-12-17 收口结论：B-01—B-13 已完成（B-09 逐像素比对等非阻断差异已明确延期）。本矩阵所列全部必需缺口已修复并通过 B-11/B-12 隔离集中验收；全部已知限制与延期项汇总见 [BETA-RELEASE-NOTES.md](BETA-RELEASE-NOTES.md)。

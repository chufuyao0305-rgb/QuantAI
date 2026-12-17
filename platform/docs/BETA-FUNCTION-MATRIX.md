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

B-03—B-10的其他差距仍需按原型实现逐项确认，不能用本路由清单作为B-01完成证明。

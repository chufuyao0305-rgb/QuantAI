import { NewsTopicsPage, SettingsBackupsPage, TaskSchedulesPage, WorkflowsPage } from './completion'
import { Navigate } from 'react-router-dom'
import type { ReactNode } from 'react'
import { NotFoundPage, SettingsPreferencesPage } from './pages'
import { WatchlistsPage } from './features/market/watchlists'
import { BacktestComparePage } from './features/backtests/compare'
import { JointScreensPage } from './features/screening/joint'
import { PortfolioRebalancePage } from './features/portfolio/rebalance'
import { PortfoliosPage } from './features/portfolio/list'
import { NewsPage } from './features/news/news-page'
import { AlertRulesPage } from './features/alerts/rules-page'
import { AlertHistoryPage } from './features/alerts/history-page'
import { AlertChannelsPage } from './features/alerts/channels-page'
import { IntradayMonitorPage } from './features/alerts/intraday-page'
import { PaperAccountsPage } from './features/paper/accounts'
import { TasksPage } from './features/tasks/list'
import { AiAdminModelsPage } from './features/ai-admin/models'
import { AiAdminUsagePage } from './features/ai-admin/usage'
import { ResearchComparison } from './features/ai-research/compare'
import { ResearchDesk } from './features/ai-research/desk'
import { AiNewPage } from './features/ai-research/new'
import { AiRunsPage } from './features/ai-research/runs'
import { BacktestsPage } from './features/backtests/list'
import { DataSourcesPage } from './features/data/sources'
import { QuantExperimentsPage } from './features/quant/experiments'
import { ResearchHome } from './features/quant/home'
import { QuantModelsPage } from './features/quant/models'
import { QuantArchivesPage } from './features/quant/archives'
import { ScreeningRulesPage } from './features/screening/rules'
import { SettingsAuditPage } from './features/settings/audit'
import { SettingsMembersPage } from './features/settings/members'
import { AiRunDetailPage } from './features/ai-research/run-detail'
import { BacktestDetailPage } from './features/backtests/detail'
import { BacktestNewPage } from './features/quant/backtest-new'
import { DashboardPage } from './features/dashboard/overview'
import { DataSnapshotsPage } from './features/data/snapshots'
import { DataSyncsPage } from './features/data/syncs'
import { MarketQuotesPage } from './features/market/quotes'
import { PaperLedgerPage } from './features/paper/ledger'
import { PaperOrdersPage } from './features/paper/orders'
import { PortfolioDetailPage } from './features/portfolio/detail'
import { QuantDatasetsTablePage } from './features/quant/datasets'
import { QuantFactorsPage } from './features/quant/factors'
import { ReportDetailPage } from './features/reports/detail'
import { ReportsListPage } from './features/reports/list'
import { StrategiesListPage } from './features/strategies/list'
import { ScreenRunDetailPage } from './features/screening/run-detail'
import { StockDetailPage } from './features/market/stock-detail'
import { StrategyDetailPage } from './features/strategies/detail'
import { TaskDetailPage } from './features/tasks/detail'




export type FormalRoute = { path: string; element: ReactNode }

const redirect = (from: string, to: string): FormalRoute => ({ path: from, element: <Navigate to={to} replace /> })
/**
 * 正式前端路由表：路径与原型（src/App.tsx）一致，16 个一级菜单、37 条菜单路由与详情路由。
 * 所有菜单路由均挂载真实业务组件（不再使用「未接入」占位）；接入状态徽标仅在需要说明的页面上展示。
 */
export const formalRoutes: FormalRoute[] = [
  // 1 综合工作台
  { path: '/dashboard', element: <DashboardPage /> },
  // 2 市场行情
  redirect('/market', '/market/quotes'),
  { path: '/market/quotes', element: <MarketQuotesPage /> },
  { path: '/market/watchlists', element: <WatchlistsPage /> },
  { path: '/stocks/:instrumentId', element: <StockDetailPage /> },
  // 3 智能选股
  redirect('/screening', '/screening/rules'),
  { path: '/screening/rules', element: <ScreeningRulesPage /> },
  { path: '/screening/joint', element: <JointScreensPage /> },
  { path: '/screening/runs/:runId', element: <ScreenRunDetailPage /> },
  // 4 AI 投研中心
  redirect('/ai-research', '/ai-research/desk'),
  { path: '/ai-research/compare', element: <ResearchComparison /> },
  { path: '/ai-research/desk', element: <ResearchDesk key="ai-research-desk" /> },
  { path: '/ai-research/archive', element: <ResearchDesk key="ai-research-archive" archive /> },
  { path: '/ai-research/tracking', element: <ResearchDesk key="ai-research-tracking" tracking /> },
  { path: '/ai-research/new', element: <AiNewPage /> },
  { path: '/ai-research/runs', element: <AiRunsPage /> },
  { path: '/ai-research/runs/:analysisId', element: <AiRunDetailPage /> },
  { path: '/ai-research/workflows', element: <WorkflowsPage /> },
  // 5 量化研究中心
  redirect('/quant', '/quant/home'),
  { path: '/quant/home', element: <ResearchHome /> },
  { path: '/quant/signals', element: <QuantModelsPage signals /> },
  { path: '/quant/datasets', element: <QuantDatasetsTablePage /> },
  { path: '/quant/factors', element: <QuantFactorsPage /> },
  { path: '/quant/experiments', element: <QuantExperimentsPage /> },
  { path: '/quant/models', element: <QuantModelsPage /> },
  { path: '/quant/archives', element: <QuantArchivesPage /> },
  // 6 策略中心
  { path: '/strategies', element: <StrategiesListPage /> },
  { path: '/strategies/:strategyId', element: <StrategyDetailPage /> },
  // 7 回测中心
  { path: '/backtests', element: <BacktestsPage /> },
  { path: '/backtests/new', element: <BacktestNewPage /> },
  { path: '/backtests/compare', element: <BacktestComparePage /> },
  { path: '/backtests/:backtestId', element: <BacktestDetailPage /> },
  // 8 投资组合
  { path: '/portfolios', element: <PortfoliosPage /> },
  { path: '/portfolios/:portfolioId', element: <PortfolioDetailPage /> },
  { path: '/portfolios/:portfolioId/rebalance', element: <PortfolioRebalancePage /> },
  // 9 模拟交易
  redirect('/paper', '/paper/accounts'),
  { path: '/paper/accounts', element: <PaperAccountsPage /> },
  { path: '/paper/accounts/:accountId', element: <PaperAccountsPage /> },
  { path: '/paper/orders', element: <PaperOrdersPage /> },
  { path: '/paper/ledger', element: <PaperLedgerPage /> },
  // 10 资讯与舆情
  { path: '/news', element: <NewsPage /> },
  { path: '/news/topics', element: <NewsTopicsPage /> },
  // 11 监控预警
  redirect('/alerts', '/alerts/rules'),
  { path: '/alerts/rules', element: <AlertRulesPage /> },
  { path: '/alerts/history', element: <AlertHistoryPage /> },
  { path: '/alerts/intraday', element: <IntradayMonitorPage /> },
  { path: '/alerts/channels', element: <AlertChannelsPage /> },
  // 12 研究报告
  { path: '/reports', element: <ReportsListPage /> },
  { path: '/reports/:reportId', element: <ReportDetailPage /> },
  // 13 AI 管理
  redirect('/ai-admin', '/ai-admin/models'),
  { path: '/ai-admin/models', element: <AiAdminModelsPage /> },
  { path: '/ai-admin/workflows', element: <WorkflowsPage admin /> },
  { path: '/ai-admin/usage', element: <AiAdminUsagePage /> },
  // 14 数据中心
  redirect('/data', '/data/sources'),
  { path: '/data/sources', element: <DataSourcesPage /> },
  { path: '/data/syncs', element: <DataSyncsPage /> },
  { path: '/data/snapshots', element: <DataSnapshotsPage /> },
  // 15 任务中心
  { path: '/tasks', element: <TasksPage /> },
  { path: '/tasks/schedules', element: <TaskSchedulesPage /> },
  { path: '/tasks/:taskId', element: <TaskDetailPage /> },
  // 16 系统管理
  redirect('/settings', '/settings/members'),
  { path: '/settings/members', element: <SettingsMembersPage /> },
  { path: '/settings/preferences', element: <SettingsPreferencesPage /> },
  { path: '/settings/audit', element: <SettingsAuditPage /> },
  { path: '/settings/backups', element: <SettingsBackupsPage /> },
  { path: '*', element: <NotFoundPage /> },
]

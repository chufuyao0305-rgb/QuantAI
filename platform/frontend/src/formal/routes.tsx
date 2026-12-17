import { NewsTopicsPage, SettingsBackupsPage, TaskSchedulesPage, WorkflowsPage } from './completion'
import { Navigate } from 'react-router-dom'
import type { ReactNode } from 'react'
import { NotFoundPage, SettingsPreferencesPage, WatchlistsPage } from './pages'
import { BacktestComparePage, JointScreensPage, PortfolioRebalancePage, PortfoliosPage } from './pages3'
import { NewsAlertsPage, PaperAccountsPage, TasksPage } from './pages4'
import {
  AiAdminModelsPage,
  AiAdminUsagePage,
  AiNewPage,
  AiRunsPage,
  BacktestsPage,
  DataSourcesPage,
  QuantExperimentsPage,
  QuantModelsPage,
  ScreeningRulesPage,
  SettingsAuditPage,
  SettingsMembersPage,
} from './pages2'
import {
  AiRunDetailPage,
  BacktestDetailPage,
  BacktestNewPage,
  DashboardPage,
  DataSnapshotsPage,
  DataSyncsPage,
  MarketQuotesPage,
  PaperLedgerPage,
  PaperOrdersPage,
  PortfolioDetailPage,
  QuantDatasetsTablePage,
  QuantFactorsPage,
  ReportDetailPage,
  ReportsListPage,
  StrategiesListPage,
  ScreenRunDetailPage,
  StockDetailPage,
  StrategyDetailPage,
  TaskDetailPage,
} from './extra'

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
  redirect('/ai-research', '/ai-research/new'),
  { path: '/ai-research/new', element: <AiNewPage /> },
  { path: '/ai-research/runs', element: <AiRunsPage /> },
  { path: '/ai-research/runs/:analysisId', element: <AiRunDetailPage /> },
  { path: '/ai-research/workflows', element: <WorkflowsPage /> },
  // 5 量化研究中心
  redirect('/quant', '/quant/datasets'),
  { path: '/quant/datasets', element: <QuantDatasetsTablePage /> },
  { path: '/quant/factors', element: <QuantFactorsPage /> },
  { path: '/quant/experiments', element: <QuantExperimentsPage /> },
  { path: '/quant/models', element: <QuantModelsPage /> },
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
  { path: '/news', element: <NewsAlertsPage /> },
  { path: '/news/topics', element: <NewsTopicsPage /> },
  // 11 监控预警
  redirect('/alerts', '/alerts/rules'),
  { path: '/alerts/rules', element: <NewsAlertsPage /> },
  { path: '/alerts/history', element: <NewsAlertsPage /> },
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

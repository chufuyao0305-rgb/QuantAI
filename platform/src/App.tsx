import { useEffect } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { App as AntApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import enUS from 'antd/locale/en_US'
import { useTranslation } from 'react-i18next'
import AppLayout from '@/layout/AppLayout'
import { getAntdTheme, applyTheme } from '@/theme/tokens'
import { useAppStore } from '@/store/app'
import Dashboard from '@/pages/Dashboard'
import MarketQuotes from '@/pages/market/MarketQuotes'
import Watchlists from '@/pages/market/Watchlists'
import StockDetail from '@/pages/market/StockDetail'
import ScreeningRules from '@/pages/screening/ScreeningRules'
import ScreeningJoint from '@/pages/screening/ScreeningJoint'
import ScreenRunDetail from '@/pages/screening/ScreenRunDetail'
import AiNew from '@/pages/ai/AiNew'
import AiRuns from '@/pages/ai/AiRuns'
import AiRunDetail from '@/pages/ai/AiRunDetail'
import AiWorkflows from '@/pages/ai/AiWorkflows'
import QuantDatasets from '@/pages/quant/QuantDatasets'
import QuantFactors from '@/pages/quant/QuantFactors'
import QuantExperiments from '@/pages/quant/QuantExperiments'
import QuantModels from '@/pages/quant/QuantModels'
import StrategyList from '@/pages/strategy/StrategyList'
import StrategyDetail from '@/pages/strategy/StrategyDetail'
import BacktestList from '@/pages/backtest/BacktestList'
import BacktestNew from '@/pages/backtest/BacktestNew'
import BacktestDetail from '@/pages/backtest/BacktestDetail'
import BacktestCompare from '@/pages/backtest/BacktestCompare'
import PortfolioList from '@/pages/portfolio/PortfolioList'
import PortfolioDetail from '@/pages/portfolio/PortfolioDetail'
import PortfolioRebalance from '@/pages/portfolio/PortfolioRebalance'
import PaperAccounts from '@/pages/paper/PaperAccounts'
import PaperOrders from '@/pages/paper/PaperOrders'
import PaperLedger from '@/pages/paper/PaperLedger'
import NewsFeed from '@/pages/news/NewsFeed'
import NewsTopics from '@/pages/news/NewsTopics'
import AlertRules from '@/pages/alerts/AlertRules'
import AlertHistory from '@/pages/alerts/AlertHistory'
import ReportList from '@/pages/reports/ReportList'
import ReportDetail from '@/pages/reports/ReportDetail'
import AiAdminModels from '@/pages/aiadmin/AiAdminModels'
import AiAdminWorkflows from '@/pages/aiadmin/AiAdminWorkflows'
import AiAdminUsage from '@/pages/aiadmin/AiAdminUsage'
import DataSources from '@/pages/data/DataSources'
import DataSyncs from '@/pages/data/DataSyncs'
import DataSnapshots from '@/pages/data/DataSnapshots'
import TaskList from '@/pages/tasks/TaskList'
import TaskDetail from '@/pages/tasks/TaskDetail'
import TaskSchedules from '@/pages/tasks/TaskSchedules'
import SettingsMembers from '@/pages/settings/SettingsMembers'
import SettingsPreferences from '@/pages/settings/SettingsPreferences'
import SettingsAudit from '@/pages/settings/SettingsAudit'
import SettingsBackups from '@/pages/settings/SettingsBackups'
import NotFound from '@/pages/NotFound'

export default function App() {
  const { i18n } = useTranslation()
  const prefs = useAppStore((s) => s.prefs)

  useEffect(() => {
    applyTheme(prefs.theme, prefs.colorConvention)
  }, [prefs.theme, prefs.colorConvention])

  useEffect(() => {
    if (i18n.language !== prefs.locale) void i18n.changeLanguage(prefs.locale)
  }, [prefs.locale, i18n])

  return (
    <ConfigProvider
      locale={prefs.locale === 'zh-CN' ? zhCN : enUS}
      theme={getAntdTheme(prefs.theme, prefs.colorConvention)}
    >
      <AntApp>
        <BrowserRouter>
          <Routes>
            <Route element={<AppLayout />}>
              <Route index element={<Navigate to="/dashboard" replace />} />
              <Route path="/dashboard" element={<Dashboard />} />
              <Route path="/market" element={<Navigate to="/market/quotes" replace />} />
              <Route path="/market/quotes" element={<MarketQuotes />} />
              <Route path="/market/watchlists" element={<Watchlists />} />
              <Route path="/stocks/:instrumentId" element={<StockDetail />} />
              <Route path="/screening" element={<Navigate to="/screening/rules" replace />} />
              <Route path="/screening/rules" element={<ScreeningRules />} />
              <Route path="/screening/joint" element={<ScreeningJoint />} />
              <Route path="/screening/runs/:runId" element={<ScreenRunDetail />} />
              <Route path="/ai-research" element={<Navigate to="/ai-research/new" replace />} />
              <Route path="/ai-research/new" element={<AiNew />} />
              <Route path="/ai-research/runs" element={<AiRuns />} />
              <Route path="/ai-research/runs/:analysisId" element={<AiRunDetail />} />
              <Route path="/ai-research/workflows" element={<AiWorkflows />} />
              <Route path="/quant" element={<Navigate to="/quant/datasets" replace />} />
              <Route path="/quant/datasets" element={<QuantDatasets />} />
              <Route path="/quant/factors" element={<QuantFactors />} />
              <Route path="/quant/experiments" element={<QuantExperiments />} />
              <Route path="/quant/models" element={<QuantModels />} />
              <Route path="/strategies" element={<StrategyList />} />
              <Route path="/strategies/:strategyId" element={<StrategyDetail />} />
              <Route path="/backtests" element={<BacktestList />} />
              <Route path="/backtests/new" element={<BacktestNew />} />
              <Route path="/backtests/compare" element={<BacktestCompare />} />
              <Route path="/backtests/:backtestId" element={<BacktestDetail />} />
              <Route path="/portfolios" element={<PortfolioList />} />
              <Route path="/portfolios/:portfolioId" element={<PortfolioDetail />} />
              <Route path="/portfolios/:portfolioId/rebalance" element={<PortfolioRebalance />} />
              <Route path="/paper" element={<Navigate to="/paper/accounts" replace />} />
              <Route path="/paper/accounts" element={<PaperAccounts />} />
              <Route path="/paper/accounts/:accountId" element={<PaperAccounts />} />
              <Route path="/paper/orders" element={<PaperOrders />} />
              <Route path="/paper/ledger" element={<PaperLedger />} />
              <Route path="/news" element={<NewsFeed />} />
              <Route path="/news/topics" element={<NewsTopics />} />
              <Route path="/alerts" element={<Navigate to="/alerts/rules" replace />} />
              <Route path="/alerts/rules" element={<AlertRules />} />
              <Route path="/alerts/history" element={<AlertHistory />} />
              <Route path="/reports" element={<ReportList />} />
              <Route path="/reports/:reportId" element={<ReportDetail />} />
              <Route path="/ai-admin" element={<Navigate to="/ai-admin/models" replace />} />
              <Route path="/ai-admin/models" element={<AiAdminModels />} />
              <Route path="/ai-admin/workflows" element={<AiAdminWorkflows />} />
              <Route path="/ai-admin/usage" element={<AiAdminUsage />} />
              <Route path="/data" element={<Navigate to="/data/sources" replace />} />
              <Route path="/data/sources" element={<DataSources />} />
              <Route path="/data/syncs" element={<DataSyncs />} />
              <Route path="/data/snapshots" element={<DataSnapshots />} />
              <Route path="/tasks" element={<TaskList />} />
              <Route path="/tasks/schedules" element={<TaskSchedules />} />
              <Route path="/tasks/:taskId" element={<TaskDetail />} />
              <Route path="/settings" element={<Navigate to="/settings/members" replace />} />
              <Route path="/settings/members" element={<SettingsMembers />} />
              <Route path="/settings/preferences" element={<SettingsPreferences />} />
              <Route path="/settings/audit" element={<SettingsAudit />} />
              <Route path="/settings/backups" element={<SettingsBackups />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AntApp>
    </ConfigProvider>
  )
}

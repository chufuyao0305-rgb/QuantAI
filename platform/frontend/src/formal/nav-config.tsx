import { useMemo } from 'react'
import type { MenuProps } from 'antd'
import {
  AppstoreOutlined,
  BarChartOutlined,
  BellOutlined,
  CloudServerOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  FundOutlined,
  GlobalOutlined,
  LineChartOutlined,
  RobotOutlined,
  SettingOutlined,
  SlidersOutlined,
  SwapOutlined,
  TagsOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import { useTranslation } from 'react-i18next'

export function useMenus(): MenuProps['items'] {
  const { t } = useTranslation('translation')
  return useMemo<MenuProps['items']>(
    () => [
      { key: '/dashboard', icon: <AppstoreOutlined />, label: t('nav.dashboard') },
      {
        key: 'market',
        icon: <LineChartOutlined />,
        label: t('nav.market'),
        children: [
          { key: '/market/quotes', label: t('nav.marketQuotes') },
          { key: '/market/watchlists', label: t('nav.marketWatchlists') },
        ],
      },
      {
        key: 'screening',
        icon: <FundOutlined />,
        label: t('nav.screening'),
        children: [
          { key: '/screening/rules', label: t('nav.screeningRules') },
          { key: '/screening/joint', label: t('nav.screeningJoint') },
        ],
      },
      {
        key: 'ai-research',
        icon: <RobotOutlined />,
        label: t('nav.aiResearch'),
        children: [
          { key: '/ai-research/new', label: t('nav.aiNew') },
          { key: '/ai-research/runs', label: t('nav.aiRuns') },
          { key: '/ai-research/workflows', label: t('nav.aiWorkflows') },
        ],
      },
      {
        key: 'quant',
        icon: <ExperimentOutlined />,
        label: t('nav.quant'),
        children: [
          { key: '/quant/datasets', label: t('nav.quantDatasets') },
          { key: '/quant/factors', label: t('nav.quantFactors') },
          { key: '/quant/experiments', label: t('nav.quantExperiments') },
          { key: '/quant/models', label: t('nav.quantModels') },
        ],
      },
      { key: '/strategies', icon: <SlidersOutlined />, label: t('nav.strategies') },
      {
        key: 'backtests',
        icon: <BarChartOutlined />,
        label: t('nav.backtests'),
        children: [
          { key: '/backtests', label: t('nav.backtests') },
          { key: '/backtests/new', label: t('nav.backtestsNew') },
          { key: '/backtests/compare', label: t('nav.backtestsCompare') },
        ],
      },
      { key: '/portfolios', icon: <SwapOutlined />, label: t('nav.portfolios') },
      {
        key: 'paper',
        icon: <ThunderboltOutlined />,
        label: t('nav.paper'),
        children: [
          { key: '/paper/accounts', label: t('nav.paperAccounts') },
          { key: '/paper/orders', label: t('nav.paperOrders') },
          { key: '/paper/ledger', label: t('nav.paperLedger') },
        ],
      },
      {
        key: 'news',
        icon: <GlobalOutlined />,
        label: t('nav.news'),
        children: [
          { key: '/news', label: t('nav.news') },
          { key: '/news/topics', label: t('nav.newsTopics') },
        ],
      },
      {
        key: 'alerts',
        icon: <BellOutlined />,
        label: t('nav.alerts'),
        children: [
          { key: '/alerts/rules', label: t('nav.alertsRules') },
          { key: '/alerts/history', label: t('nav.alertsHistory') },
        ],
      },
      { key: '/reports', icon: <FileTextOutlined />, label: t('nav.reports') },
      {
        key: 'ai-admin',
        icon: <TagsOutlined />,
        label: t('nav.aiAdmin'),
        children: [
          { key: '/ai-admin/models', label: t('nav.aiAdminModels') },
          { key: '/ai-admin/workflows', label: t('nav.aiAdminWorkflows') },
          { key: '/ai-admin/usage', label: t('nav.aiAdminUsage') },
        ],
      },
      {
        key: 'data',
        icon: <DatabaseOutlined />,
        label: t('nav.data'),
        children: [
          { key: '/data/sources', label: t('nav.dataSources') },
          { key: '/data/syncs', label: t('nav.dataSyncs') },
          { key: '/data/snapshots', label: t('nav.dataSnapshots') },
        ],
      },
      {
        key: 'tasks',
        icon: <CloudServerOutlined />,
        label: t('nav.tasks'),
        children: [
          { key: '/tasks', label: t('nav.tasks') },
          { key: '/tasks/schedules', label: t('nav.tasksSchedules') },
        ],
      },
      {
        key: 'settings',
        icon: <SettingOutlined />,
        label: t('nav.settings'),
        children: [
          { key: '/settings/members', label: t('nav.settingsMembers') },
          { key: '/settings/preferences', label: t('nav.settingsPreferences') },
          { key: '/settings/audit', label: t('nav.settingsAudit') },
          { key: '/settings/backups', label: t('nav.settingsBackups') },
        ],
      },
    ],
    [t],
  )
}

export function flattenKeys(items: MenuProps['items']): string[] {
  const flat: string[] = []
  const walk = (list: MenuProps['items']) => {
    list?.forEach((item) => {
      if (!item) return
      const anyItem = item as { key?: string; children?: MenuProps['items'] }
      if (anyItem.key && anyItem.key.startsWith('/')) flat.push(anyItem.key)
      if (anyItem.children) walk(anyItem.children)
    })
  }
  walk(items)
  return flat
}

export function openParentsOf(path: string): string[] {
  if (path.startsWith('/market')) return ['market']
  if (path.startsWith('/screening')) return ['screening']
  if (path.startsWith('/ai-research')) return ['ai-research']
  if (path.startsWith('/quant')) return ['quant']
  if (path.startsWith('/backtests')) return ['backtests']
  if (path.startsWith('/paper')) return ['paper']
  if (path.startsWith('/news')) return ['news']
  if (path.startsWith('/alerts')) return ['alerts']
  if (path.startsWith('/ai-admin')) return ['ai-admin']
  if (path.startsWith('/data')) return ['data']
  if (path.startsWith('/tasks')) return ['tasks']
  if (path.startsWith('/settings')) return ['settings']
  return []
}

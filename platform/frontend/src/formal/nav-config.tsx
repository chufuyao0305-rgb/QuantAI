import { useMemo } from 'react'
import type { ReactNode } from 'react'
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
import { useFormal } from './context'

type NavNode = {
  key: string
  icon?: ReactNode
  label: string
  /** If set, item is visible when user holds ANY of these permissions. */
  anyOf?: string[]
  children?: NavNode[]
}

export function useMenus(): MenuProps['items'] {
  const { t } = useTranslation('translation')
  const { can } = useFormal()

  return useMemo<MenuProps['items']>(() => {
    const raw: NavNode[] = [
      { key: '/dashboard', icon: <AppstoreOutlined />, label: t('nav.dashboard') },
      {
        key: 'market',
        icon: <LineChartOutlined />,
        label: t('nav.market'),
        children: [
          { key: '/market/quotes', label: t('nav.marketQuotes'), anyOf: ['market.read', 'snapshots.manage'] },
          { key: '/market/watchlists', label: t('nav.marketWatchlists'), anyOf: ['market.read', 'snapshots.manage'] },
        ],
      },
      {
        key: 'screening',
        icon: <FundOutlined />,
        label: t('nav.screening'),
        children: [
          { key: '/screening/rules', label: t('nav.screeningRules'), anyOf: ['screens.submit'] },
          { key: '/screening/joint', label: t('nav.screeningJoint'), anyOf: ['joint.manage', 'joint.mapping.manage'] },
        ],
      },
      {
        key: 'ai-research',
        icon: <RobotOutlined />,
        label: t('nav.aiResearch'),
        children: [
          { key: '/ai-research/desk', label: t('nav.aiDesk'), anyOf: ['analyses.submit'] },
          { key: '/ai-research/new', label: t('nav.aiNew'), anyOf: ['analyses.submit'] },
          { key: '/ai-research/compare', label: t('nav.aiCompare'), anyOf: ['analyses.submit'] },
          { key: '/ai-research/archive', label: t('nav.aiArchive'), anyOf: ['analyses.submit'] },
          { key: '/ai-research/tracking', label: t('nav.aiTracking'), anyOf: ['analyses.submit'] },
          { key: '/ai-research/runs', label: t('nav.aiRuns'), anyOf: ['analyses.submit'] },
          { key: '/ai-research/workflows', label: t('nav.aiWorkflows'), anyOf: ['models.read', 'models.manage'] },
        ],
      },
      {
        key: 'quant',
        icon: <ExperimentOutlined />,
        label: t('nav.quant'),
        children: [
          { key: '/quant/home', label: t('nav.quantHome'), anyOf: ['datasets.read', 'datasets.manage', 'trainings.submit', 'ml_models.read', 'ml_predictions.read'] },
          { key: '/quant/datasets', label: t('nav.quantData'), anyOf: ['datasets.read', 'datasets.manage'] },
          { key: '/quant/factors', label: t('nav.quantFactors'), anyOf: ['datasets.read', 'datasets.manage'] },
          { key: '/quant/experiments', label: t('nav.quantStudies'), anyOf: ['trainings.submit'] },
          { key: '/quant/models', label: t('nav.quantRegistry'), anyOf: ['ml_models.read'] },
          { key: '/quant/signals', label: t('nav.quantSignals'), anyOf: ['ml_predictions.read'] },
          { key: '/quant/archives', label: t('nav.quantArchives'), anyOf: ['ml_models.read'] },
        ],
      },
      { key: '/strategies', icon: <SlidersOutlined />, label: t('nav.strategies'), anyOf: ['strategies.read', 'strategies.manage'] },
      {
        key: 'backtests',
        icon: <BarChartOutlined />,
        label: t('nav.backtests'),
        children: [
          { key: '/backtests', label: t('nav.backtests'), anyOf: ['backtests.submit'] },
          { key: '/backtests/new', label: t('nav.backtestsNew'), anyOf: ['backtests.submit'] },
          { key: '/backtests/compare', label: t('nav.backtestsCompare'), anyOf: ['comparisons.manage'] },
        ],
      },
      { key: '/portfolios', icon: <SwapOutlined />, label: t('nav.portfolios'), anyOf: ['portfolios.manage'] },
      {
        key: 'paper',
        icon: <ThunderboltOutlined />,
        label: t('nav.paper'),
        children: [
          { key: '/paper/accounts', label: t('nav.paperAccounts'), anyOf: ['paper.manage', 'paper.rules.manage'] },
          { key: '/paper/orders', label: t('nav.paperOrders'), anyOf: ['paper.manage'] },
          { key: '/paper/ledger', label: t('nav.paperLedger'), anyOf: ['paper.manage'] },
        ],
      },
      {
        key: 'news',
        icon: <GlobalOutlined />,
        label: t('nav.news'),
        children: [
          { key: '/news', label: t('nav.news'), anyOf: ['news.manage'] },
          { key: '/news/topics', label: t('nav.newsTopics'), anyOf: ['news.manage'] },
        ],
      },
      {
        key: 'alerts',
        icon: <BellOutlined />,
        label: t('nav.alerts'),
        children: [
          { key: '/alerts/rules', label: t('nav.alertsRules'), anyOf: ['alerts.manage'] },
          { key: '/alerts/history', label: t('nav.alertsHistory'), anyOf: ['alerts.manage'] },
          { key: '/alerts/intraday', label: t('nav.alertsIntraday'), anyOf: ['strategies.read'] },
          { key: '/alerts/channels', label: t('nav.alertsChannels'), anyOf: ['alerts.manage'] },
        ],
      },
      { key: '/reports', icon: <FileTextOutlined />, label: t('nav.reports'), anyOf: ['models.read', 'analyses.submit'] },
      {
        key: 'ai-admin',
        icon: <TagsOutlined />,
        label: t('nav.aiAdmin'),
        children: [
          { key: '/ai-admin/models', label: t('nav.aiAdminModels'), anyOf: ['models.read', 'models.manage'] },
          { key: '/ai-admin/workflows', label: t('nav.aiAdminWorkflows'), anyOf: ['models.read', 'models.manage'] },
          { key: '/ai-admin/usage', label: t('nav.aiAdminUsage'), anyOf: ['budgets.read', 'budgets.manage'] },
        ],
      },
      {
        key: 'data',
        icon: <DatabaseOutlined />,
        label: t('nav.data'),
        children: [
          { key: '/data/sources', label: t('nav.dataSources'), anyOf: ['snapshots.manage', 'pit.manage'] },
          { key: '/data/syncs', label: t('nav.dataSyncs'), anyOf: ['snapshots.manage', 'pit.manage'] },
          { key: '/data/snapshots', label: t('nav.dataSnapshots'), anyOf: ['snapshots.manage', 'pit.manage'] },
        ],
      },
      {
        key: 'tasks',
        icon: <CloudServerOutlined />,
        label: t('nav.tasks'),
        children: [
          { key: '/tasks', label: t('nav.tasks'), anyOf: ['audit.summary'] },
          { key: '/tasks/schedules', label: t('nav.tasksSchedules'), anyOf: ['audit.summary'] },
        ],
      },
      {
        key: 'settings',
        icon: <SettingOutlined />,
        label: t('nav.settings'),
        children: [
          { key: '/settings/members', label: t('nav.settingsMembers'), anyOf: ['members.manage'] },
          { key: '/settings/preferences', label: t('nav.settingsPreferences') },
          { key: '/settings/audit', label: t('nav.settingsAudit'), anyOf: ['audit.read'] },
          { key: '/settings/backups', label: t('nav.settingsBackups'), anyOf: ['members.manage'] },
        ],
      },
    ]

    const allowed = (node: NavNode) => !node.anyOf || node.anyOf.some((p) => can(p))
    const filterNodes = (nodes: NavNode[]): MenuProps['items'] => {
      const out: NonNullable<MenuProps['items']> = []
      for (const node of nodes) {
        if (!allowed(node)) continue
        if (node.children) {
          const kids = filterNodes(node.children)
          if (kids && kids.length > 0) {
            out.push({ key: node.key, icon: node.icon, label: node.label, children: kids })
          }
        } else {
          out.push({ key: node.key, icon: node.icon, label: node.label })
        }
      }
      return out
    }
    return filterNodes(raw)
  }, [t, can])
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

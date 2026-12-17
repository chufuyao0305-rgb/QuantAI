import { useEffect, useMemo, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { AutoComplete, Button, Menu, Popconfirm, Segmented, Select, Tooltip } from 'antd'
import type { MenuProps } from 'antd'
import {
  AppstoreOutlined,
  BarChartOutlined,
  BellOutlined,
  BgColorsOutlined,
  CloudServerOutlined,
  DatabaseOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  FundOutlined,
  GlobalOutlined,
  LineChartOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MoonOutlined,
  RobotOutlined,
  SettingOutlined,
  SlidersOutlined,
  SunOutlined,
  SwapOutlined,
  TagsOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'

function useMenus(): MenuProps['items'] {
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

function flattenKeys(items: MenuProps['items']): string[] {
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

function openParentsOf(path: string): string[] {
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


function InstrumentSearch() {
  const { api, onExpired, can } = useFormal()
  const { t: tf } = useTranslation('formal')
  const navigate = useNavigate()
  const [value, setValue] = useState('')
  const [options, setOptions] = useState<{ value: string; label: string }[]>([])
  const [loading, setLoading] = useState(false)
  const allowed = can('snapshots.manage')

  useEffect(() => {
    if (!allowed || !value.trim()) {
      setOptions([])
      setLoading(false)
      return
    }
    let stale = false
    setLoading(true)
    const timer = setTimeout(() => {
      api<{ items: { instrument_id: string; local_symbol: string; market: string; currency: string }[] }>(
        'instruments?query=' + encodeURIComponent(value.trim()),
      )
        .then((res) => {
          if (stale) return
          setOptions(
            res.items.map((item) => ({
              value: item.instrument_id,
              label: `${item.local_symbol} · ${item.market} · ${item.currency}`,
            })),
          )
          setLoading(false)
        })
        .catch((reason) => {
          if (stale) return
          if (reason === 'expired') onExpired()
          setOptions([])
          setLoading(false)
        })
    }, 250)
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [value, allowed, api, onExpired])

  if (!allowed) return null
  return (
    <AutoComplete
      size="small"
      value={value}
      options={options}
      allowClear
      style={{ width: 210 }}
      placeholder={tf('ui.searchStock')}
      aria-label={tf('ui.searchStock')}
      data-testid="instrument-search"
      notFoundContent={loading ? <span className="qa-dim">…</span> : null}
      onSearch={(text) => setValue(text)}
      onSelect={(id: string) => {
        setValue('')
        setOptions([])
        navigate('/stocks/' + id)
      }}
    />
  )
}

export function FormalShell() {
  const { t } = useTranslation()
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const ctx = useFormal()
  const { prefs, setPrefs, session, space, role, busy, switchWorkspace, logout } = ctx
  const location = useLocation()
  const navigate = useNavigate()
  const menus = useMenus()
  const [collapsed, setCollapsed] = useState(false)
  const [openKeys, setOpenKeys] = useState<string[]>(() => openParentsOf(location.hash.replace(/^#/, '') || '/dashboard'))

  const path = location.pathname
  const selectedKey = useMemo(() => {
    const flat = flattenKeys(menus)
    const exact = flat.find((k) => k === path)
    if (exact) return exact
    const prefix = flat
      .filter((k) => path.startsWith(k))
      .sort((a, b) => b.length - a.length)[0]
    if (prefix) return prefix
    if (path.startsWith('/stocks')) return '/market/quotes'
    if (path.startsWith('/screening/runs')) return '/screening/rules'
    if (path.startsWith('/ai-research/runs')) return '/ai-research/runs'
    if (path.startsWith('/strategies')) return '/strategies'
    if (path.startsWith('/portfolios')) return '/portfolios'
    if (path.startsWith('/reports')) return '/reports'
    if (path.startsWith('/tasks')) return '/tasks'
    if (path.startsWith('/backtests')) return '/backtests'
    if (path.startsWith('/paper')) return '/paper/accounts'
    return '/dashboard'
  }, [path, menus])

  return (
    <div className="qa-app">
      <aside className={`qa-sider${collapsed ? ' collapsed' : ''}`}>
        <div className="qa-brand">
          <div className="qa-brand-mark">Q</div>
          {!collapsed ? (
            <div style={{ minWidth: 0 }}>
              <div className="qa-brand-text">QuantAI</div>
              <div className="qa-brand-sub">{tf('ui.siderFooter')}</div>
            </div>
          ) : null}
        </div>
        <nav className="qa-nav">
          <Menu
            mode="inline"
            inlineIndent={14}
            items={menus}
            selectedKeys={[selectedKey]}
            openKeys={openKeys}
            onOpenChange={(keys) => setOpenKeys(keys as string[])}
            onClick={({ key }) => {
              if (key.startsWith('/')) navigate(key)
            }}
            data-testid="main-nav"
          />
        </nav>
        <div className="qa-sider-footer">
          <span className="qa-dot live" />
          {collapsed ? 'Q' : tf('ui.siderFooter')}
        </div>
      </aside>

      <div className="qa-main">
        <header className="qa-header">
          <Button
            type="text"
            size="small"
            icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={() => setCollapsed((v) => !v)}
            aria-label="collapse"
            data-testid="button-collapse"
          />
          <span className="formal-workspace-name">{session.workspaces.find((w) => w.id === space)?.name}</span>
          <Select
            size="small"
            style={{ width: 180 }}
            value={space}
            disabled={busy}
            onChange={(id) => switchWorkspace(id)}
            aria-label={t('current')}
            options={session.workspaces.map((w) => ({ value: w.id, label: w.name }))}
          />
          <div style={{ flex: 1 }} />
          <InstrumentSearch />
          <Tooltip title={tf('ui.taskCenter')}>
            <Button type="text" size="small" icon={<CloudServerOutlined />} onClick={() => navigate('/tasks')} data-testid="button-task-center" />
          </Tooltip>
          <Segmented
            size="small"
            value={prefs.locale}
            onChange={(value) => setPrefs({ locale: value as 'zh' | 'en' })}
            options={[
              { label: '中', value: 'zh' },
              { label: 'EN', value: 'en' },
            ]}
            data-testid="switch-locale"
          />
          <Tooltip title={tf('ui.prefHasTheme')}>
            <Button
              type="text"
              size="small"
              icon={prefs.theme === 'dark' ? <MoonOutlined /> : <SunOutlined />}
              onClick={() => setPrefs({ theme: prefs.theme === 'dark' ? 'light' : 'dark' })}
              data-testid="button-theme"
            />
          </Tooltip>
          <Tooltip title={tf('ui.prefHasConvention')}>
            <Button
              type="text"
              size="small"
              icon={<BgColorsOutlined />}
              onClick={() => setPrefs({ convention: prefs.convention === 'cn' ? 'intl' : 'cn' })}
              data-testid="button-convention"
            />
          </Tooltip>
          <span className="formal-user" data-testid="current-user">
            {session.user.login} · {t(role)}
          </span>
          <Button size="small" disabled={busy} onClick={() => logout(false)}>
            {t('exit')}
          </Button>
          <Popconfirm title={t('exitAllAsk')} okText={t('confirmExit')} cancelText={t('keepSession')} onConfirm={() => logout(true)}>
            <Button size="small" disabled={busy}>
              {t('exitAll')}
            </Button>
          </Popconfirm>
          <Button
            type="link"
            size="small"
            onClick={() => navigate('/settings/preferences')}
            aria-label={tn('nav.settingsPreferences')}
          >
            {prefs.locale === 'zh' ? '偏好' : 'Prefs'}
          </Button>
        </header>
        <main
          className={`qa-content ${prefs.density === 'comfortable' ? 'comfortable' : 'dense'}`}
          data-testid="page-content"
        >
          <div key={space} className="formal-outlet">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  )
}

import { useEffect, useMemo, useState } from 'react'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { Badge, Button, Dropdown, Input, Menu, Select, Segmented, Tooltip, message } from 'antd'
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
  SearchOutlined,
  SettingOutlined,
  SlidersOutlined,
  SunOutlined,
  SwapOutlined,
  TagsOutlined,
  ThunderboltOutlined,
  MoreOutlined,
} from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { DemoStrip } from '@/components/common'
import { searchInstruments } from '@/mock/derive'
import { fmtNum, fmtPct, signedClass, dirGlyph } from '@/utils/format'

function useMenus(): MenuProps['items'] {
  const { t } = useTranslation()
  return [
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
  ]
}

function GlobalSearch() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const [value, setValue] = useState('')
  const hits = useMemo(() => (value ? searchInstruments(db, value, 6) : []), [db, value])

  return (
    <div style={{ position: 'relative', width: 300 }}>
      <Input
        data-testid="global-search"
        size="small"
        allowClear
        prefix={<SearchOutlined style={{ color: 'var(--qa-text-3)' }} />}
        placeholder={t('header.searchPlaceholder')}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onPressEnter={() => {
          if (hits[0]) {
            navigate(`/stocks/${hits[0].instrument.id}`)
            setValue('')
          }
        }}
      />
      {value ? (
        <div
          className="qa-panel"
          style={{ position: 'absolute', top: 34, left: 0, right: 0, zIndex: 40, padding: 4, maxHeight: 300, overflow: 'auto' }}
          data-testid="search-results"
        >
          {hits.length === 0 ? (
            <div className="qa-small qa-dim" style={{ padding: '8px 10px' }}>
              {t('header.noResult')}
            </div>
          ) : (
            hits.map((hit) => (
              <div
                key={hit.instrument.id}
                className="qa-search-hit"
                data-testid={`search-hit-${hit.instrument.symbol}`}
                onClick={() => {
                  navigate(`/stocks/${hit.instrument.id}`)
                  setValue('')
                }}
              >
                <div style={{ minWidth: 0 }}>
                  <div className="qa-small" style={{ fontWeight: 600 }}>
                    {locale === 'zh-CN' ? hit.instrument.nameZh : hit.instrument.nameEn}
                    <span className="qa-dim" style={{ marginLeft: 6, fontWeight: 400 }}>
                      {hit.instrument.symbol} · {hit.instrument.exchange}
                    </span>
                  </div>
                  <div className="qa-dim" style={{ fontSize: 10.5 }}>
                    {locale === 'zh-CN' ? hit.instrument.industryZh : hit.instrument.industry}
                  </div>
                </div>
                {hit.quote ? (
                  <div className={`qa-num qa-small ${signedClass(hit.quote.changePct)}`}>
                    {hit.quote.price} {dirGlyph(hit.quote.changePct)} {fmtPct(hit.quote.changePct)}
                  </div>
                ) : null}
              </div>
            ))
          )}
        </div>
      ) : null}
    </div>
  )
}

export default function AppLayout() {
  const { t } = useTranslation()
  const location = useLocation()
  const navigate = useNavigate()
  const menus = useMenus()
  const prefs = useAppStore((s) => s.prefs)
  const setPrefs = useAppStore((s) => s.setPrefs)
  const setFailNext = useAppStore((s) => s.setFailNext)
  const failNext = useAppStore((s) => s.failNextRequest)
  const resetDemo = useAppStore((s) => s.resetDemo)
  const tick = useAppStore((s) => s.tick)
  const activeTasks = useAppStore((s) => s.db.tasks.filter((x) => x.status === 'running' || x.status === 'queued').length)
  const members = useAppStore((s) => s.db.members)
  const currentUserId = useAppStore((s) => s.currentUserId)
  const setCurrentUserId = useAppStore((s) => s.setCurrentUserId)
  const [collapsed, setCollapsed] = useState(false)

  useEffect(() => {
    const timer = window.setInterval(() => tick(), 1100)
    return () => window.clearInterval(timer)
  }, [tick])

  const selectedKey = useMemo(() => {
    const path = location.pathname
    const flat: string[] = []
    const walk = (items: MenuProps['items']) => {
      items?.forEach((item) => {
        if (!item) return
        const anyItem = item as { key?: string; children?: MenuProps['items'] }
        if (anyItem.key && anyItem.key.startsWith('/')) flat.push(anyItem.key)
        if (anyItem.children) walk(anyItem.children)
      })
    }
    walk(menus)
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
  }, [location.pathname, menus])

  const defaultOpen = useMemo(() => ['market', 'screening', 'ai-research'], [])

  const demoMenu: MenuProps['items'] = [
    {
      key: 'fail',
      label: (
        <div style={{ minWidth: 240 }} data-testid="demo-fail-next">
          <div style={{ fontWeight: 600 }}>{t('header.failNext')}</div>
          <div className="qa-dim" style={{ fontSize: 11, whiteSpace: 'normal' }}>
            {t('header.failNextHint')}
          </div>
        </div>
      ),
      onClick: () => {
        setFailNext(!failNext)
        message.info(failNext ? t('common.off') : t('header.failNextOn'))
      },
    },
    { type: 'divider' },
    {
      key: 'reset',
      danger: true,
      label: t('header.reset'),
      onClick: () => {
        resetDemo()
        message.success(t('header.resetDone'))
        navigate('/dashboard')
      },
    },
  ]

  return (
    <div className="qa-app">
      <aside className={`qa-sider${collapsed ? ' collapsed' : ''}`}>
        <div className="qa-brand">
          <div className="qa-brand-mark">Q</div>
          {!collapsed ? (
            <div style={{ minWidth: 0 }}>
              <div className="qa-brand-text">QuantAI</div>
              <div className="qa-brand-sub">prototype</div>
            </div>
          ) : null}
        </div>
        <nav className="qa-nav">
          <Menu
            mode="inline"
            inlineIndent={14}
            items={menus}
            selectedKeys={[selectedKey]}
            defaultOpenKeys={defaultOpen}
            onClick={({ key }) => {
              if (key.startsWith('/')) navigate(key)
            }}
            data-testid="main-nav"
          />
        </nav>
        <div className="qa-sider-footer">
          <span className="qa-dot warn" />
          {collapsed ? 'proto' : t('header.prototypeBadge')} · Mock
        </div>
      </aside>

      <div className="qa-main">
        <header className="qa-header">
          <Button
            type="text"
            size="small"
            icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            onClick={() => setCollapsed((v) => !v)}
            data-testid="button-collapse"
          />
          <GlobalSearch />
          <div style={{ flex: 1 }} />
          <Tooltip title={t('header.activeTasks')}>
            <Badge count={activeTasks} size="small" offset={[-2, 2]}>
              <Button
                type="text"
                size="small"
                icon={<CloudServerOutlined />}
                onClick={() => navigate('/tasks')}
                data-testid="button-task-center"
              />
            </Badge>
          </Tooltip>
          <Segmented
            size="small"
            value={prefs.locale}
            onChange={(value) => setPrefs({ locale: value as 'zh-CN' | 'en-US' })}
            options={[
              { label: '中', value: 'zh-CN' },
              { label: 'EN', value: 'en-US' },
            ]}
            data-testid="switch-locale"
          />
          <Tooltip title={t('header.theme')}>
            <Button
              type="text"
              size="small"
              icon={prefs.theme === 'dark' ? <MoonOutlined /> : <SunOutlined />}
              onClick={() => setPrefs({ theme: prefs.theme === 'dark' ? 'light' : 'dark' })}
              data-testid="button-theme"
            />
          </Tooltip>
          <Tooltip title={t('convention.hint')}>
            <Button
              type="text"
              size="small"
              icon={<BgColorsOutlined />}
              onClick={() => setPrefs({ colorConvention: prefs.colorConvention === 'cn' ? 'intl' : 'cn' })}
              data-testid="button-convention"
            />
          </Tooltip>
          <Dropdown menu={{ items: demoMenu }} trigger={['click']} placement="bottomRight">
            <Button size="small" icon={<MoreOutlined />} data-testid="button-demo-tools">
              {t('header.demoTools')}
            </Button>
          </Dropdown>
          <Select
            size="small"
            style={{ width: 132 }}
            value={currentUserId}
            onChange={setCurrentUserId}
            data-testid="select-user"
            options={members.map((m) => ({
              value: m.id,
              label: `${m.name} · ${m.roleId === 'role-readonly' ? t('common.readOnlyTitle') : m.roleId.replace('role-', '')}`,
            }))}
          />
        </header>
        <main className={`qa-content ${prefs.density === 'comfortable' ? 'comfortable' : 'dense'}`} data-testid="page-content">
          <DemoStrip />
          <Outlet />
        </main>
      </div>
    </div>
  )
}

export function NavLink({ to, children }: { to: string; children: React.ReactNode }) {
  return (
    <Link to={to} className="qa-link">
      {children}
    </Link>
  )
}

export function PriceCell({ value, pct }: { value: number; pct: number }) {
  return (
    <div className={`qa-num ${signedClass(pct)}`}>
      <div>{fmtNum(value, 2)}</div>
      <div style={{ fontSize: 10.5 }}>
        {dirGlyph(pct)} {fmtPct(pct)}
      </div>
    </div>
  )
}

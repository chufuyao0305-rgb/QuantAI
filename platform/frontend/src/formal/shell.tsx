import { useEffect, useMemo, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'
import { AutoComplete, Button, Menu, Popconfirm, Segmented, Select, Tooltip } from 'antd'
import {
  BgColorsOutlined,
  CloudServerOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MoonOutlined,
  SunOutlined,
} from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'
import { flattenKeys, openParentsOf, useMenus } from './nav-config'

function InstrumentSearch() {
  const { api, onExpired, can } = useFormal()
  const { t: tf } = useTranslation('formal')
  const navigate = useNavigate()
  const [value, setValue] = useState('')
  const [options, setOptions] = useState<{ value: string; label: string }[]>([])
  const [loading, setLoading] = useState(false)
  const allowed = can('market.read') || can('snapshots.manage')

  useEffect(() => {
    if (!allowed || !value.trim()) {
      setOptions([])
      setLoading(false)
      return
    }
    let stale = false
    setLoading(true)
    const timer = setTimeout(() => {
      api<{ items: { instrument_id: string; local_symbol: string; name?: string; market: string; currency: string }[] }>(
        'instruments?page_size=20&query=' + encodeURIComponent(value.trim()),
      )
        .then((res) => {
          if (stale) return
          setOptions(
            res.items.map((item) => ({
              value: item.instrument_id,
              label: [item.local_symbol, item.name, item.market].filter(Boolean).join(' · '),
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

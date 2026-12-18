import { useCallback, useEffect, useMemo, useState } from 'react'
import { Alert, Button, Card, ConfigProvider, Input, Spin, Typography } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import enUS from 'antd/locale/en_US'
import { useTranslation } from 'react-i18next'
import { HashRouter, Navigate, Route, Routes } from 'react-router-dom'
import { applyTheme, getAntdTheme } from '@/theme/tokens'
import i18n, { defaultLocale } from './i18n'
import { FormalContext } from './context'
import type { Api, FormalContextValue, Prefs, Session } from './context'
import { setDisplayTimezone } from './features/shared'
import { FormalShell } from './shell'
import { formalRoutes } from './routes'

const PREFS_KEY = 'qa.formal.prefs'

const TIMEZONES = new Set(['Asia/Shanghai', 'Asia/Hong_Kong', 'UTC', 'America/New_York', 'Europe/London'])
const RANGES = new Set(['1m', '3m', '6m', '1y'])

function loadPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(PREFS_KEY)
    if (raw) {
      const p = JSON.parse(raw) as Partial<Prefs>
      return {
        theme: p.theme === 'dark' ? 'dark' : 'light',
        locale: p.locale === 'en' ? 'en' : 'zh',
        convention: p.convention === 'intl' ? 'intl' : 'cn',
        timezone: typeof p.timezone === 'string' && TIMEZONES.has(p.timezone) ? p.timezone : 'Asia/Shanghai',
        defaultMarket: 'CN',
        defaultDateRange: typeof p.defaultDateRange === 'string' && RANGES.has(p.defaultDateRange)
          ? (p.defaultDateRange as Prefs['defaultDateRange'])
          : '6m',
        density: p.density === 'comfortable' ? 'comfortable' : 'compact',
      }
    }
  } catch {
    /* Storage may be disabled. */
  }
  return {
    theme: 'light',
    locale: defaultLocale(),
    convention: 'cn',
    timezone: 'Asia/Shanghai',
    defaultMarket: 'CN',
    defaultDateRange: '6m',
    density: 'compact',
  }
}

function savePrefs(prefs: Prefs): void {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs))
    localStorage.setItem('qa.locale', prefs.locale)
  } catch {
    /* Storage may be disabled. */
  }
}

async function api<T>(path: string, body?: object, key?: string, method = 'POST', tag?: string): Promise<T> {
  const options: RequestInit = {}
  if (body) {
    const { csrf } = await api<{ csrf: string }>('auth/csrf')
    options.method = method
    options.headers = { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }
    if (key) options.headers['Idempotency-Key'] = key
    if (tag) options.headers['If-Match'] = '"' + tag + '"'
    if (method !== 'DELETE') options.body = JSON.stringify(body)
  }
  const response = await fetch('/api/v1/' + path, options)
  if (response.status === 204) return undefined as T
  const result = await response.json()
  if (!response.ok) throw result.error?.code
  return result.data
}

export function FormalRoot() {
  const { t } = useTranslation()
  const [prefs, setPrefsState] = useState<Prefs>(loadPrefs)
  const [session, setSession] = useState<Session>()
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const current = session?.workspaces.find((w) => w.id === session.workspace_id)
  // 在渲染阶段同步显示时区，保证子组件首次渲染即使用用户偏好（幂等，仅写入模块变量）。
  setDisplayTimezone(prefs.timezone)

  const setPrefs = useCallback((patch: Partial<Prefs>) => {
    setPrefsState((old) => ({ ...old, ...patch }))
    if (session) {
      void api('user/preferences', patch, undefined, 'PUT').catch(() => {
        /* Fallback to localStorage when offline or unauthenticated. */
      })
    }
  }, [session])

  useEffect(() => {
    if (!session) return
    let active = true
    void api<{ prefs: Partial<Prefs>; synced: boolean }>('user/preferences')
      .then((res) => {
        if (active && res?.synced && res.prefs) {
          setPrefsState((old) => ({ ...old, ...res.prefs }))
        }
      })
      .catch(() => {
        /* Keep localStorage prefs if server sync is unavailable. */
      })
    return () => {
      active = false
    }
  }, [session?.user?.id])

  useEffect(() => {
    savePrefs(prefs)
    applyTheme(prefs.theme, prefs.convention)
    void i18n.changeLanguage(prefs.locale)
    document.documentElement.lang = prefs.locale
    document.title = prefs.locale === 'zh' ? 'QuantAI · AI + 量化投研平台' : 'QuantAI · AI + quant research platform'
  }, [prefs])

  const describe = useCallback(
    (e: unknown) => {
      if (typeof e === 'string' && i18n.exists(e, { ns: 'identity' })) return e
      return 'unavailable'
    },
    [],
  )

  const run = useCallback(
    async (path = 'auth/me', body?: object) => {
      setBusy(true)
      setError('')
      try {
        const next = await api<Session>(path, body)
        if (['auth/login', 'auth/workspace', 'auth/logout', 'auth/logout-all'].includes(path)) {
          try {
            localStorage.setItem('qa.session.changed', crypto.randomUUID())
          } catch {
            /* Storage may be disabled. */
          }
        }
        if (path === 'auth/logout' || path === 'auth/logout-all') {
          setSession(undefined)
          return
        }
        setSession(next)
      } catch (e) {
        if (e === 'expired') setSession(undefined)
        if (!(path === 'auth/me' && e === 'expired')) setError(describe(e))
      } finally {
        setBusy(false)
      }
    },
    [describe],
  )

  useEffect(() => {
    void run()
  }, [run])

  useEffect(() => {
    function changed(event: StorageEvent) {
      // Re-read server authorization instead of trusting any browser-stored identity.
      if (event.key === 'qa.session.changed' && event.storageArea === localStorage) window.location.reload()
    }
    window.addEventListener('storage', changed)
    return () => window.removeEventListener('storage', changed)
  }, [])

  const onExpired = useCallback(() => {
    setSession(undefined)
    setError('expired')
  }, [])

  const value = useMemo<FormalContextValue | undefined>(() => {
    if (!session || !current) return undefined
    const permissions = session.permissions
    return {
      api: api as Api,
      session,
      space: current.id,
      user: session.user.id,
      role: current.role,
      permissions,
      can: (permission?: string) => !permission || permissions.includes(permission),
      onExpired,
      switchWorkspace: (id: string) => {
        void run('auth/workspace', { workspace_id: id })
      },
      logout: (all?: boolean) => {
        void run(all ? 'auth/logout-all' : 'auth/logout', {})
      },
      busy,
      prefs,
      setPrefs,
    }
  }, [session, current, onExpired, busy, prefs, setPrefs, run])

  return (
    <ConfigProvider
      theme={getAntdTheme(prefs.theme, prefs.convention)}
      locale={prefs.locale === 'zh' ? zhCN : enUS}
      button={{ autoInsertSpace: false }}
    >
      {value ? (
        <FormalContext.Provider value={value}>
          <HashRouter>
            <Routes>
              <Route element={<FormalShell />}>
                <Route index element={<Navigate to="/dashboard" replace />} />
                {formalRoutes.map((r) => (
                  <Route key={r.path} path={r.path} element={r.element} />
                ))}
              </Route>
            </Routes>
          </HashRouter>
        </FormalContext.Provider>
      ) : (
        <main className="identity">
          <Card>
            <header>
              <strong>QuantAI</strong>
              <Button type="link" onClick={() => setPrefs({ locale: prefs.locale === 'zh' ? 'en' : 'zh' })}>
                {t('switchLanguage')}
              </Button>
            </header>
            {error && (
              <Alert
                type="error"
                message={t(error)}
                action={
                  <Button size="small" onClick={() => void run()}>
                    {t('retry')}
                  </Button>
                }
              />
            )}
            <Spin spinning={busy}>
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  const values = new FormData(event.currentTarget)
                  void run('auth/login', { login: values.get('login'), password: values.get('password') })
                }}
              >
                <Typography.Title level={3}>{t('title')}</Typography.Title>
                <label>
                  {t('account')}
                  <Input required name="login" disabled={busy} autoComplete="username" maxLength={128} />
                </label>
                <label>
                  {t('password')}
                  <Input required name="password" disabled={busy} type="password" autoComplete="current-password" maxLength={256} />
                </label>
                <Button disabled={busy} block type="primary" htmlType="submit">
                  {t('enter')}
                </Button>
              </form>
            </Spin>
          </Card>
        </main>
      )}
    </ConfigProvider>
  )
}

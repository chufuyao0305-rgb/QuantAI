import { useEffect, useState } from 'react'
import type { ComponentProps } from 'react'
import { Alert, Button, Radio, Select, Spin } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'
import { FormalPage, FormalPanel, Guard } from './components'
import i18n from './i18n'
import DailyHistory from '@/identity/DailyHistory'
import { WatchlistGroupsPanel } from './features/market/watchlist-groups-panel'

function describeError(e: unknown, t: (key: string) => string): string {
  if (typeof e === 'string' && i18n.exists(e, { ns: 'identity' })) return t(e)
  return t('unavailable')
}

export function WatchlistsPage() {
  const { api, space, onExpired, can } = useFormal()
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  const canSnapshots = can('snapshots.manage')
  type Snapshots = ComponentProps<typeof DailyHistory>['snapshots']
  const [snaps, setSnaps] = useState<Snapshots>()
  const [error, setError] = useState('')
  const [revision, reload] = useState(0)
  useEffect(() => {
    if (!canSnapshots) return
    let stale = false
    setError('')
    api<{ items: Snapshots }>('snapshots')
      .then((data) => {
        if (!stale) setSnaps(data.items)
      })
      .catch((e) => {
        if (stale) return
        if (e === 'expired') {
          onExpired()
          return
        }
        setError(typeof e === 'string' ? e : 'unavailable')
      })
    return () => {
      stale = true
    }
  }, [api, onExpired, revision, canSnapshots])
  return (
    <FormalPage
      title={`${tn('nav.market')} · ${tn('nav.marketWatchlists')}`}
      desc={tf('desc.marketWatchlists')}
      status="live"
    >
      <Guard perm="market.read">
        <WatchlistGroupsPanel />
        {canSnapshots && error && (
          <FormalPanel>
            <Alert
              type="error"
              message={t(describeError(error, t))}
              action={
                <Button size="small" onClick={() => reload((n) => n + 1)}>
                  {t('retry')}
                </Button>
              }
            />
          </FormalPanel>
        )}
        {canSnapshots && !snaps && !error && (
          <FormalPanel>
            <Spin />
          </FormalPanel>
        )}
        {canSnapshots && snaps && (
          <FormalPanel>
            <DailyHistory snapshots={snaps} api={api} onExpired={onExpired} space={space} />
          </FormalPanel>
        )}
      </Guard>
    </FormalPage>
  )
}








export function SettingsPreferencesPage() {
  const { prefs, setPrefs } = useFormal()
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  return (
    <FormalPage
      title={`${tn('nav.settings')} · ${tn('nav.settingsPreferences')}`}
      desc={tf('desc.settingsPreferences')}
      status="live"
    >
      <FormalPanel>
        <h3>{tf('ui.preferencesTitle')}</h3>
        <p className="qa-dim">{tf('ui.preferencesHint')}</p>
        <div className="formal-pref-row">
          <span>{tf('ui.prefHasTheme')}</span>
          <Radio.Group
            value={prefs.theme}
            onChange={(e) => setPrefs({ theme: e.target.value })}
            options={[
              { label: tf('ui.prefThemeLight'), value: 'light' },
              { label: tf('ui.prefThemeDark'), value: 'dark' },
            ]}
            optionType="button"
          />
        </div>
        <div className="formal-pref-row">
          <span>{tf('ui.prefHasLocale')}</span>
          <Radio.Group
            value={prefs.locale}
            onChange={(e) => setPrefs({ locale: e.target.value })}
            options={[
              { label: tf('ui.prefLocaleZh'), value: 'zh' },
              { label: tf('ui.prefLocaleEn'), value: 'en' },
            ]}
            optionType="button"
          />
        </div>
        <div className="formal-pref-row">
          <span>{tf('ui.prefHasConvention')}</span>
          <Radio.Group
            value={prefs.convention}
            onChange={(e) => setPrefs({ convention: e.target.value })}
            options={[
              { label: tf('ui.prefCn'), value: 'cn' },
              { label: tf('ui.prefIntl'), value: 'intl' },
            ]}
            optionType="button"
          />
        </div>
        <div className="formal-pref-row">
          <span>{tf('ui.prefDensity')}</span>
          <Radio.Group
            value={prefs.density}
            onChange={(e) => setPrefs({ density: e.target.value })}
            options={[
              { label: tf('ui.prefDensityCompact'), value: 'compact' },
              { label: tf('ui.prefDensityComfortable'), value: 'comfortable' },
            ]}
            optionType="button"
            data-testid="segmented-density"
          />
        </div>
        <div className="formal-pref-row">
          <span>{tf('ui.prefTimezone')}</span>
          <Select
            style={{ minWidth: 260 }}
            value={prefs.timezone}
            aria-label={tf('ui.prefTimezone')}
            onChange={(value) => setPrefs({ timezone: value })}
            options={[
              { value: 'Asia/Shanghai', label: 'Asia/Shanghai (UTC+8)' },
              { value: 'Asia/Hong_Kong', label: 'Asia/Hong_Kong (UTC+8)' },
              { value: 'UTC', label: 'UTC' },
              { value: 'America/New_York', label: 'America/New_York' },
              { value: 'Europe/London', label: 'Europe/London' },
            ]}
            data-testid="select-timezone"
          />
        </div>
        <p className="qa-dim formal-note">{tf('ui.prefTimezoneNote')}</p>
        <div className="formal-pref-row">
          <span>{tf('ui.prefDefaultMarket')}</span>
          <Select
            style={{ minWidth: 220 }}
            value={prefs.defaultMarket}
            aria-label={tf('ui.prefDefaultMarket')}
            onChange={(value) => {
              if (value === 'CN') setPrefs({ defaultMarket: 'CN' })
            }}
            options={[
              { value: 'CN', label: 'CN' },
              { value: 'HK', label: 'HK', disabled: true },
              { value: 'US', label: 'US', disabled: true },
            ]}
            data-testid="select-default-market"
          />
        </div>
        <p className="qa-dim formal-note">{tf('ui.prefMarketNote')}</p>
        <div className="formal-pref-row">
          <span>{tf('ui.prefDefaultRange')}</span>
          <Select
            style={{ minWidth: 160 }}
            value={prefs.defaultDateRange}
            aria-label={tf('ui.prefDefaultRange')}
            onChange={(value) => setPrefs({ defaultDateRange: value })}
            options={(['1m', '3m', '6m', '1y'] as const).map((value) => ({ value, label: value }))}
            data-testid="select-default-range"
          />
        </div>
        <Alert type="info" showIcon message={tf('ui.prefPersistNote')} />
      </FormalPanel>
    </FormalPage>
  )
}

export function NotFoundPage() {
  const { t: tf } = useTranslation('formal')
  return <FormalPage title={tf('title.notFound')} desc={tf('title.notFoundDesc')} status={null} />
}

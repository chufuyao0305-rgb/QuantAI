import { useEffect, useState } from 'react'
import type { ComponentProps } from 'react'
import { Alert, Button, Radio, Spin } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'
import { FormalPage, FormalPanel, Guard, UnconnectedPage } from './components'
import i18n from './i18n'
import DailyHistory from '@/identity/DailyHistory'

function describeError(e: unknown, t: (key: string) => string): string {
  if (typeof e === 'string' && i18n.exists(e, { ns: 'identity' })) return t(e)
  return t('unavailable')
}

export function WatchlistsPage() {
  const { api, space, onExpired } = useFormal()
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  type Snapshots = ComponentProps<typeof DailyHistory>['snapshots']
  const [snaps, setSnaps] = useState<Snapshots>()
  const [error, setError] = useState('')
  const [revision, reload] = useState(0)
  useEffect(() => {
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
  }, [api, onExpired, revision])
  return (
    <FormalPage
      title={`${tn('nav.market')} · ${tn('nav.marketWatchlists')}`}
      desc={tf('desc.marketWatchlists')}
      status="live"
    >
      <Guard perm="snapshots.manage">
        {error && (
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
        {!snaps && !error && (
          <FormalPanel>
            <Spin />
          </FormalPanel>
        )}
        {snaps && (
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
      </FormalPanel>
    </FormalPage>
  )
}

export function UnconnectedRoute({
  nav,
  title,
  desc,
  links,
}: {
  nav?: string[]
  title?: string
  desc: string
  links?: { to: string; label: string }[]
}) {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const heading = nav ? nav.map((key) => (key.startsWith('nav.') ? tn(key) : tf(key))).join(' · ') : tf(title ?? '')
  return (
    <UnconnectedPage
      title={heading}
      desc={tf(desc)}
      links={links?.map((l) => ({ to: l.to, label: tn(l.label) }))}
    />
  )
}

export function NotFoundPage() {
  const { t: tf } = useTranslation('formal')
  return <FormalPage title={tf('title.notFound')} desc={tf('title.notFoundDesc')} status="none" />
}

import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert, Button } from 'antd'

export const referenceZh = {
  showReference: '证券映射与交易日历', hideReference: '收起日历', oldSnapshot: '重新导入可关联证券与日历',
  mappedInterval: '映射覆盖期', calendarVersion: '日历版本', regular: '常规交易', half_day: '半日交易',
  holiday: '节假日', temporary_closure: '临时休市', observed: '有日线记录',
  observedNote: '仅列出已观测日期，交易时段与休市安排未知。', syntheticNote: '合成测试日历，仅用于验证会话规则。',
  referenceFailed: '无法读取证券或日历，请重试。', idLabel: '证券 ID',
}
export const referenceEn: Record<keyof typeof referenceZh, string> = {
  showReference: 'Security mapping and calendar', hideReference: 'Hide calendar', oldSnapshot: 'Reimport to link the security and calendar',
  mappedInterval: 'Mapping coverage', calendarVersion: 'Calendar version', regular: 'Regular', half_day: 'Half day',
  holiday: 'Holiday', temporary_closure: 'Temporary closure', observed: 'Daily bar observed',
  observedNote: 'Observed dates only. Trading hours and closures are unknown.', syntheticNote: 'Synthetic calendar for session tests only.',
  referenceFailed: 'Could not load the security or calendar. Please retry.', idLabel: 'Security ID',
}
type Instrument = { market: string; local_symbol: string; currency: string; mappings: {
  alias_id: string; provider: string; provider_symbol: string; valid_from: string; valid_to: string
}[] }
type Calendar = { timezone: string; hash: string; source: string; sessions: {
  trade_date: string; kind: string; segments: {open_at: string; close_at: string}[]
}[] }
type Props = {
  snapshot: { instrument_id: string | null; alias_id: string | null; calendar_version_id: string | null }
  api: <T>(path: string) => Promise<T>; onExpired: () => void
}

export default function MarketReference({ snapshot, api, onExpired }: Props) {
  const { t, i18n } = useTranslation()
  const [data, setData] = useState<[Instrument, Calendar]>()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(false)
  if (!snapshot.instrument_id || !snapshot.calendar_version_id) return <small>{t('oldSnapshot')}</small>

  async function toggle() {
    if (data) { setData(undefined); return }
    setLoading(true)
    setError(false)
    try {
      setData(await Promise.all([
        api<Instrument>('instruments/' + snapshot.instrument_id),
        api<Calendar>('calendars/' + snapshot.calendar_version_id),
      ]))
    } catch (e) {
      if (e === 'expired') onExpired()
      else setError(true)
    } finally { setLoading(false) }
  }
  const security = data?.[0]
  const calendar = data?.[1]
  const format = new Intl.DateTimeFormat(i18n.language, {
    timeZone: calendar?.timezone, hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  })
  return <>
    <Button block loading={loading} aria-expanded={!!data} onClick={toggle}>
      {t(data ? 'hideReference' : 'showReference')}
    </Button>
    {error && <Alert type="error" message={t('referenceFailed')} />}
    {security && calendar && <div className="market-reference">
      <h4>{security.local_symbol} · {security.market} · {security.currency}</h4>
      <small>{t('idLabel')} · {snapshot.instrument_id}</small>
      {security.mappings.filter(m => m.alias_id === snapshot.alias_id).map(m =>
        <div key={m.provider_symbol + m.valid_from}>
          <p>{t(m.provider)} · {m.provider_symbol}</p>
          <small>{t('mappedInterval')} · {m.valid_from} – {m.valid_to}</small>
        </div>)}
      <p title={calendar.hash}>{t('calendarVersion')} · {calendar.hash.slice(0, 12)}</p>
      <Alert type="info" message={t(calendar.source === 'fixture' ? 'syntheticNote' : 'observedNote')} />
      <small>{calendar.timezone}</small>
      {calendar.sessions.map(s => <div key={s.trade_date}>
        <p><time>{s.trade_date}</time><span>{t(s.kind)}</span></p>
        <small>{s.segments.map(seg =>
          format.format(new Date(seg.open_at)) + '–' + format.format(new Date(seg.close_at))).join(' / ')}</small>
      </div>)}
    </div>}
  </>
}

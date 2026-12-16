import { useId, useRef, useState } from 'react'
import { Alert, Button, Input } from 'antd'
import { useTranslation } from 'react-i18next'
import type { Api } from './Watchlists'

export function OnlineHistoryForm({ api, onExpired, disabled }: {
  api: Api
  onExpired: () => void
  disabled?: boolean
}) {
  const { t } = useTranslation()
  const suggestions = useId()
  const key = useRef(crypto.randomUUID())
  const [code, setCode] = useState('000001.SZ')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [busy, setBusy] = useState(false)
  const [submitted, setSubmitted] = useState(false)
  const [error, setError] = useState('')
  const providerCode = code.trim().toUpperCase()
  const days = (Date.parse(end) - Date.parse(start)) / 86_400_000 + 1
  const validCode = /^(?:(?:60|68)[0-9]{4}[.]SH|(?:00|30)[0-9]{4}[.]SZ)$/.test(providerCode)
  const valid = validCode && days >= 1 && days <= 366

  function edit(setValue: (value: string) => void, value: string) {
    setValue(value)
    key.current = crypto.randomUUID()
    setSubmitted(false)
    setError('')
  }

  async function sync() {
    setBusy(true)
    setError('')
    try {
      await api('data-syncs/online', { provider_code: providerCode, start_date: start, end_date: end }, key.current)
      setSubmitted(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(t(reason === 'SOURCE_DISABLED' ? 'SOURCE_DISABLED' : reason === 'invalid' ? 'onlineInvalid' : 'unavailable'))
    } finally {
      setBusy(false)
    }
  }

  return <>
    <p className="qa-dim formal-note">{t('onlineHint')}</p>
    <div className="formal-toolbar">
      <label>{t('onlineStock')}
        <Input value={code} list={suggestions} placeholder="600519.SH" disabled={busy || disabled}
          onChange={e => edit(setCode, e.target.value)} />
      </label>
      <datalist id={suggestions}>
        <option value="000001.SZ">{t('onlinePingAn')}</option>
        <option value="600519.SH">{t('onlineMoutai')}</option>
      </datalist>
      <label>{t('onlineStart')}
        <Input type="date" value={start} max={end || undefined} disabled={busy || disabled}
          onChange={e => edit(setStart, e.target.value)} />
      </label>
      <label>{t('onlineEnd')}
        <Input type="date" value={end} min={start || undefined} disabled={busy || disabled}
          onChange={e => edit(setEnd, e.target.value)} />
      </label>
      <Button disabled={disabled || !valid || submitted} loading={busy} onClick={() => void sync()}>
        {t('onlineRun')}
      </Button>
    </div>
    {start && end && !valid && <Alert type="warning" message={t('onlineInvalid')} />}
    {error && <Alert type="error" message={error} />}
    {submitted && <Alert type="success" showIcon message={t('onlineSubmitted')} />}
  </>
}

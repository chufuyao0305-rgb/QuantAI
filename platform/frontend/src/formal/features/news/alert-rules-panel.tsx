import { useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Alert, Button, Checkbox, Input, InputNumber, Select, Tag } from 'antd'
import { Panel, useLoad } from '../../kit'
import { AlertsController } from './alerts-controller'
import { ACCOUNT_LEVEL_KINDS, AlertRule, MUTE_OPTIONS, NEWS_LABELS, RATIO_KINDS, RULE_KINDS } from './alerts-types'

type Props = { ctrl: AlertsController }

type AccountDetail = {
  id: string
  positions: { instrument: string; quantity: number }[]
  bars: { instrument_id: string; close: number | string }[]
}

const DEFAULT_THRESHOLD: Record<string, string> = {
  price_close: '',
  position_weight: '20',
  cash_available: '10000',
  account_drawdown: '5',
  daily_loss: '3',
  news_label: '1',
}

/** Remaining mute in whole minutes, so toggling enabled does not silently clear an active mute. */
function remainingMute(r: AlertRule): number {
  if (!r.muted_until) return 0
  const left = Math.ceil((new Date(r.muted_until).getTime() - Date.now()) / 60_000)
  return Math.min(Math.max(left, 0), 1440)
}

export function AlertRulesPanel({ ctrl }: Props) {
  const {
    t,
    tf,
    busy,
    loaded,
    accounts,
    account,
    setAccount,
    name,
    setName,
    kind,
    setKind,
    symbol,
    setSymbol,
    threshold,
    setThreshold,
    compare,
    setCompare,
    label,
    setLabel,
    days,
    setDays,
    rules,
    selectedRule,
    checked,
    setChecked,
    choices,
    setChoices,
    date,
    metric,
    showValue,
    chooseRule,
    saveRule,
    setControl,
    evaluate,
  } = ctrl

  const detail = useLoad<AccountDetail>(account ? 'paper-accounts/' + account : null)
  const current = detail.data?.id === account ? detail.data : undefined
  const held = new Map((current?.positions ?? []).map((p) => [p.instrument, p.quantity]))
  const closes = new Map((current?.bars ?? []).map((b) => [b.instrument_id, Number(b.close)]))
  const instruments = [...closes.keys()].sort((a, b) => (held.get(b) ?? 0) - (held.get(a) ?? 0) || a.localeCompare(b))
  const [search] = useSearchParams()
  const requested = search.get('instrument') ?? ''
  const requestedMatch = requested
    ? instruments.find((id) => id === requested || String(id).includes(requested.split(':').pop() ?? requested))
    : undefined
  useEffect(() => {
    if (!requestedMatch || symbol) return
    setSymbol(requestedMatch)
    const close = closes.get(requestedMatch)
    if (kind === 'price_close' && threshold === '' && close) setThreshold(String(close))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current?.id, requestedMatch])

  const accountLevel = ACCOUNT_LEVEL_KINDS.includes(kind)
  const ratio = RATIO_KINDS.includes(kind)
  const thresholdValid = threshold !== '' && Number.isFinite(Number(threshold)) && Number(threshold) >= 0
  const canSave = !!account && (accountLevel || !!symbol) && thresholdValid

  const muteLabel = (n: number) => (n % 60 === 0 ? tf('alerts.hours', { n: n / 60 }) : tf('alerts.minutes', { n }))

  return (
    <Panel title={t('m4cRules')} testId="alert-rules-panel">
      <p className="qa-dim formal-note">{t('m4cRuleHint')}</p>
      {requested && (
        <Alert
          className="qa-mb8"
          type={current && !requestedMatch ? 'warning' : 'info'}
          showIcon
          message={tf(current && !requestedMatch ? 'mkt.alertMissing' : 'mkt.alertHint', { code: requested })}
        />
      )}
      <div className="formal-toolbar">
        <Select
          style={{ minWidth: 220 }}
          aria-label={t('m4cAccount')}
          placeholder={t('m4cAccount')}
          value={account || undefined}
          onChange={(v) => {
            setAccount(v)
            setSymbol('')
            setChecked({})
          }}
          options={accounts.map((a) => ({ value: a.id, label: a.name, disabled: !a.integrity_valid }))}
        />
        <Select
          style={{ minWidth: 220 }}
          aria-label={t('m4cSelected')}
          placeholder={t('m4cSelected')}
          value={selectedRule || undefined}
          onChange={(v) => void chooseRule(v)}
          options={rules.map((r) => ({ value: r.id, label: r.name, disabled: !r.integrity_valid }))}
        />
        <Button disabled={busy || !selectedRule || !canSave} onClick={() => void saveRule(true)}>
          {t('m4cSaveVersion')}
        </Button>
      </div>
      <h4 className="formal-subhead">{t('m4cCreate')}</h4>
      <div className="formal-toolbar">
        <Input
          placeholder={t('m4cName')}
          aria-label={t('m4cName')}
          value={name}
          maxLength={80}
          onChange={(e) => setName(e.target.value)}
          style={{ width: 190 }}
        />
        <Select
          style={{ width: 200 }}
          aria-label={t('m4cKind')}
          value={kind}
          onChange={(v) => {
            setKind(v)
            setThreshold(DEFAULT_THRESHOLD[v] ?? '')
          }}
          options={RULE_KINDS.map((k) => ({ value: k, label: metric(k) }))}
        />
        {!accountLevel && (
          <Select
            showSearch
            style={{ width: 240 }}
            aria-label={t('paperSymbol')}
            placeholder={account ? tf('alerts.pickInstrument') : tf('alerts.pickAccountFirst')}
            disabled={!account}
            loading={detail.loading}
            value={symbol || undefined}
            onChange={(v: string) => {
              setSymbol(v)
              if (kind === 'price_close' && threshold === '' && closes.get(v)) setThreshold(String(closes.get(v)))
            }}
            optionFilterProp="search"
            options={instruments.map((id) => {
              const qty = held.get(id) ?? 0
              return {
                value: id,
                search: id,
                label: (
                  <span>
                    {id}
                    {qty > 0 && (
                      <Tag color="blue" style={{ marginLeft: 6 }}>
                        {tf('alerts.held', { qty })}
                      </Tag>
                    )}
                  </span>
                ),
              }
            })}
          />
        )}
        <InputNumber<number>
          aria-label={t('m4cThreshold')}
          addonBefore={t('m4cThreshold')}
          addonAfter={ratio ? '%' : kind === 'news_label' ? undefined : '¥'}
          min={0}
          max={ratio ? 100 : kind === 'news_label' ? 20 : 10_000_000}
          step={ratio ? 0.5 : kind === 'news_label' ? 1 : 0.01}
          precision={kind === 'news_label' ? 0 : undefined}
          value={threshold === '' ? null : Number(threshold)}
          onChange={(v) => setThreshold(v == null ? '' : String(v))}
          style={{ width: 230 }}
        />
        {kind === 'news_label' ? (
          <>
            <Select
              style={{ width: 210 }}
              aria-label={t('m4cAnnotation')}
              value={label}
              onChange={setLabel}
              options={NEWS_LABELS.map((l) => ({ value: l, label: t('m4c_label_' + l) }))}
            />
            <InputNumber<number>
              aria-label={t('m4cDays')}
              addonBefore={t('m4cDays')}
              min={1}
              max={30}
              precision={0}
              value={days}
              onChange={(v) => setDays(v ?? 1)}
              style={{ width: 170 }}
            />
          </>
        ) : (
          <Select
            style={{ width: 150 }}
            aria-label={t('m4cCompare')}
            value={compare}
            onChange={setCompare}
            options={[
              { value: 'gte', label: t('m4cGte') },
              { value: 'lte', label: t('m4cLte') },
            ]}
          />
        )}
        <Button type="primary" disabled={busy || !name.trim() || !canSave} onClick={() => void saveRule()}>
          {t('m4cCreate')}
        </Button>
      </div>
      {ratio && <p className="qa-dim formal-note">{tf('alerts.percentHint')}</p>}
      {loaded && rules.length === 0 && <p className="qa-dim formal-note">{t('m4cNoRules')}</p>}
      {rules.map((entry) => {
        const r = entry.rule
        if (!r) return <Alert key={entry.id} type="error" showIcon message={t('m4cIntegrity')} />
        const chosen = choices[r.id] ?? r.versions[0].id
        const muted = !!r.muted_until && new Date(r.muted_until).getTime() > Date.now()
        return (
          <div key={r.id} className="formal-rule-row">
            <div className="formal-toolbar">
              <strong>{r.name}</strong>
              <Tag color={r.enabled ? 'success' : undefined}>{r.enabled ? t('m4cEnabled') : t('m4cDisabled')}</Tag>
              {muted && (
                <Tag color="warning">
                  {t('m4cMuteUntil')}: {date(r.muted_until!)}
                </Tag>
              )}
            </div>
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 300 }}
                aria-label={r.name + ' ' + t('portfolioVersion')}
                disabled={busy}
                value={chosen}
                onChange={(v) => {
                  setChoices((old) => ({ ...old, [r.id]: v }))
                  if (checked[r.id]) setChecked((old) => ({ ...old, [r.id]: v }))
                }}
                options={r.versions.map((v) => ({
                  value: v.id,
                  label: `v${v.ordinal} · ${metric(v.config.kind)}${v.config.instrument ? ' · ' + v.config.instrument : ''} · ${
                    v.config.comparator === 'gte' ? '≥' : '≤'
                  } ${showValue(v.config.kind, v.config.threshold)}`,
                }))}
              />
              <Checkbox
                aria-label={t('m4cSelectEval') + ' ' + r.name}
                disabled={busy || r.account_id !== account || (!checked[r.id] && Object.keys(checked).length >= 10)}
                checked={!!checked[r.id]}
                onChange={(e) =>
                  setChecked((old) => {
                    const next = { ...old }
                    if (e.target.checked) next[r.id] = chosen
                    else delete next[r.id]
                    return next
                  })
                }
              >
                {t('m4cSelectEval')}
              </Checkbox>
              <Button size="small" disabled={busy} onClick={() => void setControl(r, !r.enabled, remainingMute(r))}>
                {r.enabled ? t('m4cDisable') : t('m4cEnable')}
              </Button>
              <Select<number>
                size="small"
                style={{ width: 120 }}
                aria-label={tf('alerts.muteFor') + ' ' + r.name}
                placeholder={tf('alerts.muteFor')}
                disabled={busy}
                value={null}
                onChange={(n) => void setControl(r, r.enabled, n)}
                options={MUTE_OPTIONS.map((n) => ({ value: n, label: muteLabel(n) }))}
              />
              <Button size="small" disabled={busy || !muted} onClick={() => void setControl(r, r.enabled, 0)}>
                {t('m4cUnmute')}
              </Button>
            </div>
          </div>
        )
      })}
      <div className="formal-row-actions">
        <Button type="primary" disabled={busy || !account || !Object.keys(checked).length} onClick={() => void evaluate()}>
          {t('m4cEvaluate')}
        </Button>
      </div>
    </Panel>
  )
}

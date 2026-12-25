import { Alert, Button, Checkbox, Input, Select, Tag } from 'antd'
import { Panel } from '../../kit'
import { AlertsController } from './alerts-controller'
import { NEWS_LABELS } from './alerts-types'

type Props = { ctrl: AlertsController }

export function AlertRulesPanel({ ctrl }: Props) {
  const {
    t,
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
    chooseRule,
    saveRule,
    setControl,
    evaluate,
  } = ctrl

  return (
    <Panel title={t('m4cRules')} testId="alert-rules-panel">
      <p className="qa-dim formal-note">{t('m4cRuleHint')}</p>
      <div className="formal-toolbar">
        <Select
          style={{ minWidth: 220 }}
          aria-label={t('m4cAccount')}
          placeholder={t('m4cAccount')}
          value={account || undefined}
          onChange={(v) => {
            setAccount(v)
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
        <Button disabled={busy || !selectedRule} onClick={() => void saveRule(true)}>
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
            setThreshold(v === 'account_drawdown' ? '0.05' : v === 'daily_loss' ? '0.03' : '1')
          }}
          options={['price_close', 'position_weight', 'cash_available', 'account_drawdown', 'daily_loss', 'news_label'].map((k) => ({
            value: k,
            label: metric(k),
          }))}
        />
        {!['cash_available', 'account_drawdown', 'daily_loss'].includes(kind) && (
          <Input
            style={{ width: 160 }}
            aria-label={t('paperSymbol')}
            placeholder="CN:SZ:000001"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value.trim().toUpperCase())}
          />
        )}
        <Input
          aria-label={t('m4cThreshold')}
          addonBefore={t('m4cThreshold')}
          type="number"
          min="0"
          max={['position_weight', 'account_drawdown', 'daily_loss'].includes(kind) ? 1 : kind === 'news_label' ? 20 : 10000000}
          step={kind === 'news_label' ? 1 : ['account_drawdown', 'daily_loss'].includes(kind) ? 0.01 : 0.000001}
          value={threshold}
          onChange={(e) => setThreshold(e.target.value)}
          style={{ width: 210 }}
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
            <Input
              aria-label={t('m4cDays')}
              addonBefore={t('m4cDays')}
              type="number"
              min={1}
              max={30}
              value={days}
              onChange={(e) => setDays(e.target.valueAsNumber)}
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
        <Button type="primary" disabled={busy || !name.trim() || !account} onClick={() => void saveRule()}>
          {t('m4cCreate')}
        </Button>
      </div>
      {loaded && rules.length === 0 && <p className="qa-dim formal-note">{t('m4cNoRules')}</p>}
      {rules.map((entry) => {
        const r = entry.rule
        if (!r) return <Alert key={entry.id} type="error" showIcon message={t('m4cIntegrity')} />
        const chosen = choices[r.id] ?? r.versions[0].id
        return (
          <div key={r.id} className="formal-rule-row">
            <div className="formal-toolbar">
              <strong>{r.name}</strong>
              <Tag color={r.enabled ? 'success' : undefined}>{r.enabled ? t('m4cEnabled') : t('m4cDisabled')}</Tag>
              <span className="qa-dim formal-note">
                {t('m4cMuteUntil')}: {r.muted_until ? date(r.muted_until) : '—'}
              </span>
            </div>
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 280 }}
                aria-label={r.name + ' ' + t('portfolioVersion')}
                disabled={busy}
                value={chosen}
                onChange={(v) => {
                  setChoices((old) => ({ ...old, [r.id]: v }))
                  if (checked[r.id]) setChecked((old) => ({ ...old, [r.id]: v }))
                }}
                options={r.versions.map((v) => ({
                  value: v.id,
                  label: `v${v.ordinal} · ${metric(v.config.kind)} · ${v.config.comparator === 'gte' ? '≥' : '≤'} ${
                    v.config.threshold
                  }`,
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
              <Button size="small" disabled={busy} onClick={() => void setControl(r, !r.enabled, 0)}>
                {r.enabled ? t('m4cDisable') : t('m4cEnable')}
              </Button>
              <Button size="small" disabled={busy} onClick={() => void setControl(r, r.enabled, 60)}>
                {t('m4cMute')}
              </Button>
              <Button size="small" disabled={busy || !r.muted_until} onClick={() => void setControl(r, r.enabled, 0)}>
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

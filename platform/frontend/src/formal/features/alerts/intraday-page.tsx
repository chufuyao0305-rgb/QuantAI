import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Descriptions, Table, Tag } from 'antd'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { Panel, useLoad } from '../../kit'
import { fmtCnTime } from '../shared'
import { ChangePct, EVENT_COLORS, IntradayLogsPanel, shortCode, useIntradayLogs } from './intraday-shared'

type Schedule = {
  kind: string
  enabled: boolean
  params: Record<string, unknown>
  last_run_at: string | null
  last_outcome: string | null
}

type Quote = {
  instrument_id: string
  name: string
  price: number
  change_pct: number
  quote_at: string | null
}

type Hit = { instrument_id: string; event_kind: string }

type ScanResult = {
  status: 'ok' | 'market_closed' | 'no_focus_stocks' | 'outside_trading_hours'
  monitored_count: number
  quoted_count?: number
  quotes: Quote[]
  triggered: Hit[]
  new_alerts: Hit[]
  webhook_results: { ok: boolean; name?: string; detail?: string }[]
  stale_codes?: string[]
  last_quote_at?: string | null
}

type Config = {
  interval: number
  drop: number
  surge: number
  autoSl: number | null
  trailing: number | null
  trailingDays: number
  stopLoss: Record<string, number>
  takeProfit: Record<string, number>
  push: boolean
}

function readConfig(params: Record<string, unknown> | undefined): Config {
  const p = params ?? {}
  const autoSl = Number(p.auto_cost_stop_loss_pct)
  const trailing = Number(p.trailing_stop_pct)
  return {
    interval: Number(p.interval_minutes ?? 15),
    drop: Number(p.drop_pct ?? 4),
    surge: Number(p.surge_pct ?? 5),
    autoSl: Number.isFinite(autoSl) && autoSl >= 1 ? autoSl : null,
    trailing: Number.isFinite(trailing) && trailing >= 1 ? trailing : null,
    trailingDays: Number(p.trailing_lookback_days ?? 20),
    stopLoss: (p.stop_loss_prices as Record<string, number>) ?? {},
    takeProfit: (p.take_profit_prices as Record<string, number>) ?? {},
    push: p.push_webhook !== false,
  }
}

function IntradayContent() {
  const { t } = useTranslation('formal')
  const { api, can, onExpired } = useFormal()
  const schedules = useLoad<{ items: Schedule[] }>('task-schedules', 'audit.summary')
  const logs = useIntradayLogs(50)
  const schedule = schedules.data?.items.find((s) => s.kind === 'intraday_monitor')
  const config = readConfig(schedule?.params)
  const canScan = can('strategies.manage')
  const [scanning, setScanning] = useState(false)
  const [result, setResult] = useState<ScanResult>()
  const [failed, setFailed] = useState(false)

  const lineList = (m: Record<string, number>) => {
    const entries = Object.entries(m)
    if (!entries.length) return '—'
    return entries.map(([code, price]) => `${code} ¥${price}`).join('、')
  }

  const outcomeText = (outcome: string | null) => {
    if (!outcome) return t('completion.outcome.none')
    const [state, ...rest] = outcome.split(':')
    if (state === 'skipped') return t('completion.outcome.skipped_' + rest.join(':'), { defaultValue: outcome })
    if (state === 'failed') return t('completion.outcome.failed', { code: rest.join(':') })
    if (state === 'monitored') return t('alerts.cfgLastMonitored', { monitored: rest[0], fresh: rest[2], ok: rest[4] })
    return outcome
  }

  async function scan() {
    setScanning(true)
    setFailed(false)
    try {
      const body = {
        drop_pct: config.drop,
        surge_pct: config.surge,
        stop_loss_prices: config.stopLoss,
        take_profit_prices: config.takeProfit,
        push_webhook: config.push,
        force: true,
        ...(config.autoSl != null ? { auto_cost_stop_loss_pct: config.autoSl } : {}),
        ...(config.trailing != null ? { trailing_stop_pct: config.trailing, trailing_lookback_days: config.trailingDays } : {}),
      }
      setResult(await api<ScanResult>('signals/intraday/scan', body))
      logs.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setFailed(true)
    } finally {
      setScanning(false)
    }
  }

  const failedPushes = (result?.webhook_results ?? []).filter((w) => !w.ok)
  const hitsBy = new Map<string, string[]>()
  for (const h of result?.triggered ?? []) hitsBy.set(h.instrument_id, [...(hitsBy.get(h.instrument_id) ?? []), h.event_kind])

  return (
    <>
      <Panel
        title={t('alerts.intradayConfig')}
        testId="intraday-config-panel"
        extra={
          can('audit.summary') ? (
            <Link to="/tasks/schedules">{t('alerts.cfgEdit')}</Link>
          ) : null
        }
      >
        {!schedule && !schedules.loading && <Alert type="info" showIcon message={t('alerts.cfgDefault')} style={{ marginBottom: 12 }} />}
        <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 4 }}>
          <Descriptions.Item label={t('alerts.cfgEnabled')}>
            {schedule ? (
              <Tag color={schedule.enabled ? 'success' : undefined}>{schedule.enabled ? t('alerts.cfgOn') : t('alerts.cfgOff')}</Tag>
            ) : (
              '—'
            )}
          </Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgInterval')}>{t('alerts.cfgIntervalValue', { n: config.interval })}</Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgDrop')}>−{config.drop}%</Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgSurge')}>+{config.surge}%</Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgAutoSl')}>
            {config.autoSl != null ? t('alerts.cfgAutoSlValue', { n: config.autoSl }) : '—'}
          </Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgTrailing')}>
            {config.trailing != null ? t('alerts.cfgTrailingValue', { n: config.trailing, days: config.trailingDays }) : '—'}
          </Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgSl')}>{lineList(config.stopLoss)}</Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgTp')}>{lineList(config.takeProfit)}</Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgPush')}>{config.push ? t('alerts.cfgOn') : t('alerts.cfgOff')}</Descriptions.Item>
          <Descriptions.Item label={t('alerts.cfgLast')} span={2}>
            {schedule ? (
              <span>
                {fmtCnTime(schedule.last_run_at)} · {outcomeText(schedule.last_outcome)}
              </span>
            ) : (
              '—'
            )}
          </Descriptions.Item>
        </Descriptions>
        <div className="qa-dim formal-note" data-testid="intraday-rules-note">
          {t('alerts.cfgBoardNote')}
          {config.autoSl != null ? ` ${t('alerts.cfgAutoSlNote')}` : ''}
        </div>
        <div className="formal-toolbar" style={{ marginTop: 12 }}>
          <Button
            type="primary"
            icon={<ReloadOutlined />}
            loading={scanning}
            disabled={!canScan || schedules.loading}
            onClick={() => void scan()}
          >
            {t('alerts.scanNow')}
          </Button>
          <span className="qa-dim formal-note" style={{ margin: 0 }}>
            {canScan ? t('alerts.scanHint') : t('alerts.scanNoPerm')}
          </span>
        </div>
      </Panel>

      {failed && <Alert type="error" showIcon message={t('alerts.scanFailed')} style={{ marginBottom: 12 }} />}
      {result?.status === 'market_closed' && (
        <Alert type="info" showIcon message={t('alerts.scanClosed', { at: result.last_quote_at ? result.last_quote_at.slice(0, 19).replace('T', ' ') : '—' })} style={{ marginBottom: 12 }} />
      )}
      {result?.status === 'no_focus_stocks' && (
        <Alert type="warning" showIcon message={t('alerts.scanNoFocus')} style={{ marginBottom: 12 }} />
      )}
      {result?.status === 'ok' && (
        <Alert
          type={failedPushes.length ? 'warning' : 'success'}
          showIcon
          style={{ marginBottom: 12 }}
          message={t('alerts.scanDone', {
            monitored: result.monitored_count,
            quoted: result.quoted_count ?? result.quotes.length,
            fresh: result.new_alerts.length,
            hits: result.triggered.length,
          })}
          description={
            <>
              {result.stale_codes?.length ? <div>{t('alerts.scanStale', { n: result.stale_codes.length })}</div> : null}
              {failedPushes.map((w, i) => (
                <div key={i}>{t('alerts.scanPushFailed', { detail: `${w.name ?? ''} ${w.detail ?? ''}`.trim() })}</div>
              ))}
            </>
          }
        />
      )}
      {result?.status === 'ok' && result.quotes.length > 0 && (
        <Panel title={t('alerts.scanResult')} flush testId="intraday-quotes-panel">
          <Table<Quote>
            className="qa-table"
            size="small"
            rowKey="instrument_id"
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            dataSource={[...result.quotes].sort((a, b) => (hitsBy.has(b.instrument_id) ? 1 : 0) - (hitsBy.has(a.instrument_id) ? 1 : 0))}
            columns={[
              {
                title: t('alerts.colCode'),
                render: (_, q) => (
                  <Link className="qa-link" to={'/stocks/' + encodeURIComponent(q.instrument_id)}>
                    <strong>{shortCode(q.instrument_id)}</strong> {q.name}
                  </Link>
                ),
              },
              { title: t('alerts.colQuoteAt'), dataIndex: 'quote_at', width: 170, render: (v: string | null) => fmtCnTime(v) },
              { title: t('alerts.colPrice'), dataIndex: 'price', width: 100, render: (v: number) => `¥${v.toFixed(2)}` },
              { title: t('alerts.colChange'), dataIndex: 'change_pct', width: 100, render: (v: number) => <ChangePct value={v} /> },
              {
                title: t('alerts.colHit'),
                width: 200,
                render: (_, q) =>
                  (hitsBy.get(q.instrument_id) ?? []).map((k) => (
                    <Tag key={k} color={EVENT_COLORS[k]}>
                      {t('alerts.event.' + k, { defaultValue: k })}
                    </Tag>
                  )),
              },
            ]}
          />
        </Panel>
      )}
      <IntradayLogsPanel logs={logs} />
    </>
  )
}

export function IntradayMonitorPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  return (
    <FormalPage title={`${tn('nav.alerts')} · ${tn('nav.alertsIntraday')}`} desc={tf('alerts.desc.intraday')} status="live">
      <Guard perm="strategies.read">
        <IntradayContent />
      </Guard>
    </FormalPage>
  )
}

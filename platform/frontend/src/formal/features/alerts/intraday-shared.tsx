import { Button, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { Loadable, Panel, useLoad } from '../../kit'
import { fmtCnTime } from '../shared'

export type IntradayLog = {
  id: string
  trade_date: string | null
  instrument_id: string
  event_kind: string
  name: string
  industry: string
  price: number | null
  change_pct: number | null
  threshold: number | null
  webhook_ok: boolean
  triggered_at: string | null
}

export const EVENT_COLORS: Record<string, string> = {
  stop_loss: 'red',
  trailing_stop: 'volcano',
  take_profit: 'green',
  drop: 'orange',
  drop_deep: 'volcano',
  limit_down: 'red',
  surge: 'blue',
  surge_strong: 'geekblue',
  limit_up: 'purple',
  monitor_stalled: 'magenta',
}

const PCT_EVENTS = new Set(['drop', 'drop_deep', 'surge', 'surge_strong'])

export const SYSTEM_INSTRUMENT = 'SYSTEM'

export const shortCode = (id: string) => id.replace(/^CN:(SH|SZ|BJ):/, '')

export function ChangePct({ value }: { value: number | null | undefined }) {
  if (value == null || !Number.isFinite(value)) return <>—</>
  return (
    <span className={value > 0 ? 'up' : value < 0 ? 'down' : 'flat'}>
      {value > 0 ? '+' : ''}
      {value.toFixed(2)}%
    </span>
  )
}

/** Move tiers carry a percentage, a stalled monitor its overdue minutes, every other event a price line. */
export function eventThreshold(kind: string, value: number | null, minutes: (n: number) => string): string {
  if (value == null) return '—'
  if (kind === 'monitor_stalled') return minutes(value)
  return PCT_EVENTS.has(kind) ? `${value > 0 ? '+' : ''}${value}%` : `¥${value.toFixed(2)}`
}

export function useIntradayLogs(limit = 50) {
  return useLoad<{ items: IntradayLog[] }>('signals/intraday/logs?limit=' + limit, 'strategies.read')
}

export function IntradayLogsPanel({ logs }: { logs: ReturnType<typeof useIntradayLogs> }) {
  const { t } = useTranslation('formal')
  return (
    <Panel
      title={t('alerts.logsTitle')}
      testId="intraday-logs-panel"
      flush
      extra={
        <Button size="small" onClick={logs.reload}>
          {t('alerts.refresh')}
        </Button>
      }
    >
      <Loadable {...logs}>
        <Table<IntradayLog>
          className="qa-table"
          size="small"
          rowKey="id"
          pagination={{ pageSize: 10, hideOnSinglePage: true }}
          dataSource={logs.data?.items ?? []}
          locale={{ emptyText: t('alerts.logsEmpty') }}
          columns={[
            { title: t('alerts.colTime'), dataIndex: 'triggered_at', width: 170, render: (v: string | null) => fmtCnTime(v) },
            {
              title: t('alerts.colSource'),
              dataIndex: 'event_kind',
              width: 110,
              render: (k: string) => <Tag color={EVENT_COLORS[k]}>{t('alerts.event.' + k, { defaultValue: k })}</Tag>,
            },
            {
              title: t('alerts.colCode'),
              render: (_, r) =>
                r.instrument_id === SYSTEM_INSTRUMENT ? (
                  <strong>{t('alerts.systemRow')}</strong>
                ) : (
                  <span>
                    <strong>{shortCode(r.instrument_id)}</strong> {r.name}
                    {r.industry ? <Tag style={{ marginLeft: 6 }}>{r.industry}</Tag> : null}
                  </span>
                ),
            },
            {
              title: t('alerts.colPrice'),
              dataIndex: 'price',
              width: 90,
              render: (v: number | null, r) => (v != null && r.instrument_id !== SYSTEM_INSTRUMENT ? `¥${v.toFixed(2)}` : '—'),
            },
            {
              title: t('alerts.colChange'),
              dataIndex: 'change_pct',
              width: 90,
              render: (v: number | null, r) => (r.instrument_id === SYSTEM_INSTRUMENT ? '—' : <ChangePct value={v} />),
            },
            {
              title: t('alerts.colThreshold'),
              width: 110,
              render: (_, r) => eventThreshold(r.event_kind, r.threshold, (n) => t('alerts.overdueMinutes', { n })),
            },
            {
              title: t('alerts.colPush'),
              dataIndex: 'webhook_ok',
              width: 95,
              render: (ok: boolean) => <Tag color={ok ? 'green' : 'default'}>{ok ? t('alerts.pushOk') : t('alerts.pushNone')}</Tag>,
            },
          ]}
        />
      </Loadable>
    </Panel>
  )
}

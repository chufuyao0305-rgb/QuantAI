import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Select, Space, Table, Tag } from 'antd'
import { ReactNode, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Panel } from '../../kit'
import { fmtCnTime, term } from '../shared'
import { useAlertsController } from '../news/alerts-controller'
import { AlertsModals } from '../news/alerts-modals'
import { InboxPanel } from '../news/inbox-panel'
import { ChangePct, EVENT_COLORS, eventThreshold, IntradayLog, shortCode, SYSTEM_INSTRUMENT, useIntradayLogs } from './intraday-shared'

type Source = 'rule' | 'intraday'
type Row = {
  key: string
  source: Source
  at: string | null
  subject: ReactNode
  detail: ReactNode
  push: ReactNode
  acked: boolean | null
  alertId?: string
  canRetry?: boolean
  invalid?: boolean
}

const RANGE_DAYS: Record<string, number | null> = { today: 0, '7d': 7, '30d': 30, all: null }
const shanghaiDay = (v: string | Date) => new Date(v).toLocaleDateString('en-CA', { timeZone: 'Asia/Shanghai' })

function inRange(at: string | null, range: string): boolean {
  const days = RANGE_DAYS[range]
  if (days == null) return true
  if (!at) return false
  if (days === 0) return shanghaiDay(at) === shanghaiDay(new Date())
  return new Date(at).getTime() >= Date.now() - days * 86_400_000
}

function HistoryContent() {
  const { can } = useFormal()
  const ctrl = useAlertsController('alerts')
  const { t, tf, busy, error, alert, evaluation, alerts, alertCursor, inbox, observationText } = ctrl
  const { openAlert, retry, loadMoreAlerts, acknowledgeInList, refreshNow } = ctrl
  const intradayAllowed = can('strategies.read')
  const logs = useIntradayLogs(200)
  const [source, setSource] = useState<'all' | Source>('all')
  const [status, setStatus] = useState<'all' | 'unacked' | 'acked'>('all')
  const [range, setRange] = useState('7d')

  const ruleRows: Row[] = alerts.map((x) => {
    const a = x.alert
    if (!a)
      return {
        key: 'rule:' + x.id,
        source: 'rule',
        at: null,
        subject: <Alert type="error" showIcon message={t('m4cIntegrity')} />,
        detail: '—',
        push: '—',
        acked: null,
        invalid: true,
      }
    return {
      key: 'rule:' + x.id,
      source: 'rule',
      at: a.payload.evaluated_at,
      subject: <strong>{a.payload.rule_version.name}</strong>,
      detail: observationText(a.payload.observation),
      push: a.delivery ? tf('alerts.inApp', { status: term(t, a.delivery.status) }) : '—',
      acked: !!a.acknowledged_at,
      alertId: x.id,
      canRetry: !!a.delivery?.can_retry,
    }
  })

  const intradayRows: Row[] = (logs.data?.items ?? []).map((l: IntradayLog) => ({
    key: 'intraday:' + l.id,
    source: 'intraday',
    at: l.triggered_at,
    subject:
      l.instrument_id === SYSTEM_INSTRUMENT ? (
        <strong>{tf('alerts.systemRow')}</strong>
      ) : (
        <span>
          <strong>{shortCode(l.instrument_id)}</strong> {l.name}
        </span>
      ),
    detail:
      l.instrument_id === SYSTEM_INSTRUMENT ? (
        <span>
          <Tag color={EVENT_COLORS[l.event_kind]}>{tf('alerts.event.' + l.event_kind, { defaultValue: l.event_kind })}</Tag>
          {eventThreshold(l.event_kind, l.threshold, (n) => tf('alerts.overdueMinutes', { n }))}
        </span>
      ) : (
        <span>
          <Tag color={EVENT_COLORS[l.event_kind]}>{tf('alerts.event.' + l.event_kind, { defaultValue: l.event_kind })}</Tag>
          {l.price != null ? `¥${l.price.toFixed(2)} ` : ''}
          <ChangePct value={l.change_pct} /> · {tf('alerts.colThreshold')}{' '}
          {eventThreshold(l.event_kind, l.threshold, (n) => tf('alerts.overdueMinutes', { n }))}
        </span>
      ),
    push: <Tag color={l.webhook_ok ? 'green' : 'default'}>{l.webhook_ok ? tf('alerts.pushOk') : tf('alerts.pushNone')}</Tag>,
    acked: null,
  }))

  const rows = [...ruleRows, ...intradayRows]
    .filter((r) => source === 'all' || r.source === source)
    .filter((r) => status === 'all' || (r.acked !== null && r.acked === (status === 'acked')))
    .filter((r) => r.invalid || inRange(r.at, range))
    .sort((a, b) => (b.at ?? '').localeCompare(a.at ?? ''))

  const today = [...ruleRows, ...intradayRows].filter((r) => inRange(r.at, 'today')).length
  const unacked = ruleRows.filter((r) => r.acked === false).length
  const unread = inbox.filter((x) => x.notification && !x.notification.read_at).length

  return (
    <>
      <div className="formal-toolbar" style={{ justifyContent: 'flex-end', marginBottom: 12 }}>
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={busy}
          onClick={() => {
            refreshNow()
            logs.reload()
          }}
        >
          {tf('alerts.refresh')}
        </Button>
      </div>
      {error && !alert && !evaluation && <Alert type="error" showIcon message={term(t, error)} />}
      {!intradayAllowed && <Alert type="info" showIcon message={tf('alerts.intradayNoPerm')} style={{ marginBottom: 12 }} />}
      <KpiRow>
        <KpiCard label={tf('alerts.kpiToday')} value={today} testId="alert-today-kpi" />
        <KpiCard label={tf('alerts.kpiUnacked')} value={unacked} testId="alert-unacked-kpi" />
        <KpiCard label={tf('alerts.kpiUnread')} value={unread} />
      </KpiRow>
      <Panel
        title={`${tf('alerts.sourceRule')} · ${tf('alerts.sourceIntraday')}`}
        flush
        testId="alert-history-panel"
        extra={
          <Space size={8} wrap>
            <Select
              size="small"
              style={{ width: 120 }}
              value={source}
              onChange={setSource}
              aria-label={tf('alerts.colSource')}
              options={[
                { value: 'all', label: tf('alerts.sourceAll') },
                { value: 'rule', label: tf('alerts.sourceRule') },
                ...(intradayAllowed ? [{ value: 'intraday', label: tf('alerts.sourceIntraday') }] : []),
              ]}
            />
            <Select
              size="small"
              style={{ width: 120 }}
              value={status}
              onChange={setStatus}
              aria-label={tf('alerts.colStatus')}
              options={[
                { value: 'all', label: tf('alerts.statusAll') },
                { value: 'unacked', label: tf('alerts.statusUnacked') },
                { value: 'acked', label: tf('alerts.statusAcked') },
              ]}
            />
            <Select
              size="small"
              style={{ width: 120 }}
              value={range}
              onChange={setRange}
              aria-label={tf('alerts.colTime')}
              options={[
                { value: 'today', label: tf('alerts.rangeToday') },
                { value: '7d', label: tf('alerts.range7d') },
                { value: '30d', label: tf('alerts.range30d') },
                { value: 'all', label: tf('alerts.rangeAll') },
              ]}
            />
          </Space>
        }
      >
        <Table<Row>
          className="qa-table"
          size="small"
          rowKey="key"
          loading={logs.loading}
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          dataSource={rows}
          locale={{ emptyText: tf('alerts.historyEmpty') }}
          columns={[
            { title: tf('alerts.colTime'), dataIndex: 'at', width: 170, render: (v: string | null) => fmtCnTime(v) },
            {
              title: tf('alerts.colSource'),
              dataIndex: 'source',
              width: 100,
              render: (s: Source) => (
                <Tag color={s === 'rule' ? 'purple' : 'gold'}>
                  {s === 'rule' ? tf('alerts.sourceRule') : tf('alerts.sourceIntraday')}
                </Tag>
              ),
            },
            { title: tf('alerts.colSubject'), dataIndex: 'subject', width: 200 },
            { title: tf('alerts.colDetail'), dataIndex: 'detail' },
            { title: tf('alerts.colPush'), dataIndex: 'push', width: 130 },
            {
              title: tf('alerts.colStatus'),
              width: 190,
              render: (_v, r) =>
                r.acked === null ? (
                  <span className="qa-dim">{r.invalid ? '—' : tf('alerts.noAckNeeded')}</span>
                ) : (
                  <Space size={8}>
                    {r.acked ? (
                      <Tag color="success">{tf('alerts.acked')}</Tag>
                    ) : (
                      <Button size="small" type="primary" disabled={busy} onClick={() => acknowledgeInList(r.alertId!)}>
                        {tf('alerts.ack')}
                      </Button>
                    )}
                    <a className="qa-link" onClick={() => void openAlert(r.alertId!)}>
                      {tf('alerts.view')}
                    </a>
                    {r.canRetry && (
                      <a
                        className="qa-link"
                        onClick={() => {
                          const detail = alerts.find((x) => x.id === r.alertId)?.alert
                          if (detail) void retry(detail)
                        }}
                      >
                        {t('m4cRetry')}
                      </a>
                    )}
                  </Space>
                ),
            },
          ]}
        />
        {alertCursor && (
          <div className="formal-row-actions" style={{ padding: 12 }}>
            <Button size="small" disabled={busy} onClick={loadMoreAlerts}>
              {tf('alerts.loadMoreRule')}
            </Button>
          </div>
        )}
      </Panel>
      <InboxPanel ctrl={ctrl} />
      <AlertsModals ctrl={ctrl} />
    </>
  )
}

export function AlertHistoryPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  return (
    <FormalPage title={`${tn('nav.alerts')} · ${tn('nav.alertsHistory')}`} desc={tf('alerts.desc.history')} status="live">
      <Guard perm="alerts.manage">
        <HistoryContent />
      </Guard>
    </FormalPage>
  )
}

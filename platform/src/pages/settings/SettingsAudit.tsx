import { useMemo, useState } from 'react'
import { Select } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { AuditEvent, HealthComponent } from '@/mock/types'
import {
  AsyncBoundary,
  KpiCard,
  Mono,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  StatusTag,
  usePageLoad,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtNum } from '@/utils/format'

export default function SettingsAudit() {
  const { t } = useTranslation()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const [result, setResult] = useState('all')

  const rows = useMemo(
    () => db.audit.filter((event) => result === 'all' || event.result === result),
    [db.audit, result],
  )

  const auditColumns: ColumnsType<AuditEvent> = [
    { title: t('common.time'), width: 165, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.at, locale)}</span> },
    {
      title: t('settings.actor'),
      width: 130,
      render: (_v, row) => <span className="qa-small">{db.members.find((m) => m.id === row.actor)?.name ?? row.actor}</span>,
    },
    { title: t('settings.action'), width: 200, render: (_v, row) => <Mono>{row.action}</Mono> },
    { title: t('settings.workspace'), width: 170, render: (_v, row) => <span className="qa-small qa-muted"><Mono>{row.target}</Mono></span> },
    {
      title: t('settings.result'),
      width: 100,
      render: (_v, row) => (
        <StatusTag
          status={row.result}
          text={row.result === 'success' ? t('settings.success') : row.result === 'denied' ? t('settings.denied') : t('settings.failed')}
        />
      ),
    },
    { title: t('common.description'), render: (_v, row) => <span className="qa-small qa-muted">{row.detailZh}</span> },
  ]

  const healthColumns: ColumnsType<HealthComponent> = [
    {
      title: t('settings.component'),
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.name}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono>
          </div>
        </div>
      ),
    },
    {
      title: t('common.status'),
      width: 110,
      render: (_v, row) => (
        <StatusTag
          status={row.status}
          text={row.status === 'ok' ? t('settings.ok') : row.status === 'degraded' ? t('settings.degraded') : t('settings.down')}
        />
      ),
    },
    { title: t('settings.latency'), width: 100, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtNum(row.latencyMs, 0)} ms</span> },
    { title: t('common.description'), render: (_v, row) => <span className="qa-small qa-muted">{row.detail}</span> },
  ]

  const denied = db.audit.filter((a) => a.result === 'denied').length
  const downCount = db.health.filter((h) => h.status !== 'ok').length

  return (
    <>
      <PageHeader title={`${t('settings.title')} · ${t('settings.audit')}`} desc={t('settings.desc')} />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('settings.auditEvents')} value={db.audit.length} foot={t('settings.actor')} />
              <KpiCard label={t('settings.denied')} value={denied} tone={denied > 0 ? 'down' : 'flat'} foot={t('common.readOnlyHint')} />
              <KpiCard label={t('settings.health')} value={db.health.length} foot={`${downCount} ${t('settings.degraded')}`} />
              <KpiCard label={t('settings.ok')} value={db.health.filter((h) => h.status === 'ok').length} foot={t('settings.component')} />
            </div>

            <Panel title={t('settings.health')} flush>
              <DataTable rowKey="id" columns={healthColumns} dataSource={db.health} pagination={false} testId="table-health" />
            </Panel>

            <Panel
              title={t('settings.auditEvents')}
              flush
              extra={
                <Select
                  size="small"
                  style={{ width: 130 }}
                  value={result}
                  onChange={setResult}
                  options={[
                    { value: 'all', label: t('common.all') },
                    { value: 'success', label: t('settings.success') },
                    { value: 'denied', label: t('settings.denied') },
                    { value: 'failed', label: t('settings.failed') },
                  ]}
                  data-testid="select-audit-result"
                />
              }
            >
              <DataTable rowKey="id" columns={auditColumns} dataSource={rows} testId="table-audit" />
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

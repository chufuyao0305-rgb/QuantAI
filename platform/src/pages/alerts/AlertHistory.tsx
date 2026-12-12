import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { ackAlert } from '@/mock/api'
import type { AlertEvent } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

export default function AlertHistory() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [ruleFilter, setRuleFilter] = useState('ALL')
  const [ackFilter, setAckFilter] = useState('ALL')

  const rows = useMemo(
    () =>
      db.alerts
        .filter((a) => (ruleFilter === 'ALL' ? true : a.ruleId === ruleFilter))
        .filter((a) => (ackFilter === 'ALL' ? true : ackFilter === 'unread' ? !a.ack : a.ack)),
    [db.alerts, ruleFilter, ackFilter],
  )

  const columns: ColumnsType<AlertEvent> = [
    {
      title: t('alerts.triggeredAt'),
      width: 160,
      render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.triggeredAt, locale)}</span>,
    },
    { title: t('alerts.ruleName'), width: 200, render: (_v, row) => <span className="qa-small">{row.ruleName}</span> },
    {
      title: t('common.description'),
      render: (_v, row) => (
        <div>
          <div className="qa-small">{locale === 'zh-CN' ? row.messageZh : row.messageEn}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.instrumentId ? (
              <a className="qa-link" onClick={() => navigate(`/stocks/${row.instrumentId}`)}>
                {row.instrumentId}
              </a>
            ) : null}
          </div>
        </div>
      ),
    },
    { title: t('alerts.value'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{row.value}</span> },
    { title: t('alerts.threshold'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{row.threshold}</span> },
    { title: t('alerts.notifyResult'), width: 200, render: (_v, row) => <span className="qa-small qa-dim">{row.notifyResult}</span> },
    {
      title: t('common.status'),
      width: 100,
      render: (_v, row) => <StatusTag status={row.ack ? 'succeeded' : 'running'} text={row.ack ? t('alerts.acked') : t('alerts.unread')} />,
    },
    {
      title: t('common.actions'),
      width: 110,
      render: (_v, row) =>
        row.ack ? (
          <span className="qa-dim qa-small">—</span>
        ) : (
          <Button
            size="small"
            type="link"
            disabled={!canRun}
            onClick={async () => {
              try {
                await ackAlert(row.id)
                message.success(t('alerts.ack'))
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
            data-testid={`button-ack-${row.id}`}
          >
            {t('alerts.ack')}
          </Button>
        ),
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('alerts.title')} · ${t('alerts.history')}`}
        desc={t('alerts.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/alerts/rules')}>
            {t('alerts.rules')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <Panel
            title={t('alerts.history')}
            flush
            extra={
              <div className="qa-flex" style={{ gap: 8 }}>
                <Select
                  size="small"
                  style={{ width: 180 }}
                  value={ruleFilter}
                  onChange={setRuleFilter}
                  data-testid="select-alert-rule"
                  options={[{ value: 'ALL', label: t('common.all') }, ...db.alertRules.map((r) => ({ value: r.id, label: r.name }))]}
                />
                <Select
                  size="small"
                  style={{ width: 120 }}
                  value={ackFilter}
                  onChange={setAckFilter}
                  options={[
                    { value: 'ALL', label: t('common.all') },
                    { value: 'unread', label: t('alerts.unread') },
                    { value: 'read', label: t('alerts.acked') },
                  ]}
                />
              </div>
            }
          >
            <DataTable rowKey="id" columns={columns} dataSource={rows} testId="table-alerts" />
          </Panel>
        )}
      </AsyncBoundary>
    </>
  )
}

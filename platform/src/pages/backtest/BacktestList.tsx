import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Select } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined, SwapOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { Backtest } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtNum, fmtPct, signedClass } from '@/utils/format'

export default function BacktestList() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const [modeFilter, setModeFilter] = useState<string>('ALL')
  const [statusFilter, setStatusFilter] = useState<string>('ALL')

  const rows = useMemo(
    () =>
      db.backtests
        .filter((b) => (modeFilter === 'ALL' ? true : b.mode === modeFilter))
        .filter((b) => (statusFilter === 'ALL' ? true : b.status === statusFilter)),
    [db.backtests, modeFilter, statusFilter],
  )

  const columns: ColumnsType<Backtest> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => navigate(`/backtests/${row.id}`)} data-testid={`link-backtest-${row.id}`}>
            {row.name}
          </a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.id} · {row.strategyId} v{row.strategyVersion} · {row.datasetId}
          </div>
        </div>
      ),
    },
    {
      title: t('backtest.mode'),
      width: 100,
      render: (_v, row) => (
        <StatusTag status={row.mode} text={row.mode === 'strict' ? t('backtest.strictBadge') : t('backtest.exploratoryBadge')} />
      ),
    },
    { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} /> },
    { title: t('common.period'), width: 180, render: (_v, row) => <span className="qa-mono qa-small">{row.start} → {row.end}</span> },
    {
      title: t('backtest.annualReturn'),
      align: 'right',
      width: 110,
      render: (_v, row) => <span className={`qa-num ${signedClass(row.metrics?.annualReturn)}`}>{row.metrics ? fmtPct(row.metrics.annualReturn) : '—'}</span>,
      sorter: (a, b) => (a.metrics?.annualReturn ?? -999) - (b.metrics?.annualReturn ?? -999),
    },
    {
      title: t('backtest.maxDrawdown'),
      align: 'right',
      width: 110,
      render: (_v, row) => <span className="qa-num down">{row.metrics ? fmtPct(row.metrics.maxDrawdown) : '—'}</span>,
    },
    { title: t('backtest.sharpe'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{row.metrics ? fmtNum(row.metrics.sharpe, 2) : '—'}</span> },
    { title: t('common.createdAt'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 120,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 2 }} onClick={(e) => e.stopPropagation()}>
          <Button size="small" type="link" onClick={() => navigate(`/backtests/${row.id}`)}>
            {t('common.detail')}
          </Button>
          <Button size="small" type="link" onClick={() => navigate(`/backtests/compare?ids=${row.id}`)}>
            {t('backtest.compare')}
          </Button>
        </div>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={t('backtest.title')}
        desc={t('backtest.desc')}
        actions={
          <>
            <Button size="small" icon={<PlusOutlined />} type="primary" onClick={() => navigate('/backtests/new')} data-testid="button-new-backtest">
              {t('backtest.newBacktest')}
            </Button>
            <Button size="small" icon={<SwapOutlined />} onClick={() => navigate('/backtests/compare')}>
              {t('backtest.compare')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <Panel title={t('backtest.list')} flush extra={<span className="qa-dim qa-small">{rows.length} / {db.backtests.length}</span>}>
            <div style={{ padding: 10, borderBottom: '1px solid var(--qa-border)', display: 'flex', gap: 8 }}>
              <Select
                size="small"
                style={{ width: 160 }}
                value={modeFilter}
                onChange={setModeFilter}
                data-testid="select-backtest-mode"
                options={[
                  { value: 'ALL', label: t('common.all') },
                  { value: 'strict', label: t('backtest.strict') },
                  { value: 'exploratory', label: t('backtest.exploratory') },
                ]}
              />
              <Select
                size="small"
                style={{ width: 150 }}
                value={statusFilter}
                onChange={setStatusFilter}
                options={[
                  { value: 'ALL', label: t('common.all') },
                  { value: 'succeeded', label: t('taskStatus.succeeded') },
                  { value: 'running', label: t('taskStatus.running') },
                  { value: 'queued', label: t('taskStatus.queued') },
                  { value: 'failed', label: t('taskStatus.failed') },
                ]}
              />
            </div>
            <DataTable rowKey="id" columns={columns} dataSource={rows} testId="table-backtests" onRowClick={(row) => navigate(`/backtests/${row.id}`)} />
          </Panel>
        )}
      </AsyncBoundary>
    </>
  )
}

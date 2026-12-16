import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Select } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { AiAnalysis } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, StatusTag, usePageLoad } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtUsd } from '@/utils/format'

export default function AiRuns() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const [statusFilter, setStatusFilter] = useState<string>('ALL')
  const [workflowFilter, setWorkflowFilter] = useState<string>('ALL')

  const rows = useMemo(
    () =>
      db.analyses
        .filter((a) => (statusFilter === 'ALL' ? true : a.status === statusFilter))
        .filter((a) => (workflowFilter === 'ALL' ? true : a.workflowId === workflowFilter)),
    [db.analyses, statusFilter, workflowFilter],
  )

  const columns: ColumnsType<AiAnalysis> = [
    {
      title: t('common.code'),
      width: 90,
      render: (_v, row) => (
        <a className="qa-link" onClick={() => navigate(`/ai-research/runs/${row.id}`)} data-testid={`link-analysis-${row.id}`}>
          {row.id}
        </a>
      ),
    },
    {
      title: t('ai.instruments'),
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 4, flexWrap: 'wrap' }}>
          {row.instrumentIds.map((id) => {
            const ins = db.instruments.find((i) => i.id === id)
            return (
              <a key={id} className="qa-link qa-small" onClick={(e) => { e.stopPropagation(); navigate(`/stocks/${id}`) }}>
                {ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : id}
              </a>
            )
          })}
        </div>
      ),
    },
    { title: t('ai.workflow'), width: 120, render: (_v, row) => <span className="qa-mono qa-small">{row.workflowId}</span> },
    { title: t('common.status'), width: 110, render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} /> },
    { title: t('common.asOf'), width: 100, render: (_v, row) => <span className="qa-mono qa-small">{row.asOf}</span> },
    { title: t('ai.cost'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtUsd(row.costUsd)}</span> },
    {
      title: t('common.report'),
      width: 100,
      render: (_v, row) =>
        row.reportId ? (
          <a className="qa-link qa-small" onClick={(e) => { e.stopPropagation(); navigate(`/reports/${row.reportId}`) }}>
            {row.reportId}
          </a>
        ) : (
          <span className="qa-dim qa-small">—</span>
        ),
    },
    { title: t('common.time'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
  ]

  return (
    <>
      <PageHeader
        title={`${t('ai.title')} · ${t('ai.runs')}`}
        desc={t('ai.desc')}
        actions={
          <>
            <Button size="small" type="primary" onClick={() => navigate('/ai-research/new')}>
              {t('ai.new')}
            </Button>
            <Button size="small" onClick={() => navigate('/ai-research/workflows')}>
              {t('ai.workflows')}
            </Button>
          </>
        }
      />
      <AsyncBoundary state={load}>
        {() => (
          <Panel title={t('ai.runs')} flush extra={<span className="qa-dim qa-small">{rows.length} / {db.analyses.length}</span>}>
            <div style={{ padding: 10, borderBottom: '1px solid var(--qa-border)', display: 'flex', gap: 8 }}>
              <Select
                size="small"
                style={{ width: 140 }}
                value={statusFilter}
                onChange={setStatusFilter}
                data-testid="select-analysis-status"
                options={[
                  { value: 'ALL', label: t('common.all') },
                  { value: 'queued', label: t('taskStatus.queued') },
                  { value: 'running', label: t('taskStatus.running') },
                  { value: 'succeeded', label: t('taskStatus.succeeded') },
                  { value: 'failed', label: t('taskStatus.failed') },
                  { value: 'cancelled', label: t('taskStatus.cancelled') },
                ]}
              />
              <Select
                size="small"
                style={{ width: 200 }}
                value={workflowFilter}
                onChange={setWorkflowFilter}
                options={[{ value: 'ALL', label: t('common.all') }, ...db.workflows.map((w) => ({ value: w.id, label: `${locale === 'zh-CN' ? w.nameZh : w.nameEn} v${w.version}` }))]}
              />
            </div>
            <DataTable rowKey="id" columns={columns} dataSource={rows} testId="table-analyses" onRowClick={(row) => navigate(`/ai-research/runs/${row.id}`)} />
          </Panel>
        )}
      </AsyncBoundary>
    </>
  )
}

import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Input, Select } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { Report } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

export default function ReportList() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const [typeFilter, setTypeFilter] = useState('ALL')
  const [instrument, setInstrument] = useState('ALL')
  const [keyword, setKeyword] = useState('')

  const typeLabel = (type: Report['type']) =>
    type === 'ai'
      ? t('reports.aiType')
      : type === 'quant'
        ? t('reports.quantType')
        : type === 'backtest'
          ? t('reports.backtestType')
          : type === 'screen'
            ? t('reports.screenType')
            : t('reports.customType')

  const rows = useMemo(
    () =>
      db.reports
        .filter((r) => (typeFilter === 'ALL' ? true : r.type === typeFilter))
        .filter((r) => (instrument === 'ALL' ? true : r.instrumentIds.includes(instrument)))
        .filter((r) => {
          const kw = keyword.trim()
          if (!kw) return true
          return (locale === 'zh-CN' ? r.titleZh : r.titleEn).includes(kw)
        }),
    [db.reports, typeFilter, instrument, keyword, locale],
  )

  const columns: ColumnsType<Report> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => navigate(`/reports/${row.id}`)} data-testid={`link-report-${row.id}`}>
            {locale === 'zh-CN' ? row.titleZh : row.titleEn}
          </a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.id} · {row.instrumentIds.join(', ')}
          </div>
        </div>
      ),
    },
    { title: t('reports.type'), width: 110, render: (_v, row) => typeLabel(row.type) },
    {
      title: t('reports.facts'),
      width: 200,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 6 }}>
          <span className="qa-small up">F {row.facts.length}</span>
          <span className="qa-small">I {row.inferences.length}</span>
          <span className="qa-small down">R {row.risks.length}</span>
          <span className="qa-small qa-dim">G {row.gaps.length}</span>
        </div>
      ),
    },
    { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status} text={row.status === 'published' ? t('reports.published') : t('reports.draft')} /> },
    { title: t('common.asOf'), width: 100, render: (_v, row) => <span className="qa-mono qa-small">{row.asOf}</span> },
    { title: t('common.createdAt'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 100,
      render: (_v, row) => (
        <Button size="small" type="link" onClick={() => navigate(`/reports/${row.id}`)}>
          {t('common.detail')}
        </Button>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={t('reports.title')}
        desc={t('reports.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/ai-research/runs')}>
            {t('ai.runs')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <Panel title={t('reports.list')} flush extra={<span className="qa-dim qa-small">{rows.length} / {db.reports.length}</span>}>
            <div style={{ padding: 10, borderBottom: '1px solid var(--qa-border)', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Input
                size="small"
                allowClear
                style={{ width: 240 }}
                placeholder={t('common.search')}
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                data-testid="input-report-search"
              />
              <Select
                size="small"
                style={{ width: 150 }}
                value={typeFilter}
                onChange={setTypeFilter}
                data-testid="select-report-type"
                options={[
                  { value: 'ALL', label: t('common.all') },
                  { value: 'ai', label: t('reports.aiType') },
                  { value: 'quant', label: t('reports.quantType') },
                  { value: 'backtest', label: t('reports.backtestType') },
                  { value: 'screen', label: t('reports.screenType') },
                ]}
              />
              <Select
                size="small"
                style={{ width: 200 }}
                value={instrument}
                onChange={setInstrument}
                options={[{ value: 'ALL', label: t('common.all') }, ...db.instruments.map((i) => ({ value: i.id, label: `${locale === 'zh-CN' ? i.nameZh : i.nameEn} (${i.symbol})` }))]}
              />
            </div>
            <DataTable rowKey="id" columns={columns} dataSource={rows} testId="table-reports" />
          </Panel>
        )}
      </AsyncBoundary>
    </>
  )
}

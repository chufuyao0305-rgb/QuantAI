import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button, message } from 'antd'
import { DownloadOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { exportReport, saveReportDraft } from '@/mock/api'
import type { ReportClaim } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

function ClaimBlock({ claim, kind, locale }: { claim: ReportClaim; kind: 'fact' | 'infer' | 'risk' | 'gap'; locale: 'zh-CN' | 'en-US' }) {
  return (
    <div className={`qa-claim ${kind}`}>
      <div className="qa-claim-head">
        <span className="qa-pill qa-pill-neutral">{kind.toUpperCase()}</span>
        {claim.evidenceIds.map((id) => (
          <span key={id} className="qa-code">
            {id}
          </span>
        ))}
      </div>
      <div className="qa-claim-body">{locale === 'zh-CN' ? claim.textZh : claim.textEn}</div>
    </div>
  )
}

export default function ReportDetail() {
  const { t } = useTranslation()
  const { reportId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([reportId])
  const { canRun } = usePermission()
  const [busy, setBusy] = useState(false)

  const report = db.reports.find((r) => r.id === reportId)
  const task = db.tasks.find((x) => x.relatedId === reportId && x.kind === 'export' && x.status !== 'failed')

  if (!report) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.reportMissing')} · {reportId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/reports')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  const exportMd = async () => {
    setBusy(true)
    try {
      const result = await exportReport(report.id)
      const lines = [
        `# ${locale === 'zh-CN' ? report.titleZh : report.titleEn}`,
        '',
        `- as_of: ${report.asOf}`,
        `- generated: ${report.createdAt}`,
        `- workflow: ${report.workflowVersion ?? '—'}`,
        `- model: ${report.modelVersion ?? '—'}`,
        '',
        `## ${t('reports.facts')}`,
        ...report.facts.map((f) => `- ${locale === 'zh-CN' ? f.textZh : f.textEn}`),
        '',
        `## ${t('reports.inferences')}`,
        ...report.inferences.map((f) => `- ${locale === 'zh-CN' ? f.textZh : f.textEn}`),
        '',
        `## ${t('reports.risks')}`,
        ...report.risks.map((f) => `- ${locale === 'zh-CN' ? f.textZh : f.textEn}`),
        '',
        `## ${t('reports.gaps')}`,
        ...report.gaps.map((f) => `- ${locale === 'zh-CN' ? f.textZh : f.textEn}`),
        '',
        `> ${t('common.demoNotice')}`,
      ]
      const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${report.id}.md`
      a.click()
      URL.revokeObjectURL(url)
      message.success(t('reports.exportStarted'))
      void result
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title={t('reports.title')}
        desc={locale === 'zh-CN' ? report.titleZh : report.titleEn}
        actions={
          <>
            <Button size="small" icon={<DownloadOutlined />} disabled={!canRun} loading={busy} onClick={exportMd} data-testid="button-export-report">
              {t('reports.export')}
            </Button>
            {report.status === 'draft' ? (
              <Button
                size="small"
                disabled={!canRun}
                onClick={async () => {
                  try {
                    await saveReportDraft(report.id, { status: 'published' })
                    message.success(t('reports.published'))
                  } catch (error) {
                    message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                  }
                }}
                data-testid="button-publish-report"
              >
                {t('reports.publish')}
              </Button>
            ) : null}
            <Button size="small" onClick={() => navigate('/reports')}>
              {t('common.back')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('common.status'), value: <StatusTag status={report.status} text={report.status === 'published' ? t('reports.published') : t('reports.draft')} /> },
                  { label: t('common.asOf'), value: <span className="qa-mono">{report.asOf}</span> },
                  { label: t('reports.run'), value: report.runId ? <a className="qa-link" onClick={() => navigate(`/ai-research/runs/${report.runId}`)}>{report.runId}</a> : '—' },
                  { label: t('reports.workflowVersion'), value: <span className="qa-mono">{report.workflowVersion ?? '—'}</span> },
                  { label: t('reports.modelVersion'), value: <span className="qa-mono">{report.modelVersion ?? '—'}</span> },
                  { label: t('common.createdAt'), value: <span className="qa-mono qa-small">{fmtDateTime(report.createdAt, locale)}</span> },
                  {
                    label: t('ai.instruments'),
                    value: (
                      <div className="qa-flex" style={{ gap: 6, flexWrap: 'wrap' }}>
                        {report.instrumentIds.map((id) => {
                          const ins = db.instruments.find((i) => i.id === id)
                          return (
                            <a key={id} className="qa-link qa-small" onClick={() => navigate(`/stocks/${id}`)}>
                              {ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : id}
                            </a>
                          )
                        })}
                      </div>
                    ),
                  },
                  { label: t('reports.export'), value: task ? <span className="qa-code">{task.id}</span> : '—' },
                ]}
              />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={`${t('reports.facts')} · ${report.facts.length}`}>
                {report.facts.map((f) => (
                  <ClaimBlock key={f.id} claim={f} kind="fact" locale={locale} />
                ))}
              </Panel>
              <Panel title={`${t('reports.inferences')} · ${report.inferences.length}`}>
                {report.inferences.map((f) => (
                  <ClaimBlock key={f.id} claim={f} kind="infer" locale={locale} />
                ))}
              </Panel>
              <Panel title={`${t('reports.risks')} · ${report.risks.length}`}>
                {report.risks.map((f) => (
                  <ClaimBlock key={f.id} claim={f} kind="risk" locale={locale} />
                ))}
              </Panel>
              <Panel title={`${t('reports.gaps')} · ${report.gaps.length}`} extra={<span className="qa-dim qa-small">{t('reports.newVersionHint')}</span>}>
                {report.gaps.length === 0 ? <div className="qa-small qa-dim">{t('reports.emptyGaps')}</div> : null}
                {report.gaps.map((f) => (
                  <ClaimBlock key={f.id} claim={f} kind="gap" locale={locale} />
                ))}
              </Panel>
            </div>

            <Panel title={t('reports.evidence')} flush>
              {report.evidence.length === 0 ? (
                <div className="qa-dim qa-small" style={{ padding: 16 }}>{t('reports.noEvidence')}</div>
              ) : (
                <DataTable
                  rowKey="id"
                  pagination={false}
                  testId="table-report-evidence"
                  columns={[
                    { title: t('reports.evidenceRef'), width: 220, render: (_v, row) => <span className="qa-code">{row.id}</span> },
                    { title: t('common.type'), width: 100, render: (_v, row) => row.kind },
                    { title: t('common.name'), render: (_v, row) => (locale === 'zh-CN' ? row.labelZh : row.labelEn) },
                    { title: t('common.source'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{row.source}</span> },
                    { title: 'ref', width: 260, render: (_v, row) => <span className="qa-code">{row.ref}</span> },
                  ]}
                  dataSource={report.evidence}
                />
              )}
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

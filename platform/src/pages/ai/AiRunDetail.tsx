import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Alert, Button, Progress, Tag, message } from 'antd'
import { CopyOutlined, StopOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { cancelAnalysis, retryAnalysis } from '@/mock/api'
import {
  AsyncBoundary,
  FieldGrid,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtUsd } from '@/utils/format'

export default function AiRunDetail() {
  const { t } = useTranslation()
  const { analysisId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([analysisId])
  const { canRun } = usePermission()
  const [busy, setBusy] = useState(false)

  const analysis = db.analyses.find((a) => a.id === analysisId)
  const task = db.tasks.find((x) => x.id === analysis?.taskId)
  const report = db.reports.find((r) => r.id === analysis?.reportId)
  const workflow = db.workflows.find((w) => w.id === analysis?.workflowId)

  if (!analysis) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.analysisMissing')} · {analysisId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/ai-research/runs')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  const cancel = async () => {
    setBusy(true)
    try {
      await cancelAnalysis(analysis.id)
      message.info(t('ai.cancelledHint'))
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const retry = async () => {
    setBusy(true)
    try {
      const result = await retryAnalysis(analysis.id)
      message.success(t('common.success'))
      navigate(`/ai-research/runs/${result.analysisId}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const running = analysis.status === 'running' || analysis.status === 'queued'

  return (
    <>
      <PageHeader
        title={`${t('ai.runs')} · ${analysis.id}`}
        desc={`${analysis.instrumentIds.join(' / ')} · ${locale === 'zh-CN' ? workflow?.nameZh : workflow?.nameEn}`}
        actions={
          <>
            {running ? (
              <Button size="small" danger icon={<StopOutlined />} disabled={!canRun} loading={busy} onClick={cancel} data-testid="button-cancel-analysis">
                {t('ai.cancelAnalysis')}
              </Button>
            ) : null}
            {!running ? (
              <Button size="small" icon={<CopyOutlined />} disabled={!canRun} loading={busy} onClick={retry} data-testid="button-retry-analysis">
                {t('ai.retry')}
              </Button>
            ) : null}
            {report ? (
              <Button size="small" type="primary" onClick={() => navigate(`/reports/${report.id}`)} data-testid="button-view-report">
                {t('ai.viewReport')}
              </Button>
            ) : null}
            <Button size="small" onClick={() => navigate('/ai-research/runs')}>
              {t('common.back')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            {task ? (
              <div className="qa-panel" style={{ padding: 12 }}>
                <div className="qa-flex-between">
                  <div className="qa-flex" style={{ gap: 8 }}>
                    <StatusTag status={task.status} text={t(`taskStatus.${task.status}` as never)} />
                    <span className="qa-small qa-muted">
                      {task.progress}% · {t('common.progress')}
                    </span>
                    {task.failureCode ? <Tag color="red" bordered={false}>{task.failureCode}</Tag> : null}
                  </div>
                  <div className="qa-flex" style={{ gap: 8 }}>
                    <a className="qa-link qa-small" onClick={() => navigate(`/tasks/${task.id}`)} data-testid="link-analysis-task">
                      {t('common.taskLink')} {task.id}
                    </a>
                    <span className="qa-small qa-dim">{fmtDateTime(task.createdAt, locale)}</span>
                  </div>
                </div>
                <Progress percent={task.progress} size="small" strokeColor="var(--qa-accent)" showInfo={false} style={{ marginTop: 6 }} />
              </div>
            ) : null}

            {analysis.status === 'failed' ? (
              <Alert
                type="error"
                showIcon
                message={t('ai.failedReason')}
                description={`${locale === 'zh-CN' ? analysis.failureZh : analysis.failureEn} ${analysis.failureCode ? `· ${analysis.failureCode}` : ''}`}
                data-testid="alert-analysis-failed"
              />
            ) : null}
            {analysis.status === 'cancelled' ? <Alert type="warning" showIcon message={t('taskStatus.cancelled')} description={t('ai.cancelledHint')} /> : null}

            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('common.status'), value: <StatusTag status={analysis.status} text={t(`taskStatus.${analysis.status}` as never)} /> },
                  { label: t('ai.workflow'), value: `${locale === 'zh-CN' ? workflow?.nameZh : workflow?.nameEn} v${analysis.workflowVersion ?? 'legacy'}` },
                  { label: t('ai.model'), value: <span className="qa-mono">{analysis.modelConfigId}</span> },
                  { label: t('ai.asOf'), value: <span className="qa-mono">{analysis.asOf}</span> },
                  { label: t('ai.budget'), value: <span className="qa-mono">{fmtUsd(analysis.budgetUsd)}</span> },
                  { label: t('ai.cost'), value: <span className="qa-mono">{fmtUsd(analysis.costUsd)}</span> },
                  { label: t('ai.tokens'), value: <span className="qa-mono">{analysis.tokens.toLocaleString()}</span> },
                  { label: t('common.owner'), value: analysis.taskId },
                ]}
              />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={t('ai.agents')} flush>
                <DataTable
                  rowKey="key"
                  pagination={false}
                  testId="table-analysis-steps"
                  columns={[
                    {
                      title: t('ai.steps'),
                      render: (_v, row) => (
                        <div>
                          <div className="qa-small" style={{ fontWeight: 600 }}>
                            {locale === 'zh-CN' ? row.nameZh : row.nameEn}
                          </div>
                          <div className="qa-dim" style={{ fontSize: 10.5 }}>
                            {locale === 'zh-CN' ? row.outputZh : row.outputEn}
                          </div>
                        </div>
                      ),
                    },
                    {
                      title: t('common.status'),
                      width: 100,
                      render: (_v, row) => (
                        <StatusTag
                          status={row.status === 'done' ? 'succeeded' : row.status === 'running' ? 'running' : row.status === 'failed' ? 'failed' : 'queued'}
                          text={t(`ai.status${row.status === 'done' ? 'Done' : row.status === 'running' ? 'Running' : row.status === 'failed' ? 'Failed' : 'Pending'}` as never)}
                        />
                      ),
                    },
                    { title: t('ai.tokens'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{row.tokens.toLocaleString()}</span> },
                    { title: t('ai.cost'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{fmtUsd(row.costUsd)}</span> },
                  ]}
                  dataSource={analysis.steps}
                />
              </Panel>

              <Panel title={t('ai.evidence')} extra={<span className="qa-dim qa-small">{t('ai.evidenceHint')}</span>} flush>
                {analysis.evidence.length === 0 ? (
                  <div className="qa-dim qa-small" style={{ padding: 16 }}>
                    {t('ai.noReport')}
                  </div>
                ) : (
                  <DataTable
                    rowKey="id"
                    pagination={false}
                    testId="table-analysis-evidence"
                    columns={[
                      { title: t('common.type'), width: 100, render: (_v, row) => <Tag bordered={false}>{row.kind}</Tag> },
                      { title: t('common.name'), render: (_v, row) => (locale === 'zh-CN' ? row.labelZh : row.labelEn) },
                      { title: t('common.source'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{row.source}</span> },
                      { title: t('common.asOf'), width: 140, render: (_v, row) => <span className="qa-mono qa-small">{row.asOf.slice(0, 19)}</span> },
                    ]}
                    dataSource={analysis.evidence}
                  />
                )}
              </Panel>
            </div>

            {report ? (
              <Panel title={t('common.report')} extra={<Button size="small" type="link" onClick={() => navigate(`/reports/${report.id}`)}>{t('common.view')}</Button>}>
                <div className="qa-small" style={{ fontWeight: 600 }}>{locale === 'zh-CN' ? report.titleZh : report.titleEn}</div>
                <div className="qa-dim qa-small qa-mt8">
                  {t('reports.facts')} {report.facts.length} · {t('reports.inferences')} {report.inferences.length} · {t('reports.risks')} {report.risks.length} · {t('reports.gaps')} {report.gaps.length}
                </div>
              </Panel>
            ) : null}
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

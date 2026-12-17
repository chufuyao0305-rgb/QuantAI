import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'
import { useFormal } from '../../context'
import { useState } from 'react'
import { useLoad, Loadable, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Descriptions, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { EvidenceDetails } from '@/identity/DailyHistory'
import { BackLink, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 报告详情                                                            */
/* ------------------------------------------------------------------ */
type ReportDetail = {
  id: string
  run_id: string
  created_at: string
  sha256: string
  report: {
    engine?: string
    workflow_execution?: { steps: { id?: string; node: string; output: Record<string, unknown> }[] }
    engine_result?: {
      commit: string
      model?: string
      usage: { inputTokens: number; outputTokens: number }
      events: { seq: number; type: string }[]
    } | null
    inputs: { dataset_version_id: string; model_config_version_id: string; as_of: string }
    facts: { code: string; snapshot_id: string; sha256: string }[]
    inferences: string[]
    risks: string[]
    uncertainties: string[]
  }
}

export function ReportDetailPage() {
  const { reportId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const { api, onExpired } = useFormal()
  const [evidence, setEvidence] = useState<string>()
  const detail = useLoad<ReportDetail>(reportId ? 'reports/' + reportId : null)
  const report = detail.data?.report
  const mismatch = detail.data && detail.data.id !== reportId
  return (
    <FormalPage
      title={`${tn('nav.reports')} · ${tf('title.reportDetail')}`}
      desc={tf('desc.reportDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/reports" label={tn('nav.reports')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={detail.reload}>
            {t('reload')}
          </Button>
          {detail.data && (
            <Button size="small" href={'/api/v1/reports/' + reportId + '/download'}>
              {t('reportDownload')}
            </Button>
          )}
        </>
      }
    >
      <Guard perm="models.read">
        <Loadable loading={detail.loading} error={mismatch ? 'missing' : detail.error} reload={detail.reload}>
          {report && detail.data && (
            <>
              <Alert type="warning" showIcon message={t('reportsHint')} />
              <Panel title={tf('ui.reportInputs')} testId="report-inputs">
                <Descriptions column={2} size="small" bordered>
                  <Descriptions.Item label={t('reportSnapshot')}>{report.inputs.dataset_version_id}</Descriptions.Item>
                  <Descriptions.Item label={t('reportModel')}>{report.inputs.model_config_version_id}</Descriptions.Item>
                  <Descriptions.Item label={t('reportAsOf')}>{report.inputs.as_of}</Descriptions.Item>
                  <Descriptions.Item label={tf('ui.createdAt')}>{detail.data.created_at}</Descriptions.Item>
                  <Descriptions.Item label={t('reportHash')} span={2}>
                    <span className="qa-mono qa-small" style={{ overflowWrap: 'anywhere' }}>
                      {detail.data.sha256}
                    </span>
                  </Descriptions.Item>
                </Descriptions>
              </Panel>
              <div className="formal-row-actions">
                <Button size="small" onClick={() => setEvidence(report.inputs.dataset_version_id)}>
                  {t('historyTitle')}
                </Button>
              </div>
              {report.workflow_execution && <Panel title={tf('workflow.execution')} testId="workflow-report">
                {report.workflow_execution.steps.map((step) => <div key={step.id ?? step.node}>
                  <strong>{tf('workflow.node.' + step.node)}</strong>
                  <pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(step.output, null, 2)}</pre>
                </div>)}
              </Panel>}
              {report.engine_result && (
                <Panel title={t('reportEngine')} testId="report-engine">
                  <p className="qa-dim formal-note">{t('reportEngineHint')}</p>
                  <Descriptions column={2} size="small" bordered>
                    <Descriptions.Item label={t('reportEngine')}>{report.engine ?? '—'}{report.engine_result.model && ` · ${report.engine_result.model}`}</Descriptions.Item>
                    <Descriptions.Item label="commit">
                      <span className="qa-mono qa-small">{report.engine_result.commit}</span>
                    </Descriptions.Item>
                    <Descriptions.Item label={t('reportInputTokens')}>
                      {report.engine_result.usage.inputTokens}
                    </Descriptions.Item>
                    <Descriptions.Item label={t('reportOutputTokens')}>
                      {report.engine_result.usage.outputTokens}
                    </Descriptions.Item>
                  </Descriptions>
                  <ol className="formal-event-list">
                    {report.engine_result.events.map((event) => (
                      <li key={event.seq}>
                        <span className="qa-mono">#{event.seq}</span> · {event.type}
                      </li>
                    ))}
                  </ol>
                </Panel>
              )}
              <Panel title={t('reportFacts')} flush testId="report-facts">
                <Table<ReportDetail['report']['facts'][number]>
                  className="qa-table"
                  rowKey={(r, i) => `${r.code}-${i}`}
                  size="small"
                  pagination={false}
                  dataSource={report.facts}
                  locale={{ emptyText: t('reportNone') }}
                  columns={[
                    { title: tf('ui.code'), dataIndex: 'code', render: (v: string) => term(t, v) },
                    { title: t('reportSnapshot'), dataIndex: 'snapshot_id' },
                    {
                      title: t('reportHash'),
                      dataIndex: 'sha256',
                      render: (v: string) => (
                        <span className="qa-mono qa-small" title={v}>
                          {short(v)}
                        </span>
                      ),
                    },
                  ]}
                />
              </Panel>
              <div className="formal-grid-3">
                {(
                  [
                    [t('reportInferences'), report.inferences],
                    [t('reportRisks'), report.risks],
                    [t('reportUncertainties'), report.uncertainties],
                  ] as [string, string[]][]
                ).map(([title, list]) => (
                  <Panel key={title} title={title}>
                    {list.length === 0 ? (
                      <p className="qa-dim formal-note">{t('reportNone')}</p>
                    ) : (
                      <ul className="formal-bullet-list">
                        {list.map((item, i) => (
                          <li key={i}>{term(t, item)}</li>
                        ))}
                      </ul>
                    )}
                  </Panel>
                ))}
              </div>
            </>
          )}
        </Loadable>
        {evidence && (
          <EvidenceDetails
            snapshotId={evidence}
            api={api}
            onExpired={onExpired}
            onClose={() => setEvidence(undefined)}
          />
        )}
      </Guard>
    </FormalPage>
  )
}

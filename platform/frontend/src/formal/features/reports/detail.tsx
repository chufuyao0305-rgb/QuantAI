import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router-dom'
import { useFormal } from '../../context'
import { useState } from 'react'
import { useLoad, Loadable, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Descriptions, Table, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { EvidenceDetails } from '@/identity/DailyHistory'
import { BackLink, fmtCnTime, fmtTimeText, reportBanner, short, term } from '../shared'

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
      active_agents?: string[]
      model?: string
      usage: { inputTokens: number; outputTokens: number }
      events: { seq: number; type: string }[]
    } | null
    inputs: { instrument_id?: string; dataset_version_id: string | null; model_config_version_id: string; as_of: string }
    facts: { code: string; snapshot_id: string; sha256: string }[]
    inferences: string[]
    risks: string[]
    uncertainties: string[]
    citations?: { type: string; value?: string | number; verified: boolean; field?: string; report_period?: string; disclosed_at?: string }[]
    as_of?: string
    data_hash?: string
    model_version?: { provider?: string; model?: string; config_id?: string }
    engine_version?: { name?: string; commit?: string; workflow_id?: string }
    report_status?: string
    reproducibility?: Record<string, unknown>
    capabilities?: { available?: string[]; unsupported?: string[]; data_domains?: string[] }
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

  function exportMarkdown() {
    if (!report || !detail.data) return
    const lines = [
      `# Research Report (${detail.data.id})`,
      '',
      `- **Created At**: ${fmtTimeText(detail.data.created_at)}`,
      `- **As Of**: ${report.inputs.as_of}`,
      `- **Dataset Version**: \`${report.inputs.dataset_version_id}\``,
      `- **Model Config**: \`${report.inputs.model_config_version_id}\``,
      `- **SHA-256**: \`${detail.data.sha256}\``,
      '',
      '## Facts',
      ...(report.facts.length ? report.facts.map((f) => `- \`${f.code}\` (snapshot \`${f.snapshot_id}\`)`) : ['- None']),
      '',
      '## Inferences',
      ...(report.inferences.length ? report.inferences.map((x) => `- ${x}`) : ['- None']),
      '',
      '## Risks',
      ...(report.risks.length ? report.risks.map((x) => `- ${x}`) : ['- None']),
      '',
      '## Uncertainties',
      ...(report.uncertainties.length ? report.uncertainties.map((x) => `- ${x}`) : ['- None']),
    ]
    const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `report-${detail.data.id.slice(0, 8)}.md`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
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
            <>
              <Button size="small" href={'/api/v1/reports/' + reportId + '/download'}>
                {t('reportDownload')}
              </Button>
              <Button size="small" onClick={exportMarkdown}>
                Export Markdown
              </Button>
            </>
          )}
        </>
      }
    >
      <Guard perm="models.read">
        <Loadable loading={detail.loading} error={mismatch ? 'missing' : detail.error} reload={detail.reload}>
          {report && detail.data && (
            <>
              <Alert showIcon {...reportBanner(t, report as unknown as Record<string, unknown>)} />
              {report.inputs.instrument_id && <div className="formal-row-actions">
                <Link to={'/ai-research/archive?instrument=' + report.inputs.instrument_id}>{tn('nav.aiArchive')}</Link>
                <Link to={'/ai-research/new?instrument=' + report.inputs.instrument_id}>{tn('nav.aiNew')}</Link>
                <Tag>{report.as_of ?? report.inputs.as_of}</Tag>
                <Tag color={report.report_status === 'guard_passed' ? 'success' : 'warning'}>
                  {report.report_status === 'guard_passed' ? tf('ui.guardPassed') : report.report_status ?? 'legacy'}
                </Tag>
              </div>}
              <div style={{ display: "grid", gap: 12 }}>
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
                          <li key={i} style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{term(t, item)}</li>
                        ))}
                      </ul>
                    )}
                  </Panel>
                ))}
              </div>
              <details>
                <summary style={{ cursor: 'pointer' }}>{tf('ui.reportInputs')} · {t('reportEngine')}</summary>
              <Panel title={tf('ui.reportInputs')} testId="report-inputs">
                <Descriptions column={2} size="small" bordered>
                  <Descriptions.Item label={t('reportSnapshot')}>{report.inputs.dataset_version_id ?? 'PIT lake'}</Descriptions.Item>
                  <Descriptions.Item label={t('reportModel')}>{report.inputs.model_config_version_id}</Descriptions.Item>
                  <Descriptions.Item label={t('reportAsOf')}>{report.as_of ?? report.inputs.as_of}</Descriptions.Item>
                  <Descriptions.Item label={tf('ui.createdAt')}>{fmtCnTime(detail.data.created_at)}</Descriptions.Item>
                  <Descriptions.Item label={t('ui.reportStatus')}>
                    <Tag color={report.report_status === 'guard_passed' ? 'success' : 'warning'}>
                      {report.report_status === 'guard_passed' ? tf('ui.guardPassed') : report.report_status ?? 'legacy'}
                    </Tag>
                  </Descriptions.Item>
                  <Descriptions.Item label={t('ui.reportEngineVersion')}>
                    {report.engine_version?.name ?? report.engine ?? '—'} · {report.engine_version?.workflow_id ?? '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label={t('ui.reportModelVersion')}>
                    {report.model_version?.provider ?? '—'} · {report.model_version?.model ?? '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label={t('ui.dataHash')} span={2}>
                    <span className="qa-mono qa-small" style={{ overflowWrap: 'anywhere' }}>
                      {report.data_hash ?? '—'}
                    </span>
                  </Descriptions.Item>
                  <Descriptions.Item label={t('reportHash')} span={2}>
                    <span className="qa-mono qa-small" style={{ overflowWrap: 'anywhere' }}>
                      {detail.data.sha256}
                    </span>
                  </Descriptions.Item>
                </Descriptions>
              </Panel>
              {report.inputs.dataset_version_id && <div className="formal-row-actions">
                <Button size="small" onClick={() => setEvidence(report.inputs.dataset_version_id ?? undefined)}>
                  {t('historyTitle')}
                </Button>
              </div>}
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
              </details>
              {report.capabilities && (
                <Panel title={t('ui.executionCapabilities')} testId="report-capabilities">
                  <Descriptions column={1} size="small" bordered>
                    <Descriptions.Item label={t('ui.activeExperts')}>
                      {report.engine_result?.active_agents?.join(', ') || '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label={t('ui.accessibleDataDomains')}>
                      {(report.capabilities.data_domains ?? []).join(', ') || '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label={t('ui.availableCapabilities')}>
                      {(report.capabilities.available ?? []).join(', ') || '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label={t('ui.unsupportedCapabilities')}>
                      {(report.capabilities.unsupported ?? []).join(', ') || '—'}
                    </Descriptions.Item>
                  </Descriptions>
                </Panel>
              )}
              {report.citations && report.citations.length > 0 && (
                <Panel title={t('ui.structuredCitations')} testId="report-citations">
                  <Table
                    className="qa-table"
                    rowKey={(_, index) => String(index)}
                    size="small"
                    pagination={false}
                    dataSource={report.citations}
                    columns={[
                      { title: t('ui.citationType'), dataIndex: 'type' },
                      { title: t('ui.citationValue'), dataIndex: 'value', render: (value: string | number | undefined) => value ?? '—' },
                      { title: t('ui.citationFieldPeriod'), render: (_value, row) => [row.field, row.report_period, row.disclosed_at].filter(Boolean).join(' · ') || '—' },
                      { title: t('ui.evidenceCheck'), dataIndex: 'verified', render: (verified: boolean) => <Tag color={verified ? 'success' : 'warning'}>{verified ? t('ui.verified') : t('ui.unverified')}</Tag> },
                    ]}
                  />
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

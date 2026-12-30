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
type TraceAgent = {
  run?: string
  seq?: number
  agent: string
  label?: string | null
  tier?: string | null
  status?: string
  last_seq?: number
  report_excerpt?: string
  error?: string
}
type TraceEvidence = {
  seq: number
  call?: string
  name: string
  label?: string | null
  kind?: string | null
  status?: string
  source?: string
  evidence?: string
  as_of?: string
  summary?: string
  error?: string
  chars?: number
}
type QuantSource = {
  prediction_id: string
  model_id: string
  training_task_id?: string
  artifact_sha256?: string
  model_type?: string | null
  dataset_version_id?: string | null
  dataset_name?: string | null
  snapshot_version?: string | null
  feature_version?: string | null
  date?: string
  available_at?: string
  raw_score?: number
  quant_rank?: number
  universe_size?: number
  quant_score?: number
  quant_stance?: string
}
type QuantLink = {
  available: boolean
  rule?: string
  as_of?: string
  instrument?: string | null
  quant_stance?: string | null
  ai_stance?: string | null
  ai_stance_basis?: string | null
  divergence?: string | null
  primary?: QuantSource | null
  sources?: QuantSource[]
  restrictions?: string[]
}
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
      active_skills?: string[]
      model?: string
      usage?: { inputTokens: number; outputTokens: number }
      events: { seq: number; type: string; agent?: string; tool?: string; label?: string; call?: string }[]
      agent_trace?: TraceAgent[]
      evidence_trace?: TraceEvidence[]
      tool_calls?: { capability: string; method: string; instrument?: string; rows?: number; argsCount?: number; count?: number; id?: string; query?: string }[]
    } | null
    quant_link?: QuantLink
    inputs: { comparison_packet?: {peer_comparison:{primary:string; start:string; end:string; items:{code:string; change:number; drawdown:number; relative:number}[]}}
      comparison?: {instruments:string[]; periods:number}; instrument_id?: string; dataset_version_id: string | null; model_config_version_id: string; as_of: string }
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
  const engineTraceAgents = report?.engine_result?.agent_trace ?? []
  const engineTraceTools = report?.engine_result?.evidence_trace ?? []
  const engineProviderCalls = report?.engine_result?.tool_calls ?? []
  const quantLink = report?.quant_link
  const peers = report?.inputs.comparison_packet?.peer_comparison
  const { i18n } = useTranslation()
  const peerLabel = (zh:string, en:string) => i18n.language === 'en' ? en : zh
  const rankText = (source: QuantSource) => source.universe_size != null && source.universe_size < 2
    ? tf('ui.quantInsufficient')
    : source.quant_score == null ? '—' : String(source.quant_score)
  const stanceText = (value?: string | null) =>
    value === 'bullish' ? tf('ui.stanceBullish')
      : value === 'bearish' ? tf('ui.stanceBearish')
        : value === 'neutral' ? tf('ui.stanceNeutral')
          : '—'
  const divergenceText = (value?: string | null) =>
    value === 'aligned' ? tf('ui.fusionAligned')
      : value === 'divergent' ? tf('ui.fusionDivergent')
        : value === 'partial' ? tf('ui.fusionPartial')
          : tf('ui.divergenceNone')
  const divergenceColor = (value?: string | null) =>
    value === 'aligned' ? 'success' : value === 'divergent' ? 'error' : 'warning'
  const toolStatusText = (value?: string | null) => {
    const status = value || 'called'
    return status === 'completed' ? tf('ui.toolCompleted')
      : status === 'failed' ? tf('ui.toolFailed')
        : tf('ui.toolCalled')
  }
  const agentStatusText = (value?: string | null) => {
    const status = value || 'started'
    return status === 'completed' ? tf('ui.agentCompleted')
      : status === 'failed' ? tf('ui.agentFailed')
        : status === 'capped' ? tf('ui.agentCapped')
          : tf('ui.agentStarted')
  }

  function exportMarkdown() {
    if (!report || !detail.data) return
    const lines = [
      `# Research Report (${detail.data.id})`,
      '',
      `- **Created At**: ${fmtTimeText(detail.data.created_at)}`,
      `- **As Of**: ${report.inputs.as_of}`,
      `- **Dataset Version**: \`${report.inputs.dataset_version_id ?? 'PIT lake'}\``,
      `- **Model Config**: \`${report.inputs.model_config_version_id}\``,
      `- **SHA-256**: \`${detail.data.sha256}\``,
      '',
      ...(peers ? [
        '## ' + peerLabel('联合研究证据','Peer evidence'),
        peers.primary + ' · ' + peers.start + ' — ' + peers.end,
        peerLabel('未复权收盘价。仅主标的经过数值核验，同业数据需人工复核。','Raw closes. Only primary evidence is checked. Review peer claims manually.'),
        ...peers.items.map(row => '- ' + row.code + ' · ' + peerLabel('涨跌幅 ','return ') +
          (100 * row.change).toFixed(2) + '% · ' + peerLabel('最大回撤 ','drawdown ') + (100 * row.drawdown).toFixed(2) + '%'),
        '',
      ] : []),
      '## Facts',
      ...((report.facts ?? []).length ? report.facts.map((f) => `- \`${f.code}\` (snapshot \`${f.snapshot_id}\`)`) : ['- None']),
      '',
      '## Inferences',
      ...((report.inferences ?? []).length ? report.inferences.map((x) => `- ${x}`) : ['- None']),
      '',
      '## Risks',
      ...((report.risks ?? []).length ? report.risks.map((x) => `- ${x}`) : ['- None']),
      '',
      '## Uncertainties',
      ...((report.uncertainties ?? []).length ? report.uncertainties.map((x) => `- ${x}`) : ['- None']),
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
                {tf('ui.exportMarkdown')}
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
              {peers && <Panel title={peerLabel('联合研究证据','Peer research evidence')} testId="report-peers">
                <p>{peerLabel('主标的 ','Primary ')}{peers.primary} · {peers.start} — {peers.end}</p>
                <Alert type="warning" message={peerLabel('数值核验仅覆盖主标的，请用下表复核同业结论。涨跌幅按未复权收盘价计算。','Only primary citations are checked. Review peer claims against raw close returns below.')} />
                <Table size="small" rowKey="code" pagination={false} dataSource={peers.items} columns={[
                  { title:peerLabel('标的','Security'), dataIndex:'code' },
                  { title:peerLabel('涨跌幅','Return'), render:(_,row) => (row.change*100).toFixed(2) + '%' },
                  { title:peerLabel('最大回撤','Drawdown'), render:(_,row) => (row.drawdown*100).toFixed(2) + '%' },
                  { title:peerLabel('相对中位数','vs median'), render:(_,row) => (row.relative*100).toFixed(2) + ' pp' },
                ]} />
                <Link to={'/ai-research/compare?as_of=' + report.inputs.as_of + '&periods=' + report.inputs.comparison?.periods + '&' + report.inputs.comparison?.instruments.map(id => 'instrument=' + id).join('&')}>{tn('nav.aiCompare')}</Link>
              </Panel>}
              {report.inputs.instrument_id && <div className="formal-row-actions">
                <Link to={'/ai-research/archive?instrument=' + report.inputs.instrument_id}>{tn('nav.aiArchive')}</Link>
                <Link to={'/ai-research/new?instrument=' + report.inputs.instrument_id}>{tn('nav.aiNew')}</Link>
                <Tag>{report.as_of ?? report.inputs.as_of}</Tag>
                <Tag color={report.report_status === 'guard_passed' ? 'success' : 'warning'}>
                  {term(t, report.report_status ?? 'legacy')}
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
                  <Descriptions.Item label={tf('ui.reportStatus')}>
                    <Tag color={report.report_status === 'guard_passed' ? 'success' : 'warning'}>
                      {term(t, report.report_status ?? 'legacy')}
                    </Tag>
                  </Descriptions.Item>
                  <Descriptions.Item label={tf('ui.reportEngineVersion')}>
                    {report.engine_version?.name ?? report.engine ?? '—'} · {report.engine_version?.workflow_id ?? '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label={tf('ui.reportModelVersion')}>
                    {report.model_version?.provider ?? '—'} · {report.model_version?.model ?? '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label={tf('ui.dataHash')} span={2}>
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
                      {report.engine_result.usage?.inputTokens ?? '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label={t('reportOutputTokens')}>
                      {report.engine_result.usage?.outputTokens ?? '—'}
                    </Descriptions.Item>
                  </Descriptions>
                  <ol className="formal-event-list">
                    {(report.engine_result.events ?? []).map((event) => (
                      <li key={event.seq}>
                        <span className="qa-mono">#{event.seq}</span> · {event.type}
                        {event.agent ? ` · ${event.agent}` : ''}
                        {event.tool ? ` · ${event.tool}` : ''}
                        {event.label ? ` · ${event.label}` : ''}
                      </li>
                    ))}
                  </ol>
                </Panel>
              )}
              </details>
              {report.capabilities && (
                <Panel title={tf('ui.executionCapabilities')} testId="report-capabilities">
                  <Descriptions column={1} size="small" bordered>
                    <Descriptions.Item label={tf('ui.activeExperts')}>
                      {report.engine_result?.active_agents?.join(', ') || '—'}
                    </Descriptions.Item>
                    {(report.engine_result?.active_skills?.length ?? 0) > 0 && (
                      <Descriptions.Item label={tf('ui.activeSkills')}>
                        {report.engine_result?.active_skills?.join(', ')}
                      </Descriptions.Item>
                    )}
                    <Descriptions.Item label={tf('ui.accessibleDataDomains')}>
                      {(report.capabilities.data_domains ?? []).join(', ') || '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label={tf('ui.availableCapabilities')}>
                      {(report.capabilities.available ?? []).join(', ') || '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label={tf('ui.unsupportedCapabilities')}>
                      {(report.capabilities.unsupported ?? []).join(', ') || '—'}
                    </Descriptions.Item>
                  </Descriptions>
                </Panel>
              )}
              {report.engine_result && (engineTraceAgents.length > 0 || engineTraceTools.length > 0 || engineProviderCalls.length > 0) && (
                <Panel title={tf('ui.evidenceTrace')} testId="report-evidence-trace">
                  {engineTraceAgents.length > 0 && (
                    <div data-testid="report-agent-trace">
                      <h4>{tf('ui.expert')}</h4>
                      <Table
                        className="qa-table"
                        rowKey={(row, index) => `${row.run ?? row.agent}-${index}`}
                        size="small"
                        pagination={false}
                        dataSource={engineTraceAgents}
                        columns={[
                          {
                            title: tf('ui.expert'),
                            render: (_value, row) => row.label ? `${row.label} (${row.agent})` : row.agent,
                          },
                          {
                            title: tf('ui.agentStatus'),
                            dataIndex: 'status',
                            render: (status: string) => <Tag color={status === 'completed' ? 'success' : status === 'failed' ? 'error' : 'default'}>{agentStatusText(status)}</Tag>,
                          },
                          {
                            title: tf('ui.agentSummary'),
                            dataIndex: 'report_excerpt',
                            render: (excerpt: string | undefined, row) => excerpt || row.error || '—',
                          },
                        ]}
                      />
                    </div>
                  )}
                  {engineTraceTools.length > 0 && (
                    <div data-testid="report-tool-trace">
                      <h4>{tf('ui.evidenceCalls')}</h4>
                      <Table
                        className="qa-table"
                        rowKey={(row, index) => `${row.seq}-${row.call ?? index}`}
                        size="small"
                        pagination={false}
                        dataSource={engineTraceTools}
                        columns={[
                          { title: '#', dataIndex: 'seq', width: 56 },
                          {
                            title: tf('ui.toolName'),
                            render: (_value, row) => [row.name || row.call, row.label].filter(Boolean).join(' · ') || '—',
                          },
                          {
                            title: tf('ui.agentStatus'),
                            dataIndex: 'status',
                            render: (status: string) => <Tag color={status === 'completed' ? 'success' : status === 'failed' ? 'error' : 'default'}>{toolStatusText(status)}</Tag>,
                          },
                          { title: tf('ui.evidenceAsOf'), dataIndex: 'as_of', render: (value?: string) => value || '—' },
                          {
                            title: tf('ui.evidenceSource'),
                            render: (_value, row) => [row.source, row.evidence].filter(Boolean).join(' · ') || '—',
                          },
                          {
                            title: tf('ui.toolSummary'),
                            render: (_value, row) => row.summary || row.error || '—',
                          },
                        ]}
                      />
                    </div>
                  )}
                  {engineTraceTools.length === 0 && engineProviderCalls.length > 0 && (
                    <div data-testid="report-provider-calls">
                      <h4>{tf('ui.dataCapabilityCalls')}</h4>
                      <Table
                        className="qa-table"
                        rowKey={(row, index) => `${row.capability}-${row.method}-${index}`}
                        size="small"
                        pagination={false}
                        dataSource={engineProviderCalls}
                        columns={[
                          { title: tf('ui.capability'), dataIndex: 'capability' },
                          { title: tf('ui.method'), dataIndex: 'method' },
                          {
                            title: tf('ui.rowsArgs'),
                            render: (_value, row) => row.instrument || row.id || row.query || [row.rows != null ? `${row.rows}` : null, row.argsCount != null ? `${row.argsCount}` : null, row.count != null ? `${row.count}` : null].filter(Boolean).join(' / ') || '—',
                          },
                        ]}
                      />
                    </div>
                  )}
                </Panel>
              )}
              {quantLink && (
                <Panel title={tf('ui.quantLinkTitle')} testId="report-quant-link">
                  <p className="qa-dim formal-note">{tf('ui.quantLinkHint')}</p>
                  {quantLink.available && quantLink.primary ? (
                    <>
                      <Descriptions column={2} size="small" bordered>
                        <Descriptions.Item label={tf('ui.quantInstrument')}>{quantLink.instrument ?? '—'}</Descriptions.Item>
                        <Descriptions.Item label={tf('ui.quantMatchedAsOf')}>{quantLink.as_of ?? '—'}</Descriptions.Item>
                        <Descriptions.Item label={tf('ui.quantScore')}>
                          <Tag>{rankText(quantLink.primary)}</Tag>
                        </Descriptions.Item>
                        <Descriptions.Item label={tf('ui.aiStance')}>
                          {quantLink.ai_stance ? <Tag>{stanceText(quantLink.ai_stance)}</Tag> : <span className="qa-dim">{tf('ui.aiStanceUnknown')}</span>}
                          {quantLink.ai_stance_basis === 'report_text_lexicon_v1' && <span className="qa-dim formal-note"> · {tf('ui.aiStanceHeuristic')}</span>}
                        </Descriptions.Item>
                        <Descriptions.Item label={tf('ui.fusionDivergence')}>
                          {quantLink.divergence
                            ? <Tag color={divergenceColor(quantLink.divergence)}>{divergenceText(quantLink.divergence)}</Tag>
                            : <span className="qa-dim">{tf('ui.divergenceNone')}</span>}
                        </Descriptions.Item>
                      </Descriptions>
                      <h4>{tf('ui.quantSource')}</h4>
                      <Descriptions column={2} size="small" bordered>
                        <Descriptions.Item label={tf('ui.predictionId')}><span className="qa-mono qa-small">{quantLink.primary.prediction_id}</span></Descriptions.Item>
                        <Descriptions.Item label={tf('ui.modelId')}><span className="qa-mono qa-small">{quantLink.primary.model_id}</span></Descriptions.Item>
                        <Descriptions.Item label={tf('ui.trainingTaskId')}><span className="qa-mono qa-small">{quantLink.primary.training_task_id ?? '—'}</span></Descriptions.Item>
                        <Descriptions.Item label={tf('ui.modelType')}>{quantLink.primary.model_type ?? '—'}</Descriptions.Item>
                        <Descriptions.Item label={tf('ui.datasetVersionId')}><span className="qa-mono qa-small">{quantLink.primary.dataset_version_id ?? '—'}</span></Descriptions.Item>
                        <Descriptions.Item label={tf('ui.snapshotVersion')}>{quantLink.primary.snapshot_version ?? '—'}</Descriptions.Item>
                        <Descriptions.Item label={tf('ui.featureVersion')}>{quantLink.primary.feature_version ?? '—'}</Descriptions.Item>
                        <Descriptions.Item label={tf('ui.availableAt')}>{quantLink.primary.available_at ?? '—'}</Descriptions.Item>
                        <Descriptions.Item label={tf('ui.rawScore')}>{quantLink.primary.raw_score ?? '—'}</Descriptions.Item>
                        <Descriptions.Item label={tf('ui.quantRank')}>
                          {quantLink.primary.quant_rank != null ? `${quantLink.primary.quant_rank} / ${quantLink.primary.universe_size ?? '—'}` : '—'}
                        </Descriptions.Item>
                      </Descriptions>
                      {(quantLink.sources?.length ?? 0) > 1 && (
                        <>
                          <h4>{tf('ui.quantSources')}</h4>
                          <Table
                            className="qa-table"
                            rowKey={(row) => row.prediction_id + '-' + (row.quant_rank ?? '')}
                            size="small"
                            pagination={false}
                            dataSource={quantLink.sources ?? []}
                            columns={[
                              { title: tf('ui.predictionId'), dataIndex: 'prediction_id', render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
                              { title: tf('ui.modelType'), dataIndex: 'model_type' },
                              { title: tf('ui.availableAt'), dataIndex: 'available_at' },
                              { title: tf('ui.rawScore'), dataIndex: 'raw_score' },
                              { title: tf('ui.quantRank'), render: (_v, row) => row.quant_rank != null ? `${row.quant_rank} / ${row.universe_size ?? '—'}` : '—' },
                              { title: tf('ui.quantScore'), render: (_v, row) => rankText(row) },
                            ]}
                          />
                        </>
                      )}
                      <p className="qa-dim formal-note">{tf('ui.quantRuleNote')}</p>
                    </>
                  ) : (
                    <p className="qa-dim formal-note">{tf('ui.quantLinkNone')}</p>
                  )}
                </Panel>
              )}
              {report.citations && report.citations.length > 0 && (
                <Panel title={tf('ui.structuredCitations')} testId="report-citations">
                  <Table
                    className="qa-table"
                    rowKey={(_, index) => String(index)}
                    size="small"
                    pagination={false}
                    dataSource={report.citations}
                    columns={[
                      { title: tf('ui.citationType'), dataIndex: 'type' },
                      { title: tf('ui.citationValue'), dataIndex: 'value', render: (value: string | number | undefined) => value ?? '—' },
                      { title: tf('ui.citationFieldPeriod'), render: (_value, row) => [row.field, row.report_period, row.disclosed_at].filter(Boolean).join(' · ') || '—' },
                      { title: tf('ui.evidenceCheck'), dataIndex: 'verified', render: (verified: boolean) => <Tag color={verified ? 'success' : 'warning'}>{verified ? tf('ui.verified') : tf('ui.unverified')}</Tag> },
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

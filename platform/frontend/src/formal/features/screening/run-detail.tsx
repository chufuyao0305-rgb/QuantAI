import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { useState, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Space, Table, Tag, message } from 'antd'
import { CopyOutlined, DownloadOutlined, FundProjectionScreenOutlined, ReloadOutlined } from '@ant-design/icons'
import { Loadable, KpiRow, KpiCard, Panel } from '../../kit'
import { ACTIVE, BackLink, fmtCnTime, term, useAutoReload } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n } = useTranslation()
  const isZh = (i18n.language || 'zh').startsWith('zh')
  return { tn, tf, t, isZh }
}

/* ------------------------------------------------------------------ */
/* 选股运行详情                                                        */
/* ------------------------------------------------------------------ */
type FactorDetail = {
  factor: string
  raw_value?: number | null
  standardized?: number | null
  configured_weight?: number | null
  effective_weight?: number | null
  contribution?: number | null
  missing?: boolean
  missing_reason?: string | null
}

type ScreenCandidate = {
  instrument_id: string
  close: number | null
  momentum?: number
  volume: number | null
  symbol?: string
  name?: string
  industry?: string
  return_20?: number | null
  pe_ttm?: number | null
  pb_mrq?: number | null
  roe?: number | null
  net_profit_yoy?: number | null
  debt_to_assets?: number | null
  cfo_to_np?: number | null
  fundamental_report_period?: string | null
  fundamental_disclosed_at?: string | null
  composite_score?: number
  factor_coverage?: number
  factor_scores?: Record<string, number | null>
  factor_details?: FactorDetail[]
  missing_factors?: string[]
  coverage_warning?: string | null
  dataset_version_id?: string
}

type ScreenTask = {
  task_id: string
  workspace_id?: string
  operation?: string
  status: string
  created_at: string
  error_code?: string | null
  result?: {
    kind: string
    engine?: string
    source?: string
    synthetic?: boolean
    total: number
    total_scanned?: number
    matched_count?: number
    eligible_count?: number
    coverage_excluded_count?: number
    scoring_policy?: string
    min_factor_coverage?: number | null
    as_of: string
    rules?: Record<string, unknown>
    data_provenance?: { data_frozen?: boolean; note?: string | null; version_id?: string | null }
    industry_distribution?: { industry: string; count: number }[]
    uncertainties?: string[]
    candidates: ScreenCandidate[]
  } | null
}

function downloadJson(task: ScreenTask) {
  const blob = new Blob([JSON.stringify(task, null, 2)], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `screen-${task.task_id}.json`
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function ScreenRunDetailPage() {
  const { runId = '' } = useParams()
  const { tn, tf, t, isZh } = useLabels()
  const { api, onExpired, can } = useFormal()
  const navigate = useNavigate()
  const [jointReason, setJointReason] = useState('')
  const [task, setTask] = useState<ScreenTask>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let stale = false
    if (!task || task.task_id !== runId) setLoading(true)
    setError('')
    api<ScreenTask>('tasks/' + runId)
      .then((res) => {
        if (stale) return
        if (res.task_id !== runId || res.operation !== 'screen') {
          setError('missing')
          setLoading(false)
          return
        }
        setTask(res)
        setLoading(false)
      })
      .catch((reason) => {
        if (stale) return
        if (reason === 'expired') {
          onExpired()
          return
        }
        setError(typeof reason === 'string' ? reason : 'unavailable')
        setLoading(false)
      })
    return () => {
      stale = true
    }
  }, [api, onExpired, runId, revision])
  useAutoReload(() => setRevision((n) => n + 1), Boolean(task && ACTIVE.includes(task.status)), 2000)

  const candidates = task?.result?.candidates ?? []
  const isCrossSection = task?.result?.kind === 'cross_section_screen'
  const recorded = (value: unknown) => (value === undefined || value === null ? tf('screen.notRecorded') : String(value))

  function jointBlockReason(): string {
    if (!can('joint.manage')) return tf('screen.jointNeedPermission')
    if (task?.result?.synthetic) return tf('screen.jointDemo')
    if (!candidates.length) return tf('screen.jointNoCandidates')
    if (!task?.result?.as_of) return tf('screen.jointDateMismatch')
    return ''
  }

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tf('title.screenRunDetail')}`}
      desc={tf('desc.screenRunDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/screening/rules" label={tn('nav.screeningRules')} />
          {task?.result && isCrossSection && (
            <>
              <Button
                size="small"
                onClick={() => navigate(`/screening/rules?reuse=${task.task_id}&tab=strategy`)}
              >
                {tf('screen.reuseConfig')}
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<FundProjectionScreenOutlined />}
                onClick={() => {
                  const reason = jointBlockReason()
                  if (reason) {
                    setJointReason(reason)
                    return
                  }
                  navigate(`/screening/joint?screenTaskId=${task.task_id}`)
                }}
              >
                {isZh ? '送入 AI 联合评审' : 'Send to Joint Screen'}
              </Button>
              {candidates.length > 0 && (
                <Button
                  size="small"
                  icon={<CopyOutlined />}
                  onClick={() => {
                    const codes = candidates.map((c) => c.instrument_id).join(',')
                    void navigator.clipboard?.writeText(codes)
                    void message.success(isZh ? `已复制 ${candidates.length} 只候选代码` : `Copied ${candidates.length} codes`)
                  }}
                >
                  {isZh ? '复制候选代码' : 'Copy Codes'}
                </Button>
              )}
            </>
          )}
          {task?.result && (
            <Button size="small" icon={<DownloadOutlined />} onClick={() => downloadJson(task)}>
              {isZh ? '导出 JSON' : 'Export JSON'}
            </Button>
          )}
          <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="screens.submit">
        <Loadable loading={loading} error={error} reload={() => setRevision((n) => n + 1)}>
          {task && (
            <>
              <KpiRow>
                <KpiCard label={tf('ui.status')} value={term(t, task.status)} />
                {isCrossSection && (
                  <KpiCard
                    label={isZh ? '扫描总数' : 'Total Scanned'}
                    value={task.result?.total_scanned ?? '—'}
                  />
                )}
                {isCrossSection && (
                  <KpiCard
                    label={isZh ? '命中条件数' : 'Matched'}
                    value={task.result?.matched_count ?? '—'}
                  />
                )}
                {isCrossSection && (
                  <KpiCard
                    label={tf('screen.eligibleCount')}
                    value={task.result?.eligible_count ?? tf('screen.notRecorded')}
                  />
                )}
                {isCrossSection && (
                  <KpiCard
                    label={tf('screen.excludedCoverage')}
                    value={task.result?.coverage_excluded_count ?? tf('screen.notRecorded')}
                  />
                )}
                <KpiCard label={tf('ui.screenRunTotal')} value={task.result?.total ?? '—'} />
                <KpiCard label={tf('ui.screenRunAsOf')} value={task.result?.as_of ?? '—'} />
                <KpiCard label={tf('ui.createdAt')} value={<span className="formal-kpi-small">{fmtCnTime(task.created_at)}</span>} />
              </KpiRow>
              <Panel title={tf('ui.screenRunCandidates')} flush testId="screen-run-candidates">
                {jointReason && <Alert type="warning" showIcon message={jointReason} className="formal-inner-alert" />}
                {isCrossSection && (
                  <Alert
                    type="info"
                    showIcon
                    className="formal-inner-alert"
                    message={`${tf('screen.funnel')}：${tf('screen.funnelScanned')} ${recorded(task.result?.total_scanned)} → ${tf('screen.funnelMatched')} ${recorded(task.result?.matched_count)} → ${tf('screen.funnelEligible')} ${recorded(task.result?.eligible_count)} → ${tf('screen.funnelSelected')} ${recorded(task.result?.total)}`}
                    description={
                      <span className="qa-small">
                        {tf('screen.scoreNote')}{' '}
                        {task.result?.scoring_policy === 'legacy_renormalize_v1' || task.result?.min_factor_coverage == null
                          ? tf('screen.legacyPolicy')
                          : tf('screen.coveragePolicy')}
                        {task.result?.data_provenance?.note ? ` · ${tf('screen.notFrozen')}` : ''}
                      </span>
                    }
                  />
                )}
                {isCrossSection && task.result?.rules && (
                  <details style={{ padding: '8px 16px' }}>
                    <summary className="qa-small">{tf('screen.viewRules')}</summary>
                    <pre className="qa-mono qa-small" style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(task.result.rules, null, 2)}</pre>
                  </details>
                )}
                {task.error_code && <Alert type="error" message={task.error_code} className="formal-inner-alert" />}
                {task.result?.industry_distribution && task.result.industry_distribution.length > 0 && (
                  <div style={{ padding: '10px 16px 0' }}>
                    <Space wrap size={[6, 6]}>
                      <span className="qa-small qa-dim">{isZh ? '行业分布：' : 'Industry mix:'}</span>
                      {task.result.industry_distribution.slice(0, 12).map((item) => (
                        <Tag key={item.industry} color="geekblue">
                          {item.industry} {item.count}
                        </Tag>
                      ))}
                    </Space>
                  </div>
                )}
                {task.result?.uncertainties && task.result.uncertainties.length > 0 && (
                  <Alert
                    type="info"
                    showIcon
                    className="formal-inner-alert"
                    message={
                      isZh
                        ? `数据范围提示：${task.result.uncertainties.join('、')}`
                        : `Data coverage notes: ${task.result.uncertainties.join(', ')}`
                    }
                  />
                )}
                {!task.result ? (
                  <Alert type="info" showIcon message={tf('ui.screenRunNotReady')} className="formal-inner-alert" />
                ) : (
                  <Table<ScreenCandidate>
                    className="qa-table"
                    rowKey="instrument_id"
                    size="small"
                    pagination={{ pageSize: 50, hideOnSinglePage: true }}
                    dataSource={candidates}
                    locale={{ emptyText: t('screenNone') }}
                    expandable={
                      isCrossSection
                        ? {
                            expandedRowRender: (row) => {
                              const details = row.factor_details
                              if (!details?.length) return <span className="qa-dim">{tf('screen.notRecorded')}</span>
                              return (
                                <div data-testid="screen-candidate-detail">
                                  <p className="qa-small">{tf('screen.passReason')} · {tf('screen.rankReason')}</p>
                                  <p className="qa-small qa-dim">{tf('screen.negativeContribution')}</p>
                                  <Table
                                    size="small"
                                    pagination={false}
                                    rowKey="factor"
                                    dataSource={details}
                                    columns={[
                                      { title: isZh ? '因子' : 'Factor', dataIndex: 'factor' },
                                      { title: tf('screen.rawValue'), dataIndex: 'raw_value', render: (v?: number | null) => (v == null ? tf('screen.noEvidence') : v) },
                                      { title: tf('screen.stdScore'), dataIndex: 'standardized', render: (v?: number | null) => (v == null ? tf('screen.noEvidence') : v.toFixed(4)) },
                                      {
                                        title: tf('screen.direction'),
                                        render: (_v, item) =>
                                          item.configured_weight == null
                                            ? tf('screen.notRecorded')
                                            : item.configured_weight < 0
                                              ? tf('screen.lowerIsBetter')
                                              : tf('screen.higherIsBetter'),
                                      },
                                      { title: tf('screen.configuredWeight'), dataIndex: 'configured_weight' },
                                      { title: tf('screen.effectiveWeight'), dataIndex: 'effective_weight', render: (v?: number | null) => (v == null ? tf('screen.noEvidence') : v.toFixed(4)) },
                                      {
                                        title: tf('screen.contribution'),
                                        dataIndex: 'contribution',
                                        render: (v?: number | null) => (v == null ? tf('screen.noEvidence') : v.toFixed(6)),
                                      },
                                      {
                                        title: tf('screen.missingReason'),
                                        dataIndex: 'missing_reason',
                                        render: (v?: string | null) =>
                                          v === 'MISSING_RAW' ? tf('screen.missingRaw') : v === 'MISSING_STANDARDIZED' ? tf('screen.missingStd') : '—',
                                      },
                                    ]}
                                  />
                                  <p className="qa-small">
                                    {tf('screen.riskHint')}：{row.coverage_warning ? `${tf('screen.coverageMissing')} ${(row.missing_factors ?? []).join(', ')}` : tf('screen.noEvidence')}
                                  </p>
                                </div>
                              )
                            },
                          }
                        : undefined
                    }
                    columns={
                      isCrossSection
                        ? [
                            {
                              title: tf('screen.rank'),
                              width: 64,
                              render: (_v, _row, index) => index + 1,
                            },
                            {
                              title: tf('ui.marketSymbol'),
                              render: (_v, row) => (
                                <Link to={'/stocks/' + row.instrument_id} className="qa-link qa-mono">
                                  {row.symbol ?? row.instrument_id}{row.name ? ` · ${row.name}` : ''}
                                </Link>
                              ),
                            },
                            { title: isZh ? '行业' : 'Industry', dataIndex: 'industry' },
                            {
                              title: isZh ? '综合分' : 'Score',
                              dataIndex: 'composite_score',
                              align: 'right',
                              render: (v?: number) => (v !== undefined ? v.toFixed(4) : '—'),
                            },
                            {
                              title: isZh ? '因子覆盖率' : 'Coverage',
                              dataIndex: 'factor_coverage',
                              align: 'right',
                              render: (v?: number) => {
                                if (v === undefined || v === null) return '—'
                                const pct = `${(v * 100).toFixed(0)}%`
                                return v < 1 ? <Tag color="gold">{pct}</Tag> : pct
                              },
                            },
                            {
                              title: tf('screen.mainContribution'),
                              render: (_v, row) => {
                                const details = (row.factor_details ?? []).filter((item) => item.contribution != null)
                                if (!details.length) return tf('screen.notRecorded')
                                const lead = [...details].sort(
                                  (a, b) => Math.abs(Number(b.contribution)) - Math.abs(Number(a.contribution)),
                                )[0]
                                return `${lead.factor} ${Number(lead.contribution).toFixed(4)}`
                              },
                            },
                            {
                              title: tf('screen.riskHint'),
                              render: (_v, row) =>
                                row.missing_factors?.length
                                  ? `${tf('screen.coverageMissing')}: ${row.missing_factors.join(', ')}`
                                  : tf('screen.riskNone'),
                            },
                            {
                              title: t('screenClosePrice'),
                              dataIndex: 'close',
                              align: 'right',
                              render: (v: number | null) => (v !== null ? v.toFixed(2) : '—'),
                            },
                            {
                              title: isZh ? '20日涨跌' : '20D Ret',
                              dataIndex: 'return_20',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(2)}%` : '—'),
                            },
                            {
                              title: 'PE_TTM',
                              dataIndex: 'pe_ttm',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? v.toFixed(2) : '—'),
                            },
                            {
                              title: 'PB_MRQ',
                              dataIndex: 'pb_mrq',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? v.toFixed(2) : '—'),
                            },
                            {
                              title: 'ROE',
                              dataIndex: 'roe',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(2)}%` : '—'),
                            },
                            {
                              title: isZh ? '净利同比' : 'YoY NI',
                              dataIndex: 'net_profit_yoy',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(1)}%` : '—'),
                            },
                            {
                              title: isZh ? '负债率' : 'Debt/Asset',
                              dataIndex: 'debt_to_assets',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(1)}%` : '—'),
                            },
                            {
                              title: isZh ? '财报公告日' : 'PIT PubDate',
                              dataIndex: 'fundamental_disclosed_at',
                              render: (v?: string | null) => v ?? '—',
                            },
                            {
                              title: tf('ui.actions'),
                              width: 110,
                              render: (_v, row) => (
                                <Link to={'/stocks/' + row.instrument_id} className="qa-link">
                                  {isZh ? '个股详情' : 'Detail'}
                                </Link>
                              ),
                            },
                          ]
                        : [
                            {
                              title: tf('ui.marketSymbol'),
                              render: (_v, row) => (
                                <Link to={'/stocks/' + row.instrument_id} className="qa-link">
                                  {row.symbol ?? row.instrument_id}
                                </Link>
                              ),
                            },
                            { title: t('screenClosePrice'), dataIndex: 'close', align: 'right' },
                            { title: t('screenMomentum'), dataIndex: 'momentum', align: 'right' },
                            { title: t('screenVolume'), dataIndex: 'volume', align: 'right' },
                            {
                              title: tf('ui.actions'),
                              width: 140,
                              render: (_v, row) =>
                                row.dataset_version_id && !task?.result?.synthetic ? (
                                  <Button
                                    size="small"
                                    onClick={() => navigate('/ai-research/new?snapshot=' + row.dataset_version_id)}
                                  >
                                    {t('screenResearch')}
                                  </Button>
                                ) : (
                                  '—'
                                ),
                            },
                          ]
                    }
                  />
                )}
              </Panel>
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

import { useTranslation } from 'react-i18next'
import { useParams, Link, useNavigate } from 'react-router-dom'
import { useFormal } from '../../context'
import { useLoad, Loadable, KpiRow, KpiCard, Panel } from '../../kit'
import { useEffect, useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Table, Space, Input, Radio, Tag, Descriptions, Tabs } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { BackLink, short, term } from '../shared'
import { PerformanceCurves } from './performance-curves'
import { engineOf, metric, metricSet, formatValue, initialCash, retestQuery, type ResearchResult, type RunConfig } from './research-model'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 回测详情                                                            */
/* ------------------------------------------------------------------ */
type BacktestDetail = {
  run_id: string
  kind: string
  status: string
  result: ResearchResult | null
  config?: RunConfig
  strategy_id?: string
  strategy_name?: string
  result_sha256: string | null
  reproducible: boolean
  reason: string | null
}

export function BacktestDetailPage() {
  const { backtestId = '' } = useParams()
  const { api, onExpired, can } = useFormal()
  const navigate = useNavigate()
  const { tn, tf, t } = useLabels()
  const { i18n } = useTranslation()
  const isZh = (i18n.language || 'zh').startsWith('zh')
  const detail = useLoad<BacktestDetail>(backtestId ? 'backtests/' + backtestId : null)
  const view = detail.data?.result
  const m = view?.metrics
  const [tab, setTab] = useState('overview')
  const standardized = metricSet(view)
  const schema = standardized?.schema ?? view?.manifest?.metric_schema
  const formatMetric = (key: string, unit: 'ratio' | 'number' = 'ratio') => {
    const value = metric(view, key)
    return value == null ? tf('bt.missingMetric', { reason: term(t, standardized?.values[key]?.reason ?? 'MISSING_EQUITY') }) : formatValue(value, i18n.language, unit)
  }
  const benchmarkReturn = view?.benchmark?.total_return ?? m?.benchmark_total_return
  const totalReturn = metric(view, 'total_return')
  const excess = totalReturn != null && benchmarkReturn != null ? totalReturn - benchmarkReturn : null
  const benchmarkName = view?.benchmark?.name ?? view?.manifest?.benchmark
  const benchmarkLabel = benchmarkName === 'equal_weight_pit_universe' ? tf('bt.equalWeight') : benchmarkName === 'synthetic_zero_return_series' ? tf('bt.zeroBenchmark') : benchmarkName ?? tf('bt.missing')
  const [diagBusy, setDiagBusy] = useState(false)
  const [diagMode, setDiagMode] = useState<'rules' | 'live'>('rules')
  const [diagGoal, setDiagGoal] = useState('')
  const [diagError, setDiagError] = useState('')
  const [diag, setDiag] = useState<{
    engine_mode?: string
    observed_metrics?: {
      return_rate?: number | null
      annual_return?: number | null
      volatility?: number | null
      max_drawdown?: number | null
      sharpe_ratio?: number | null
      turnover_total?: number | null
      total_fees?: number | null
      fee_to_initial_ratio?: number | null
      benchmark_total_return?: number | null
      excess_return?: number | null
      orders?: number
      sessions?: number
      reconciliation_passed?: boolean | null
    }
    diagnosis: { code: string; severity: string; summary: string; evidence: string }[]
    suggested_draft: { name: string; kind: string; params: Record<string, unknown> }
    usage?: { inputTokens?: number; outputTokens?: number } | null
    actual_amount?: string | null
  } | null>(null)

  async function runDiagnose(modeOverride?: 'rules' | 'live') {
    if (!backtestId) return
    const targetMode = modeOverride ?? diagMode
    setDiagMode(targetMode)
    setDiagBusy(true)
    setDiagError('')
    try {
      const payload: Record<string, unknown> = { mode: targetMode }
      if (diagGoal.trim()) payload.goal = diagGoal.trim()
      const res = await api(`backtests/${backtestId}/ai-diagnose`, payload)
      setDiag(res as typeof diag)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setDiagError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setDiagBusy(false)
    }
  }

  async function confirmOptimizedDraft() {
    if (!diag) return
    setDiagBusy(true)
    setDiagError('')
    try {
      const familyId = detail.data?.strategy_id
      if (familyId && view?.strategy?.kind === 'dsl_rules' && diag.suggested_draft.kind === 'dsl_rules') {
        const saved = (await api(`strategies/${familyId}/versions`, {
          params: diag.suggested_draft.params,
        }, crypto.randomUUID(), 'POST')) as { id: string; family_id?: string }
        navigate(retestQuery(familyId, { ...detail.data?.config, strategy_version_id: saved.id }, view))
      } else {
        const saved = (await api('strategies', {
          name: diag.suggested_draft.name,
          kind: diag.suggested_draft.kind,
          params: diag.suggested_draft.params,
        })) as { id: string }
        if (saved?.id) {
          navigate(retestQuery(saved.id, { ...detail.data?.config, strategy_version_id: undefined }, view))
        }
      }
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setDiagError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setDiagBusy(false)
    }
  }

  useEffect(() => {
    if (!detail.data || !['queued', 'running', 'cancel_requested'].includes(detail.data.status)) return
    const timer = window.setTimeout(() => detail.reload(), 3000)
    return () => window.clearTimeout(timer)
  }, [detail.data])

  function exportJson() {
    if (!view) return
    const url = URL.createObjectURL(new Blob([JSON.stringify(view, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'backtest-result.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  function exportMarkdown() {
    if (!view || !detail.data) return
    const lines = [
      `# Backtest Report (${detail.data.run_id})`,
      '',
      `- **Status**: ${detail.data.status}`,
      `- **Mode**: ${view.mode ?? 'baseline'}`,
      `- **Result SHA-256**: \`${detail.data.result_sha256 ?? 'N/A'}\``,
      `- **Return Rate (ratio)**: ${metric(view, 'total_return') ?? 'N/A'}`,
      `- **Benchmark**: ${benchmarkLabel}`,
      `- **Benchmark Return (ratio)**: ${benchmarkReturn ?? 'N/A'}`,
      `- **Reproducible**: ${detail.data.reproducible}`,
      '',
      '## Metrics and execution evidence',
      '```json',
      JSON.stringify({ metrics: standardized, execution: view.execution, manifest: view.manifest, input_evidence: view.input_evidence, config: detail.data.config, risks: view.risks, uncertainties: view.uncertainties }, null, 2),
      '```',
      `- **Final Equity**: ${m?.final_equity ?? 'N/A'}`,
      `- **Final Cash**: ${m?.final_cash ?? 'N/A'}`,
      `- **Orders**: ${m?.orders ?? 0} | **Sessions**: ${m?.sessions ?? 0}`,
      '',
      '## Strategy',
      '```json',
      JSON.stringify(view.strategy ?? {}, null, 2),
      '```',
      '',
      '## Orders',
      '| Date | Instrument | Side | Price | Shares | Fee |',
      '| --- | --- | --- | ---: | ---: | ---: |',
      ...(view.orders ?? []).map(
        (o) => `| ${o.date} | ${o.instrument_id} | ${o.side} | ${o.price} | ${o.shares} | ${o.fee} |`,
      ),
    ]
    const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = `backtest-${detail.data.run_id.slice(0, 8)}.md`
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tf('title.backtestDetail')}`}
      desc={tf('desc.backtestDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/backtests" label={tn('nav.backtests')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={detail.reload}>
            {t('reload')}
          </Button>
          {view && (
            <>
              <Button size="small" onClick={exportJson}>
                {t('backtestExport')}
              </Button>
              <Button size="small" onClick={exportMarkdown}>
                {tf('bt.exportMd')}
              </Button>
            </>
          )}
          {view && detail.data?.strategy_id && <Button size="small" onClick={() => navigate(retestQuery(detail.data!.strategy_id!, detail.data?.config, view))}>{tf('bt.retest')}</Button>}
          {view && detail.data?.status === 'succeeded' && (
            <Button size="small" type="primary" disabled={diagBusy} onClick={() => setTab('ai')}>
              {tf('bt.ai')}
            </Button>
          )}
        </>
      }
    >
      <Guard perm="backtests.submit">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <>
              <Space wrap style={{ marginBottom: 12 }}>
                <Tag>{term(t, detail.data.status)}</Tag>
                <span>{view?.strategy?.name ?? detail.data.strategy_name ?? '—'}</span>
                <span className="qa-mono qa-small qa-dim">{short(detail.data.run_id)}</span>
              </Space>
              <KpiRow>
                <KpiCard label={tf('bt.return')} value={formatMetric('total_return')} />
                <KpiCard label={tf('bt.annual')} value={formatMetric('annual_return')} />
                <KpiCard label={tf('bt.drawdown')} value={formatMetric('max_drawdown')} />
                <KpiCard label={tf('bt.sharpe')} value={formatMetric('sharpe', 'number')} />
                <KpiCard label={tf('bt.benchmark')} value={formatValue(benchmarkReturn, i18n.language, 'ratio')} foot={benchmarkLabel} />
                <KpiCard label={tf('bt.excess')} value={formatValue(excess, i18n.language, 'pp')} />
              </KpiRow>
              {view?.reconciliation && (
                <Alert
                  type={view.reconciliation.passed ? 'success' : 'error'}
                  showIcon
                  message={
                    (view.reconciliation.passed
                      ? (isZh ? '独立账本对账通过' : 'Independent ledger reconciliation passed')
                      : (isZh ? '独立账本对账未通过' : 'Independent ledger reconciliation failed'))
                    + ` · fills=${view.reconciliation.fills} · max_rel=${view.reconciliation.equity_max_rel_diff.toExponential(2)} · lot_violations=${view.reconciliation.lot_violations}`
                  }
                />
              )}
              {!view && !detail.loading && (
                <Alert type="info" showIcon message={detail.data.status === 'failed' ? t('failed') : tf('ui.empty')} />
              )}
              {view && (
                <>
                  <Alert
                    type="warning"
                    showIcon
                    message={view.mode === 'point_in_time' ? tf('bt.pitNote') : t('backtestExploratory')}
                  />
                  {[...(view.risks ?? []), ...(view.uncertainties ?? [])].length > 0 && (
                    <p className="qa-dim formal-note">
                      {[...(view.risks ?? []), ...(view.uncertainties ?? [])].map((r) => term(t, r)).join(' · ')}
                    </p>
                  )}
                  <Tabs activeKey={tab} onChange={setTab} items={['overview', 'trades', 'execution', 'evidence', 'ai'].map(key => ({ key, label: tf('bt.' + key) }))} />
                  {tab === 'overview' && <Panel title={tf('bt.overview')}>
                    <p className="qa-dim formal-note">{benchmarkLabel} · {tf('bt.benchmarkDifference')}</p>
                    <PerformanceCurves result={view} />
                    <KpiRow>
                      <KpiCard label={tf('bt.volatility')} value={formatMetric('volatility')} />
                      <KpiCard label={tf('bt.turnover')} value={formatMetric('turnover_mean')} />
                      <KpiCard label={tf('bt.fees')} value={formatMetric('total_fees', 'number')} />
                      <KpiCard label={t('backtestFinalEquity')} value={formatValue(m?.final_equity, i18n.language)} />
                    </KpiRow>
                    <p className="qa-dim formal-note">{tf('bt.schemaNote')}</p>
                    <Descriptions size="small" column={2} bordered>
                      <Descriptions.Item label={tf('bt.annualSessions')}>{String(schema?.annual_sessions ?? '—')}</Descriptions.Item>
                      <Descriptions.Item label={tf('bt.riskFree')}>{formatValue(schema?.risk_free_annual, i18n.language, 'ratio')}</Descriptions.Item>
                    </Descriptions>
                  </Panel>}
                  {tab === 'trades' && <>
                  <Alert type="info" showIcon message={tf('bt.noHoldings')} />
                  <div className="formal-grid-2">
                    <Panel title={t('backtestEquity')} flush testId="backtest-equity">
                      <Table<NonNullable<ResearchResult['equity']>[number]>
                        className="qa-table"
                        rowKey="date"
                        size="small"
                        pagination={{ pageSize: 10, hideOnSinglePage: true }}
                        dataSource={view.equity ?? []}
                        locale={{ emptyText: tf('ui.empty') }}
                        columns={[
                          { title: tf('ui.tradeDate'), dataIndex: 'date' },
                          { title: t('backtestFinalCash'), dataIndex: 'cash', align: 'right' },
                          { title: t('backtestFinalEquity'), dataIndex: 'equity', align: 'right', render: (v) => v ?? '—' },
                        ]}
                      />
                    </Panel>
                    <Panel title={t('backtestOrders')} flush testId="backtest-orders">
                      <Table<NonNullable<ResearchResult['orders']>[number]>
                        className="qa-table"
                        rowKey={(r, i) => `${r.date}-${r.instrument_id}-${i}`}
                        size="small"
                        pagination={{ pageSize: 10, hideOnSinglePage: true }}
                        dataSource={view.orders ?? []}
                        locale={{ emptyText: tf('ui.empty') }}
                        columns={[
                          { title: t('ui.orderInstrument'), dataIndex: 'instrument_id' },
                          { title: t('ui.orderSide'), dataIndex: 'side', render: (v: string) => term(t, v) },
                          { title: tf('ui.tradeDate'), dataIndex: 'date' },
                          { title: tf('bt.price'), dataIndex: 'price', align: 'right' },
                          { title: t('paperFilled'), dataIndex: 'shares', align: 'right' },
                          { title: tf('bt.fee'), dataIndex: 'fee', align: 'right', render: v => formatValue(v, i18n.language) },
                        ]}
                      />
                    </Panel>
                  </div>
                  {view.blocked_orders?.length ? <Panel title={tf('bt.blocked')}>
                    <Table size="small" rowKey={(_r, i) => String(i)} dataSource={view.blocked_orders} scroll={{ x: true }} pagination={{ pageSize: 10 }} columns={[
                      { title: tf('ui.tradeDate'), dataIndex: 'date' }, { title: t('ui.orderInstrument'), dataIndex: 'instrument_id' },
                      { title: tf('bt.reason'), dataIndex: 'reason', render: v => term(t, v ?? '—') },
                    ]} />
                  </Panel> : null}
                  </>}
                  {tab === 'execution' && <Panel title={tf('bt.execution')}>
                    <KpiRow>
                      <KpiCard label={tf('bt.initial')} value={formatValue(initialCash(view), i18n.language)} />
                      <KpiCard label={tf('bt.fees')} value={formatMetric('total_fees', 'number')} />
                      <KpiCard label={t('backtestOrders')} value={m?.orders ?? '—'} />
                      <KpiCard label={t('backtestSessions')} value={m?.sessions ?? '—'} />
                    </KpiRow>
                    <p className="qa-dim">{tf('bt.fixedRules')}</p>
                    <Descriptions size="small" bordered column={2}>
                      {(['open_cost', 'close_cost', 'min_cost', 'trade_unit', 'tax_model', 'slippage_model', 'price_limit_model', 'signal'] as const).map((key, i) => <Descriptions.Item key={key} label={tf(['bt.commissionBuy', 'bt.commissionSell', 'bt.minimumFee', 'bt.lot', 'bt.tax', 'bt.slippage', 'bt.limits', 'bt.signal'][i])}>
                        {i < 2 ? formatValue(view.execution?.[key], i18n.language, 'ratio') : String(view.execution?.[key] ?? '—')}
                      </Descriptions.Item>)}
                    </Descriptions>
                    <details><summary>{tf('bt.executionRules')}</summary><pre className="formal-pre">{JSON.stringify(view.execution ?? {}, null, 2)}</pre></details>
                  </Panel>}
                  {tab === 'evidence' && <Panel title={t('backtestEvidence')}>
                    <Alert type="info" showIcon message={tf('bt.pitNote')} />
                    <Descriptions column={2} bordered size="small" style={{ marginTop: 12 }}>
                      <Descriptions.Item label={tf('bt.source')}>{view.input_evidence?.source ?? (view.synthetic ? tf('bt.synthetic') : tf('bt.missing'))}</Descriptions.Item>
                      <Descriptions.Item label={tf('bt.engine')}>{engineOf(view, detail.data.config) || '—'}</Descriptions.Item>
                      <Descriptions.Item label={tf('bt.dataTiming')}>{view.mode === 'point_in_time' ? 'PIT' : view.mode ?? '—'}</Descriptions.Item>
                      <Descriptions.Item label={tf('bt.priceBasis')}>{String(view.manifest?.price_basis ?? view.execution?.price_basis ?? '—')}</Descriptions.Item>
                      <Descriptions.Item label={tf('bt.reconciliation')}>{view.reconciliation ? tf(view.reconciliation.passed ? 'bt.yes' : 'bt.no') : tf('bt.notChecked')}</Descriptions.Item>
                      <Descriptions.Item label={tf('bt.reproducible')}>{tf(detail.data.reproducible ? 'bt.yes' : 'bt.no')} {detail.data.reason ? term(t, detail.data.reason) : ''}</Descriptions.Item>
                    </Descriptions>
                    {view.input_evidence?.pit_dataset_id && (
                      <p className="qa-dim formal-note">
                        {t('backtestPitEvidence')}:{' '}
                        <span className="qa-mono qa-small">
                          {view.input_evidence.pit_dataset_id} · {view.input_evidence.instrument_count ?? '—'} ·{' '}
                          {view.input_evidence.as_of ?? '—'} · {view.input_evidence.valuation_source ?? '—'}
                        </span>
                      </p>
                    )}
                    {view.input_evidence && !view.input_evidence.pit_dataset_id && (
                      <p className="qa-dim formal-note">
                        {t('backtestInputEvidence')}:{' '}
                        <span className="qa-mono qa-small">
                          {view.input_evidence.dataset_version_id} · {view.input_evidence.dataset_sha256} ·{' '}
                          {view.input_evidence.as_of}
                        </span>
                      </p>
                    )}
                    {typeof view.strategy?.id === 'string' && (
                      <p className="formal-note">
                        <Link to={'/strategies/' + (detail.data.strategy_id ?? view.strategy.id)} className="qa-link">
                          {t('backtestOpenStrategy')}
                        </Link>
                      </p>
                    )}
                    <pre className="formal-pre">{JSON.stringify({ result_sha256: detail.data?.result_sha256, reproducible: detail.data?.reproducible, reason: detail.data?.reason, strategy: view.strategy }, null, 2)}</pre>
                    <details><summary>{tf('bt.snapshot')} / {tf('bt.metricSchema')}</summary><pre className="formal-pre">{JSON.stringify({ manifest: view.manifest, input_evidence: view.input_evidence, config: detail.data.config, metric_schema: schema }, null, 2)}</pre></details>
                  </Panel>}
                  {tab === 'ai' && <Panel
                    title={isZh ? 'AI 回测复盘诊断与策略优化草稿（闭环 B · 人工确认落库）' : 'AI Backtest Diagnosis & Draft'}
                    testId="backtest-ai-diagnose-panel"
                  >
                    <Alert type="info" showIcon message={tf('bt.retestNote')} style={{ marginBottom: 12 }} />
                    <Space wrap style={{ marginBottom: 12 }}>
                      <Radio.Group
                        size="small"
                        value={diagMode}
                        onChange={(e) => setDiagMode(e.target.value)}
                        disabled={diagBusy}
                      >
                        <Radio.Button value="rules">{isZh ? '规则诊断（不调用 AI）' : 'Rule-based (no AI call)'}</Radio.Button>
                        <Radio.Button value="live">{isZh ? 'DeepSeek 实网深度复盘' : 'DeepSeek Live Review'}</Radio.Button>
                      </Radio.Group>
                      <Input
                        size="small"
                        style={{ width: 280 }}
                        value={diagGoal}
                        disabled={diagBusy}
                        onChange={(e) => setDiagGoal(e.target.value)}
                        placeholder={isZh ? '可选优化目标，如：降低换手与手续费 / 控制熊市回撤' : 'Optional goal (e.g. lower turnover / drawdown)'}
                      />
                      <Button size="small" type="primary" loading={diagBusy} onClick={() => void runDiagnose()}>
                        {diagMode === 'live'
                          ? (isZh ? '运行 DeepSeek 复盘' : 'Run Live Review')
                          : (isZh ? '运行规则诊断' : 'Run Diagnosis')}
                      </Button>
                    </Space>
                    {diagError && <Alert type="error" showIcon style={{ marginBottom: 10 }} message={term(t, diagError)} />}
                    {diag && (
                      <>
                        {diag.observed_metrics && (
                          <Descriptions size="small" bordered column={4} style={{ marginBottom: 12 }}>
                            <Descriptions.Item label={isZh ? '策略收益' : 'Return'}>
                              {diag.observed_metrics.return_rate != null ? `${(diag.observed_metrics.return_rate * 100).toFixed(2)}%` : '—'}
                            </Descriptions.Item>
                            <Descriptions.Item label={isZh ? '基准收益' : 'Benchmark'}>
                              {diag.observed_metrics.benchmark_total_return != null
                                ? `${(diag.observed_metrics.benchmark_total_return * 100).toFixed(2)}%`
                                : '—'}
                            </Descriptions.Item>
                            <Descriptions.Item label={isZh ? '超额收益' : 'Excess'}>
                              {diag.observed_metrics.excess_return != null
                                ? `${(diag.observed_metrics.excess_return * 100 >= 0 ? '+' : '')}${(diag.observed_metrics.excess_return * 100).toFixed(2)}%`
                                : '—'}
                            </Descriptions.Item>
                            <Descriptions.Item label={isZh ? '最大回撤' : 'Max DD'}>
                              {diag.observed_metrics.max_drawdown != null ? `${(diag.observed_metrics.max_drawdown * 100).toFixed(2)}%` : '—'}
                            </Descriptions.Item>
                            <Descriptions.Item label={isZh ? '夏普比率' : 'Sharpe'}>
                              {diag.observed_metrics.sharpe_ratio != null ? diag.observed_metrics.sharpe_ratio.toFixed(2) : '—'}
                            </Descriptions.Item>
                            <Descriptions.Item label={isZh ? '总换手' : 'Turnover'}>
                              {diag.observed_metrics.turnover_total != null ? `${diag.observed_metrics.turnover_total.toFixed(2)}x` : '—'}
                            </Descriptions.Item>
                            <Descriptions.Item label={isZh ? '累计手续费' : 'Fees'}>
                              {diag.observed_metrics.total_fees != null ? `${diag.observed_metrics.total_fees.toFixed(2)} CNY` : '—'}
                            </Descriptions.Item>
                            <Descriptions.Item label={isZh ? '复盘模式' : 'Mode'}>
                              <Tag color={diag.engine_mode === 'live' ? 'blue' : 'default'}>
                                {diag.engine_mode === 'live' ? 'DeepSeek Live' : (isZh ? '规则诊断（不调用 AI）' : 'Rule-based (no AI call)')}
                              </Tag>
                              {diag.actual_amount && <span className="qa-mono qa-small"> {diag.actual_amount} CNY</span>}
                            </Descriptions.Item>
                          </Descriptions>
                        )}
                        {diag.diagnosis.map((item, idx) => (
                          <Alert
                            key={idx}
                            type={item.code === 'LLM_INSIGHT' ? 'success' : item.severity === 'high' ? 'error' : item.severity === 'medium' ? 'warning' : 'info'}
                            showIcon
                            style={{ marginBottom: 8 }}
                            message={
                              <span>
                                <Tag color={item.code === 'LLM_INSIGHT' ? 'purple' : item.severity === 'high' ? 'red' : item.severity === 'medium' ? 'orange' : 'blue'}>
                                  {item.code}
                                </Tag>
                                {item.summary}
                              </span>
                            }
                            description={<span className="qa-mono qa-small">{isZh ? '确定性依据：' : 'Evidence: '}{item.evidence}</span>}
                          />
                        ))}
                        <pre className="formal-pre">{JSON.stringify(diag.suggested_draft, null, 2)}</pre>
                        {can('strategies.manage') && (
                          <Space>
                            <Button type="primary" disabled={diagBusy} onClick={() => void confirmOptimizedDraft()}>
                              {isZh ? '确认发布为新版本并重新回测' : 'Publish as new version and retest'}
                            </Button>
                            <Button disabled={diagBusy} onClick={() => setDiag(null)}>
                              {isZh ? '放弃建议' : 'Discard'}
                            </Button>
                          </Space>
                        )}
                      </>
                    )}
                  </Panel>}
                </>
              )}
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

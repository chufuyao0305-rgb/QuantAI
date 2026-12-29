import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useNavigate, useSearchParams, Link } from 'react-router-dom'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState, useEffect, useRef } from 'react'
import { FormalPage, Guard } from '../../components'
import { Alert, Select, Button, Input, Space, Form, Collapse, Descriptions } from 'antd'
import { BackLink, term } from '../shared'
import type { StrategyVersion } from '../backtests/compare-types'

type TimingMetricSummary = {
  total_return_pct: number
  annual_return_pct: number
  max_drawdown_pct: number
  sharpe: number
  trade_count: number
  ending_equity: number
}

type RegimeTimingCompareResult = {
  strategy_name: string
  start_date: string
  end_date: string
  universe_size: number
  baseline: TimingMetricSummary
  with_regime_timing: TimingMetricSummary
  delta: {
    total_return_pp: number
    max_drawdown_improvement_pp: number
    sharpe_delta: number
    avg_timing_position_pct: number | null
  }
}


type StrategyOption = { id: string; name: string; kind: string; params?: Record<string, unknown>; latest_version_id?: string }
type PitDataset = { id: string; instrument_count: number; start_date: string; end_date: string }
type LakeRef = { first_session: string; last_session: string; sessions: number }
const validDate = (v: string) => /^\d{4}-\d{2}-\d{2}$/.test(v) && !Number.isNaN(Date.parse(v)) && new Date(v).toISOString().slice(0, 10) === v

export function BacktestNewPage() {
  const { api, onExpired } = useFormal()
  const { t } = useTranslation()
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { i18n } = useTranslation()
  const isZh = i18n.language.startsWith('zh')
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const strategies = useLoad<{ items: StrategyOption[] }>('strategies')
  const [strategyId, setStrategyId] = useState(search.get('strategy') ?? '')
  const initialEngine = search.get('engine')
  const [engine, setEngine] = useState<'baseline' | 'qlib' | 'pit' | 'pit_lake'>(
    initialEngine === 'baseline' || initialEngine === 'qlib' || initialEngine === 'pit' || initialEngine === 'pit_lake' ? initialEngine : 'pit_lake',
  )
  const isPit = engine === 'pit' || engine === 'pit_lake'
  const versions = useLoad<{ items: StrategyVersion[] }>(strategyId ? `strategies/${strategyId}/versions` : null)
  const [versionId, setVersionId] = useState(search.get('version') ?? '')
  const version = versions.data?.items.find(v => v.id === versionId && v.family_id === strategyId)
  const [pitDatasetId, setPitDatasetId] = useState(search.get('dataset') ?? '')
  const pitDatasets = useLoad<{ items: PitDataset[] }>(engine === 'pit' ? 'pit-datasets' : null)
  const dataset = pitDatasets.data?.items.find(d => d.id === pitDatasetId)
  const lakeRef = useLoad<{ manifest: LakeRef | null }>(engine === 'pit_lake' ? 'lake-research/reference' : null)
  const [lakeStart, setLakeStart] = useState(search.get('start') ?? '')
  const [lakeEnd, setLakeEnd] = useState(search.get('end') ?? '')
  const [lakeSymbols, setLakeSymbols] = useState(search.get('symbols') ?? '')
  const [lakeUniverseSize, setLakeUniverseSize] = useState(search.get('size') ?? '30')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [reviewed, setReviewed] = useState('')
  const [showValidation, setShowValidation] = useState(false)
  const selectedStrategy = strategies.data?.items.find(s => s.id === strategyId)
  useEffect(() => {
    if (versionId || versions.loading) return
    const choices = (versions.data?.items ?? []).filter(v => v.family_id === strategyId)
    const latest = choices.slice().sort((a, b) => b.ordinal - a.ordinal)[0]
    if (latest) setVersionId(latest.id)
  }, [strategyId, versionId, versions.data, versions.loading])
  const strategyOptions = (strategies.data?.items ?? []).filter(s => isPit ? ['close_momentum', 'valuation_value', 'dsl_rules'].includes(s.kind) : s.kind === 'close_momentum')
  const symbols = lakeSymbols.split(/[\s,;，；]+/).map(s => s.trim().toUpperCase()).filter(Boolean)
  const manifest = lakeRef.data?.manifest
  let validation = ''
  if (strategies.loading || strategies.error || !strategyOptions.some(s => s.id === strategyId)) validation = 'bt.chooseStrategy'
  else if (versions.loading || versions.error || (versionId && !version)) validation = 'bt.version'
  else if (engine === 'pit' && (pitDatasets.loading || pitDatasets.error || !dataset)) validation = 'bt.dataUnavailable'
  else if (engine === 'pit_lake') {
    if (lakeRef.loading || lakeRef.error || !manifest) validation = 'bt.dataUnavailable'
    else if (!validDate(lakeStart) || !validDate(lakeEnd) || lakeStart > lakeEnd) validation = 'bt.invalidDates'
    else if (lakeStart < manifest.first_session || lakeEnd > manifest.last_session) validation = 'bt.outOfRange'
    else if (!Number.isInteger(Number(lakeUniverseSize)) || Number(lakeUniverseSize) < 1 || Number(lakeUniverseSize) > 200) validation = 'bt.invalidUniverse'
    else if (symbols.some(s => !/^\d{6}\.(SH|SZ|BJ)$/.test(s)) || new Set(symbols).size !== symbols.length) validation = 'bt.invalidSymbols'
  }
  const config = {
    ...(versionId ? { strategy_version_id: versionId } : { strategy_id: strategyId }), engine,
    ...(engine === 'pit' ? { pit_dataset_id: pitDatasetId } : {}),
    ...(engine === 'pit_lake' ? { lake_config: { start_date: lakeStart, end_date: lakeEnd, universe_size: Number(lakeUniverseSize), ...(symbols.length ? { symbols } : {}) } } : {}),
  }
  const signature = JSON.stringify({ config, strategy: selectedStrategy, version: version?.sha256, dataset, manifest })
  const ready = reviewed === signature && !validation
  const experimentAllowed = !versionId || versionId === selectedStrategy?.latest_version_id
  const compareSignature = useRef(signature)
  compareSignature.current = signature
  const [cmpBusy, setCmpBusy] = useState(false)
  const [cmpError, setCmpError] = useState('')
  const [cmpResult, setCmpResult] = useState<RegimeTimingCompareResult | null>(null)
  useEffect(() => { setCmpResult(null); setCmpError('') }, [signature])
  useEffect(() => {
    const m = lakeRef.data?.manifest
    if (engine === 'pit_lake' && m && !lakeStart && !lakeEnd) {
      // Date arithmetic keeps leap-day defaults valid.
      const end = new Date(m.last_session + 'T00:00:00Z')
      const start = new Date(end)
      start.setUTCFullYear(end.getUTCFullYear() - 1)
      const startText = start.toISOString().slice(0, 10)
      setLakeStart(startText < m.first_session ? m.first_session : startText)
      setLakeEnd(m.last_session)
    }
  }, [engine, lakeRef.data, lakeStart, lakeEnd])
  useEffect(() => {
    if (engine === 'pit' && !pitDatasetId && pitDatasets.data?.items[0]) setPitDatasetId(pitDatasets.data.items[0].id)
  }, [engine, pitDatasets.data, pitDatasetId])
  const submitKeys = useRef(new Map<string, string>())
  async function submit() {
    if (!ready) { setShowValidation(true); return }
    setBusy(true); setError('')
    const key = submitKeys.current.get(signature) ?? crypto.randomUUID()
    submitKeys.current.set(signature, key)
    try {
      const task = await api<{ task_id: string }>('backtests', config, key, 'POST')
      submitKeys.current.delete(signature)
      navigate('/backtests/' + task.task_id)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally { setBusy(false) }
  }
  async function runRegimeCompare() {
    if (validation || !experimentAllowed) { setCmpError(validation || 'bt.experimentScope'); return }
    setCmpBusy(true)
    setCmpError('')
    try {
      const syms = symbols
      const res = await api<RegimeTimingCompareResult>(
        `strategies/${strategyId}/regime-timing-compare`,
        {
          start_date: lakeStart || undefined,
          end_date: lakeEnd || undefined,
          universe_size: Number(lakeUniverseSize) || 30,
          ...(syms.length > 0 ? { symbols: syms } : {}),
        },
        undefined,
        'POST',
      )
      if (compareSignature.current === signature) setCmpResult(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else if (compareSignature.current === signature) setCmpError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setCmpBusy(false)
    }
  }

  return <FormalPage title={`${tn('nav.backtests')} · ${tn('nav.backtestsNew')}`} desc={tf('desc.backtestsNew')} status="live" actions={<BackLink to="/backtests" label={tn('nav.backtests')} />}>
    <Guard perm="backtests.submit">
      {search.get('retained') && <Alert type="info" showIcon message={tf('bt.retained')} />}
      <Panel title={tf('bt.stepStrategy')} testId="backtest-new-panel">
        <Loadable loading={strategies.loading} error={strategies.error} reload={strategies.reload}>
          <Form layout="vertical" disabled={busy}>
            <Form.Item label={tf('bt.strategy')}>
              <Select value={strategyId || undefined} onChange={v => { setStrategyId(v); setVersionId('') }} aria-label={t('backtestSelect')} placeholder={t('backtestSelect')} options={strategyOptions.map(s => ({ value: s.id, label: `${s.name} · ${s.kind}` }))} />
            </Form.Item>
            {<Loadable loading={versions.loading} error={versions.error} reload={versions.reload}>
              <Form.Item label={tf('bt.version')}>
                <Select value={versionId} onChange={setVersionId} aria-label={tf('bt.version')} options={[...(!(versions.data?.items ?? []).some(v => v.family_id === strategyId) ? [{ value: '', label: tf('bt.currentStrategy') }] : []), ...(versions.data?.items ?? []).filter(v => v.family_id === strategyId).map(v => ({ value: v.id, label: `v${v.ordinal} · ${v.sha256.slice(0, 8)}` }))]} />
              </Form.Item>
            </Loadable>}
          </Form>
          <Alert type="info" showIcon message={tf('bt.versionHint')} />
          {selectedStrategy && <details><summary>{tf('bt.parameters')}</summary><pre className="formal-pre">{JSON.stringify(version?.config.params ?? selectedStrategy.params, null, 2)}</pre></details>}
          {!strategyOptions.length && <Alert type="info" showIcon message={t('backtestNoStrategy')} action={<Link to="/strategies">{t('backtestGoStrategies')}</Link>} />}
        </Loadable>
      </Panel>
      <Panel title={tf('bt.stepData')}>
        <Collapse items={[{ key: 'engine', label: tf('bt.advanced'), children: <Select disabled={busy} value={engine} onChange={v => { setEngine(v); setVersionId('') }} aria-label={t('backtestEngine')} style={{ width: '100%' }} options={[
          { value: 'pit_lake', label: tf('bt.pitLake') }, { value: 'pit', label: t('backtestPit') }, { value: 'qlib', label: t('backtestQlib') }, { value: 'baseline', label: t('backtestBaseline') },
        ]} /> }]} />
        <p className="qa-dim">{tf('bt.dataMode')}: {engine}</p>
        {engine === 'pit_lake' && <Loadable loading={lakeRef.loading} error={lakeRef.error} reload={lakeRef.reload}>
          <Form layout="vertical" disabled={busy}>
            <p className="qa-mono">{manifest ? `${manifest.first_session} → ${manifest.last_session} (${manifest.sessions})` : tf('bt.dataUnavailable')}</p>
            <Space wrap align="start">
              <Form.Item label={tf('bt.start')}><Input type="date" value={lakeStart} onChange={e => setLakeStart(e.target.value)} aria-label={t('backtestPitStart')} /></Form.Item>
              <Form.Item label={tf('bt.end')}><Input type="date" value={lakeEnd} onChange={e => setLakeEnd(e.target.value)} aria-label={t('backtestPitEnd')} /></Form.Item>
              <Form.Item label={tf('bt.universeSize')}><Input type="number" min={1} max={200} step={1} value={lakeUniverseSize} onChange={e => setLakeUniverseSize(e.target.value)} aria-label={tf('bt.universeSize')} /></Form.Item>
            </Space>
            <Form.Item label={tf('bt.symbols')} help={tf('bt.dynamicUniverse')}><Input.TextArea rows={2} value={lakeSymbols} onChange={e => setLakeSymbols(e.target.value)} aria-label={tf('bt.symbols')} placeholder={tf('bt.symbolPlaceholder')} /></Form.Item>
          </Form>
        </Loadable>}
        {engine === 'pit' && <>
          <Loadable loading={pitDatasets.loading} error={pitDatasets.error} reload={pitDatasets.reload}>
            <Select disabled={busy} style={{ width: '100%' }} value={pitDatasetId || undefined} onChange={setPitDatasetId} aria-label={t('backtestPitSelect')} placeholder={t('backtestPitSelect')} options={(pitDatasets.data?.items ?? []).map(d => ({ value: d.id, label: `${d.instrument_count} · ${d.start_date} → ${d.end_date} · ${d.id.slice(0, 8)}` }))} />
            <Button style={{ marginTop: 8 }} onClick={pitDatasets.reload}>{t('reload')}</Button>
          </Loadable>
          <Collapse style={{ marginTop: 12 }} items={[{ key: 'prepare', label: tf('bt.dataPreparation'), children: <PrepareDataset onPrepared={pitDatasets.reload} /> }]} />
        </>}
        {!isPit && <Alert type="info" showIcon message={t('backtestExploratory')} />}
      </Panel>
      <Panel title={tf('bt.stepExecution')}>
        <Alert type="warning" showIcon message={tf(isPit ? 'bt.rulePit' : 'bt.ruleSynthetic')} description={tf('bt.fixedRules')} />
        {isPit && <p className="qa-dim">{tf('bt.pitNote')}</p>}
      </Panel>
      <Panel title={tf('bt.stepReview')}>
        <p className="qa-dim">{tf('bt.checkHint')}</p>
        <Descriptions bordered size="small" column={2}>
          <Descriptions.Item label={tf('bt.strategy')}>{selectedStrategy?.name ?? '—'} · {version ? `v${version.ordinal}` : tf('bt.noVersion')}</Descriptions.Item>
          <Descriptions.Item label={tf('bt.engine')}>{engine}</Descriptions.Item>
          <Descriptions.Item label={tf('bt.period')}>{engine === 'pit_lake' ? `${lakeStart} → ${lakeEnd}` : dataset ? `${dataset.start_date} → ${dataset.end_date}` : tf('bt.currentStrategy')}</Descriptions.Item>
          <Descriptions.Item label={tf('bt.universe')}>{engine === 'pit_lake' ? symbols.length ? symbols.join(', ') : lakeUniverseSize : dataset?.instrument_count ?? '—'}</Descriptions.Item>
        </Descriptions>
        <Space wrap style={{ marginTop: 12 }}>
          <Button disabled={busy} onClick={() => { setShowValidation(true); if (!validation) setReviewed(signature) }}>{tf('bt.check')}</Button>
          <Button type="primary" disabled={!ready || busy} loading={busy} onClick={() => void submit()}>{t('backtestRun')}</Button>
          <span className="qa-dim">{tf(ready ? 'bt.checked' : 'bt.changeHint')}</span>
        </Space>
        {showValidation && validation && <Alert type="error" showIcon style={{ marginTop: 12 }} message={tf(validation)} />}
        {error && <Alert type="error" showIcon message={term(t, error)} />}
      </Panel>
      {engine === 'pit_lake' && selectedStrategy?.kind === 'dsl_rules' && <Collapse items={[{ key: 'timing', label: tf('bt.experiments'), children: <>
                <Alert type="info" showIcon message={tf('bt.experimentScope')} />
                {selectedStrategy?.kind === 'dsl_rules' && (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingTop: 4, borderTop: '1px solid var(--border-subtle, #2a2f3a)' }}>
                    <Space wrap>
                      <Button size="small" disabled={!!validation || !experimentAllowed || busy} loading={cmpBusy} onClick={() => void runRegimeCompare()}>
                        {isZh ? '慢变量择时 A/B 对比（不择时 vs Guard PE5Y + SlowTrend）' : 'Slow-Variable Timing A/B Compare'}
                      </Button>
                      <span className="qa-dim qa-small">
                        {isZh ? '严格 t-1 因果仓位控制，不修改原策略版本' : 'Strict t-1 causal sizing without mutating the strategy'}
                      </span>
                    </Space>
                    {cmpError && <Alert type="error" showIcon message={cmpError.startsWith('bt.') ? tf(cmpError) : term(t, cmpError)} />}
                    {cmpResult && (
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 8 }}>
                        <div style={{ padding: 10, borderRadius: 6, background: 'rgba(128,128,128,0.08)' }}>
                          <div className="qa-small qa-dim">{isZh ? '基准（不择时 · 95%满仓）' : 'Baseline (No Timing)'}</div>
                          <div className="qa-mono" style={{ marginTop: 4 }}>
                            {isZh ? '总收益' : 'Return'}: <b>{cmpResult.baseline.total_return_pct >= 0 ? '+' : ''}{cmpResult.baseline.total_return_pct}%</b> ·{' '}
                            {isZh ? '最大回撤' : 'MaxDD'}: <b>{cmpResult.baseline.max_drawdown_pct}%</b> ·{' '}
                            Sharpe: <b>{cmpResult.baseline.sharpe}</b>
                          </div>
                        </div>
                        <div style={{ padding: 10, borderRadius: 6, background: 'rgba(22,119,255,0.08)' }}>
                          <div className="qa-small qa-dim">
                            {isZh ? '开启慢变量择时' : 'With Slow Timing'}
                            {cmpResult.delta.avg_timing_position_pct != null ? ` (${isZh ? '均仓' : 'Avg'} ${cmpResult.delta.avg_timing_position_pct}%)` : ''}
                          </div>
                          <div className="qa-mono" style={{ marginTop: 4 }}>
                            {isZh ? '总收益' : 'Return'}: <b>{cmpResult.with_regime_timing.total_return_pct >= 0 ? '+' : ''}{cmpResult.with_regime_timing.total_return_pct}%</b> ·{' '}
                            {isZh ? '最大回撤' : 'MaxDD'}: <b>{cmpResult.with_regime_timing.max_drawdown_pct}%</b> ·{' '}
                            Sharpe: <b>{cmpResult.with_regime_timing.sharpe}</b>
                          </div>
                        </div>
                        <div style={{ padding: 10, borderRadius: 6, background: 'rgba(82,196,26,0.08)' }}>
                          <div className="qa-small qa-dim">{isZh ? '择时净改善（Delta）' : 'Timing Delta'}</div>
                          <div className="qa-mono" style={{ marginTop: 4 }}>
                            {isZh ? '收益差' : 'Ret Δ'}: <b>{cmpResult.delta.total_return_pp >= 0 ? '+' : ''}{cmpResult.delta.total_return_pp}pp</b> ·{' '}
                            {isZh ? '回撤改善' : 'DD ↓'}: <b>{cmpResult.delta.max_drawdown_improvement_pp >= 0 ? '+' : ''}{cmpResult.delta.max_drawdown_improvement_pp}pp</b> ·{' '}
                            Sharpe Δ: <b>{cmpResult.delta.sharpe_delta >= 0 ? '+' : ''}{cmpResult.delta.sharpe_delta}</b>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}
      </> }]} />}
    </Guard>
  </FormalPage>
}

function PrepareDataset({ onPrepared }: { onPrepared: () => void }) {
  const { api, onExpired } = useFormal()
  const { t } = useTranslation()
  const { t: tf } = useTranslation('formal')
  const [codes, setCodes] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [task, setTask] = useState('')
  async function prepare() {
    const symbols = codes.split(/[\s,;，；]+/).filter(Boolean).map(s => s.toUpperCase())
    if (!validDate(start) || !validDate(end) || start > end) { setError(tf('bt.invalidDates')); return }
    if (!symbols.length || symbols.some(s => !/^\d{6}\.(SH|SZ|BJ)$/.test(s)) || new Set(symbols).size !== symbols.length) { setError(tf('bt.invalidSymbols')); return }
    setBusy(true); setError('')
    try {
      const r = await api<{ task_id: string }>('pit-datasets', { codes: symbols, start_date: start, end_date: end }, crypto.randomUUID(), 'POST')
      setTask(r.task_id); onPrepared()
    } catch (e) { if (e === 'expired') onExpired(); else setError(typeof e === 'string' ? e : 'unavailable') }
    finally { setBusy(false) }
  }
  return <Space direction="vertical" style={{ width: '100%' }}>
    <Input.TextArea disabled={busy} value={codes} onChange={e => setCodes(e.target.value)} placeholder={t('backtestPitCodes')} aria-label={tf('bt.symbols')} />
    <Space wrap><Input disabled={busy} type="date" aria-label={tf('bt.start')} value={start} onChange={e => setStart(e.target.value)} /><Input disabled={busy} type="date" aria-label={tf('bt.end')} value={end} onChange={e => setEnd(e.target.value)} /><Button loading={busy} onClick={() => void prepare()}>{t('backtestPitSubmit')}</Button></Space>
    {task && <Alert type="info" showIcon message={<Link to={'/tasks/' + task}>{t('backtestPitPreparing')} · {task.slice(0, 8)}</Link>} />}
    {error && <Alert type="error" showIcon message={term(t, error)} />}
  </Space>
}

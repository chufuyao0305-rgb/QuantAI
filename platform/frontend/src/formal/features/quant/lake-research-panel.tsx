import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import {
  Alert,
  Button,
  Descriptions,
  Input,
  Popconfirm,
  Space,
  Table,
  Tag,
} from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { errorLabel, fmtCnTime, term, useAutoReload } from '../shared'

type ReferenceManifest = {
  source: string
  built_at: string
  first_session: string
  last_session: string
  sessions: number
  rows: Record<string, number>
  adj_event_instruments: number
  delisted_in_window: number
  ipo_in_window: number
  code_migrations: number
}

type IcSummary = {
  days: number
  ic_mean: number | null
  rank_ic_mean: number | null
  icir: number | null
  rank_icir: number | null
  ic_positive_ratio: number | null
}

type RiskStats = {
  mean: number
  std: number
  annualized_return: number
  information_ratio: number
  max_drawdown: number
}

type LakeWindowRow = {
  index: number
  test: [string, string]
  oos: IcSummary
  best_iteration: number
  rows: { train: number; valid: number; test: number }
  model_sha256: string
  top_features?: { feature: string; gain: number }[]
}

type LakeResearchResult = {
  kind: string
  engine: string
  external_calls: number
  seconds: number
  python?: string
  packages?: Record<string, string>
  dataset: {
    version: string
    start_date: string
    end_date: string
    rows: number
    universe: { size: number; rebalances: number; instruments?: number }
  }
  config: {
    train_sessions: number
    valid_sessions: number
    test_sessions: number
    topk: number
    n_drop: number
  }
  features: { set: string; count: number; processing: string }
  label: { expression: string; semantics: string }
  oos: IcSummary
  windows: LakeWindowRow[]
  backtest: {
    sessions: number
    start: string
    end: string
    total_return: number
    benchmark_total_return: number
    net: RiskStats
    excess: RiskStats
    turnover_mean: number
    cost_total_ratio: number
    yearly?: Record<string, number>
    yearly_benchmark?: Record<string, number>
  }
  reconciliation: {
    passed: boolean
    fills: number
    equity_max_rel_diff: number
    lot_violations: number
    odd_lot_full_exits?: number
    no_buy_at_limit_up?: boolean
    no_sell_at_limit_down?: boolean
    no_fill_on_suspended?: boolean
  }
  benchmark: string
  execution?: { deal_price?: string; trade_unit?: string; limit_rule?: string; suspension?: string }
  artifacts?: Record<string, { sha256: string; bytes: number }>
}

type LakeDiagnosisItem = {
  code: string
  severity: 'high' | 'medium' | 'info' | string
  summary: string
  evidence: string
}

type LakeDiagnosisResponse = {
  mode: 'rules' | 'live'
  task_id: string
  diagnosis: LakeDiagnosisItem[]
  suggested_config: {
    start_date: string
    end_date: string
    universe_size: number
    train_sessions: number
    valid_sessions: number
    test_sessions: number
    topk: number
    n_drop: number
    num_boost_round: number
  }
  auto_persisted: boolean
  confirmation_required: boolean
}

type LakeResearchTask = {
  task_id: string
  status: string
  created_at: string
  error?: string | null
  can_cancel?: boolean
  result?: LakeResearchResult
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded') return 'success'
  if (status === 'failed' || status === 'cancelled') return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait'].includes(status)) return 'processing'
  return undefined
}

function fmtPct(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return '—'
  return `${(v * 100).toFixed(digits)}%`
}

function fmtNum(v: number | null | undefined, digits = 4): string {
  if (v == null || !Number.isFinite(v)) return '—'
  return v.toFixed(digits)
}

function shiftYears(iso: string, years: number): string {
  const [y, m, d] = iso.split('-').map(Number)
  if (!y || !m || !d) return iso
  return `${y - years}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
}

export function LakeResearchPanel() {
  const { api, can, onExpired } = useFormal()
  const { t, i18n } = useTranslation()
  const { t: tf } = useTranslation('formal')
  const isZh = (i18n.language || 'zh').startsWith('zh')

  const refLoad = useLoad<{ manifest: ReferenceManifest | null }>('lake-research/reference')
  const runsLoad = useLoad<{ items: LakeResearchTask[] }>('lake-research')

  const manifest = refLoad.data?.manifest ?? null
  const items = runsLoad.data?.items ?? []
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const selectedRuns = items.flatMap(r => selectedIds.includes(r.task_id) && r.result
    ? [{id: r.task_id, ...r.result}] : [])
  const scopes = new Set(selectedRuns.map(r => JSON.stringify([
    r.dataset.version, r.dataset.universe.size, r.label.expression,
    r.backtest.start, r.backtest.end, r.backtest.sessions,
  ])))
  const active = items.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))
  useAutoReload(runsLoad.reload, active, 5000)

  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [universeSize, setUniverseSize] = useState('1500')
  const [trainSessions, setTrainSessions] = useState('250')
  const [validSessions, setValidSessions] = useState('60')
  const [testSessions, setTestSessions] = useState('60')
  const [topk, setTopk] = useState('50')
  const [nDrop, setNDrop] = useState('5')
  const [numBoostRound, setNumBoostRound] = useState('1000')
  const [busy, setBusy] = useState(false)
  const [rebuilding, setRebuilding] = useState(false)
  const [diagnosing, setDiagnosing] = useState(false)
  const [actionError, setActionError] = useState('')
  const [view, setView] = useState<{ taskId: string; result: LakeResearchResult } | null>(null)
  const [diag, setDiag] = useState<LakeDiagnosisResponse | null>(null)
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    if (manifest && !startDate && !endDate) {
      setStartDate(manifest.first_session)
      setEndDate(manifest.last_session)
    }
  }, [manifest, startDate, endDate])

  useEffect(() => {
    if (!view) {
      const firstDone = items.find((r) => r.status === 'succeeded' && r.result)
      if (firstDone?.result) setView({ taskId: firstDone.task_id, result: firstDone.result })
    }
  }, [items, view])

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
  }, [startDate, endDate, universeSize, trainSessions, validSessions, testSessions, topk, nDrop, numBoostRound])

  function applyPreset(preset: 'full' | 'fast') {
    if (!manifest) return
    if (preset === 'full') {
      setStartDate(manifest.first_session)
      setEndDate(manifest.last_session)
      setUniverseSize('1500')
      setTrainSessions('250')
      setValidSessions('60')
      setTestSessions('60')
      setTopk('50')
      setNDrop('5')
      setNumBoostRound('1000')
    } else {
      const twoYrStart = shiftYears(manifest.last_session, 2)
      setStartDate(twoYrStart < manifest.first_session ? manifest.first_session : twoYrStart)
      setEndDate(manifest.last_session)
      setUniverseSize('300')
      setTrainSessions('180')
      setValidSessions('40')
      setTestSessions('40')
      setTopk('30')
      setNDrop('5')
      setNumBoostRound('300')
    }
  }

  async function rebuildReference() {
    setRebuilding(true)
    setActionError('')
    try {
      await api('lake-research/reference/rebuild', {})
      refLoad.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', isZh ? '参考表构建失败' : 'Failed to rebuild reference tables'))
    } finally {
      setRebuilding(false)
    }
  }

  async function submitRun() {
    if (!startDate || !endDate) return
    setBusy(true)
    setActionError('')
    try {
      await api(
        'lake-research',
        {
          start_date: startDate,
          end_date: endDate,
          universe_size: Number(universeSize),
          train_sessions: Number(trainSessions),
          valid_sessions: Number(validSessions),
          test_sessions: Number(testSessions),
          topk: Number(topk),
          n_drop: Number(nDrop),
          num_boost_round: Number(numBoostRound),
        },
        submitKey.current,
      )
      submitKey.current = crypto.randomUUID()
      runsLoad.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('trainingError')))
    } finally {
      setBusy(false)
    }
  }

  async function cancelRun(taskId: string) {
    setBusy(true)
    setActionError('')
    try {
      await api(`lake-research/${taskId}/cancel`, { reason: 'user_request' })
      runsLoad.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('trainingError')))
    } finally {
      setBusy(false)
    }
  }

  async function runDiagnose(mode: 'rules' | 'live') {
    if (!view) return
    setDiagnosing(true)
    setActionError('')
    try {
      const res = await api<LakeDiagnosisResponse>(`lake-research/${view.taskId}/ai-diagnose`, { mode })
      setDiag(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', isZh ? 'AI 诊断失败' : 'AI diagnosis failed'))
    } finally {
      setDiagnosing(false)
    }
  }

  function applySuggestedConfig(cfg: LakeDiagnosisResponse['suggested_config']) {
    if (cfg.start_date) setStartDate(cfg.start_date)
    if (cfg.end_date) setEndDate(cfg.end_date)
    setUniverseSize(String(cfg.universe_size))
    setTrainSessions(String(cfg.train_sessions))
    setValidSessions(String(cfg.valid_sessions))
    setTestSessions(String(cfg.test_sessions))
    setTopk(String(cfg.topk))
    setNDrop(String(cfg.n_drop))
    setNumBoostRound(String(cfg.num_boost_round))
  }

  const resView = view?.result ?? null
  const yearlyRows = resView?.backtest.yearly
    ? Object.keys(resView.backtest.yearly)
        .sort()
        .map((year) => {
          const strat = resView.backtest.yearly?.[year] ?? 0
          const bench = resView.backtest.yearly_benchmark?.[year] ?? 0
          return { year, strat, bench, excess: strat - bench }
        })
    : []

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Panel
        title={isZh ? '全市场多年度 PIT 湖 Qlib 滚动研究（Alpha158 · LightGBM · TopK 独立对账）' : 'Full-Market Multi-Year PIT Lake Qlib Rolling Research (Alpha158 · LightGBM · TopK Reconciled)'}
        extra={
          <Space size={8}>
            {can('snapshots.manage') && (
              <Button size="small" loading={rebuilding} onClick={() => void rebuildReference()}>
                {isZh ? '重建湖参考表' : 'Rebuild Reference'}
              </Button>
            )}
            <Button
              size="small"
              icon={<ReloadOutlined />}
              onClick={() => {
                refLoad.reload()
                runsLoad.reload()
              }}
            >
              {t('reload')}
            </Button>
          </Space>
        }
        testId="lake-research-panel"
      >
        <p className="qa-dim formal-note" style={{ marginTop: 0 }}>
          {isZh
            ? '基于本地通达信日包与派生复权/停复牌/ST 参考表，执行零外网调用的月度动态流动性选池、Alpha158 滚动训练与 A 股 100 股整手 + 涨跌停开盘成交回测及账本独立重放校验。'
            : 'Offline Qlib pipeline over local TDX daily lake and derived corporate-action/ST tables: monthly liquidity universe, Alpha158 rolling LightGBM, 100-share A-share TopK backtest, and independent ledger reconciliation.'}
        </p>
        {actionError && <Alert type="error" showIcon message={actionError} style={{ marginBottom: 12 }} />}

        {manifest ? (
          <Descriptions size="small" bordered column={{ xs: 1, sm: 2, md: 4 }} style={{ marginBottom: 12 }}>
            <Descriptions.Item label={isZh ? 'PIT 湖覆盖区间' : 'Lake Coverage'}>
              <span className="qa-mono">{manifest.first_session} → {manifest.last_session}</span>
            </Descriptions.Item>
            <Descriptions.Item label={isZh ? '交易日数' : 'Sessions'}>
              <span className="qa-mono">{manifest.sessions}</span>
            </Descriptions.Item>
            <Descriptions.Item label={isZh ? '证券主表 / 退市' : 'Instruments / Delisted'}>
              <span className="qa-mono">{manifest.rows.instruments ?? 0} / {manifest.delisted_in_window}</span>
            </Descriptions.Item>
            <Descriptions.Item label={isZh ? '除权事件 / ST 区间' : 'Adj Events / ST Spans'}>
              <span className="qa-mono">{manifest.rows.adj_events ?? 0} / {manifest.rows.status_intervals ?? 0}</span>
            </Descriptions.Item>
          </Descriptions>
        ) : (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message={
              isZh
                ? 'PIT 湖派生参考表尚未构建，请先同步通达信日包并点击右上角「重建湖参考表」。'
                : 'PIT lake reference tables are not built yet. Sync TDX daily packages and click Rebuild Reference.'
            }
          />
        )}

        <Space wrap size={10} style={{ marginBottom: 12 }}>
          <Button size="small" disabled={!manifest || busy} onClick={() => applyPreset('full')}>
            {isZh ? '预设：全覆盖 5 年 · 1500 股（标准）' : 'Preset: Full 5Y · 1500 stocks'}
          </Button>
          <Button size="small" disabled={!manifest || busy} onClick={() => applyPreset('fast')}>
            {isZh ? '预设：近 2 年 · 300 股（快速验证）' : 'Preset: 2Y · 300 stocks (Fast)'}
          </Button>
        </Space>

        <Space wrap size={12} align="end">
          <div>
            <div className="qa-small qa-dim">{isZh ? '开始日期' : 'Start Date'}</div>
            <Input
              aria-label={isZh ? '开始日期' : 'Start Date'}
              type="date"
              size="small"
              style={{ width: 145 }}
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">{isZh ? '结束日期' : 'End Date'}</div>
            <Input
              aria-label={isZh ? '结束日期' : 'End Date'}
              type="date"
              size="small"
              style={{ width: 145 }}
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">{isZh ? '流动池规模' : 'Universe Size'}</div>
            <Input
              aria-label={isZh ? '流动池规模' : 'Universe Size'}
              type="number"
              size="small"
              style={{ width: 96 }}
              value={universeSize}
              onChange={(e) => setUniverseSize(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">{isZh ? '训练窗口(日)' : 'Train Days'}</div>
            <Input
              aria-label={isZh ? '训练窗口(日)' : 'Train Days'}
              type="number"
              size="small"
              style={{ width: 88 }}
              value={trainSessions}
              onChange={(e) => setTrainSessions(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">{isZh ? '验证(日)' : 'Valid Days'}</div>
            <Input
              aria-label={isZh ? '验证(日)' : 'Valid Days'}
              type="number"
              size="small"
              style={{ width: 80 }}
              value={validSessions}
              onChange={(e) => setValidSessions(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">{isZh ? '测试(日)' : 'Test Days'}</div>
            <Input
              aria-label={isZh ? '测试(日)' : 'Test Days'}
              type="number"
              size="small"
              style={{ width: 80 }}
              value={testSessions}
              onChange={(e) => setTestSessions(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">TopK</div>
            <Input
              aria-label="TopK"
              type="number"
              size="small"
              style={{ width: 72 }}
              value={topk}
              onChange={(e) => setTopk(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">N-Drop</div>
            <Input
              aria-label="N-Drop"
              type="number"
              size="small"
              style={{ width: 72 }}
              value={nDrop}
              onChange={(e) => setNDrop(e.target.value)}
            />
          </div>
          <div>
            <div className="qa-small qa-dim">{isZh ? '最大迭代' : 'Boost Rounds'}</div>
            <Input
              aria-label={isZh ? '最大迭代' : 'Boost Rounds'}
              type="number"
              size="small"
              style={{ width: 88 }}
              value={numBoostRound}
              onChange={(e) => setNumBoostRound(e.target.value)}
            />
          </div>
          <Button
            type="primary"
            size="small"
            loading={busy}
            disabled={!manifest || !startDate || !endDate}
            onClick={() => void submitRun()}
          >
            {isZh ? '提交全市场滚动研究' : 'Submit Lake Research'}
          </Button>
        </Space>
      </Panel>

      {resView && (
        <Panel
          title={isZh ? '全市场 PIT 湖滚动研究结果与账本对账报告' : 'Lake Rolling Research Result & Reconciliation'}
          extra={
            <Space size={8} wrap>
              <Tag color={resView.reconciliation.passed ? 'success' : 'error'}>
                {resView.reconciliation.passed
                  ? isZh ? '账本独立对账 PASS' : 'Ledger Reconciled PASS'
                  : isZh ? '账本对账 FAIL' : 'Reconciliation FAIL'}
              </Tag>
              <Button size="small" loading={diagnosing} onClick={() => void runDiagnose('rules')}>
                {isZh ? '规则诊断（不调用 AI）' : 'Rule-based (no AI call)'}
              </Button>
              <Button size="small" type="primary" ghost loading={diagnosing} onClick={() => void runDiagnose('live')}>
                {isZh ? 'AI 诊断（DeepSeek）' : 'AI Diagnose (DeepSeek)'}
              </Button>
              <Button
                size="small"
                onClick={() => {
                  setView(null)
                  setDiag(null)
                }}
              >
                {t('close')}
              </Button>
            </Space>
          }
          testId="lake-research-result"
        >
          <p className="qa-dim formal-note qa-mono" style={{ marginTop: 0 }}>
            {`${resView.engine} · ${resView.features.set.toUpperCase()} (${resView.features.count}) · ${resView.backtest.start} → ${resView.backtest.end} (${resView.backtest.sessions} ${isZh ? '交易日' : 'sessions'}) · ${resView.seconds}s`}
          </p>
          {diag && diag.task_id === view?.taskId && (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 12 }}
              message={
                <Space wrap size={8}>
                  <span>{isZh ? `AI 归因诊断与参数调优建议（${diag.mode === 'live' ? 'DeepSeek 实网' : '规则诊断（不调用 AI）'}）` : `AI Diagnosis & Tuning (${diag.mode})`}</span>
                  <Button size="small" type="primary" onClick={() => applySuggestedConfig(diag.suggested_config)}>
                    {isZh ? '一键回填建议参数到表单' : 'Apply Suggested Params'}
                  </Button>
                </Space>
              }
              description={
                <Space direction="vertical" size={6} style={{ width: '100%', marginTop: 4 }}>
                  {diag.diagnosis.map((d, idx) => (
                    <div key={`${d.code}-${idx}`}>
                      <Tag color={d.severity === 'high' ? 'error' : d.severity === 'medium' ? 'warning' : 'blue'}>{d.code}</Tag>
                      <span>{d.summary}</span>
                      <div className="qa-mono qa-small qa-dim">{d.evidence}</div>
                    </div>
                  ))}
                  <div className="qa-mono qa-small">
                    {isZh ? '建议参数：' : 'Suggested: '}
                    {`universe=${diag.suggested_config.universe_size}, train=${diag.suggested_config.train_sessions}, valid=${diag.suggested_config.valid_sessions}, test=${diag.suggested_config.test_sessions}, topk=${diag.suggested_config.topk}, n_drop=${diag.suggested_config.n_drop}, rounds=${diag.suggested_config.num_boost_round}`}
                  </div>
                </Space>
              }
            />
          )}
          <KpiRow>
            <KpiCard label="OOS Rank IC" value={fmtNum(resView.oos.rank_ic_mean)} />
            <KpiCard label="OOS Rank ICIR" value={fmtNum(resView.oos.rank_icir)} />
            <KpiCard label={isZh ? 'IC 胜率' : 'IC Win Rate'} value={fmtPct(resView.oos.ic_positive_ratio, 1)} />
            <KpiCard label={isZh ? '策略累计净收益' : 'Net Total Return'} value={fmtPct(resView.backtest.total_return)} />
            <KpiCard label={isZh ? '基准累计收益' : 'Benchmark Return'} value={fmtPct(resView.backtest.benchmark_total_return)} />
            <KpiCard label={isZh ? '净年化收益' : 'Net Ann. Return'} value={fmtPct(resView.backtest.net.annualized_return)} />
            <KpiCard label={isZh ? '超额年化 / IR' : 'Excess Ann. / IR'} value={`${fmtPct(resView.backtest.excess.annualized_return)} / ${fmtNum(resView.backtest.excess.information_ratio, 2)}`} />
            <KpiCard label={isZh ? '最大回撤' : 'Max Drawdown'} value={fmtPct(resView.backtest.net.max_drawdown)} />
          </KpiRow>

          <Descriptions size="small" bordered column={{ xs: 1, sm: 2, md: 3 }} style={{ marginTop: 12 }}>
            <Descriptions.Item label={isZh ? '独立账本对账' : 'Ledger Reconciliation'}>
              <span className="qa-mono qa-small">
                fills={resView.reconciliation.fills} · max_rel={resView.reconciliation.equity_max_rel_diff.toExponential(2)} · lot_violations={resView.reconciliation.lot_violations}
              </span>
            </Descriptions.Item>
            <Descriptions.Item label={isZh ? '换手与交易成本' : 'Turnover & Cost'}>
              <span className="qa-mono qa-small">
                {isZh ? '日均换手' : 'Daily turnover'} {fmtPct(resView.backtest.turnover_mean)} · {isZh ? '累计费率' : 'Total cost'} {fmtPct(resView.backtest.cost_total_ratio)}
              </span>
            </Descriptions.Item>
            <Descriptions.Item label={isZh ? '样本规模与滚动窗口' : 'Dataset & Windows'}>
              <span className="qa-mono qa-small">
                {resView.dataset.rows.toLocaleString()} rows · Top {resView.dataset.universe.size} · {resView.windows.length} {isZh ? '窗口' : 'windows'}
              </span>
            </Descriptions.Item>
            <Descriptions.Item label={isZh ? '标签与成交规则' : 'Label & Execution'} span={3}>
              <span className="qa-small">
                <span className="qa-mono">{resView.label.expression}</span>（{resView.label.semantics}）· {resView.execution?.trade_unit ?? '100 raw shares'} · {resView.execution?.limit_rule ?? 'board limit'} · {isZh ? '零外网调用' : 'external_calls=0'}
              </span>
            </Descriptions.Item>
          </Descriptions>

          {yearlyRows.length > 0 && (
            <Table
              className="qa-table"
              rowKey="year"
              size="small"
              style={{ marginTop: 12 }}
              pagination={false}
              dataSource={yearlyRows}
              columns={[
                { title: isZh ? '年份' : 'Year', dataIndex: 'year', width: 90 },
                { title: isZh ? '策略净收益' : 'Strategy Net', dataIndex: 'strat', render: (v: number) => <span className="qa-mono">{fmtPct(v)}</span> },
                { title: isZh ? '等权流动池基准' : 'Universe Benchmark', dataIndex: 'bench', render: (v: number) => <span className="qa-mono">{fmtPct(v)}</span> },
                { title: isZh ? '年度超额' : 'Excess', dataIndex: 'excess', render: (v: number) => <span className="qa-mono">{fmtPct(v)}</span> },
              ]}
            />
          )}

          <Table<LakeWindowRow>
            className="qa-table"
            rowKey="index"
            size="small"
            style={{ marginTop: 12 }}
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            dataSource={resView.windows}
            columns={[
              { title: '#', dataIndex: 'index', width: 52 },
              {
                title: isZh ? '样本外测试区间' : 'OOS Test Range',
                width: 190,
                render: (_v, r) => <span className="qa-mono qa-small">{r.test[0]} → {r.test[1]}</span>,
              },
              {
                title: 'Rank IC',
                width: 95,
                render: (_v, r) => <span className="qa-mono">{fmtNum(r.oos.rank_ic_mean)}</span>,
              },
              {
                title: 'ICIR',
                width: 85,
                render: (_v, r) => <span className="qa-mono">{fmtNum(r.oos.rank_icir, 2)}</span>,
              },
              { title: 'Iter', dataIndex: 'best_iteration', width: 70 },
              {
                title: isZh ? '样本行数(训/验/测)' : 'Rows (Tr/Va/Te)',
                width: 170,
                render: (_v, r) => (
                  <span className="qa-mono qa-small">
                    {r.rows.train.toLocaleString()} / {r.rows.valid.toLocaleString()} / {r.rows.test.toLocaleString()}
                  </span>
                ),
              },
              {
                title: isZh ? 'Top 特征' : 'Top Features',
                render: (_v, r) => (
                  <span className="qa-mono qa-small">
                    {(r.top_features ?? []).slice(0, 3).map((f) => f.feature).join(', ') || '—'}
                  </span>
                ),
              },
              {
                title: 'Model SHA',
                width: 100,
                render: (_v, r) => <span className="qa-mono qa-small">{r.model_sha256.slice(0, 10)}</span>,
              },
            ]}
          />
        </Panel>
      )}

      {selectedRuns.length >= 2 && (
        <Panel title={isZh ? '全市场实验对比' : 'Market-wide comparison'}
          extra={<Button onClick={() => setSelectedIds([])}>{isZh ? '清空' : 'Clear'}</Button>}>
          {scopes.size > 1 && <Alert type="warning" showIcon message={isZh
            ? '数据版本、股票池规模、标签或回测区间存在差异，请勿直接排名。'
            : 'Dataset, universe size, label or test dates differ. Avoid ranking.'}/>}
          <Table rowKey="id" size="small" pagination={false} scroll={{x:1050}} dataSource={selectedRuns}
            columns={[
              {title:tf('ui.id'),render:(_,r) => r.id.slice(0,8)},
              {title:isZh?'测试区间':'Test dates',render:(_,r) => r.backtest.start+' – '+r.backtest.end},
              {title:'Rank IC',render:(_,r) => fmtNum(r.oos.rank_ic_mean)},
              {title:'Rank ICIR',render:(_,r) => fmtNum(r.oos.rank_icir)},
              {title:isZh?'年化超额':'Ann. excess',render:(_,r) => fmtPct(r.backtest.excess.annualized_return)},
              {title:isZh?'最大回撤':'Drawdown',render:(_,r) => fmtPct(r.backtest.net.max_drawdown)},
              {title:isZh?'日均换手':'Turnover',render:(_,r) => fmtPct(r.backtest.turnover_mean)},
              {title:isZh?'累计费率':'Cost',render:(_,r) => fmtPct(r.backtest.cost_total_ratio)},
              {title:isZh?'对账':'Reconciliation',render:(_,r) => <Tag color={r.reconciliation.passed?'green':'red'}>{r.reconciliation.passed?'PASS':'FAIL'}</Tag>},
            ]}/>
        </Panel>
      )}
      <Panel extra={isZh?'勾选至少两项已完成研究进行对比':'Select at least two completed runs'}
        title={isZh ? '全市场 PIT 湖滚动研究运行记录' : 'Lake Research Run History'} flush>
        <Loadable loading={runsLoad.loading} error={runsLoad.error} reload={runsLoad.reload}>
          <Table<LakeResearchTask>
            className="qa-table"
            rowKey="task_id"
            size="small"
            dataSource={items}
            rowSelection={{
              selectedRowKeys:selectedIds,
              onChange:keys => setSelectedIds(keys.map(String)),
              getCheckboxProps:r => ({disabled:r.status !== 'succeeded' || !r.result}),
            }}
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            locale={{ emptyText: isZh ? '暂无全市场 PIT 湖滚动研究任务' : 'No lake research runs yet' }}
            columns={[
              {
                title: tf('ui.id'),
                dataIndex: 'task_id',
                render: (v: string) => (
                  <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                    {v}
                  </Link>
                ),
              },
              { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 165, render: (v: string) => fmtCnTime(v) },
              {
                title: tf('ui.status'),
                dataIndex: 'status',
                width: 115,
                render: (v: string, row) => (
                  <Space size={4}>
                    <Tag color={statusColor(v)}>{term(t, v)}</Tag>
                    {row.error && <span className="qa-small qa-dim">{row.error}</span>}
                  </Space>
                ),
              },
              {
                title: isZh ? '测试区间' : 'Backtest Span',
                width: 185,
                render: (_v, row) =>
                  row.result ? (
                    <span className="qa-mono qa-small">{row.result.backtest.start} → {row.result.backtest.end}</span>
                  ) : '—',
              },
              {
                title: 'Rank IC / Net',
                width: 155,
                render: (_v, row) =>
                  row.result ? (
                    <span className="qa-mono qa-small">
                      {fmtNum(row.result.oos.rank_ic_mean)} / {fmtPct(row.result.backtest.total_return)}
                    </span>
                  ) : '—',
              },
              {
                title: isZh ? '对账' : 'Reconcile',
                width: 85,
                render: (_v, row) =>
                  row.result ? (
                    <Tag color={row.result.reconciliation.passed ? 'success' : 'error'}>
                      {row.result.reconciliation.passed ? 'PASS' : 'FAIL'}
                    </Tag>
                  ) : '—',
              },
              {
                title: tf('ui.actions'),
                width: 145,
                render: (_v, row) => (
                  <Space size={10}>
                    {row.status === 'succeeded' && row.result && (
                      <a
                        className="qa-link"
                        onClick={() => {
                          setView({ taskId: row.task_id, result: row.result! })
                          setDiag(null)
                        }}
                      >
                        {t('trainingView')}
                      </a>
                    )}
                    {row.can_cancel && (
                      <Popconfirm
                        title={t('trainingCancelAsk')}
                        okText={t('confirm')}
                        cancelText={t('keep')}
                        onConfirm={() => void cancelRun(row.task_id)}
                      >
                        <Button size="small" type="link" disabled={busy} style={{ padding: 0, height: 'auto' }}>
                          {t('trainingCancel')}
                        </Button>
                      </Popconfirm>
                    )}
                  </Space>
                ),
              },
            ]}
          />
        </Loadable>
      </Panel>
    </Space>
  )
}

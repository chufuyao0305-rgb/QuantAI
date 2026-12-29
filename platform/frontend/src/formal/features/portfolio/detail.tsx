import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLoad, Loadable, Panel, KpiCard, KpiRow } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { Space, Descriptions, Alert, Table, Tag, Select, InputNumber, Button } from 'antd'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { BackLink, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 组合详情 / 再平衡                                                   */
/* ------------------------------------------------------------------ */
type Portfolio = {
  id: string
  name: string
  account_id: string
  account_name: string
  latest_target_id: string | null
  as_of?: string
  session?: number
  equity?: string
  cash?: string
  available_cash?: string
  price_basis?: string
  mode?: string
  holdings?: { instrument: string; quantity: number; market_value: string }[]
}

type PortfolioTarget = {
  id: string
  ordinal: number
  integrity_valid: boolean
  version: {
    id: string
    ordinal: number
    sha256: string
    config: { weights: Record<string, string>; max_weight: string; max_turnover: string; cash_weight: string }
  } | null
}

type RebalancePlan = { id: string; status: string; integrity_valid: boolean }

type BrinsonSector = {
  sector_code: string
  sector_name: string
  portfolio_weight: number
  benchmark_weight: number
  active_weight: number
  portfolio_return: number
  benchmark_return: number
  allocation_effect: number
  selection_effect: number
  interaction_effect: number
  total_effect: number
}

type PortfolioAttribution = {
  benchmark_code: string
  benchmark_name: string
  benchmark_status: string
  benchmark_sector_mode: string
  brinson_status: string
  benchmark_comparison?: {
    sessions: number
    start_date: string
    end_date: string
    portfolio_cumulative_return: number
    benchmark_cumulative_return: number
    excess_return: number
    tracking_error_annual: number | null
    information_ratio: number | null
    beta: number | null
    alpha_annual: number | null
  } | null
  brinson?: {
    portfolio_return: number
    benchmark_return: number
    active_return: number
    allocation_effect: number
    selection_effect: number
    interaction_effect: number
    sectors: BrinsonSector[]
  } | null
  benchmark_sector?: {
    weight_date: string
    closes_synced_through: string | null
    covered_weight_ratio: number
    sector_count: number
    window?: { start: string; end: string }
  } | null
}

type PortfolioRisk = {
  sessions: number
  returns?: number
  as_of?: string
  price_basis?: string
  window_start?: string | null
  window_end?: string | null
  annualization_status?: string
  weight_source: string
  book?: {
    as_of?: string
    equity?: string
    cash?: string
    available_cash?: string
    cash_weight?: number
    holdings?: { instrument: string; quantity?: number; market_value?: string; weight: number }[]
  }
  drift?: { instrument: string; target_weight: number; holding_weight: number; delta: number }[]
  correlation_matrix?: { instrument: string; correlations: Record<string, number | null> }[]
  metrics: {
    annual_return: number | null
    annual_volatility: number | null
    sharpe: number | null
    max_drawdown: number | null
    var_95_1d: number | null
    cvar_95_1d: number | null
    hhi: number | null
    effective_n: number | null
    diversification_ratio: number | null
  }
  industry_exposure?: {
    status: string
    as_of: string | null
    classified_weight: number
    hhi_industry: number | null
    items: { l1_code: string; l1_name: string; weight: number; symbols: string[] }[]
  } | null
  risk_contributions: {
    instrument: string
    weight: number
    annual_volatility: number
    risk_contribution_pct: number
  }[]
}

type OptimizeSide = {
  weights: Record<string, number>
  annual_volatility: number
  risk_contributions: Record<string, number>
  max_weight: number
}

type PortfolioOptimize = {
  method: 'risk_parity' | 'min_variance'
  sessions: number
  symbols: string[]
  max_weight_limit: number | null
  current: OptimizeSide
  proposed: OptimizeSide
}

const BENCHMARK_OPTIONS = [
  { value: '000300', label: '000300 · 沪深300' },
  { value: '000905', label: '000905 · 中证500' },
  { value: '000016', label: '000016 · 上证50' },
  { value: '000852', label: '000852 · 中证1000' },
]

function pct(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  const sign = v > 0 ? '+' : ''
  return `${sign}${(v * 100).toFixed(digits)}%`
}

function pctPlain(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  return `${(v * 100).toFixed(digits)}%`
}

function PortfolioHeader({ portfolioId }: { portfolioId: string }) {
  const { tn, tf, t } = useLabels()
  const { i18n } = useTranslation()
  const { api, onExpired } = useFormal()
  const navigate = useNavigate()
  const zh = i18n.language !== 'en'
  const [benchmark, setBenchmark] = useState('000300')
  const [optMethod, setOptMethod] = useState<'risk_parity' | 'min_variance'>('risk_parity')
  const [optMaxWeight, setOptMaxWeight] = useState<number>(0.5)
  const [applyingOpt, setApplyingOpt] = useState(false)
  const [applyFeedback, setApplyFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null)
  const detail = useLoad<Portfolio>('portfolios/' + portfolioId)
  const targets = useLoad<{ items: PortfolioTarget[] }>('portfolios/' + portfolioId + '/targets')
  const plans = useLoad<{ items: RebalancePlan[] }>('portfolios/' + portfolioId + '/plans')
  const risk = useLoad<PortfolioRisk>('portfolios/' + portfolioId + '/risk')
  const optimize = useLoad<PortfolioOptimize>(
    `portfolios/${portfolioId}/optimize?method=${optMethod}&max_weight=${optMaxWeight}`,
  )
  const attribution = useLoad<PortfolioAttribution>(
    `portfolios/${portfolioId}/attribution?benchmark=${benchmark}&fetch=false`,
  )
  const latest = targets.data?.items.find((t) => t.version?.id === detail.data?.latest_target_id) ?? targets.data?.items[0]

  async function applyOptimizedWeights() {
    if (!optimize.data || applyingOpt) return
    setApplyingOpt(true)
    setApplyFeedback(null)
    try {
      const weights: Record<string, string> = {}
      let sum = 0
      let maxW = 0
      for (const sym of optimize.data.symbols) {
        const raw = optimize.data.proposed.weights[sym] ?? 0
        const floored = Math.floor(raw * 10000) / 10000
        if (floored > 0) {
          weights[sym] = floored.toFixed(4)
          sum += floored
          if (floored > maxW) maxW = floored
        }
      }
      if (Object.keys(weights).length === 0 || sum > 1) {
        throw new Error('INVALID_WEIGHTS')
      }
      const prevMax = Number(latest?.version?.config.max_weight ?? 0.6)
      const cap = Math.min(1, Math.max(prevMax, Math.ceil(maxW * 10000) / 10000, 0.5))
      const body = {
        parent_version_id: latest?.id ?? null,
        weights,
        max_weight: cap.toFixed(4),
        max_turnover: latest?.version?.config.max_turnover ?? '1',
        source_draft_id: null,
        excluded_instruments: [],
        acknowledge_cross_dataset: false,
      }
      const idemKey =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(16).slice(2)}`
      const created = await api<{ ordinal?: number; id?: string }>('portfolios/' + portfolioId + '/targets', body, idemKey)
      detail.reload()
      targets.reload()
      risk.reload()
      optimize.reload()
      attribution.reload()
      setApplyFeedback({
        type: 'success',
        text: zh
          ? `已保存为新目标权重版本${created.ordinal ? ` (v${created.ordinal})` : ''}，可直接前往再平衡生成模拟委托。`
          : `Saved as a new target weight version${created.ordinal ? ` (v${created.ordinal})` : ''}. Ready to rebalance.`,
      })
    } catch (reason) {
      if (reason === 'expired') {
        onExpired()
        return
      }
      const code = typeof reason === 'string' ? reason : 'apply_failed'
      setApplyFeedback({
        type: 'error',
        text: zh ? `应用优化权重失败（${code}），请检查权重约束后重试。` : `Failed to apply weights (${code}).`,
      })
    } finally {
      setApplyingOpt(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.portfolios')} · ${tf('title.portfolioDetail')}`}
      desc={tf('desc.portfolioDetail')}
      status="live"
      actions={<Space><BackLink to="/portfolios" label={tn('nav.portfolios')} /><Link to={'/portfolios/' + portfolioId + '/rebalance'}>{tf('title.portfolioRebalance')}</Link></Space>}
    >
      <Guard perm="portfolios.manage">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <Panel title={tf('ui.overview')} testId="portfolio-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={tf('ui.portfolioName')}>{detail.data.name}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.portfolioAccount')}>{detail.data.account_name}</Descriptions.Item>
                <Descriptions.Item label={t('portfolioAsOf')}>{detail.data.as_of ?? '—'}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.priceBasis')}>{detail.data.price_basis ?? '—'}</Descriptions.Item>
                <Descriptions.Item label={t('portfolioEquity')}>{detail.data.equity ?? '—'}</Descriptions.Item>
                <Descriptions.Item label={t('portfolioAvailable')}>{detail.data.available_cash ?? detail.data.cash ?? '—'}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')} span={2}>
                  <span className="qa-mono">{detail.data.id}</span>
                </Descriptions.Item>
              </Descriptions>
              {(detail.data.holdings?.length ?? 0) > 0 && (
                <Table<{ instrument: string; quantity: number; market_value: string }>
                  className="qa-table"
                  rowKey="instrument"
                  size="small"
                  pagination={false}
                  style={{ marginTop: 12 }}
                  dataSource={detail.data.holdings}
                  columns={[
                    { title: tf('ui.marketSymbol'), dataIndex: 'instrument' },
                    { title: t('portfolioHeld'), dataIndex: 'quantity', align: 'right' },
                    { title: t('portfolioEquity'), dataIndex: 'market_value', align: 'right' },
                  ]}
                />
              )}
            </Panel>
          )}
        </Loadable>
          <Panel title={tf('ui.portfolioTargets')} flush testId="portfolio-targets">
            <Loadable loading={targets.loading} error={targets.error} reload={targets.reload}>
              {!latest ? (
                <Alert type="info" showIcon message={tf('ui.portfolioNoTarget')} className="formal-inner-alert" />
              ) : (
                <Table<{ symbol: string; weight: string }>
                  className="qa-table"
                  rowKey="symbol"
                  size="small"
                  pagination={false}
                  dataSource={Object.entries(latest.version?.config.weights ?? {}).map(([symbol, weight]) => ({ symbol, weight }))}
                  locale={{ emptyText: tf('ui.empty') }}
                  columns={[
                    { title: tf('ui.marketSymbol'), dataIndex: 'symbol' },
                    { title: tf('ui.portfolioWeights'), dataIndex: 'weight', align: 'right' },
                  ]}
                />
              )}
            </Loadable>
          </Panel>
        <Panel title={zh ? '组合风险敞口与行业集中度' : 'Portfolio Risk & Industry Exposure'} testId="portfolio-risk">
          {risk.error === 'PORTFOLIO_HISTORY_TOO_SHORT' || risk.error === 'PORTFOLIO_NO_TARGETS' ? (
            <Alert
              type="info"
              showIcon
              message={zh ? `暂无法计算风险指标（${risk.error}）` : `Risk metrics unavailable (${risk.error})`}
              description={
                zh
                  ? '请确保组合已配置目标权重且关联模拟账户的 PIT 数据集包含足够的历史交易日。'
                  : 'Ensure the portfolio has target weights and sufficient PIT history sessions.'
              }
            />
          ) : (
            <Loadable loading={risk.loading} error={risk.error} reload={risk.reload}>
              {risk.data && (
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <p className="qa-dim formal-note">
                    {tf('ui.portfolioRiskHint')} · {t('portfolioAsOf')} {risk.data.as_of ?? '—'} · {tf('ui.priceBasis')} {risk.data.price_basis ?? '—'} ·{' '}
                    {risk.data.weight_source === 'holdings' ? (zh ? '当前持仓' : 'Holdings') : risk.data.weight_source === 'target' ? (zh ? '目标权重' : 'Target') : zh ? '无权重' : 'No weights'} ·{' '}
                    {risk.data.window_start ?? '—'} → {risk.data.window_end ?? '—'} · {risk.data.sessions}
                    {zh ? ' 交易日' : ' sessions'}
                  </p>
                  {risk.data.annualization_status === 'INSUFFICIENT_SAMPLE' && (
                    <Alert
                      type="warning"
                      showIcon
                      message={zh ? '样本不足 20 个收益日，不展示年化收益与夏普。' : 'Fewer than 20 return days; annualized return and Sharpe are withheld.'}
                    />
                  )}
                  {risk.data.weight_source === 'none' && (
                    <Alert type="info" showIcon message={zh ? '当前没有持仓或目标权重，风险指标为空。' : 'No holdings or target weights; risk metrics are empty.'} />
                  )}
                  {risk.data.book && (
                    <KpiRow>
                      <KpiCard label={t('portfolioEquity')} value={risk.data.book.equity ?? '—'} />
                      <KpiCard label={t('portfolioAvailable')} value={risk.data.book.available_cash ?? risk.data.book.cash ?? '—'} />
                      <KpiCard label={zh ? '现金权重' : 'Cash weight'} value={pctPlain(risk.data.book.cash_weight)} />
                      <KpiCard
                        label={zh ? '年化收益 / 夏普' : 'Ann. return / Sharpe'}
                        value={risk.data.metrics.annual_return == null ? '—' : pct(risk.data.metrics.annual_return)}
                        foot={risk.data.metrics.sharpe == null ? '—' : String(risk.data.metrics.sharpe)}
                      />
                    </KpiRow>
                  )}
                  <KpiRow>
                    <KpiCard
                      label={zh ? '年化波动率' : 'Annual Volatility'}
                      value={pctPlain(risk.data.metrics.annual_volatility)}
                      foot={`${zh ? '最大回撤' : 'Max DD'} ${pct(risk.data.metrics.max_drawdown)}`}
                      testId="risk-annual-vol"
                    />
                    <KpiCard
                      label={zh ? '1日 VaR (95%)' : '1D VaR (95%)'}
                      value={pctPlain(risk.data.metrics.var_95_1d)}
                      foot={`CVaR95 ${pctPlain(risk.data.metrics.cvar_95_1d)}`}
                    />
                    <KpiCard
                      label={zh ? '申万行业 HHI' : 'SW Industry HHI'}
                      value={
                        risk.data.industry_exposure?.hhi_industry != null
                          ? risk.data.industry_exposure.hhi_industry.toFixed(4)
                          : '—'
                      }
                      foot={
                        risk.data.industry_exposure
                          ? `${zh ? '已分类覆盖' : 'Classified'} ${pctPlain(risk.data.industry_exposure.classified_weight, 1)}`
                          : undefined
                      }
                    />
                    <KpiCard
                      label={zh ? '分散化比率' : 'Diversification Ratio'}
                      value={
                        risk.data.metrics.diversification_ratio != null
                          ? risk.data.metrics.diversification_ratio.toFixed(2)
                          : '—'
                      }
                      foot={`${zh ? '有效持股数' : 'Eff N'} ${risk.data.metrics.effective_n?.toFixed(2) ?? '—'} · ${risk.data.sessions}${zh ? ' 交易日' : ' sessions'}`}
                    />
                  </KpiRow>
                  {risk.data.industry_exposure && risk.data.industry_exposure.items.length > 0 && (
                    <Table<{ l1_code: string; l1_name: string; weight: number; symbols: string[] }>
                      className="qa-table"
                      rowKey="l1_code"
                      size="small"
                      pagination={false}
                      dataSource={risk.data.industry_exposure.items}
                      columns={[
                        { title: zh ? '申万一级行业' : 'SW L1 Industry', dataIndex: 'l1_name' },
                        { title: zh ? '行业权重' : 'Weight', dataIndex: 'weight', align: 'right', render: (v: number) => pctPlain(v) },
                        { title: zh ? '成分股' : 'Symbols', dataIndex: 'symbols', render: (s: string[]) => s.join(', ') },
                      ]}
                    />
                  )}
                  <Table<{ instrument: string; weight: number; annual_volatility: number; risk_contribution_pct: number }>
                    className="qa-table"
                    rowKey="instrument"
                    size="small"
                    pagination={false}
                    dataSource={risk.data.risk_contributions}
                    columns={[
                      { title: zh ? '证券代码' : 'Instrument', dataIndex: 'instrument' },
                      { title: zh ? '当前权重' : 'Weight', dataIndex: 'weight', align: 'right', render: (v: number) => pctPlain(v) },
                      { title: zh ? '个股年化波动率' : 'Asset Vol', dataIndex: 'annual_volatility', align: 'right', render: (v: number) => pctPlain(v) },
                      { title: zh ? '风险贡献占比' : 'Risk Contrib', dataIndex: 'risk_contribution_pct', align: 'right', render: (v: number) => pctPlain(v) },
                    ]}
                  />
                  {risk.data.drift && risk.data.drift.length > 0 && (
                    <Table<{ instrument: string; target_weight: number; holding_weight: number; delta: number }>
                      className="qa-table"
                      rowKey="instrument"
                      size="small"
                      pagination={false}
                      dataSource={risk.data.drift}
                      columns={[
                        { title: zh ? '持仓对照' : 'Drift', dataIndex: 'instrument' },
                        { title: zh ? '目标权重' : 'Target', dataIndex: 'target_weight', align: 'right', render: (v: number) => pctPlain(v) },
                        { title: zh ? '持仓权重' : 'Holding', dataIndex: 'holding_weight', align: 'right', render: (v: number) => pctPlain(v) },
                        { title: zh ? '偏离' : 'Delta', dataIndex: 'delta', align: 'right', render: (v: number) => pct(v) },
                      ]}
                    />
                  )}
                  {risk.data.correlation_matrix && risk.data.correlation_matrix.length > 0 && (
                    <Table<Record<string, string | number | null>>
                      className="qa-table"
                      rowKey="instrument"
                      size="small"
                      pagination={false}
                      dataSource={risk.data.correlation_matrix.map((row) => ({ instrument: row.instrument, ...row.correlations }))}
                      columns={[
                        { title: zh ? '相关系数' : 'Correlation', dataIndex: 'instrument' },
                        ...risk.data.correlation_matrix.map((row) => ({
                          title: row.instrument,
                          dataIndex: row.instrument,
                          align: 'right' as const,
                          render: (v: number | null) => (v == null ? '—' : v.toFixed(2)),
                        })),
                      ]}
                    />
                  )}
                </Space>
              )}
            </Loadable>
          )}
        </Panel>
        <Panel
          title={zh ? '组合权重优化测算' : 'Portfolio Weight Optimization'}
          extra={
            <Space size="small">
              <Select<'risk_parity' | 'min_variance'>
                size="small"
                value={optMethod}
                onChange={setOptMethod}
                style={{ width: 150 }}
                aria-label={zh ? '优化方法' : 'Optimization method'}
                options={[
                  { value: 'risk_parity', label: zh ? '风险平价 (RP)' : 'Risk Parity' },
                  { value: 'min_variance', label: zh ? '最小方差 (MinVar)' : 'Min Variance' },
                ]}
              />
              {optMethod === 'min_variance' && (
                <InputNumber
                  size="small"
                  min={0.25}
                  max={1}
                  step={0.05}
                  value={optMaxWeight}
                  onChange={(v) => {
                    if (typeof v === 'number' && v >= 0.25 && v <= 1) setOptMaxWeight(v)
                  }}
                  style={{ width: 92 }}
                  addonBefore={zh ? '上限' : 'Cap'}
                  aria-label={zh ? '单股权重上限' : 'Max weight cap'}
                />
              )}
              <Button
                type="primary"
                size="small"
                loading={applyingOpt}
                disabled={!optimize.data || optimize.loading}
                onClick={() => void applyOptimizedWeights()}
                data-testid="apply-optimized-weights"
              >
                {zh ? '应用为新目标权重' : 'Apply as New Target'}
              </Button>
            </Space>
          }
          testId="portfolio-optimize"
        >
          {applyFeedback && (
            <Alert
              type={applyFeedback.type}
              showIcon
              message={applyFeedback.text}
              style={{ marginBottom: 12 }}
              action={
                applyFeedback.type === 'success' ? (
                  <Button
                    size="small"
                    type="link"
                    onClick={() => navigate('/portfolios/' + portfolioId + '/rebalance')}
                  >
                    {zh ? '去再平衡 →' : 'Rebalance →'}
                  </Button>
                ) : undefined
              }
            />
          )}
          {optimize.error === 'PORTFOLIO_HISTORY_TOO_SHORT' || optimize.error === 'PORTFOLIO_NO_TARGETS' ? (
            <Alert
              type="info"
              showIcon
              message={zh ? '历史交易日不足，暂无法进行协方差权重优化（PORTFOLIO_HISTORY_TOO_SHORT）' : 'Insufficient history for covariance optimization (PORTFOLIO_HISTORY_TOO_SHORT)'}
              description={
                zh
                  ? '协方差矩阵估计需要较长的历史交易日窗口（如 20+ 交易日）；较短窗口的组合可先参考上方风险敞口与下方 Brinson 归因。'
                  : 'Covariance optimization requires a longer historical trading window (20+ sessions).'
              }
            />
          ) : (
            <Loadable loading={optimize.loading} error={optimize.error} reload={optimize.reload}>
              {optimize.data && (
                <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                  <KpiRow>
                    <KpiCard
                      label={zh ? '当前年化波动率' : 'Current Volatility'}
                      value={pctPlain(optimize.data.current.annual_volatility)}
                    />
                    <KpiCard
                      label={zh ? '优化后年化波动率' : 'Optimized Volatility'}
                      value={pctPlain(optimize.data.proposed.annual_volatility)}
                      testId="optimize-proposed-vol"
                    />
                    <KpiCard
                      label={zh ? '波动率变化' : 'Volatility Delta'}
                      value={pct(optimize.data.proposed.annual_volatility - optimize.data.current.annual_volatility)}
                    />
                    <KpiCard
                      label={zh ? '样本窗口' : 'Sample Window'}
                      value={`${optimize.data.sessions}${zh ? ' 交易日' : ' sessions'}`}
                      foot={optMethod === 'risk_parity' ? (zh ? '目标：等风险贡献' : 'Target: Equal Risk') : `${zh ? '单股上限' : 'Cap'} ${pctPlain(optMaxWeight, 0)}`}
                    />
                  </KpiRow>
                  <Table<{
                    symbol: string
                    curW: number
                    propW: number
                    deltaW: number
                    curRC: number
                    propRC: number
                  }>
                    className="qa-table"
                    rowKey="symbol"
                    size="small"
                    pagination={false}
                    dataSource={optimize.data.symbols.map((symbol) => {
                      const curW = optimize.data!.current.weights[symbol] ?? 0
                      const propW = optimize.data!.proposed.weights[symbol] ?? 0
                      return {
                        symbol,
                        curW,
                        propW,
                        deltaW: propW - curW,
                        curRC: optimize.data!.current.risk_contributions[symbol] ?? 0,
                        propRC: optimize.data!.proposed.risk_contributions[symbol] ?? 0,
                      }
                    })}
                    columns={[
                      { title: zh ? '证券代码' : 'Symbol', dataIndex: 'symbol' },
                      { title: zh ? '当前权重' : 'Current Wt', dataIndex: 'curW', align: 'right', render: (v: number) => pctPlain(v) },
                      { title: zh ? '建议权重' : 'Proposed Wt', dataIndex: 'propW', align: 'right', render: (v: number) => pctPlain(v) },
                      { title: zh ? '权重调整' : 'Delta', dataIndex: 'deltaW', align: 'right', render: (v: number) => pct(v) },
                      { title: zh ? '当前风险贡献' : 'Current RC', dataIndex: 'curRC', align: 'right', render: (v: number) => pctPlain(v) },
                      { title: zh ? '优化后风险贡献' : 'Proposed RC', dataIndex: 'propRC', align: 'right', render: (v: number) => pctPlain(v) },
                    ]}
                  />
                </Space>
              )}
            </Loadable>
          )}
        </Panel>
        <Panel
          title={zh ? '基准对比与 Brinson 行业归因' : 'Benchmark & Brinson Sector Attribution'}
          extra={
            <Select
              size="small"
              value={benchmark}
              onChange={setBenchmark}
              options={BENCHMARK_OPTIONS}
              style={{ width: 170 }}
              aria-label={zh ? '基准指数' : 'Benchmark'}
            />
          }
          testId="portfolio-attribution"
        >
          <Loadable loading={attribution.loading} error={attribution.error} reload={attribution.reload}>
            {attribution.data && (
              <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                {attribution.data.brinson ? (
                  <>
                    <KpiRow>
                      <KpiCard
                        label={zh ? 'Brinson 主动收益' : 'Brinson Active Return'}
                        value={pct(attribution.data.brinson.active_return)}
                        foot={`${zh ? '组合' : 'Port'} ${pct(attribution.data.brinson.portfolio_return)} · ${attribution.data.benchmark_name} ${pct(attribution.data.brinson.benchmark_return)}`}
                        testId="brinson-active-return"
                      />
                      <KpiCard
                        label={zh ? '行业配置效应 (Allocation)' : 'Allocation Effect'}
                        value={pct(attribution.data.brinson.allocation_effect)}
                      />
                      <KpiCard
                        label={zh ? '个股选择效应 (Selection)' : 'Selection Effect'}
                        value={pct(attribution.data.brinson.selection_effect)}
                      />
                      <KpiCard
                        label={zh ? '交互效应 (Interaction)' : 'Interaction Effect'}
                        value={pct(attribution.data.brinson.interaction_effect)}
                        foot={
                          attribution.data.benchmark_sector
                            ? `${zh ? '权重快照' : 'Weights'} ${attribution.data.benchmark_sector.weight_date} · ${zh ? '覆盖' : 'Cov'} ${(attribution.data.benchmark_sector.covered_weight_ratio * 100).toFixed(1)}% · ${attribution.data.benchmark_sector.sector_count}${zh ? ' 行业' : ' sectors'}`
                            : undefined
                        }
                      />
                    </KpiRow>
                    <Table<BrinsonSector>
                      className="qa-table"
                      rowKey="sector_code"
                      size="small"
                      pagination={{ pageSize: 10, hideOnSinglePage: true }}
                      dataSource={attribution.data.brinson.sectors}
                      columns={[
                        { title: zh ? '申万一级行业' : 'SW L1 Sector', dataIndex: 'sector_name' },
                        { title: zh ? '组合权重' : 'Port Wt', dataIndex: 'portfolio_weight', align: 'right', render: (v: number) => `${(v * 100).toFixed(2)}%` },
                        { title: zh ? '基准权重' : 'Bench Wt', dataIndex: 'benchmark_weight', align: 'right', render: (v: number) => `${(v * 100).toFixed(2)}%` },
                        { title: zh ? '超配权重' : 'Active Wt', dataIndex: 'active_weight', align: 'right', render: (v: number) => pct(v) },
                        { title: zh ? '行业配置' : 'Allocation', dataIndex: 'allocation_effect', align: 'right', render: (v: number) => pct(v, 3) },
                        { title: zh ? '个股选择' : 'Selection', dataIndex: 'selection_effect', align: 'right', render: (v: number) => pct(v, 3) },
                        { title: zh ? '交互效应' : 'Interaction', dataIndex: 'interaction_effect', align: 'right', render: (v: number) => pct(v, 3) },
                        { title: zh ? '总主动贡献' : 'Total Effect', dataIndex: 'total_effect', align: 'right', render: (v: number) => pct(v, 3) },
                      ]}
                    />
                  </>
                ) : (
                  <Alert
                    type="info"
                    showIcon
                    message={
                      zh
                        ? `Brinson 行业归因暂不可用（${attribution.data.brinson_status}）`
                        : `Brinson attribution unavailable (${attribution.data.brinson_status})`
                    }
                    description={
                      attribution.data.brinson_status === 'BENCHMARK_WEIGHTS_NOT_EFFECTIVE'
                        ? (zh
                            ? '严格 PIT 约束：组合窗口早于当前已同步的基准成分权重快照生效日，拒绝使用未来成分权重做历史归因。'
                            : 'Strict PIT guard: portfolio window predates the earliest synced benchmark constituent weight snapshot.')
                        : (zh
                            ? '请先在任务调度或基准同步中完成对应指数成分权重与申万行业收盘同步。'
                            : 'Sync the benchmark constituent weights and SW sector closes first.')
                    }
                  />
                )}
              </Space>
            )}
          </Loadable>
        </Panel>
        <Panel title={tf('ui.portfolioPlans')} flush testId="portfolio-plans">
          <Loadable loading={plans.loading} error={plans.error} reload={plans.reload}>
            <Table<RebalancePlan>
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={plans.data?.items ?? []}
              locale={{ emptyText: tf('ui.portfolioNoPlan') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v, 8)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.portfolioPlanStatus'),
                  dataIndex: 'status',
                  render: (v: string) => <Tag color={v === 'ready' ? 'success' : v === 'confirmed' ? 'blue' : undefined}>{term(t, 'portfolio_' + v)}</Tag>,
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

export function PortfolioDetailPage() {
  const { portfolioId = '' } = useParams()
  return <PortfolioHeader key={portfolioId} portfolioId={portfolioId} />
}

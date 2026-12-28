import { Alert } from 'antd'
import { KpiCard, KpiRow, useLoad } from '../../kit'

type MarketTiming = {
  model: string
  rebalance_freq: string
  anchor_date: string
  target_position_pct: number
  cash_buffer_ratio: number
  raw_anchored_position_pct: number
  spot_position_pct: number
  min_floor_pct: number
  max_cap_pct: number
  floor_triggered: boolean
  cap_triggered: boolean
  slow_trend_pct: number
  pe_5y_pct: number
  valuation_zone: string
  valuation_label: string
  rationale: string
}

type MarketRegime = {
  as_of: string
  regime: string
  label: string
  score: number
  breadth: {
    active_count: number
    advancers: number
    decliners: number
    adv_ratio_pct: number
    turnover_yi: number
    avg_return_20_pct: number
  }
  top_sectors: { industry: string; avg_return_1_pct: number }[]
  bottom_sectors: { industry: string; avg_return_1_pct: number }[]
  summary: string
  timing?: MarketTiming | null
}

export function MarketRegimeStrip() {
  const regime = useLoad<MarketRegime>('market/regime', 'market.read')
  if (regime.error || (!regime.loading && !regime.data)) return null
  if (regime.loading && !regime.data) {
    return (
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message="正在计算最新全市场大盘景气度与慢变量择时仓位…"
      />
    )
  }

  const data = regime.data!
  return (
    <>
      <KpiRow>
        <KpiCard label="大盘景气度" value={`${data.label} (${data.score.toFixed(0)}/100)`} testId="market-regime-kpi" />
        {data.timing && (
          <KpiCard label="慢变量择时仓位 (周频)" value={`${data.timing.target_position_pct.toFixed(0)}%`} />
        )}
        <KpiCard
          label="涨跌家数 / 成交额"
          value={`${data.breadth.advancers}↑ ${data.breadth.decliners}↓ · ¥${data.breadth.turnover_yi.toFixed(0)}亿`}
        />
      </KpiRow>
      <Alert
        type={data.regime === 'bull' ? 'success' : data.regime === 'neutral' ? 'info' : 'warning'}
        showIcon
        style={{ marginBottom: 12 }}
        message={`大盘风向标（${data.as_of}）：${data.summary}`}
        description={
          data.timing
            ? `慢变量择时（${data.timing.model}，周频锚定）：${data.timing.rationale}`
            : undefined
        }
      />
    </>
  )
}

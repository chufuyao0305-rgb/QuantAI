import { Alert } from 'antd'
import { useTranslation } from 'react-i18next'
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
  bound_note?: string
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

function timingBoundNote(
  timing: MarketTiming,
  t: (key: string, opts?: Record<string, string | number>) => string,
) {
  if (timing.floor_triggered) return t('regime.boundFloor', { pct: timing.min_floor_pct.toFixed(0) })
  if (timing.cap_triggered) return t('regime.boundCap', { pct: ((1 - timing.max_cap_pct / 100) * 100).toFixed(0) })
  if (timing.target_position_pct <= 0) return t('regime.boundCash')
  return t('regime.boundRange')
}

function timingZoneLabel(
  timing: MarketTiming,
  t: (key: string, opts?: Record<string, string | number>) => string,
) {
  if (timing.valuation_zone === 'cheap') return t('regime.zoneCheap')
  if (timing.valuation_zone === 'expensive') return t('regime.zoneExpensive')
  if (timing.valuation_zone === 'neutral') return t('regime.zoneNeutral')
  return timing.valuation_label
}

export function MarketRegimeStrip() {
  const { t } = useTranslation('formal')
  const regime = useLoad<MarketRegime>('market/regime', 'market.read')
  if (regime.error || (!regime.loading && !regime.data)) return null
  if (regime.loading && !regime.data) {
    return (
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        message={t('regime.loading')}
      />
    )
  }

  const data = regime.data!
  const timing = data.timing
  return (
    <>
      <KpiRow>
        <KpiCard
          label={t('regime.scoreLabel')}
          value={t('regime.scoreValue', { label: data.label, score: data.score.toFixed(0) })}
          testId="market-regime-kpi"
        />
        {timing && (
          <KpiCard
            label={t('regime.timingLabel')}
            value={`${timing.target_position_pct.toFixed(0)}%`}
            foot={t('regime.timingFoot', {
              note: timingBoundNote(timing, t),
              date: timing.anchor_date,
              trend: timing.slow_trend_pct.toFixed(0),
              pe: timing.pe_5y_pct.toFixed(1),
              zone: timingZoneLabel(timing, t),
            })}
            testId="market-timing-kpi"
          />
        )}
        <KpiCard
          label={t('regime.breadthLabel')}
          value={t('regime.breadthValue', {
            up: data.breadth.advancers,
            down: data.breadth.decliners,
            yi: data.breadth.turnover_yi.toFixed(0),
          })}
        />
      </KpiRow>
      <Alert
        type={data.regime === 'bull' ? 'success' : data.regime === 'neutral' ? 'info' : 'warning'}
        showIcon
        style={{ marginBottom: 12 }}
        message={t('regime.alertTitle', { asOf: data.as_of, summary: data.summary })}
        description={
          timing
            ? t('regime.timingDesc', { model: timing.model, rationale: timing.rationale })
            : undefined
        }
      />
    </>
  )
}

import { useEffect, useRef } from 'react'
import { Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import * as echarts from 'echarts'
import type { NewsArticle } from './alerts-types'

export type NewsReview = {
  summary: string
  sentiment: string
  impact: string
  affected: string[]
  rationale: string
  uncertainty: string
  rule_label: string
  agrees_with_rule: boolean | null
  cost_cny: string | null
  disclaimer: string
  created_at: string
}

export type NewsList = {
  items: NewsArticle[]
  next_cursor: string | null
  as_of: string
  names: Record<string, string>
  reviews: Record<string, NewsReview>
}

export type SeriesPoint = {
  date: string
  total: number
  positive: number
  negative: number
  mixed: number
  high_impact: number
  sentiment_index: number | null
  avg_score: number | null
}

export type NewsInsights = {
  as_of: string
  days: number
  total: number
  multi_source_items: number
  series: SeriesPoint[]
  by_source: { source_id: string; count: number }[]
  by_event: { event_type: string; count: number; positive: number; negative: number }[]
}

export type StreamSchedule = {
  enabled: boolean
  params: { sources?: string[]; interval_minutes?: number; limit?: number; only_a_share?: boolean }
  last_run_at: string | null
  next_run_at: string | null
  last_outcome: string | null
}

export type CollectionStatus = {
  sources: { source_id: string; total: number; last_24h: number; latest_at: string | null; retrieved_at: string | null }[]
  imports: {
    source: string
    task_id: string
    status: string
    error_code: string | null
    created_at: string | null
    result: { fetched?: number; added_items?: number; merged_sources?: number } | null
  }[]
  schedule: StreamSchedule | null
  multi_source_items: number
}

export const NEWS_EVENT_TYPES = [
  'risk_regulatory',
  'earnings',
  'ma_restructure',
  'buyback',
  'dividend',
  'stake_change',
  'contract_order',
  'macro_policy',
  'governance',
  'general',
]
export const NEWS_IMPACTS = ['high', 'medium', 'low']
export const SENTIMENT_LABELS = ['positive', 'negative', 'mixed', 'neutral', 'unassessed']
export const LIVE_SOURCES = ['cls', 'wallstreetcn', 'cninfo', 'eastmoney']
export const STREAM_DEFAULTS = { sources: ['cls', 'wallstreetcn'], interval_minutes: 10, limit: 50, only_a_share: false }

export const CN_INSTRUMENT = /^CN:(SH|SZ|BJ):\d{6}$/

export function labelColor(label: string | undefined): string | undefined {
  if (label === 'positive') return 'red'
  if (label === 'negative') return 'green'
  if (label === 'mixed') return 'orange'
  return undefined
}

export function impactColor(impact: string | undefined): string | undefined {
  if (impact === 'high') return 'volcano'
  if (impact === 'medium') return 'gold'
  return undefined
}

/** Name for a source id; unknown ids (synthetic publishers) are shown as-is. */
export function useSourceName() {
  const { t, i18n } = useTranslation('formal')
  return (id: string) => (i18n.exists('news.source.' + id, { ns: 'formal' }) ? t('news.source.' + id) : id)
}

export function SentimentTag({ label, score }: { label?: string; score?: number }) {
  const { t } = useTranslation('formal')
  if (!label) return null
  const text = t('news.label.' + label)
  return (
    <Tag color={labelColor(label)} title={score !== undefined ? t('news.score', { score }) : undefined}>
      {score !== undefined && score !== 0 ? `${text} ${score > 0 ? '+' : ''}${score}` : text}
    </Tag>
  )
}

export function NewsTrendChart({ series, height = 240 }: { series: SeriesPoint[]; height?: number }) {
  const container = useRef<HTMLDivElement>(null)
  const { t, i18n } = useTranslation('formal')
  const label = t('news.trend')
  useEffect(() => {
    if (!container.current) return
    const chart = echarts.init(container.current, undefined, { locale: i18n.language === 'en' ? 'EN' : 'ZH' })
    chart.setOption({
      animation: false,
      aria: { enabled: true, description: label },
      tooltip: { trigger: 'axis' },
      legend: { top: 0 },
      grid: { left: 45, right: 45, bottom: 28, top: 32 },
      xAxis: { type: 'category', data: series.map((p) => p.date.slice(5)) },
      yAxis: [
        { type: 'value', minInterval: 1, name: t('news.trendVolume') },
        { type: 'value', min: -100, max: 100, name: t('news.trendSentiment'), splitLine: { show: false } },
      ],
      series: [
        { name: t('news.trendVolume'), type: 'bar', stack: 'n', data: series.map((p) => p.total - p.high_impact), color: '#8fb3d9' },
        { name: t('news.trendHigh'), type: 'bar', stack: 'n', data: series.map((p) => p.high_impact), color: '#e8684a' },
        {
          name: t('news.trendSentiment'),
          type: 'line',
          yAxisIndex: 1,
          connectNulls: false,
          smooth: true,
          data: series.map((p) => p.sentiment_index),
          color: '#d4380d',
        },
      ],
    })
    const resize = () => chart.resize()
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('resize', resize)
      chart.dispose()
    }
  }, [series, label, t, i18n.language])
  return <div role="img" aria-label={label} ref={container} style={{ height, width: '100%' }} />
}

/** Translated message for a NEWS_* error code returned by the API. */
export function newsError(t: (key: string, options?: Record<string, unknown>) => string, code: unknown): string {
  const value = typeof code === 'string' ? code : 'unavailable'
  const key = 'news.err' + value
  const text = t(key)
  return text === key ? t('news.errGeneric', { code: value }) : text
}

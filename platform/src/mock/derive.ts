import type { Bar, Db, FundamentalRow, Instrument, PredictionSignal, Quote } from '@/mock/types'
import { generateBars, hashString, mulberry32, round } from '@/mock/series'

export function barsFor(db: Db, instrumentId: string, count = 240): Bar[] {
  const quote = db.quotes.find((q) => q.instrumentId === instrumentId)
  const base = quote?.prevClose ?? 20
  return generateBars(instrumentId, base, count)
}

export function fundamentalsFor(db: Db, instrumentId: string): FundamentalRow[] {
  const ins = db.instruments.find((i) => i.id === instrumentId)
  const quote = db.quotes.find((q) => q.instrumentId === instrumentId)
  const rand = mulberry32(hashString(`fund:${instrumentId}`))
  const baseRevenue = (quote?.marketCap ?? 5e10) / 6
  const periods = ['2024Q4', '2025Q1', '2025Q2', '2025Q3', '2025Q4', '2026Q1', '2026Q2', '2026Q3']
  const missingFrom = ins?.status === 'st' ? 5 : 99
  return periods.map((period, i) => {
    const missing = i >= missingFrom
    const growth = 1 + (i - 4) * 0.045 + (rand() - 0.5) * 0.06
    const revenue = missing ? 0 : round((baseRevenue / 4) * growth, 0)
    const netProfit = missing ? 0 : round(revenue * (0.12 + rand() * 0.12), 0)
    return {
      period,
      disclosedAt: `${period.slice(0, 4)}-${String(Number(period.slice(5)) * 3).padStart(2, '0')}-28`,
      availableAt: `${period.slice(0, 4)}-${String(Number(period.slice(5)) * 3 + 1).padStart(2, '0')}-02`,
      revenue,
      netProfit,
      grossMargin: missing ? 0 : round(28 + rand() * 24, 2),
      roe: missing ? 0 : round(8 + rand() * 12, 2),
      eps: missing ? 0 : round(0.3 + rand() * 2.6, 2),
      debtRatio: missing ? 0 : round(30 + rand() * 32, 2),
      revision: i % 3 === 0 ? 'rev-1' : 'orig',
      unit: 'CNY',
    }
  })
}

export interface SignalPoint {
  date: string
  score: number
  factor: number
}

export function signalsFor(db: Db, instrumentId: string): SignalPoint[] {
  const rand = mulberry32(hashString(`sig:${instrumentId}`))
  const bars = barsFor(db, instrumentId, 120)
  return bars.map((b, i) => ({
    date: b.date,
    score: round(50 + Math.sin(i / 9) * 18 + (rand() - 0.5) * 12, 2),
    factor: round(50 + Math.cos(i / 13) * 14 + (rand() - 0.5) * 10, 2),
  }))
}

export function predictionFor(db: Db, instrumentId: string): PredictionSignal | undefined {
  return db.predictions.flatMap((p) => p.signals).find((s) => s.instrumentId === instrumentId)
}

export interface SearchHit {
  instrument: Instrument
  quote?: Quote
}

export function searchInstruments(db: Db, keyword: string, limit = 8): SearchHit[] {
  const kw = keyword.trim().toLowerCase()
  if (!kw) return []
  return db.instruments
    .filter((i) => i.symbol.toLowerCase().includes(kw) || i.nameZh.includes(keyword.trim()) || i.nameEn.toLowerCase().includes(kw))
    .slice(0, limit)
    .map((instrument) => ({ instrument, quote: db.quotes.find((q) => q.instrumentId === instrument.id) }))
}

export interface DashboardSnapshot {
  totalMarketValue: number
  todayPnl: number
  todayPnlPct: number
  watchlistCount: number
  activeTasks: number
  failedTasks: number
  runningAnalyses: number
  latestReports: number
  monthlyCostUsd: number
  monthlyBudgetUsd: number
  reservedUsd: number
  dataQualityIssues: number
  staleSources: number
  alertUnread: number
  portfolioNav: number
  portfolioDrawdown: number
}

export function dashboardSnapshot(db: Db): DashboardSnapshot {
  const watch = db.watchlistGroups.flatMap((g) => g.instrumentIds)
  const quotes = watch.map((id) => db.quotes.find((q) => q.instrumentId === id)).filter(Boolean) as Quote[]
  const totalMarketValue = quotes.reduce((sum, q) => sum + q.price * 100, 0)
  const todayPnl = quotes.reduce((sum, q) => sum + q.change * 100, 0)
  const budget = db.budgets.find((b) => b.scope === 'global')
  return {
    totalMarketValue,
    todayPnl,
    todayPnlPct: totalMarketValue ? round((todayPnl / (totalMarketValue - todayPnl)) * 100, 2) : 0,
    watchlistCount: new Set(watch).size,
    activeTasks: db.tasks.filter((t) => t.status === 'running' || t.status === 'queued').length,
    failedTasks: db.tasks.filter((t) => t.status === 'failed').length,
    runningAnalyses: db.analyses.filter((a) => a.status === 'running' || a.status === 'queued').length,
    latestReports: db.reports.filter((r) => r.status === 'published').length,
    monthlyCostUsd: budget?.usedUsd ?? 0,
    monthlyBudgetUsd: budget?.monthlyLimitUsd ?? 0,
    reservedUsd: budget?.reservedUsd ?? 0,
    dataQualityIssues: db.dataQuality.filter((q) => q.status !== 'pass').length,
    staleSources: db.dataSources.filter((s) => s.status !== 'connected').length,
    alertUnread: db.alerts.filter((a) => !a.ack).length,
    portfolioNav: db.portfolios.reduce((sum, p) => sum + p.nav, 0),
    portfolioDrawdown: -3.4,
  }
}

export interface ResearchLink {
  kind: 'report' | 'backtest' | 'portfolio' | 'analysis' | 'screen'
  id: string
  labelZh: string
  labelEn: string
  to: string
}

export function researchLinksFor(db: Db, instrumentId: string): ResearchLink[] {
  const links: ResearchLink[] = []
  db.reports
    .filter((r) => r.instrumentIds.includes(instrumentId))
    .forEach((r) => links.push({ kind: 'report', id: r.id, labelZh: r.titleZh, labelEn: r.titleEn, to: `/reports/${r.id}` }))
  db.analyses
    .filter((a) => a.instrumentIds.includes(instrumentId))
    .forEach((a) => links.push({ kind: 'analysis', id: a.id, labelZh: `AI 运行 ${a.id}`, labelEn: `AI run ${a.id}`, to: `/ai-research/runs/${a.id}` }))
  db.portfolios
    .filter((p) => p.positions.some((pos) => pos.instrumentId === instrumentId))
    .forEach((p) => links.push({ kind: 'portfolio', id: p.id, labelZh: `组合：${p.name}`, labelEn: `Portfolio: ${p.name}`, to: `/portfolios/${p.id}` }))
  db.backtests
    .filter((b) => b.orders.some((o) => o.instrumentId === instrumentId))
    .forEach((b) => links.push({ kind: 'backtest', id: b.id, labelZh: `回测：${b.name}`, labelEn: `Backtest: ${b.name}`, to: `/backtests/${b.id}` }))
  return links
}

export function newsFor(db: Db, instrumentId: string) {
  return db.news.filter((n) => n.instrumentIds.includes(instrumentId))
}

export function alertsFor(db: Db, instrumentId: string) {
  return db.alerts.filter((a) => a.instrumentId === instrumentId)
}

export function positionsOf(db: Db, instrumentId: string) {
  return db.paperAccounts.flatMap((a) =>
    a.positions.filter((p) => p.instrumentId === instrumentId).map((p) => ({ account: a, position: p })),
  )
}

import type { Bar, BacktestMetrics, BacktestOrder } from '@/mock/types'

/** 稳定字符串哈希，用于从标识派生确定性随机种子 */
export function hashString(input: string): number {
  let h = 2166136261
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return h >>> 0
}

export function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

export function randn(rand: () => number): number {
  const u = Math.max(rand(), 1e-9)
  const v = Math.max(rand(), 1e-9)
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v)
}

/** 生成交易日序列（周末跳过；原型不处理法定节假日，见 D-007 限制） */
export function tradingDays(count: number, endDate = '2026-12-11'): string[] {
  const out: string[] = []
  const d = new Date(`${endDate}T00:00:00`)
  while (out.length < count) {
    const day = d.getDay()
    if (day !== 0 && day !== 6) out.push(d.toISOString().slice(0, 10))
    d.setDate(d.getDate() - 1)
  }
  return out.reverse()
}

const daysCache = new Map<number, string[]>()
function getDays(count: number): string[] {
  if (!daysCache.has(count)) daysCache.set(count, tradingDays(count))
  return daysCache.get(count) as string[]
}

/** 确定性日线：同一 instrumentId 永远得到同一序列，供所有页面复用 */
export function generateBars(instrumentId: string, basePrice: number, count = 240): Bar[] {
  const rand = mulberry32(hashString(`bars:${instrumentId}`))
  const dates = getDays(count)
  const vol = 0.012 + (hashString(instrumentId) % 90) / 10000
  let close = basePrice * (0.82 + rand() * 0.2)
  const bars: Bar[] = []
  dates.forEach((date, i) => {
    const drift = 0.0006 * Math.sin(i / 21) + 0.0002
    const shock = randn(rand) * vol
    const open = close * (1 + randn(rand) * vol * 0.35)
    close = Math.max(0.8, close * (1 + drift + shock))
    const high = Math.max(open, close) * (1 + Math.abs(randn(rand)) * vol * 0.45)
    const low = Math.min(open, close) * (1 - Math.abs(randn(rand)) * vol * 0.45)
    const volume = Math.round((3e5 + rand() * 9e6) * (1 + Math.abs(shock) * 6))
    bars.push({
      date,
      open: round(open, 2),
      high: round(high, 2),
      low: round(low, 2),
      close: round(close, 2),
      volume,
      amount: round(volume * close, 0),
    })
  })
  return bars
}

export function round(v: number, digits = 2): number {
  const f = 10 ** digits
  return Math.round(v * f) / f
}

export interface CurvePoint {
  date: string
  nav: number
  benchmark: number
  drawdown: number
}

/** 净值曲线由 metrics 与 seed 派生，保证回测报告、对比、复现口径一致 */
export function generateEquityCurve(
  seedKey: string,
  metrics: BacktestMetrics,
  count = 240,
): CurvePoint[] {
  const rand = mulberry32(hashString(seedKey))
  const dates = getDays(count)
  const dailyDrift = metrics.annualReturn / 100 / 252
  const dailyVol = metrics.volatility / 100 / Math.sqrt(252)
  const benchDrift = metrics.benchmarkReturn / 100 / 252
  let nav = 1
  let bench = 1
  let peak = 1
  return dates.map((date) => {
    nav *= 1 + dailyDrift + randn(rand) * dailyVol
    bench *= 1 + benchDrift + randn(rand) * dailyVol * 0.82
    peak = Math.max(peak, nav)
    return {
      date,
      nav: round(nav, 4),
      benchmark: round(bench, 4),
      drawdown: round((nav / peak - 1) * 100, 2),
    }
  })
}

/** 因子分层收益：确定性，用于因子评价页图表 */
export function quantileReturns(seedKey: string): number[] {
  const rand = mulberry32(hashString(seedKey))
  return Array.from({ length: 10 }, (_, i) => round(-0.4 + i * 0.42 + (rand() - 0.5) * 0.35, 2))
}

/** 回测订单流：确定性生成，含少量拒单以覆盖异常展示 */
export function generateBacktestOrders(
  seedKey: string,
  instrumentIds: string[],
  _metrics: BacktestMetrics,
): BacktestOrder[] {
  const rand = mulberry32(hashString(seedKey))
  const dates = getDays(240)
  const orders: BacktestOrder[] = []
  const n = 18
  for (let i = 0; i < n; i += 1) {
    const date = dates[Math.min(dates.length - 1, 8 + i * 12)]
    const instrumentId = instrumentIds[Math.floor(rand() * instrumentIds.length)]
    const side = i % 3 === 2 ? 'sell' : 'buy'
    const qty = Math.max(100, Math.round((rand() * 9000) / 100) * 100)
    const price = round(8 + rand() * 90, 2)
    const rejected = i === 11
    orders.push({
      id: `ord-${i + 1}`,
      date,
      instrumentId,
      side,
      qty,
      price,
      amount: round(qty * price, 2),
      fee: round(qty * price * 0.00025, 2),
      slippage: round(qty * price * 0.0005, 2),
      status: rejected ? 'rejected' : i === 7 ? 'partial' : 'filled',
      rejectReason: rejected ? 'limit_up_no_liquidity' : undefined,
    })
  }
  return orders
}

/** 统一构造回测指标，避免各页面各写一套数字 */
export function buildMetrics(seedKey: string): BacktestMetrics {
  const rand = mulberry32(hashString(`metrics:${seedKey}`))
  const annual = round(6 + rand() * 16, 2)
  const bench = round(2 + rand() * 8, 2)
  return {
    annualReturn: annual,
    benchmarkReturn: bench,
    maxDrawdown: round(-(8 + rand() * 14), 2),
    sharpe: round(0.6 + rand() * 1.3, 2),
    calmar: round(0.4 + rand() * 1.2, 2),
    winRate: round(42 + rand() * 18, 1),
    turnover: round(1.2 + rand() * 2.4, 2),
    trades: Math.round(80 + rand() * 240),
    alpha: round(annual - bench, 2),
    beta: round(0.7 + rand() * 0.5, 2),
    volatility: round(12 + rand() * 14, 2),
  }
}

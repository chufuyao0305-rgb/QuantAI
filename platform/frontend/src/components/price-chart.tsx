import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { createChart, ColorType, type IChartApi, type ISeriesApi } from 'lightweight-charts'

export function useChartColorsFor(theme: string, convention: string) {
  const read = (name: string, fallback: string) =>
    typeof window === 'undefined' ? fallback : getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
  const up = convention === 'cn' ? '#d92f45' : '#0f9960'
  const down = convention === 'cn' ? '#0f9960' : '#d92f45'
  return {
    theme,
    text: read('--qa-text-2', '#475569'),
    textDim: read('--qa-text-3', '#8391a5'),
    grid: read('--qa-grid', '#eef2f7'),
    panel: read('--qa-chart-bg', '#ffffff'),
    accent: read('--qa-accent', '#1d4ed8'),
    up,
    down,
    flat: read('--qa-flat', '#64748b'),
  }
}

export type PriceBar = { date: string; open: number; high: number; low: number; close: number; volume: number }

export type PriceChartProps = {
  bars: PriceBar[]
  height?: number
  testId?: string
}

type OverlayMode = 'ma' | 'boll' | 'none'

function calcSMA(bars: PriceBar[], period: number): { time: string; value: number }[] {
  const out: { time: string; value: number }[] = []
  if (bars.length < period) return out
  let sum = 0
  for (let i = 0; i < bars.length; i++) {
    sum += bars[i].close
    if (i >= period) sum -= bars[i - period].close
    if (i >= period - 1) out.push({ time: bars[i].date, value: Number((sum / period).toFixed(4)) })
  }
  return out
}

function calcBOLL(bars: PriceBar[], period = 20, mult = 2) {
  const upper: { time: string; value: number }[] = []
  const mid: { time: string; value: number }[] = []
  const lower: { time: string; value: number }[] = []
  if (bars.length < period) return { upper, mid, lower }
  for (let i = period - 1; i < bars.length; i++) {
    let sum = 0
    for (let k = i - period + 1; k <= i; k++) sum += bars[k].close
    const mean = sum / period
    let sq = 0
    for (let k = i - period + 1; k <= i; k++) {
      const diff = bars[k].close - mean
      sq += diff * diff
    }
    const sd = Math.sqrt(sq / period)
    const time = bars[i].date
    mid.push({ time, value: Number(mean.toFixed(4)) })
    upper.push({ time, value: Number((mean + mult * sd).toFixed(4)) })
    lower.push({ time, value: Number((mean - mult * sd).toFixed(4)) })
  }
  return { upper, mid, lower }
}

function calcMACD(bars: PriceBar[], fast = 12, slow = 26, signal = 9) {
  const dif: { time: string; value: number }[] = []
  const dea: { time: string; value: number }[] = []
  const hist: { time: string; value: number }[] = []
  if (bars.length < 2) return { dif, dea, hist }
  const kFast = 2 / (fast + 1)
  const kSlow = 2 / (slow + 1)
  const kSig = 2 / (signal + 1)
  let emaFast = bars[0].close
  let emaSlow = bars[0].close
  let emaDea = 0
  for (let i = 0; i < bars.length; i++) {
    const c = bars[i].close
    emaFast = i === 0 ? c : c * kFast + emaFast * (1 - kFast)
    emaSlow = i === 0 ? c : c * kSlow + emaSlow * (1 - kSlow)
    const curDif = emaFast - emaSlow
    emaDea = i === 0 ? curDif : curDif * kSig + emaDea * (1 - kSig)
    const curHist = (curDif - emaDea) * 2
    const time = bars[i].date
    dif.push({ time, value: Number(curDif.toFixed(4)) })
    dea.push({ time, value: Number(emaDea.toFixed(4)) })
    hist.push({ time, value: Number(curHist.toFixed(4)) })
  }
  return { dif, dea, hist }
}

const MA_STYLES = [
  { period: 5, label: 'MA5', color: '#f59e0b' },
  { period: 10, label: 'MA10', color: '#3b82f6' },
  { period: 20, label: 'MA20', color: '#a855f7' },
  { period: 60, label: 'MA60', color: '#14b8a6' },
] as const

export function DailyPriceChart({
  bars, height = 300, testId, colors, footnote, markers, visibleBars,
}: PriceChartProps & {
  colors: ReturnType<typeof useChartColorsFor>; footnote?: string
  markers?: { date: string; text: string }[]; visibleBars?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  const macdRef = useRef<HTMLDivElement>(null)
  const { theme, up, down, grid, text, panel } = colors
  const [overlay, setOverlay] = useState<OverlayMode>('ma')
  const [showMacd, setShowMacd] = useState(false)

  const chartRef = useRef<IChartApi | null>(null)
  const macdChartRef = useRef<IChartApi | null>(null)
  const candleRef = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const volumeRef = useRef<ISeriesApi<'Histogram'> | null>(null)
  const overlaySeriesRef = useRef<ISeriesApi<'Line'>[]>([])
  const macdSeriesRef = useRef<{
    dif: ISeriesApi<'Line'>
    dea: ISeriesApi<'Line'>
    hist: ISeriesApi<'Histogram'>
  } | null>(null)

  const indicators = useMemo(() => {
    const ma = MA_STYLES.map((cfg) => ({ ...cfg, data: calcSMA(bars, cfg.period) }))
    const boll = calcBOLL(bars, 20, 2)
    const macd = calcMACD(bars, 12, 26, 9)
    return { ma, boll, macd }
  }, [bars])

  useEffect(() => {
    if (!ref.current) return
    const chart = createChart(ref.current, {
      height,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: text,
        fontSize: 11,
        fontFamily: 'SFMono-Regular, Consolas, monospace',
      },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderColor: grid, scaleMargins: { top: 0.08, bottom: 0.28 } },
      timeScale: { borderColor: grid, rightOffset: 2, fixLeftEdge: true },
      crosshair: { mode: 1 },
      handleScale: { axisPressedMouseMove: true },
    })
    const candle = chart.addCandlestickSeries({
      upColor: up,
      downColor: down,
      borderUpColor: up,
      borderDownColor: down,
      wickUpColor: up,
      wickDownColor: down,
      priceLineVisible: false,
    })
    const volume = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
      color: up,
    })
    chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } })
    chartRef.current = chart
    candleRef.current = candle
    volumeRef.current = volume
    overlaySeriesRef.current = []
    const ro = new ResizeObserver(() => chart.applyOptions({ width: ref.current?.clientWidth ?? 600 }))
    ro.observe(ref.current)
    return () => {
      ro.disconnect()
      chart.remove()
      chartRef.current = null
      candleRef.current = null
      volumeRef.current = null
      overlaySeriesRef.current = []
    }
    // 主题变化时重建图表以保证配色一致
  }, [theme, up, down, grid, text, height])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart || !candleRef.current || !volumeRef.current) return
    candleRef.current.setData(
      bars.map((b) => ({ time: b.date, open: b.open, high: b.high, low: b.low, close: b.close })),
    )
    volumeRef.current.setData(
      bars.map((b) => ({
        time: b.date,
        value: b.volume,
        color: b.close >= b.open ? `${up}88` : `${down}88`,
      })),
    )

    for (const s of overlaySeriesRef.current) {
      try { chart.removeSeries(s) } catch { /* ignore */ }
    }
    overlaySeriesRef.current = []

    if (overlay === 'ma') {
      for (const m of indicators.ma) {
        if (!m.data.length) continue
        const line = chart.addLineSeries({
          color: m.color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        })
        line.setData(m.data)
        overlaySeriesRef.current.push(line)
      }
    } else if (overlay === 'boll' && indicators.boll.mid.length > 0) {
      const specs = [
        { data: indicators.boll.upper, color: '#f59e0b' },
        { data: indicators.boll.mid, color: '#3b82f6' },
        { data: indicators.boll.lower, color: '#a855f7' },
      ]
      for (const spec of specs) {
        const line = chart.addLineSeries({
          color: spec.color,
          lineWidth: 1,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        })
        line.setData(spec.data)
        overlaySeriesRef.current.push(line)
      }
    }

  }, [bars, up, down, overlay, indicators, theme, grid, text, height])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    if (visibleBars && bars.length > visibleBars) {
      chart.timeScale().setVisibleLogicalRange({ from: bars.length - visibleBars, to: bars.length + 1 })
    } else {
      chart.timeScale().fitContent()
    }
  }, [bars, visibleBars, up, down, theme, grid, text, height])

  useEffect(() => {
    const candle = candleRef.current
    if (!candle) return
    const days = new Set(bars.map((b) => b.date))
    candle.setMarkers((markers ?? []).filter((m) => days.has(m.date)).sort((a, b) => a.date.localeCompare(b.date))
      .map((m) => ({ time: m.date, position: 'aboveBar' as const, shape: 'circle' as const, color: '#f59e0b', text: m.text })))
  }, [bars, markers, up, down, theme, grid, text, height])

  useEffect(() => {
    if (!showMacd || !macdRef.current) return
    const sub = createChart(macdRef.current, {
      height: 115,
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: text,
        fontSize: 11,
        fontFamily: 'SFMono-Regular, Consolas, monospace',
      },
      grid: { vertLines: { color: grid }, horzLines: { color: grid } },
      rightPriceScale: { borderColor: grid, scaleMargins: { top: 0.12, bottom: 0.12 } },
      timeScale: { borderColor: grid, rightOffset: 2, fixLeftEdge: true },
      crosshair: { mode: 1 },
    })
    const hist = sub.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false })
    const dif = sub.addLineSeries({ color: '#f59e0b', lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
    const dea = sub.addLineSeries({ color: '#3b82f6', lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
    macdChartRef.current = sub
    macdSeriesRef.current = { dif, dea, hist }

    const main = chartRef.current
    const syncToSub = (range: { from: number; to: number } | null) => {
      if (range && macdChartRef.current) macdChartRef.current.timeScale().setVisibleLogicalRange(range)
    }
    if (main) main.timeScale().subscribeVisibleLogicalRangeChange(syncToSub)

    const ro = new ResizeObserver(() => sub.applyOptions({ width: macdRef.current?.clientWidth ?? 600 }))
    ro.observe(macdRef.current)
    return () => {
      if (main) main.timeScale().unsubscribeVisibleLogicalRangeChange(syncToSub)
      ro.disconnect()
      sub.remove()
      macdChartRef.current = null
      macdSeriesRef.current = null
    }
  }, [showMacd, theme, up, down, grid, text])

  useEffect(() => {
    if (!showMacd || !macdSeriesRef.current) return
    macdSeriesRef.current.dif.setData(indicators.macd.dif)
    macdSeriesRef.current.dea.setData(indicators.macd.dea)
    macdSeriesRef.current.hist.setData(
      indicators.macd.hist.map((p) => ({
        time: p.time,
        value: p.value,
        color: p.value >= 0 ? `${up}aa` : `${down}aa`,
      })),
    )
    const range = chartRef.current?.timeScale().getVisibleLogicalRange()
    if (range) macdChartRef.current?.timeScale().setVisibleLogicalRange(range)
    else macdChartRef.current?.timeScale().fitContent()
  }, [showMacd, indicators, up, down, theme, grid, text])

  const btnStyle = (active: boolean): CSSProperties => ({
    padding: '1px 8px',
    fontSize: 11,
    borderRadius: 4,
    cursor: 'pointer',
    border: `1px solid ${active ? colors.accent : grid}`,
    background: active ? `${colors.accent}1a` : 'transparent',
    color: active ? colors.accent : text,
  })

  const latestBollUpper = indicators.boll.upper[indicators.boll.upper.length - 1]?.value
  const latestBollMid = indicators.boll.mid[indicators.boll.mid.length - 1]?.value
  const latestBollLower = indicators.boll.lower[indicators.boll.lower.length - 1]?.value

  return (
    <div>
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 8,
          marginBottom: 6,
          fontSize: 11,
          fontFamily: 'SFMono-Regular, Consolas, monospace',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
          <button type="button" style={btnStyle(overlay === 'ma')} onClick={() => setOverlay('ma')}>MA</button>
          <button type="button" style={btnStyle(overlay === 'boll')} onClick={() => setOverlay('boll')}>BOLL</button>
          <button type="button" style={btnStyle(overlay === 'none')} onClick={() => setOverlay('none')}>OHLC</button>
          <button type="button" style={btnStyle(showMacd)} onClick={() => setShowMacd((v) => !v)}>MACD</button>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', color: text }}>
          {overlay === 'ma' && indicators.ma.map((m) => {
            const last = m.data[m.data.length - 1]?.value
            return last !== undefined ? (
              <span key={m.label} style={{ color: m.color }}>
                {m.label}:{last.toFixed(2)}
              </span>
            ) : null
          })}
          {overlay === 'boll' && latestBollMid !== undefined && (
            <>
              <span style={{ color: '#f59e0b' }}>UP:{latestBollUpper?.toFixed(2)}</span>
              <span style={{ color: '#3b82f6' }}>MID:{latestBollMid.toFixed(2)}</span>
              <span style={{ color: '#a855f7' }}>LOW:{latestBollLower?.toFixed(2)}</span>
            </>
          )}
        </div>
      </div>
      <div ref={ref} style={{ height, background: panel }} data-testid={testId} />
      {showMacd && (
        <div style={{ marginTop: 4, borderTop: `1px solid ${grid}`, paddingTop: 4 }}>
          <div style={{ fontSize: 11, color: text, fontFamily: 'SFMono-Regular, Consolas, monospace', marginBottom: 2 }}>
            MACD(12,26,9) · <span style={{ color: '#f59e0b' }}>DIF</span> · <span style={{ color: '#3b82f6' }}>DEA</span>
          </div>
          <div ref={macdRef} style={{ height: 115, background: panel }} data-testid={testId ? `${testId}-macd` : undefined} />
        </div>
      )}
      <div className="qa-chart-foot">
        <span>OHLC + VOL{overlay !== 'none' ? ` + ${overlay.toUpperCase()}` : ''}{showMacd ? ' + MACD' : ''}</span>
        {footnote && <span>{footnote}</span>}
      </div>
    </div>
  )
}

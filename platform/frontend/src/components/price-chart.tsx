import { useEffect, useRef } from 'react'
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

export type PriceChartProps = {
  bars: { date: string; open: number; high: number; low: number; close: number; volume: number }[]
  height?: number
  testId?: string
}

export function DailyPriceChart({
  bars, height = 300, testId, colors, footnote,
}: PriceChartProps & { colors: ReturnType<typeof useChartColorsFor>; footnote?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const { theme, up, down, grid, text, panel } = colors
  const chartRef = useRef<IChartApi | null>(null)
  const candleRef = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const volumeRef = useRef<ISeriesApi<'Histogram'> | null>(null)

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
    const ro = new ResizeObserver(() => chart.applyOptions({ width: ref.current?.clientWidth ?? 600 }))
    ro.observe(ref.current)
    return () => {
      ro.disconnect()
      chart.remove()
      chartRef.current = null
      candleRef.current = null
      volumeRef.current = null
    }
    // 主题变化时重建图表以保证配色一致
  }, [theme, up, down, grid, text, height])

  useEffect(() => {
    if (!candleRef.current || !volumeRef.current) return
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
    chartRef.current?.timeScale().fitContent()
  }, [bars, up, down])

  return (
    <div>
      <div ref={ref} style={{ height, background: panel }} data-testid={testId} />
      <div className="qa-chart-foot">
        <span>Lightweight Charts · OHLC + Volume</span>
        {footnote && <span>{footnote}</span>}
      </div>
    </div>
  )
}

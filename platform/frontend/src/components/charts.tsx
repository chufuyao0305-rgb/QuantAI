import { useEffect, useRef } from 'react'
import * as echarts from 'echarts'
import { useAppStore } from '@/store/app'
import { DailyPriceChart, useChartColorsFor, type PriceChartProps } from './price-chart'

/** 从 CSS 变量读取图表配色，保证深浅主题与涨跌口径一致（D-007） */
export function useChartColors() {
  const theme = useAppStore((s) => s.prefs.theme)
  const convention = useAppStore((s) => s.prefs.colorConvention)
  return useChartColorsFor(theme, convention)
}

export function EChart({
  option,
  height = 240,
  testId,
  onEvents,
}: {
  option: echarts.EChartsOption
  height?: number
  testId?: string
  onEvents?: Record<string, (params: unknown) => void>
}) {
  const ref = useRef<HTMLDivElement>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)
  const eventsRef = useRef(onEvents)
  eventsRef.current = onEvents

  useEffect(() => {
    if (!ref.current) return
    const chart = echarts.init(ref.current, undefined, { renderer: 'canvas' })
    chartRef.current = chart
    const handler = () => chart.resize()
    window.addEventListener('resize', handler)
    const ro = new ResizeObserver(handler)
    ro.observe(ref.current)
    return () => {
      window.removeEventListener('resize', handler)
      ro.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    chart.setOption(option, true)
    chart.resize()
    const events = eventsRef.current
    if (events) {
      Object.keys(events).forEach((name) => chart.off(name))
      Object.entries(events).forEach(([name, handler]) => chart.on(name, handler))
    }
  }, [option])

  return <div ref={ref} className="qa-chart" style={{ height }} data-testid={testId} />
}

export function PriceChart(props: PriceChartProps) {
  return <DailyPriceChart {...props} colors={useChartColors()} footnote="演示数据" />
}


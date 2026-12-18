import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import * as echarts from 'echarts'
import type { CompareReport } from './compare-types'

export function Curves({
  report,
  field,
  label,
  initial,
}: {
  report: CompareReport
  field: 'equity' | 'drawdown'
  label: string
  initial: string
}) {
  const container = useRef<HTMLDivElement>(null)
  const { i18n: instance } = useTranslation()
  useEffect(() => {
    if (!container.current) return
    const chart = echarts.init(container.current, undefined, { locale: instance.language === 'zh' ? 'ZH' : 'EN' })
    const dates = [...new Set(report.members.flatMap((m) => m.metrics.curve.map((p) => p.date)))].sort()
    const axis = [initial, ...dates]
    chart.setOption({
      animation: false,
      aria: { enabled: true, description: label },
      tooltip: { trigger: 'axis' },
      legend: { type: 'scroll' },
      grid: { left: 75, right: 20, bottom: 50, top: 45 },
      xAxis: { type: 'category', data: axis },
      yAxis: {
        type: 'value',
        scale: true,
        name: field === 'drawdown' ? '%' : String(report.members[0].manifest?.currency ?? 'CNY'),
        axisLabel: {
          formatter: (value: number) =>
            new Intl.NumberFormat(
              instance.language === 'zh' ? 'zh-CN' : 'en-US',
              field === 'drawdown'
                ? { style: 'percent', maximumFractionDigits: 1 }
                : { maximumFractionDigits: 0 },
            ).format(value),
        },
      },
      series: report.members.map((m, i) => {
        const points = new Map(m.metrics.curve.map((p) => [p.date, p[field]]))
        return {
          name: (m.manifest?.strategy?.name ?? m.run_id.slice(0, 8)) + ' · ' + m.run_id.slice(0, 6),
          type: 'line',
          connectNulls: false,
          symbol: ['circle', 'rect', 'triangle'][i % 3],
          lineStyle: { type: i % 2 ? 'dashed' : 'solid' },
          data: [m.metrics.initial_point?.[field] ?? null, ...dates.map((d) => points.get(d) ?? null)],
        }
      }),
    })
    const resize = () => chart.resize()
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('resize', resize)
      chart.dispose()
    }
  }, [report, field, initial, label, instance.language])
  return <div role="img" aria-label={label} ref={container} style={{ height: 300, width: '100%' }} />
}

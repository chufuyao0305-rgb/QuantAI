import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert } from 'antd'
import * as echarts from 'echarts'
import { initialCash, metricSet, type ResearchResult } from './research-model'

export function PerformanceCurves({ result }: { result: ResearchResult }) {
  const { t, i18n } = useTranslation('formal')
  const container = useRef<HTMLDivElement>(null)
  const initial = initialCash(result)
  const points = metricSet(result)?.curve ?? []
  const usable = initial != null && points.length > 0
  const benchmark = result.benchmark?.curve
  const benchmarkMap = new Map((benchmark ?? []).map(p => [p.date, p.benchmark]))
  const hasBenchmark = usable && points.every(p => Number.isFinite(benchmarkMap.get(p.date)))
  useEffect(() => {
    if (!container.current || !usable || initial == null) return
    const chart = echarts.init(container.current)
    const nav = points.map(p => p.equity / initial)
    const dates = [t('bt.initial'), ...points.map(p => p.date)]
    chart.setOption({
      animation: false, aria: { enabled: true },
      tooltip: { trigger: 'axis', valueFormatter: (v: unknown) => typeof v === 'number' ? v.toFixed(4) : '—' },
      legend: { top: 0, textStyle: { color: '#8b95a5' } },
      grid: [{ left: 65, right: 25, top: 45, height: '48%' }, { left: 65, right: 25, top: '70%', bottom: 45 }],
      xAxis: [0, 1].map(i => ({ type: 'category', gridIndex: i, data: dates, axisLabel: { color: '#8b95a5' } })),
      yAxis: [
        { type: 'value', scale: true, name: t('bt.equityCurve'), axisLabel: { color: '#8b95a5' } },
        { type: 'value', gridIndex: 1, name: t('bt.drawdownCurve'), axisLabel: { color: '#8b95a5', formatter: (v: number) => `${(v * 100).toFixed(1)}%` } },
      ],
      series: [
        { name: t('bt.strategyLine'), type: 'line', showSymbol: false, connectNulls: false, data: [1, ...nav] },
        ...(hasBenchmark ? [{ name: t('bt.benchmarkLine'), type: 'line', showSymbol: false, lineStyle: { type: 'dashed' }, data: [1, ...points.map(p => benchmarkMap.get(p.date))] }] : []),
        { name: t('bt.drawdownCurve'), type: 'line', xAxisIndex: 1, yAxisIndex: 1, showSymbol: false, areaStyle: { opacity: 0.12 }, data: [0, ...points.map(p => p.drawdown)] },
      ],
    })
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(container.current)
    return () => { observer.disconnect(); chart.dispose() }
  }, [result, usable, initial, t, i18n.language])
  if (!usable) return <Alert type="info" showIcon message={t('bt.noCurve')} />
  return <>
    {!hasBenchmark && <Alert type="info" showIcon message={t('bt.noBenchmark')} />}
    <div role="img" aria-label={`${t('bt.equityCurve')} / ${t('bt.drawdownCurve')}`}><div ref={container} style={{ width: '100%', height: 480 }} /></div>
  </>
}

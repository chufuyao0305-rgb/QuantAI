import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Alert, Button, Table } from 'antd'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { Backtest } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, StatusTag, usePageLoad } from '@/components/common'
import { DataTable } from '@/components/table'
import { EChart, useChartColors } from '@/components/charts'
import { fmtNum, fmtPct, signedClass } from '@/utils/format'

const METRICS: { key: keyof NonNullable<Backtest['metrics']>; labelKey: string; pct?: boolean }[] = [
  { key: 'annualReturn', labelKey: 'backtest.annualReturn', pct: true },
  { key: 'benchmarkReturn', labelKey: 'backtest.benchmarkReturn', pct: true },
  { key: 'maxDrawdown', labelKey: 'backtest.maxDrawdown', pct: true },
  { key: 'sharpe', labelKey: 'backtest.sharpe' },
  { key: 'calmar', labelKey: 'backtest.calmar' },
  { key: 'winRate', labelKey: 'backtest.winRate', pct: true },
  { key: 'turnover', labelKey: 'backtest.turnover' },
  { key: 'alpha', labelKey: 'backtest.alpha', pct: true },
  { key: 'beta', labelKey: 'backtest.beta' },
  { key: 'volatility', labelKey: 'backtest.volatility', pct: true },
]

export default function BacktestCompare() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const db = useAppStore((s) => s.db)
  const load = usePageLoad()
  const colors = useChartColors()
  const completed = db.backtests.filter((b) => b.status === 'succeeded')
  const [selected, setSelected] = useState<string[]>(() => {
    const fromQuery = params.get('ids')?.split(',').filter(Boolean) ?? []
    if (fromQuery.length) {
      const all = db.backtests.filter((b) => b.status === 'succeeded').map((b) => b.id)
      return Array.from(new Set([...fromQuery, ...all])).slice(0, 4)
    }
    return completed.slice(0, 3).map((b) => b.id)
  })

  useEffect(() => {
    if (selected.length === 0 && completed.length) setSelected(completed.slice(0, 2).map((b) => b.id))
  }, [completed, selected.length])

  const items = db.backtests.filter((b) => selected.includes(b.id))
  const comparable = items.length > 1 && items.every((b) => b.start === items[0].start && b.end === items[0].end && b.benchmark === items[0].benchmark)

  const chartOption = useMemo(() => {
    const first = items[0]
    if (!first) return {}
    const base = db.backtests.find((b) => b.id === first.id)
    void base
    const dates = Array.from({ length: 60 }, (_, i) => `T${i + 1}`)
    return {
      grid: { left: 10, right: 14, top: 24, bottom: 10, containLabel: true },
      tooltip: { trigger: 'axis' as const },
      legend: { top: 0, textStyle: { color: colors.text, fontSize: 10 }, itemWidth: 10, itemHeight: 6 },
      xAxis: { type: 'category' as const, data: dates, axisLabel: { color: colors.textDim, fontSize: 9, interval: 9 }, axisLine: { lineStyle: { color: colors.grid } } },
      yAxis: { type: 'value' as const, scale: true, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim, fontSize: 9 } },
      series: items.map((b, idx) => ({
        name: b.name.slice(0, 18),
        type: 'line' as const,
        smooth: true,
        symbol: 'none',
        data: Array.from({ length: 60 }, (_, i) => {
          const drift = (b.metrics?.annualReturn ?? 5) / 252
          const wave = Math.sin(i / 7 + idx) * ((b.metrics?.volatility ?? 15) / 100)
          return Number((1 + drift * (i + 1) * 3 + wave).toFixed(4))
        }),
        lineStyle: { width: 1.4, color: [colors.accent, colors.up, colors.textDim, colors.down][idx % 4] },
      })),
    }
  }, [items, colors, db.backtests])

  const columns = [
    {
      title: t('common.name'),
      dataIndex: 'name',
      render: (v: string, row: Backtest) => (
        <a className="qa-link" onClick={() => navigate(`/backtests/${row.id}`)}>
          {v}
        </a>
      ),
    },
    { title: 'ID', dataIndex: 'id', width: 80, render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
    { title: t('backtest.mode'), width: 100, render: (_v: unknown, row: Backtest) => <StatusTag status={row.mode} text={row.mode === 'strict' ? t('backtest.strictBadge') : t('backtest.exploratoryBadge')} /> },
    ...METRICS.map((m) => ({
      title: t(m.labelKey as never),
      align: 'right' as const,
      width: 110,
      render: (_v: unknown, row: Backtest) => {
        const value = row.metrics?.[m.key]
        if (value === undefined) return <span className="qa-dim">—</span>
        return (
          <span className={`qa-num ${m.pct ? signedClass(value) : ''}`}>
            {m.pct ? fmtPct(value) : fmtNum(value, 2)}
          </span>
        )
      },
    })),
  ]

  return (
    <>
      <PageHeader
        title={`${t('backtest.title')} · ${t('backtest.compare')}`}
        desc={t('backtest.compareHint')}
        actions={
          <Button size="small" onClick={() => navigate('/backtests')}>
            {t('common.back')}
          </Button>
        }
      />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('backtest.compare')} extra={<span className="qa-dim qa-small">{t('backtest.selectTwo')}</span>} flush>
              <Table
                size="small"
                rowKey="id"
                pagination={false}
                dataSource={completed}
                rowSelection={{
                  selectedRowKeys: selected,
                  onChange: (keys) => setSelected((keys as string[]).slice(0, 4)),
                  type: 'checkbox',
                }}
                columns={[
                  { title: t('common.name'), dataIndex: 'name' },
                  { title: t('common.period'), render: (_v, row: Backtest) => <span className="qa-mono qa-small">{row.start} → {row.end}</span> },
                  { title: t('common.benchmark'), dataIndex: 'benchmark', width: 110 },
                  { title: t('backtest.mode'), width: 100, render: (_v, row: Backtest) => <StatusTag status={row.mode} text={row.mode} /> },
                ]}
                data-testid="table-compare-select"
              />
            </Panel>

            {items.length < 2 ? (
              <Alert type="info" showIcon message={t('backtest.selectTwo')} data-testid="alert-compare-need-two" />
            ) : (
              <>
                {!comparable ? <Alert type="warning" showIcon message={t('backtest.notComparable')} data-testid="alert-not-comparable" /> : null}
                <Panel title={t('backtest.equity')} extra={<span className="qa-dim qa-small">{comparable ? 'same basis' : 'different basis'}</span>}>
                  <EChart option={chartOption} height={260} testId="chart-compare" />
                  <div className="qa-chart-foot">
                    <span>演示归一化曲线（非真实净值）</span>
                    <span>{t('common.demo')}</span>
                  </div>
                </Panel>
                <Panel title={t('backtest.metrics')} flush>
                  <DataTable rowKey="id" columns={columns} dataSource={items} pagination={false} testId="table-compare-metrics" scroll={{ x: 'max-content' }} />
                </Panel>
              </>
            )}
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

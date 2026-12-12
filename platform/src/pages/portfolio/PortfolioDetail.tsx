import { useMemo } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { SwapOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { generateEquityCurve, hashString, mulberry32 } from '@/mock/series'
import type { PortfolioPosition } from '@/mock/types'
import { AsyncBoundary, FieldGrid, KpiCard, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad } from '@/components/common'
import { DataTable } from '@/components/table'
import { EChart, useChartColors } from '@/components/charts'
import { fmtCompact, fmtNum, fmtPct, signedClass } from '@/utils/format'

export default function PortfolioDetail() {
  const { t } = useTranslation()
  const { portfolioId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([portfolioId])
  const colors = useChartColors()

  const portfolio = db.portfolios.find((p) => p.id === portfolioId)

  const curve = useMemo(() => {
    if (!portfolio) return []
    const metrics = {
      annualReturn: 8 + (hashString(portfolio.id) % 9),
      benchmarkReturn: 5,
      maxDrawdown: -9,
      sharpe: 1.1,
      calmar: 0.9,
      winRate: 55,
      turnover: 1.4,
      trades: 120,
      alpha: 4,
      beta: 0.9,
      volatility: 15,
    }
    return generateEquityCurve(`pf-${portfolio.id}`, metrics, 180)
  }, [portfolio])

  const industryExposure = useMemo(() => {
    if (!portfolio) return []
    const map = new Map<string, number>()
    portfolio.positions.forEach((pos) => {
      const ins = db.instruments.find((i) => i.id === pos.instrumentId)
      const key = ins ? (locale === 'zh-CN' ? ins.industryZh : ins.industry) : pos.instrumentId
      map.set(key, (map.get(key) ?? 0) + pos.weight)
    })
    return Array.from(map.entries()).sort((a, b) => b[1] - a[1])
  }, [portfolio, db.instruments, locale])

  const exposureOption = useMemo(
    () => ({
      grid: { left: 8, right: 30, top: 10, bottom: 8, containLabel: true },
      tooltip: { trigger: 'axis' as const },
      xAxis: { type: 'value' as const, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim, fontSize: 9, formatter: '{value}%' } },
      yAxis: { type: 'category' as const, data: industryExposure.map(([k]) => k).reverse(), axisLabel: { color: colors.textDim, fontSize: 10 }, axisLine: { lineStyle: { color: colors.grid } } },
      series: [
        {
          type: 'bar' as const,
          barWidth: 12,
          data: industryExposure.map(([, v]) => v).reverse(),
          itemStyle: { color: colors.accent },
          label: { show: true, position: 'right' as const, fontSize: 9, color: colors.textDim, formatter: '{c}%' },
        },
      ],
    }),
    [industryExposure, colors],
  )

  const navOption = useMemo(
    () => ({
      grid: { left: 8, right: 14, top: 20, bottom: 8, containLabel: true },
      tooltip: { trigger: 'axis' as const },
      legend: { top: 0, textStyle: { color: colors.text, fontSize: 10 }, itemWidth: 10, itemHeight: 6 },
      xAxis: { type: 'category' as const, data: curve.map((c) => c.date), axisLabel: { color: colors.textDim, fontSize: 9, interval: 29 }, axisLine: { lineStyle: { color: colors.grid } } },
      yAxis: { type: 'value' as const, scale: true, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim, fontSize: 9 } },
      series: [
        { name: 'NAV', type: 'line' as const, data: curve.map((c) => c.nav), smooth: true, symbol: 'none', lineStyle: { width: 1.5, color: colors.accent } },
        { name: 'Benchmark', type: 'line' as const, data: curve.map((c) => c.benchmark), smooth: true, symbol: 'none', lineStyle: { width: 1.1, color: colors.textDim, type: 'dashed' as const } },
      ],
    }),
    [curve, colors],
  )

  const rand = portfolio ? mulberry32(hashString(portfolio.id)) : null
  const drawdown = portfolio ? -Number((3 + (rand ? rand() * 4 : 2)).toFixed(2)) : 0
  const vol = portfolio ? Number((12 + (rand ? rand() * 6 : 3)).toFixed(2)) : 0
  const sharpe = portfolio ? Number((0.8 + (rand ? rand() * 0.9 : 0.3)).toFixed(2)) : 0
  const concentration = portfolio && portfolio.positions.length ? Math.max(...portfolio.positions.map((p) => p.weight)) : 0

  if (!portfolio) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.portfolioMissing')} · {portfolioId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/portfolios')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  const columns: ColumnsType<PortfolioPosition> = [
    {
      title: t('common.name'),
      render: (_v, row) => {
        const ins = db.instruments.find((i) => i.id === row.instrumentId)
        return (
          <a className="qa-link" onClick={() => navigate(`/stocks/${row.instrumentId}`)}>
            {ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : row.instrumentId} ({ins?.symbol})
          </a>
        )
      },
    },
    { title: t('paper.qty'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.qty, 0)}</span> },
    { title: t('stock.avgCost'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{fmtNum(row.avgCost, 2)}</span> },
    { title: t('common.amount'), align: 'right', width: 120, render: (_v, row) => <span className="qa-num">{fmtCompact(row.marketValue)}</span> },
    {
      title: t('portfolio.currentWeights'),
      align: 'right',
      width: 110,
      render: (_v, row) => <span className="qa-num">{fmtPct(row.weight, 2, false)}</span>,
    },
    {
      title: t('portfolio.targets'),
      align: 'right',
      width: 110,
      render: (_v, row) => {
        const target = portfolio.targets.find((tg) => tg.instrumentId === row.instrumentId)
        return <span className="qa-num">{target ? fmtPct(target.weight, 2, false) : '—'}</span>
      },
    },
    {
      title: t('portfolio.delta'),
      align: 'right',
      width: 100,
      render: (_v, row) => {
        const target = portfolio.targets.find((tg) => tg.instrumentId === row.instrumentId)
        const delta = target ? target.weight - row.weight : 0
        return <span className={`qa-num ${signedClass(delta)}`}>{fmtPct(delta)}</span>
      },
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('portfolio.title')} · ${portfolio.name}`}
        desc={t('portfolio.desc')}
        actions={
          <>
            <Button size="small" type="primary" icon={<SwapOutlined />} onClick={() => navigate(`/portfolios/${portfolio.id}/rebalance`)} data-testid="button-generate-rebalance">
              {t('portfolio.toRebalance')}
            </Button>
            <Button size="small" onClick={() => navigate('/portfolios')}>
              {t('common.back')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('common.nav')} value={fmtCompact(portfolio.nav)} foot={t('common.demo')} />
              <KpiCard label={t('common.cash')} value={fmtCompact(portfolio.cash)} foot={`${fmtPct((portfolio.cash / Math.max(1, portfolio.nav)) * 100, 1, false)}`} />
              <KpiCard label={t('backtest.maxDrawdown')} value={fmtPct(drawdown)} tone="down" foot={t('portfolio.navTrend')} />
              <KpiCard label={t('backtest.volatility')} value={fmtPct(vol, 2, false)} foot={`${t('backtest.sharpe')} ${fmtNum(sharpe, 2)}`} />
              <KpiCard label={t('strategy.maxPosition')} value={fmtPct(concentration, 2, false)} foot={`${portfolio.positions.length} ${t('common.positions')}`} />
              <KpiCard label={t('portfolio.risk')} value={portfolio.riskLevel.toUpperCase()} foot={t('common.benchmark') + ' ' + portfolio.benchmark} />
            </div>

            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('portfolio.name'), value: portfolio.name },
                  { label: t('portfolio.baseCurrency'), value: portfolio.baseCurrency },
                  { label: t('common.benchmark'), value: portfolio.benchmark },
                  { label: t('common.status'), value: <StatusTag status={portfolio.riskLevel} text={portfolio.riskLevel} /> },
                  { label: t('common.updatedAt'), value: <span className="qa-mono qa-small">{portfolio.updatedAt.slice(0, 19)}</span> },
                  { label: t('common.targets'), value: `${portfolio.targets.length}` },
                ]}
              />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={t('portfolio.navTrend')}>
                <EChart option={navOption} height={230} testId="chart-portfolio-nav" />
                <div className="qa-chart-foot">
                  <span>NAV / benchmark · 180D</span>
                  <span>{t('common.demo')}</span>
                </div>
              </Panel>
              <Panel title={t('portfolio.exposure')}>
                <EChart option={exposureOption} height={230} testId="chart-portfolio-exposure" />
                <div className="qa-chart-foot">
                  <span>{t('portfolio.exposure')} · top {industryExposure.length}</span>
                  <span>{t('common.demo')}</span>
                </div>
              </Panel>
            </div>

            <Panel title={t('common.positions')} flush>
              {portfolio.positions.length ? (
                <DataTable rowKey="instrumentId" columns={columns} dataSource={portfolio.positions} pagination={false} testId="table-portfolio-positions" />
              ) : (
                <div className="qa-dim qa-small" style={{ padding: 16 }} data-testid="state-empty">
                  {t('portfolio.noPositions')}
                </div>
              )}
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

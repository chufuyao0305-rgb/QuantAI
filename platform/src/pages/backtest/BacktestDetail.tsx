import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Alert, Button, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { CopyOutlined, SwapOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { reproduceBacktest } from '@/mock/api'
import { generateEquityCurve } from '@/mock/series'
import type { BacktestOrder } from '@/mock/types'
import { AsyncBoundary, FieldGrid, KpiCard, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { EChart, useChartColors } from '@/components/charts'
import { dirGlyph, fmtCompact, fmtDateTime, fmtNum, fmtPct, signedClass } from '@/utils/format'

export default function BacktestDetail() {
  const { t } = useTranslation()
  const { backtestId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([backtestId])
  const { canRun } = usePermission()
  const colors = useChartColors()
  const [busy, setBusy] = useState(false)

  const bt = db.backtests.find((b) => b.id === backtestId)
  const task = db.tasks.find((x) => x.id === bt?.taskId)
  const strategy = db.strategies.find((s) => s.id === bt?.strategyId)

  const curve = useMemo(() => (bt?.metrics ? generateEquityCurve(bt.id, bt.metrics) : []), [bt])

  const equityOption = useMemo(
    () => ({
      grid: [
        { left: 10, right: 14, top: 20, height: 150, containLabel: true },
        { left: 10, right: 14, top: 196, height: 70, containLabel: true },
      ],
      tooltip: { trigger: 'axis' as const },
      legend: { top: 0, textStyle: { color: colors.text, fontSize: 10 }, itemWidth: 10, itemHeight: 6 },
      xAxis: [
        { type: 'category' as const, data: curve.map((c) => c.date), gridIndex: 0, axisLabel: { show: false }, axisLine: { lineStyle: { color: colors.grid } } },
        { type: 'category' as const, data: curve.map((c) => c.date), gridIndex: 1, axisLabel: { color: colors.textDim, fontSize: 9, interval: 39 }, axisLine: { lineStyle: { color: colors.grid } } },
      ],
      yAxis: [
        { type: 'value' as const, gridIndex: 0, scale: true, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim, fontSize: 9 } },
        { type: 'value' as const, gridIndex: 1, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim, fontSize: 9, formatter: '{value}%' } },
      ],
      series: [
        { name: 'NAV', type: 'line' as const, data: curve.map((c) => c.nav), smooth: true, symbol: 'none', xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 1.5, color: colors.accent } },
        { name: 'Benchmark', type: 'line' as const, data: curve.map((c) => c.benchmark), smooth: true, symbol: 'none', xAxisIndex: 0, yAxisIndex: 0, lineStyle: { width: 1.1, color: colors.textDim, type: 'dashed' as const } },
        { name: 'Drawdown', type: 'line' as const, data: curve.map((c) => c.drawdown), smooth: true, symbol: 'none', xAxisIndex: 1, yAxisIndex: 1, areaStyle: { color: `${colors.down}33` }, lineStyle: { width: 1, color: colors.down } },
      ],
    }),
    [curve, colors],
  )

  if (!bt) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.backtestMissing')} · {backtestId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/backtests')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  const reproduce = async () => {
    setBusy(true)
    try {
      const result = await reproduceBacktest(bt.id)
      message.success(t('common.success'))
      navigate(`/backtests/${result.backtestId}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const orderColumns: ColumnsType<BacktestOrder> = [
    { title: t('common.time'), width: 110, render: (_v, row) => <span className="qa-mono qa-small">{row.date}</span> },
    {
      title: t('common.name'),
      render: (_v, row) => {
        const ins = db.instruments.find((i) => i.id === row.instrumentId)
        return <a className="qa-link" onClick={() => navigate(`/stocks/${row.instrumentId}`)}>{ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : row.instrumentId}</a>
      },
    },
    { title: t('paper.side'), width: 70, render: (_v, row) => <Tag color={row.side === 'buy' ? 'red' : 'green'} bordered={false}>{row.side.toUpperCase()}</Tag> },
    { title: t('paper.qty'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.qty, 0)}</span> },
    { title: t('common.price'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.price, 2)}</span> },
    { title: t('paper.fee'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.fee, 2)}</span> },
    { title: t('common.status'), width: 110, render: (_v, row) => <StatusTag status={row.status === 'filled' ? 'succeeded' : row.status === 'partial' ? 'partial' : 'failed'} text={row.status} /> },
    { title: t('common.reason'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{row.rejectReason ?? '—'}</span> },
  ]

  const metrics = bt.metrics
  const rejected = bt.orders.filter((o) => o.status === 'rejected').length
  const filled = bt.orders.filter((o) => o.status !== 'rejected').length
  const totalFee = bt.orders.reduce((sum, o) => sum + o.fee + o.slippage, 0)

  return (
    <>
      <PageHeader
        title={`${t('backtest.title')} · ${bt.id}`}
        desc={bt.name}
        actions={
          <>
            <Button size="small" icon={<CopyOutlined />} disabled={!canRun || bt.status !== 'succeeded'} loading={busy} onClick={reproduce} data-testid="button-reproduce">
              {t('backtest.reproduce')}
            </Button>
            <Button size="small" icon={<SwapOutlined />} onClick={() => navigate(`/backtests/compare?ids=${bt.id}`)}>
              {t('backtest.compare')}
            </Button>
            <Button size="small" onClick={() => navigate('/backtests')}>
              {t('common.back')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            {bt.status === 'failed' ? <Alert type="error" showIcon message={t('backtest.failedHint')} description={task?.failureCode} data-testid="alert-backtest-failed" /> : null}
            {bt.mode === 'exploratory' ? <Alert type="warning" showIcon message={t('backtest.modeWarning')} /> : null}

            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('common.status'), value: <StatusTag status={bt.status} text={t(`taskStatus.${bt.status}` as never)} /> },
                  {
                    label: t('backtest.mode'),
                    value: <StatusTag status={bt.mode} text={bt.mode === 'strict' ? t('backtest.strictBadge') : t('backtest.exploratoryBadge')} />,
                  },
                  { label: t('backtest.strategyVersion'), value: <span className="qa-mono">{strategy?.name} v{bt.strategyVersion}</span> },
                  { label: t('common.dataset'), value: <span className="qa-mono">{bt.datasetId}</span> },
                  { label: t('common.period'), value: <span className="qa-mono qa-small">{bt.start} → {bt.end}</span> },
                  { label: t('common.benchmark'), value: <span className="qa-mono">{bt.benchmark}</span> },
                  { label: t('backtest.fee'), value: <span className="qa-mono">{bt.feeBps} bps</span> },
                  { label: t('backtest.slippage'), value: <span className="qa-mono">{bt.slippageBps} bps</span> },
                  { label: t('common.cash'), value: <span className="qa-mono">{fmtCompact(bt.initialCash)}</span> },
                  { label: t('common.task'), value: task ? <a className="qa-link" onClick={() => navigate(`/tasks/${task.id}`)}>{task.id}</a> : '—' },
                  { label: t('common.createdAt'), value: <span className="qa-mono qa-small">{fmtDateTime(bt.createdAt, locale)}</span> },
                  { label: 'seed', value: <span className="qa-mono">{bt.seed}</span> },
                ]}
              />
            </Panel>

            {metrics ? (
              <>
                <div className="qa-kpi-row">
                  <KpiCard label={t('backtest.annualReturn')} value={fmtPct(metrics.annualReturn)} tone={metrics.annualReturn >= 0 ? 'up' : 'down'} foot={`${dirGlyph(metrics.annualReturn)} vs ${t('backtest.benchmarkReturn')} ${fmtPct(metrics.benchmarkReturn)}`} />
                  <KpiCard label={t('backtest.maxDrawdown')} value={fmtPct(metrics.maxDrawdown)} tone="down" />
                  <KpiCard label={t('backtest.sharpe')} value={fmtNum(metrics.sharpe, 2)} />
                  <KpiCard label={t('backtest.calmar')} value={fmtNum(metrics.calmar, 2)} />
                  <KpiCard label={t('backtest.winRate')} value={fmtPct(metrics.winRate, 1, false)} />
                  <KpiCard label={t('backtest.turnover')} value={fmtNum(metrics.turnover, 2)} />
                  <KpiCard label={t('backtest.alpha')} value={fmtPct(metrics.alpha)} tone={metrics.alpha >= 0 ? 'up' : 'down'} foot={`beta ${fmtNum(metrics.beta, 2)}`} />
                  <KpiCard label={t('backtest.trades')} value={metrics.trades} foot={`${t('backtest.fillRate')} ${((filled / Math.max(1, bt.orders.length)) * 100).toFixed(0)}%`} />
                </div>

                <Panel title={t('backtest.equity')} extra={<span className="qa-dim qa-small">{t('backtest.drawdown')}</span>}>
                  <EChart option={equityOption} height={286} testId="chart-equity" />
                  <div className="qa-chart-foot">
                    <span>NAV / Benchmark / Drawdown · seed {bt.seed}</span>
                    <span>{t('common.demo')}</span>
                  </div>
                </Panel>
              </>
            ) : (
              <Alert type="info" showIcon message={t('backtest.noMetrics')} />
            )}

            <div className="qa-grid-2">
              <Panel title={t('backtest.limitations')}>
                <ul className="qa-small qa-muted" style={{ margin: 0, paddingLeft: 16, lineHeight: 1.9 }}>
                  {(locale === 'zh-CN' ? bt.limitationsZh : bt.limitationsEn).map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
                <div className="qa-dim qa-small qa-mt8">
                  {t('backtest.fees')}: {fmtNum(totalFee, 2)} · {t('backtest.rejects')}: {rejected}
                </div>
              </Panel>
              <Panel title={t('backtest.metrics')}>
                {metrics ? (
                  <FieldGrid
                    items={[
                      { label: t('backtest.volatility'), value: <span className="qa-mono">{fmtPct(metrics.volatility, 2, false)}</span> },
                      { label: t('backtest.alpha'), value: <span className={`qa-mono ${signedClass(metrics.alpha)}`}>{fmtPct(metrics.alpha)}</span> },
                      { label: t('backtest.beta'), value: <span className="qa-mono">{fmtNum(metrics.beta, 2)}</span> },
                      { label: t('backtest.fillRate'), value: <span className="qa-mono">{((filled / Math.max(1, bt.orders.length)) * 100).toFixed(1)}%</span> },
                    ]}
                  />
                ) : (
                  <div className="qa-muted qa-small">{t('backtest.noMetrics')}</div>
                )}
              </Panel>
            </div>

            <Panel title={t('backtest.orders')} flush>
              <DataTable rowKey="id" columns={orderColumns} dataSource={bt.orders} testId="table-backtest-orders" pagination={{ pageSize: 8 }} />
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

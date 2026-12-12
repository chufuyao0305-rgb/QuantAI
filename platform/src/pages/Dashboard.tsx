import { useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Progress, Table, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ArrowRightOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { dashboardSnapshot } from '@/mock/derive'
import type { Instrument, Quote, Report, Task } from '@/mock/types'
import { AsyncBoundary, CostBar, KpiCard, PageHeader, Panel, StatusTag, usePageLoad } from '@/components/common'
import { EChart, useChartColors } from '@/components/charts'
import { DataTable } from '@/components/table'
import { dirGlyph, fmtCompact, fmtDateTime, fmtNum, fmtPct, fmtUsd, signedClass, timeAgo } from '@/utils/format'

export default function Dashboard() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const colors = useChartColors()

  const snap = useMemo(() => dashboardSnapshot(db), [db])

  const watchRows = useMemo(() => {
    const ids = db.watchlistGroups.flatMap((g) => g.instrumentIds)
    return Array.from(new Set(ids))
      .map((id) => ({
        instrument: db.instruments.find((i) => i.id === id),
        quote: db.quotes.find((q) => q.instrumentId === id),
        group: db.watchlistGroups.find((g) => g.instrumentIds.includes(id)),
      }))
      .filter((row) => row.instrument && row.quote)
      .slice(0, 8)
  }, [db])

  const watchColumns: ColumnsType<{ instrument?: Instrument; quote?: Quote; group?: { name: string } }> = [
    {
      title: t('common.name'),
      dataIndex: ['instrument', 'nameZh'],
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>
            {locale === 'zh-CN' ? row.instrument?.nameZh : row.instrument?.nameEn}
          </div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.instrument?.symbol} · {row.group?.name}
          </div>
        </div>
      ),
    },
    {
      title: t('common.price'),
      align: 'right',
      render: (_v, row) => (
        <div className={`qa-num ${signedClass(row.quote?.changePct)}`}>
          <div>{fmtNum(row.quote?.price, 2)}</div>
          <div style={{ fontSize: 10.5 }}>
            {dirGlyph(row.quote?.changePct)} {fmtPct(row.quote?.changePct)}
          </div>
        </div>
      ),
    },
    {
      title: t('common.turnover'),
      align: 'right',
      render: (_v, row) => <span className="qa-num">{fmtPct(row.quote?.turnoverRate, 2, false)}</span>,
      responsive: ['md'],
    },
  ]

  const reportColumns: ColumnsType<Report> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <a className="qa-link" onClick={() => navigate(`/reports/${row.id}`)}>
          {locale === 'zh-CN' ? row.titleZh : row.titleEn}
        </a>
      ),
    },
    {
      title: t('common.status'),
      width: 90,
      render: (_v, row) => <StatusTag status={row.status} text={row.status === 'published' ? t('reports.published') : t('reports.draft')} />,
    },
    {
      title: t('common.asOf'),
      width: 110,
      render: (_v, row) => <span className="qa-mono qa-small">{row.asOf}</span>,
    },
  ]

  const taskColumns: ColumnsType<Task> = [
    {
      title: t('tasks.titleLabel'),
      render: (_v, row) => (
        <a className="qa-link" onClick={() => navigate(`/tasks/${row.id}`)}>
          {locale === 'zh-CN' ? row.titleZh : row.titleEn}
        </a>
      ),
    },
    {
      title: t('common.status'),
      width: 100,
      render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} />,
    },
    {
      title: t('common.progress'),
      width: 110,
      render: (_v, row) => (
        <Progress percent={row.progress} size="small" showInfo={false} strokeColor="var(--qa-accent)" />
      ),
    },
  ]

  const breadth = useMemo(() => {
    const cn = db.quotes.filter((q) => q.instrumentId.startsWith('CN:'))
    const up = cn.filter((q) => q.changePct > 0).length
    const down = cn.filter((q) => q.changePct < 0).length
    const flat = cn.length - up - down
    return { up, down, flat }
  }, [db])

  const breadthOption = useMemo(
    () => ({
      grid: { left: 8, right: 12, top: 16, bottom: 8, containLabel: true },
      tooltip: { trigger: 'axis' as const },
      xAxis: {
        type: 'category' as const,
        data: [t('dashboard.marketBreadth')],
        axisLine: { lineStyle: { color: colors.grid } },
        axisLabel: { color: colors.textDim },
      },
      yAxis: { type: 'value' as const, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim } },
      series: [
        {
          name: t('common.change'),
          type: 'bar' as const,
          stack: 'b',
          barWidth: 46,
          label: { show: true, color: '#fff', fontSize: 11, formatter: '{c}' },
          data: [{ value: breadth.up, itemStyle: { color: colors.up } }],
        },
        {
          type: 'bar' as const,
          stack: 'b',
          label: { show: true, color: '#fff', fontSize: 11, formatter: '{c}' },
          data: [{ value: breadth.flat, itemStyle: { color: colors.flat } }],
        },
        {
          type: 'bar' as const,
          stack: 'b',
          label: { show: true, color: '#fff', fontSize: 11, formatter: '{c}' },
          data: [{ value: breadth.down, itemStyle: { color: colors.down } }],
        },
      ],
    }),
    [breadth, colors, t],
  )

  const qualityIssues = db.dataQuality.filter((q) => q.status !== 'pass')

  return (
    <>
      <PageHeader
        title={t('dashboard.title')}
        desc={t('dashboard.desc')}
        actions={
          <>
            <Button size="small" onClick={() => navigate('/screening/rules')}>
              {t('dashboard.goScreen')}
            </Button>
            <Button size="small" onClick={() => navigate('/ai-research/new')}>
              {t('dashboard.goAnalysis')}
            </Button>
            <Button size="small" type="primary" onClick={() => navigate('/backtests/new')}>
              {t('dashboard.goBacktest')}
            </Button>
          </>
        }
      />
      <AsyncBoundary state={load}>
        {() => (
          <>
            <div className="qa-kpi-row">
              <KpiCard
                label={t('dashboard.watchlistValue')}
                value={fmtCompact(snap.totalMarketValue)}
                foot={<span>{t('common.asOf')} 2026-12-12 15:00</span>}
                testId="kpi-watch-value"
              />
              <KpiCard
                label={t('dashboard.todayPnl')}
                value={`${fmtNum(snap.todayPnl, 0)}`}
                tone={Math.sign(snap.todayPnl) > 0 ? 'up' : 'down'}
                foot={<span className={signedClass(snap.todayPnlPct)}>{dirGlyph(snap.todayPnlPct)} {fmtPct(snap.todayPnlPct)}</span>}
                testId="kpi-pnl"
              />
              <KpiCard
                label={t('dashboard.activeTasks')}
                value={snap.activeTasks}
                foot={
                  <a className="qa-link" onClick={() => navigate('/tasks')}>
                    {t('dashboard.jumpTask')} <ArrowRightOutlined />
                  </a>
                }
                testId="kpi-active-tasks"
              />
              <KpiCard
                label={t('dashboard.monthlyCost')}
                value={fmtUsd(snap.monthlyCostUsd)}
                foot={
                  <span>
                    {t('dashboard.budgetLeft')} {fmtUsd(snap.monthlyBudgetUsd - snap.monthlyCostUsd - snap.reservedUsd)}
                  </span>
                }
                testId="kpi-cost"
              />
              <KpiCard
                label={t('dashboard.qualityIssues')}
                value={snap.dataQualityIssues}
                foot={
                  <a className="qa-link" onClick={() => navigate('/data/syncs')}>
                    {t('dashboard.jumpData')} <ArrowRightOutlined />
                  </a>
                }
                testId="kpi-quality"
              />
              <KpiCard
                label={t('dashboard.alertUnread')}
                value={snap.alertUnread}
                foot={
                  <a className="qa-link" onClick={() => navigate('/alerts/history')}>
                    {t('dashboard.jumpAlerts')} <ArrowRightOutlined />
                  </a>
                }
                testId="kpi-alerts"
              />
              <KpiCard label={t('dashboard.portfolioNav')} value={fmtCompact(snap.portfolioNav)} foot={t('dashboard.riskSummary')} testId="kpi-nav" />
            </div>

            <div className="qa-grid-2" style={{ marginBottom: 12 }}>
              <Panel
                title={t('dashboard.watchlist')}
                extra={
                  <Button size="small" type="link" onClick={() => navigate('/market/watchlists')}>
                    {t('common.detail')}
                  </Button>
                }
                flush
              >
                {watchRows.length ? (
                  <Table
                    size="small"
                    rowKey={(row) => row.instrument?.id ?? Math.random().toString()}
                    pagination={false}
                    columns={watchColumns}
                    dataSource={watchRows}
                    onRow={(row) => ({ onClick: () => navigate(`/stocks/${row.instrument?.id}`), className: 'clickable' })}
                  />
                ) : (
                  <div className="qa-dim" style={{ padding: 16 }}>
                    {t('common.empty')}
                  </div>
                )}
              </Panel>

              <Panel title={t('dashboard.marketBreadth')} extra={<span className="qa-dim qa-small">{t('dashboard.marketBreadthHint')}</span>}>
                <EChart option={breadthOption} height={168} testId="chart-breadth" />
                <div className="qa-chart-foot">
                  <span>A 股演示样本 {db.quotes.filter((q) => q.instrumentId.startsWith('CN:')).length} 只</span>
                  <span>{t('common.demo')}</span>
                </div>
                <div className="qa-flex" style={{ marginTop: 8, gap: 12 }}>
                  <span className="up qa-small">↑ {breadth.up}</span>
                  <span className="flat qa-small">→ {breadth.flat}</span>
                  <span className="down qa-small">↓ {breadth.down}</span>
                </div>
              </Panel>
            </div>

            <div className="qa-grid-2" style={{ marginBottom: 12 }}>
              <Panel title={t('dashboard.latestReports')} flush extra={<Button size="small" type="link" onClick={() => navigate('/reports')}>{t('common.detail')}</Button>}>
                <DataTable
                  size="small"
                  rowKey="id"
                  columns={reportColumns}
                  dataSource={db.reports.slice(0, 4)}
                  pagination={false}
                  testId="table-latest-reports"
                  emptyText={t('dashboard.noReports')}
                />
              </Panel>
              <Panel title={t('dashboard.recentTasks')} flush extra={<Button size="small" type="link" onClick={() => navigate('/tasks')}>{t('dashboard.jumpTask')}</Button>}>
                <DataTable
                  size="small"
                  rowKey="id"
                  columns={taskColumns}
                  dataSource={db.tasks.slice(0, 5)}
                  pagination={false}
                  testId="table-recent-tasks"
                />
              </Panel>
            </div>

            <div className="qa-grid-2">
              <Panel title={t('dashboard.dataHealth')} flush>
                <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {db.health.map((h) => (
                    <div key={h.id} className="qa-flex-between">
                      <div className="qa-flex" style={{ minWidth: 0 }}>
                        <span className={`qa-dot ${h.status === 'ok' ? 'live' : h.status === 'degraded' ? 'warn' : 'err'}`} />
                        <span className="qa-small">{h.name}</span>
                      </div>
                      <div className="qa-flex" style={{ gap: 8 }}>
                        <span className="qa-dim qa-small">{h.detail}</span>
                        <StatusTag status={h.status} text={t(`settings.${h.status === 'ok' ? 'ok' : h.status}` as never)} />
                      </div>
                    </div>
                  ))}
                </div>
              </Panel>

              <Panel title={t('dashboard.riskSummary')} extra={<span className="qa-dim qa-small">{t('dashboard.costRatio')}</span>}>
                <CostBar used={snap.monthlyCostUsd} reserved={snap.reservedUsd} limit={snap.monthlyBudgetUsd} />
                <div className="qa-mt12 qa-col">
                  {qualityIssues.map((q) => (
                    <div key={q.id} className="qa-flex-between">
                      <div className="qa-flex">
                        <Tag color={q.status === 'fail' ? 'red' : 'orange'} bordered={false}>
                          {t(`data.${q.status}` as never)}
                        </Tag>
                        <span className="qa-small">{q.metric}</span>
                      </div>
                      <span className="qa-small qa-mono">
                        {q.value} / {q.threshold}
                      </span>
                    </div>
                  ))}
                  <div className="qa-flex-between">
                    <span className="qa-small qa-muted">{t('dashboard.failedTasks')}</span>
                    <span className="qa-small">
                      {snap.failedTasks} · {fmtDateTime('2026-12-12T15:00:00+08:00', locale)}
                    </span>
                  </div>
                  <div className="qa-flex-between">
                    <span className="qa-small qa-muted">{t('dashboard.portfolioNav')}</span>
                    <span className="qa-small qa-mono">{fmtCompact(snap.portfolioNav)}</span>
                  </div>
                  <div className="qa-flex-between">
                    <span className="qa-small qa-muted">{t('dashboard.todayPnl')}</span>
                    <span className={`qa-small qa-mono ${signedClass(snap.todayPnl)}`}>
                      {dirGlyph(snap.todayPnl)} {fmtNum(snap.todayPnl, 0)}
                    </span>
                  </div>
                  <div className="qa-dim qa-small">最近更新：{timeAgo(db.tasks[0]?.createdAt, locale)}</div>
                </div>
              </Panel>
            </div>
          </>
        )}
      </AsyncBoundary>
    </>
  )
}

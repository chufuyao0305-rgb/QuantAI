import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button, Modal, Radio, Select, Tabs, Tag, message } from 'antd'
import { PlusOutlined, RobotOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { addToWatchlist } from '@/mock/api'
import { alertsFor, barsFor, fundamentalsFor, newsFor, positionsOf, predictionFor, researchLinksFor, signalsFor } from '@/mock/derive'
import type { Bar, FundamentalRow } from '@/mock/types'
import {
  AsyncBoundary,
  FieldGrid,
  PageHeader,
  Panel,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { EChart, PriceChart, useChartColors } from '@/components/charts'
import { dirGlyph, fmtCompact, fmtInt, fmtNum, fmtPct, fmtDateTime, signedClass } from '@/utils/format'

export default function StockDetail() {
  const { t } = useTranslation()
  const { instrumentId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([instrumentId])
  const { canRun } = usePermission()
  const [adj, setAdj] = useState<'raw' | 'forward' | 'backward'>('forward')
  const [watchOpen, setWatchOpen] = useState(false)
  const [groupId, setGroupId] = useState(db.watchlistGroups[0]?.id ?? '')
  const colors = useChartColors()

  const instrument = db.instruments.find((i) => i.id === instrumentId)
  const quote = db.quotes.find((q) => q.instrumentId === instrumentId)

  const bars = useMemo<Bar[]>(() => {
    const raw = barsFor(db, instrumentId, 240)
    const factor = adj === 'forward' ? 1 : adj === 'backward' ? 1.12 : 0.94
    return raw.map((b) => ({
      ...b,
      open: Number((b.open * factor).toFixed(2)),
      high: Number((b.high * factor).toFixed(2)),
      low: Number((b.low * factor).toFixed(2)),
      close: Number((b.close * factor).toFixed(2)),
    }))
  }, [db, instrumentId, adj])

  const fundamentals = useMemo(() => (instrument ? fundamentalsFor(db, instrument.id) : []), [db, instrument])
  const analyses = db.analyses.filter((a) => a.instrumentIds.includes(instrumentId))
  const reports = db.reports.filter((r) => r.instrumentIds.includes(instrumentId))
  const signals = useMemo(() => signalsFor(db, instrumentId), [db, instrumentId])
  const prediction = predictionFor(db, instrumentId)
  const news = newsFor(db, instrumentId)
  const alerts = alertsFor(db, instrumentId)
  const holdings = positionsOf(db, instrumentId)
  const links = researchLinksFor(db, instrumentId)

  const signalOption = useMemo(
    () => ({
      grid: { left: 8, right: 12, top: 18, bottom: 8, containLabel: true },
      tooltip: { trigger: 'axis' as const },
      legend: { top: 0, textStyle: { color: colors.text, fontSize: 10 }, itemWidth: 10, itemHeight: 6 },
      xAxis: {
        type: 'category' as const,
        data: signals.map((s) => s.date),
        axisLine: { lineStyle: { color: colors.grid } },
        axisLabel: { color: colors.textDim, fontSize: 9, interval: 29 },
      },
      yAxis: { type: 'value' as const, min: 0, max: 100, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim, fontSize: 9 } },
      series: [
        { name: 'model score', type: 'line' as const, data: signals.map((s) => s.score), smooth: true, symbol: 'none', lineStyle: { width: 1.6, color: colors.accent } },
        { name: 'factor', type: 'line' as const, data: signals.map((s) => s.factor), smooth: true, symbol: 'none', lineStyle: { width: 1.2, color: colors.textDim, type: 'dashed' as const } },
      ],
    }),
    [signals, colors],
  )

  if (!instrument) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.instrumentMissing')} · {instrumentId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/market/quotes')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  const addWatch = async () => {
    try {
      const result = await addToWatchlist(instrument.id, groupId)
      message.success(result.duplicated ? t('market.duplicated') : t('market.added'))
      setWatchOpen(false)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    }
  }

  const header = (
    <div className="qa-panel" style={{ padding: '12px 14px', marginBottom: 12 }}>
      <div className="qa-flex-between" style={{ alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
        <div style={{ minWidth: 0 }}>
          <div className="qa-flex" style={{ gap: 8, flexWrap: 'wrap' }}>
            <span style={{ fontSize: 20, fontWeight: 700 }} data-testid="stock-name">
              {locale === 'zh-CN' ? instrument.nameZh : instrument.nameEn}
            </span>
            <span className="qa-mono qa-muted">{instrument.symbol}</span>
            <span className="qa-dim qa-small">
              {instrument.exchange} · {instrument.currency} · {instrument.board}
            </span>
            <StatusTag status={instrument.status} text={t(`market.${instrument.status}` as never)} />
          </div>
          <div className="qa-flex" style={{ gap: 12, marginTop: 6, alignItems: 'baseline' }}>
            <span className={`qa-mono ${signedClass(quote?.changePct)}`} style={{ fontSize: 22, fontWeight: 700 }} data-testid="stock-price">
              {fmtNum(quote?.price, 2)}
            </span>
            <span className={`qa-mono ${signedClass(quote?.changePct)}`}>
              {dirGlyph(quote?.changePct)} {fmtNum(quote?.change, 2)} ({fmtPct(quote?.changePct)})
            </span>
            <span className="qa-dim qa-small">
              {t('common.asOf')} {fmtDateTime(quote?.asOf, locale)} · {quote?.source} · {quote?.delaySec}s
            </span>
          </div>
        </div>
        <div className="qa-page-actions">
          <Select
            size="small"
            style={{ width: 160 }}
            value={groupId}
            onChange={setGroupId}
            options={db.watchlistGroups.map((g) => ({ value: g.id, label: g.name }))}
            data-testid="select-detail-group"
          />
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setWatchOpen(true)} data-testid="button-detail-add-watch">
            {t('stock.addWatch')}
          </Button>
          <Button
            size="small"
            type="primary"
            icon={<RobotOutlined />}
            disabled={!canRun}
            onClick={() => navigate(`/ai-research/new?instruments=${instrument.id}&from=stock`)}
            data-testid="button-detail-analyze"
          >
            {t('stock.analyze')}
          </Button>
        </div>
      </div>
      <div className="qa-field-grid qa-mt12">
        <div className="qa-field">
          <div className="qa-field-label">{t('stock.listedAt')}</div>
          <div className="qa-field-value qa-mono">{instrument.listedAt}</div>
        </div>
        <div className="qa-field">
          <div className="qa-field-label">{t('stock.lotSize')}</div>
          <div className="qa-field-value qa-mono">{instrument.lotSize}</div>
        </div>
        <div className="qa-field">
          <div className="qa-field-label">{t('common.industry')}</div>
          <div className="qa-field-value">{locale === 'zh-CN' ? instrument.industryZh : instrument.industry}</div>
        </div>
        <div className="qa-field">
          <div className="qa-field-label">{t('common.marketCap')}</div>
          <div className="qa-field-value qa-mono">{fmtCompact(quote?.marketCap)}</div>
        </div>
        <div className="qa-field">
          <div className="qa-field-label">{t('common.pe')} / {t('common.pb')}</div>
          <div className="qa-field-value qa-mono">
            {fmtNum(quote?.pe, 1)} / {fmtNum(quote?.pb, 2)}
          </div>
        </div>
        <div className="qa-field">
          <div className="qa-field-label">{t('stock.priceLimit')}</div>
          <div className="qa-field-value qa-mono">
            {fmtNum((quote?.prevClose ?? 0) * 1.1, 2)} / {fmtNum((quote?.prevClose ?? 0) * 0.9, 2)}
          </div>
        </div>
      </div>
    </div>
  )

  const quoteTab = (
    <div className="qa-col">
      <Panel
        title={t('stock.bars')}
        extra={
          <div className="qa-flex">
            <Radio.Group size="small" value={adj} onChange={(e) => setAdj(e.target.value)} data-testid="radio-adj">
              <Radio.Button value="raw">{t('stock.adjRaw')}</Radio.Button>
              <Radio.Button value="forward">{t('stock.adjForward')}</Radio.Button>
              <Radio.Button value="backward">{t('stock.adjBackward')}</Radio.Button>
            </Radio.Group>
            <span className="qa-dim qa-small">{t('market.bars60')}</span>
          </div>
        }
      >
        <PriceChart bars={bars} height={320} testId="chart-price" />
        <div className="qa-chart-foot">
          <span>{t('stock.barsFoot')}</span>
          <span>
            {t('stock.adj')}: {adj === 'raw' ? t('stock.adjRaw') : adj === 'forward' ? t('stock.adjForward') : t('stock.adjBackward')}
          </span>
        </div>
      </Panel>
      <div className="qa-grid-2">
        <Panel title={t('common.period') + ' · 60D'}>
          <FieldGrid
            items={[
              { label: 'Open', value: <span className="qa-mono">{fmtNum(quote?.open, 2)}</span> },
              { label: 'High', value: <span className="qa-mono">{fmtNum(quote?.high, 2)}</span> },
              { label: 'Low', value: <span className="qa-mono">{fmtNum(quote?.low, 2)}</span> },
              { label: 'Prev close', value: <span className="qa-mono">{fmtNum(quote?.prevClose, 2)}</span> },
              { label: t('common.volume'), value: <span className="qa-mono">{fmtCompact(quote?.volume)}</span> },
              { label: t('common.amount'), value: <span className="qa-mono">{fmtCompact(quote?.amount)}</span> },
              { label: t('common.turnover'), value: <span className="qa-mono">{fmtPct(quote?.turnoverRate, 2, false)}</span> },
              { label: t('common.changePct'), value: <span className={`qa-mono ${signedClass(quote?.changePct)}`}>{fmtPct(quote?.changePct)}</span> },
            ]}
          />
        </Panel>
        <Panel title={t('stock.fundamental')} extra={<span className="qa-dim qa-small">{t('stock.missingHint')}</span>}>
          <div className="qa-small qa-muted">2026Q3</div>
          <FieldGrid
            items={[
              { label: t('financial.revenue'), value: <span className="qa-mono">{fmtCompact(fundamentals.at(-1)?.revenue)}</span> },
              { label: t('financial.netProfit'), value: <span className="qa-mono">{fmtCompact(fundamentals.at(-1)?.netProfit)}</span> },
              { label: 'ROE', value: <span className="qa-mono">{fmtPct(fundamentals.at(-1)?.roe, 2, false)}</span> },
              { label: t('financial.grossMargin'), value: <span className="qa-mono">{fmtPct(fundamentals.at(-1)?.grossMargin, 2, false)}</span> },
              { label: 'EPS', value: <span className="qa-mono">{fmtNum(fundamentals.at(-1)?.eps, 2)}</span> },
              { label: t('financial.debtRatio'), value: <span className="qa-mono">{fmtPct(fundamentals.at(-1)?.debtRatio, 2, false)}</span> },
            ]}
          />
        </Panel>
      </div>
    </div>
  )

  const fundamentalTab = (
    <Panel title={t('stock.fundamental')} extra={<span className="qa-dim qa-small">{t('stock.missingHint')}</span>} flush>
      <DataTable<FundamentalRow>
        rowKey="period"
        testId="table-fundamentals"
        pagination={false}
        dataSource={fundamentals}
        columns={[
          { title: t('common.period'), dataIndex: 'period', width: 100 },
          { title: t('stock.disclosedAt'), dataIndex: 'disclosedAt', width: 120, render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
          { title: t('stock.availableAt'), dataIndex: 'availableAt', width: 120, render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
          {
            title: t('financial.revenue'),
            align: 'right',
            render: (_v, row) => (row.revenue ? <span className="qa-num">{fmtCompact(row.revenue)}</span> : <span className="qa-dim">{t('stock.missing')}</span>),
          },
          {
            title: t('financial.netProfit'),
            align: 'right',
            render: (_v, row) => (row.netProfit ? <span className="qa-num">{fmtCompact(row.netProfit)}</span> : <span className="qa-dim">{t('stock.missing')}</span>),
          },
          {
            title: 'ROE',
            align: 'right',
            render: (_v, row) => (row.roe ? <span className="qa-num">{fmtPct(row.roe, 2, false)}</span> : <span className="qa-dim">{t('stock.missing')}</span>),
          },
          {
            title: t('financial.grossMargin'),
            align: 'right',
            render: (_v, row) => (row.grossMargin ? <span className="qa-num">{fmtPct(row.grossMargin, 2, false)}</span> : <span className="qa-dim">{t('stock.missing')}</span>),
          },
          { title: t('stock.revision'), dataIndex: 'revision', width: 100, render: (v: string) => <Tag bordered={false}>{v}</Tag> },
        ]}
      />
    </Panel>
  )

  const aiTab = (
    <div className="qa-col">
      <Panel
        title={t('stock.aiSummary')}
        extra={
          <Button size="small" disabled={!canRun} onClick={() => navigate(`/ai-research/new?instruments=${instrument.id}&from=stock`)}>
            {t('stock.newAnalysis')}
          </Button>
        }
      >
        {analyses.length === 0 ? (
          <div className="qa-muted qa-small">{t('stock.noAnalysis')}</div>
        ) : (
          <DataTable
            rowKey="id"
            pagination={false}
            testId="table-stock-analyses"
            columns={[
              { title: t('common.code'), dataIndex: 'id', width: 90, render: (v: string) => <a className="qa-link" onClick={() => navigate(`/ai-research/runs/${v}`)}>{v}</a> },
              { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} /> },
              { title: t('common.asOf'), dataIndex: 'asOf', width: 110, render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
              { title: t('ai.cost'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">${row.costUsd.toFixed(2)}</span> },
              {
                title: t('common.report'),
                render: (_v, row) =>
                  row.reportId ? <a className="qa-link" onClick={() => navigate(`/reports/${row.reportId}`)}>{row.reportId}</a> : <span className="qa-dim qa-small">{t('ai.noReport')}</span>,
              },
            ]}
            dataSource={analyses}
          />
        )}
        {reports.length ? (
          <div style={{ marginTop: 10 }}>
            <div className="qa-small qa-muted qa-mb8">{t('nav.reports')}</div>
            {reports.map((r) => (
              <div key={r.id} className="qa-flex-between" style={{ padding: '4px 0' }}>
                <a className="qa-link qa-small" onClick={() => navigate(`/reports/${r.id}`)}>
                  {locale === 'zh-CN' ? r.titleZh : r.titleEn}
                </a>
                <StatusTag status={r.status} text={r.status === 'published' ? t('reports.published') : t('reports.draft')} />
              </div>
            ))}
          </div>
        ) : null}
      </Panel>
    </div>
  )

  const quantTab = (
    <div className="qa-col">
      <Panel title={t('stock.quantSignals')} extra={<span className="qa-dim qa-small">{t('stock.quantHint')}</span>}>
        <EChart option={signalOption} height={240} testId="chart-signals" />
        <div className="qa-chart-foot">
          <span>model score / factor · 120D</span>
          <span>{t('common.demo')}</span>
        </div>
      </Panel>
      <Panel title={t('quant.predictionSignals')}>
        <FieldGrid
          items={[
            { label: t('quant.score'), value: <span className="qa-mono">{prediction ? fmtNum(prediction.score, 1) : '—'}</span> },
            { label: t('quant.rank'), value: <span className="qa-mono">{prediction ? prediction.rank : '—'}</span> },
            { label: t('quant.percentile'), value: <span className="qa-mono">{prediction ? `${prediction.quantile}%` : '—'}</span> },
            { label: t('common.model'), value: <span className="qa-mono">{db.predictions[0]?.modelId ?? '—'}</span> },
            { label: t('common.asOf'), value: <span className="qa-mono">{db.predictions[0]?.asOf ?? '—'}</span> },
            { label: t('common.quality'), value: <span className="qa-mono">{fmtNum(db.datasets[0]?.quality, 1)}</span> },
          ]}
        />
      </Panel>
    </div>
  )

  const newsTab = (
    <div className="qa-grid-2">
      <Panel title={t('stock.news')} flush>
        {news.length === 0 ? (
          <div className="qa-dim qa-small" style={{ padding: 16 }}>
            {t('common.empty')}
          </div>
        ) : (
          news.map((n) => (
            <div key={n.id} style={{ padding: '8px 12px', borderBottom: '1px solid var(--qa-border)' }}>
              <div className="qa-small" style={{ fontWeight: 600 }}>
                {locale === 'zh-CN' ? n.titleZh : n.titleEn}
              </div>
              <div className="qa-dim" style={{ fontSize: 10.5, marginTop: 2 }}>
                {n.source} · {fmtDateTime(n.publishedAt, locale)} · {n.contentRestricted ? t('stock.restricted') : t('news.openOriginal')}
              </div>
              <div className="qa-small qa-muted" style={{ marginTop: 4 }}>
                {locale === 'zh-CN' ? n.summaryZh : n.summaryEn}
              </div>
            </div>
          ))
        )}
      </Panel>
      <Panel title={t('stock.risk')} flush>
        {alerts.length === 0 ? (
          <div className="qa-dim qa-small" style={{ padding: 16 }}>
            {t('common.empty')}
          </div>
        ) : (
          alerts.map((a) => (
            <div key={a.id} style={{ padding: '8px 12px', borderBottom: '1px solid var(--qa-border)' }}>
              <div className="qa-flex-between">
                <span className="qa-small" style={{ fontWeight: 600 }}>
                  {locale === 'zh-CN' ? a.messageZh : a.messageEn}
                </span>
                <StatusTag status={a.ack ? 'succeeded' : 'running'} text={a.ack ? t('alerts.acked') : t('alerts.unread')} />
              </div>
              <div className="qa-dim" style={{ fontSize: 10.5 }}>
                {fmtDateTime(a.triggeredAt, locale)} · {a.value} / {a.threshold} · {a.notifyResult}
              </div>
            </div>
          ))
        )}
      </Panel>
    </div>
  )

  const researchTab = (
    <div className="qa-grid-2">
      <Panel title={t('stock.holdings')} flush>
        {holdings.length === 0 ? (
          <div className="qa-dim qa-small" style={{ padding: 16 }}>
            {t('common.empty')}
          </div>
        ) : (
          <DataTable
            rowKey={(row) => row.account.id + row.position.instrumentId}
            pagination={false}
            columns={[
              { title: t('paper.accounts'), render: (_v, row) => <a className="qa-link" onClick={() => navigate(`/paper/accounts/${row.account.id}`)}>{row.account.name}</a> },
              { title: t('stock.positionQty'), align: 'right', render: (_v, row) => <span className="qa-num">{fmtInt(row.position.qty)} / {fmtInt(row.position.availableQty)}</span> },
              { title: t('stock.avgCost'), align: 'right', render: (_v, row) => <span className="qa-num">{fmtNum(row.position.avgCost, 2)}</span> },
              { title: t('stock.settlement'), render: (_v, row) => <span className="qa-mono qa-small">{row.position.settlementDate}</span> },
            ]}
            dataSource={holdings}
          />
        )}
      </Panel>
      <Panel title={t('stock.researchLinks')} flush>
        {links.length === 0 ? (
          <div className="qa-dim qa-small" style={{ padding: 16 }}>
            {t('stock.noLinks')}
          </div>
        ) : (
          <div style={{ padding: 8 }}>
            {links.map((link) => (
              <div key={`${link.kind}-${link.id}`} className="qa-flex-between" style={{ padding: '5px 4px' }}>
                <a className="qa-link qa-small" onClick={() => navigate(link.to)}>
                  {locale === 'zh-CN' ? link.labelZh : link.labelEn}
                </a>
                <Tag bordered={false}>{link.kind}</Tag>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  )

  return (
    <>
      <PageHeader
        title={t('nav.stocks')}
        desc={`${instrument.symbol} · ${locale === 'zh-CN' ? instrument.nameZh : instrument.nameEn}`}
        actions={
          <Button size="small" onClick={() => navigate(-1)}>
            {t('common.back')}
          </Button>
        }
      />
      <AsyncBoundary state={load}>
        {() => (
          <>
            {header}
            <Tabs
              defaultActiveKey="quote"
              destroyInactiveTabPane={false}
              data-testid="stock-tabs"
              items={[
                { key: 'quote', label: t('stock.tabs.quote'), children: quoteTab },
                { key: 'fundamental', label: t('stock.tabs.fundamental'), children: fundamentalTab },
                { key: 'ai', label: t('stock.tabs.ai'), children: aiTab },
                { key: 'quant', label: t('stock.tabs.quant'), children: quantTab },
                { key: 'news', label: t('stock.tabs.news'), children: newsTab },
                { key: 'research', label: t('stock.tabs.research'), children: researchTab },
              ]}
            />
          </>
        )}
      </AsyncBoundary>
      <Modal
        open={watchOpen}
        title={t('market.addWatch')}
        onCancel={() => setWatchOpen(false)}
        onOk={addWatch}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <div className="qa-col">
          <div className="qa-small qa-muted">
            {locale === 'zh-CN' ? instrument.nameZh : instrument.nameEn} ({instrument.symbol})
          </div>
          <Select
            style={{ width: '100%' }}
            value={groupId}
            onChange={setGroupId}
            options={db.watchlistGroups.map((g) => ({ value: g.id, label: `${g.name} (${g.instrumentIds.length})` }))}
          />
        </div>
      </Modal>
    </>
  )
}

import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Descriptions, Input, Modal, Select, Space, Spin, Table, Tabs, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ArrowLeftOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'
import { FormalPage, Guard } from './components'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from './kit'
import { DailyPriceChart, useChartColorsFor } from '@/components/price-chart'
import MarketReference from '@/identity/MarketReference'
import { EvidenceDetails } from '@/identity/DailyHistory'
import i18n from './i18n'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

function term(t: (key: string) => string, value: string): string {
  return i18n.exists(value, { ns: 'identity' }) ? t(value) : value
}

function short(value: string | null | undefined, n = 12): string {
  if (!value) return '—'
  return value.length > n ? value.slice(0, n) + '…' : value
}

function BackLink({ to, label }: { to: string; label: string }) {
  return (
    <Link to={to} className="qa-link">
      <ArrowLeftOutlined /> {label}
    </Link>
  )
}

/* ------------------------------------------------------------------ */
/* 综合工作台：原型 KPI + 快速入口 + 服务状态                           */
/* ------------------------------------------------------------------ */

type Summary = { reports: number; backtests: number; screens: number; analyses: number }
type Health = { ready: boolean; checks: Record<string, boolean> }

export function HealthPanel() {
  const { onExpired } = useFormal()
  const { t } = useLabels()
  const [data, setData] = useState<Health>()
  const [error, setError] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let active = true
    setData(undefined)
    setError(false)
    fetch('/api/v1/health/ready')
      .then(async (response) => {
        if (response.status === 401) {
          if (active) onExpired()
          return
        }
        const body = await response.json()
        if (!body.data?.checks) throw new Error('invalid')
        if (active) setData(body.data as Health)
      })
      .catch(() => {
        if (active) setError(true)
      })
    return () => {
      active = false
    }
  }, [revision, onExpired])
  return (
    <Panel
      title={t('healthTitle')}
      extra={
        <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
          {t('reload')}
        </Button>
      }
      testId="dashboard-health"
    >
      <p className="qa-dim formal-note">{t('healthHint')}</p>
      {error && <Alert type="error" message={t('unavailable')} />}
      {data && (
        <>
          <Alert type={data.ready ? 'success' : 'warning'} showIcon message={t(data.ready ? 'healthReady' : 'healthDegraded')} />
          <div className="formal-health-grid">
            {Object.entries(data.checks).map(([key, ok]) => (
              <div key={key} className="formal-health-item">
                <span className="qa-dim">{t('health_' + key)}</span>
                <Tag color={ok ? 'success' : 'error'}>{t(ok ? 'healthUp' : 'healthDown')}</Tag>
              </div>
            ))}
          </div>
        </>
      )}
    </Panel>
  )
}

export function DashboardPage() {
  const { can, role } = useFormal()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const canSummary = can('analyses.submit')
  const canHealth = can('audit.read')
  const summary = useLoad<Summary>(canSummary ? 'research-summary' : null)

  const quick = [
    { to: '/market/quotes', label: tn('nav.marketQuotes') },
    { to: '/screening/rules', label: tn('nav.screeningRules') },
    { to: '/ai-research/new', label: tn('nav.aiNew') },
    { to: '/quant/datasets', label: tn('nav.quantDatasets') },
    { to: '/backtests', label: tn('nav.backtests') },
    { to: '/tasks', label: tn('nav.tasks') },
  ]

  return (
    <FormalPage
      title={tn('nav.dashboard')}
      desc={tf('desc.dashboard')}
      status="live"
      actions={
        <>
          <Button size="small" onClick={() => navigate('/screening/rules')}>
            {tn('nav.screeningRules')}
          </Button>
          <Button size="small" type="primary" onClick={() => navigate('/ai-research/new')}>
            {tn('nav.aiNew')}
          </Button>
        </>
      }
    >
      {canSummary && (
        <Guard perm="analyses.submit">
          <Loadable loading={summary.loading} error={summary.error} reload={summary.reload}>
            {summary.data && (
              <KpiRow>
                <KpiCard label={t('summaryReports')} value={summary.data.reports} testId="kpi-reports" />
                <KpiCard label={t('summaryBacktests')} value={summary.data.backtests} testId="kpi-backtests" />
                <KpiCard label={t('summaryScreens')} value={summary.data.screens} testId="kpi-screens" />
                <KpiCard label={t('summaryAnalyses')} value={summary.data.analyses} testId="kpi-analyses" />
              </KpiRow>
            )}
          </Loadable>
        </Guard>
      )}
      <div className="formal-grid-2">
        <Panel title={tf('ui.quickEntry')}>
          <div className="formal-quick-grid">
            {quick.map((item) => (
              <Link key={item.to} to={item.to} className="formal-quick-card">
                {item.label}
              </Link>
            ))}
          </div>
        </Panel>
        {canHealth ? (
          <HealthPanel />
        ) : (
          <Panel title={t('healthTitle')}>
            <Alert type="info" showIcon message={tf('ui.deniedDesc', { perm: 'audit.read', role })} />
          </Panel>
        )}
      </div>
      {!canSummary && !canHealth && (
        <Panel>
          <Alert type="info" showIcon message={tf('ui.noSections')} />
        </Panel>
      )}
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 市场行情 · 证券目录                                                  */
/* ------------------------------------------------------------------ */

type Mapping = { alias_id: string; provider: string; provider_symbol: string; valid_from: string; valid_to: string }
type Instrument = {
  instrument_id: string
  market: string
  local_symbol: string
  asset_type: string
  currency: string
  status: string
  mappings: Mapping[]
}

export function MarketQuotesPage() {
  const { tn, tf, t } = useLabels()
  const [input, setInput] = useState('')
  const [query, setQuery] = useState('')
  const [market, setMarket] = useState('')
  const path = 'instruments?query=' + encodeURIComponent(query)
  const { data, loading, error, reload } = useLoad<{ items: Instrument[] }>(path)
  const items = data?.items ?? []
  const markets = useMemo(() => Array.from(new Set(items.map((i) => i.market))).sort(), [items])
  const rows = useMemo(() => (market ? items.filter((i) => i.market === market) : items), [items, market])

  const [page, setPage] = useState(1)
  const visibleRows = rows.slice((page - 1) * 20, page * 20)
  const quoteParams = new URLSearchParams(visibleRows.map((row) => ['ids', row.instrument_id]))
  const quotes = useLoad<{ items: Record<string, DailyQuote> }>(
    visibleRows.length ? 'instruments/daily-quotes?' + quoteParams : null,
  )
  const quoteFor = (row: Instrument) => quotes.loading || quotes.error ? undefined : quotes.data?.items[row.instrument_id]
  function search() {
    setPage(1)
    setQuery(input.trim())
  }

  const columns: ColumnsType<Instrument> = [
    {
      title: tf('ui.marketSymbol'),
      dataIndex: 'local_symbol',
      render: (_v, row) => (
        <Link to={'/stocks/' + row.instrument_id} className="qa-link">
          <strong>{row.local_symbol}</strong>
        </Link>
      ),
    },
    { title: tf('ui.marketExchange'), dataIndex: 'market', width: 110 },
    { title: tf('ui.tradeDate'), render: (_, row) => quoteFor(row)?.trade_date ?? '—' },
    { title: tf('ui.close'), align: 'right', render: (_, row) => quoteFor(row)?.close ?? '—' },
    { title: tn('common.changePct'), align: 'right', render: (_, row) => <DailyChange quote={quoteFor(row)} /> },
    { title: tf('ui.volume'), align: 'right', render: (_, row) => quoteFor(row)?.volume_shares ?? '—' },
    { title: tf('ui.turnover'), align: 'right', render: (_, row) => quoteFor(row)?.turnover_amount ?? '—' },
    { title: tf('ui.marketCurrency'), dataIndex: 'currency', width: 90 },
    { title: tf('ui.marketStatus'), dataIndex: 'status', width: 110 },
    {
      title: tf('ui.marketProviders'),
      render: (_v, row) => (
        <span className="qa-dim">{row.mappings.map((m) => m.provider + ':' + m.provider_symbol).join(' · ')}</span>
      ),
    },
    {
      title: tf('ui.actions'),
      width: 90,
      render: (_v, row) => (
        <Link to={'/stocks/' + row.instrument_id} className="qa-link">
          {tf('ui.view')}
        </Link>
      ),
    },
  ]

  return (
    <FormalPage title={`${tn('nav.market')} · ${tn('nav.marketQuotes')}`} desc={tf('desc.marketQuotes')} status="live">
      <Guard perm="snapshots.manage">
        <Alert type="info" showIcon message={tf('ui.marketQuoteHint')} />
        <Panel
          title={tf('ui.instrumentList')}
          extra={
            <span className="qa-dim">
              {tf('ui.instrumentCount', { n: rows.length })}
              <Button size="small" type="link" icon={<ReloadOutlined />} onClick={() => { reload(); quotes.reload() }}>
                {t('reload')}
              </Button>
            </span>
          }
          testId="market-quotes-panel"
        >
          <div className="formal-toolbar">
            <Input
              allowClear
              prefix={<SearchOutlined />}
              placeholder={tf('ui.instrumentSearch')}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onPressEnter={search}
              style={{ maxWidth: 280 }}
              aria-label={tf('ui.instrumentSearch')}
            />
            <Button type="primary" onClick={search}>
              {tf('ui.instrumentSearchBtn')}
            </Button>
            <Select
              value={market}
              onChange={(value) => { setMarket(value); setPage(1) }}
              style={{ width: 160 }}
              aria-label={tf('ui.marketExchange')}
              options={[
                { value: '', label: tf('ui.marketFilterAll') },
                ...markets.map((m) => ({ value: m, label: m })),
              ]}
            />
          </div>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<Instrument>
              className="qa-table"
              rowKey="instrument_id"
              size="small"
              columns={columns}
              loading={visibleRows.length > 0 && quotes.loading}
              scroll={{ x: 1050 }}
              dataSource={rows}
              pagination={{ current: page, pageSize: 20, showSizeChanger: false, hideOnSinglePage: true, onChange: setPage }}
              locale={{ emptyText: tf('ui.empty') }}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 个股详情 · 历史日线                                                  */
/* ------------------------------------------------------------------ */

type BarsResponse = {
  instrument_id: string
  market: string
  local_symbol: string
  snapshot_id: string
  source_id: string
  version: number
  price_basis: string
  currency: string
  coverage?: { start: string; end: string }
  items: {
    trade_date: string
    open: string
    high: string
    low: string
    close: string
    previous_close: string
    volume_shares: string
    turnover_amount: string
  }[]
}

type DailyQuote = BarsResponse['items'][number] & { source_id?: string; currency?: string }

function DailyChange({ quote }: { quote?: DailyQuote }) {
  const close = Number(quote?.close)
  const previous = Number(quote?.previous_close)
  if (!Number.isFinite(close) || !Number.isFinite(previous) || previous <= 0) return <>—</>
  const change = (close / previous - 1) * 100
  return <span className={change > 0 ? 'up' : change < 0 ? 'down' : 'flat'}>
    {new Intl.NumberFormat(undefined, { signDisplay: 'exceptZero', maximumFractionDigits: 2 }).format(change)}%
  </span>
}

type RealtimeQuote = {
  provider_code: string
  trading: boolean
  price: number | null
  previous_close: number
  change: number | null
  change_pct: number | null
  volume_shares: number | null
  amount_cny: number
  as_of: string
  retrieved_at: string
}

function StockRealtime({ instrumentId }: { instrumentId: string }) {
  const { tn, tf, t } = useLabels()
  const quote = useLoad<RealtimeQuote>('instruments/' + instrumentId + '/realtime')
  const data = quote.data
  const pct = data?.change_pct
  const number = new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 2 })
  return <Panel title={tf('ui.realtimeTitle')} testId="stock-realtime"
    extra={<Button size="small" icon={<ReloadOutlined />} loading={quote.loading} onClick={quote.reload}>{t('reload')}</Button>}>
    <Loadable loading={quote.loading && !data} error={quote.error} reload={quote.reload}>
      {data && <>
        <KpiRow>
          <KpiCard label={tf('ui.realtimePrice')} value={data.trading ? data.price : tf('ui.realtimeSuspended')}
            foot={data.provider_code} />
          <KpiCard label={tn('common.changePct')} value={pct == null ? '—' :
            <span className={pct > 0 ? 'up' : pct < 0 ? 'down' : 'flat'}>
              {new Intl.NumberFormat(undefined, { signDisplay: 'exceptZero', maximumFractionDigits: 2 }).format(pct)}%
            </span>} foot={`${tf('ui.preClose')} ${data.previous_close}`} />
          <KpiCard label={tf('ui.volume')} value={data.volume_shares == null ? '—' : number.format(data.volume_shares)} />
          <KpiCard label={tf('ui.turnover')} value={number.format(data.amount_cny)} />
        </KpiRow>
        <p className="qa-dim formal-note">{tf('ui.realtimeNote').replace('{{asOf}}', data.as_of)}</p>
      </>}
    </Loadable>
  </Panel>
}

// Mirrors the server's A-share identity so the page can ask for CN-only evidence without guessing.
const cnSymbolPattern = /^(?:(?:60|68)\d{4}\.SH|(?:00|30)\d{4}\.SZ)$/
export function cnResearchKey(localSymbol: string | undefined): string | null {
  if (!localSymbol || !cnSymbolPattern.test(localSymbol)) return null
  const [code, market] = localSymbol.split('.')
  return `CN:${market}:${code}`
}

type FundamentalItem = {
  kind: string
  report_period: string | null
  disclosed_at: string | null
  disclosure_basis: 'plrq' | 'no_disclosure_date'
}
type FundamentalResponse = {
  instrument_id: string
  research_key: string | null
  reason: string | null
  dataset: { id: string; source_id: string | null; start_date: string | null; end_date: string | null; restrictions: string[] } | null
  items: FundamentalItem[]
}

function StockFundamentals({ instrumentId, ready }: { instrumentId: string; ready: boolean }) {
  const { tf, t } = useLabels()
  const data = useLoad<FundamentalResponse>(ready ? 'instruments/' + instrumentId + '/fundamental-disclosures' : null)
  const response = data.data
  const errorText = data.error === 'forbidden' ? tf('ui.fundForbidden')
    : data.error === 'PIT_DATASET_CHANGED' ? tf('ui.fundChanged') : tf('ui.fundUnavailable')
  return <Panel title={tf('ui.fundTitle')} testId="stock-fundamentals"
    extra={<Button size="small" icon={<ReloadOutlined />} loading={data.loading} onClick={data.reload}>{t('reload')}</Button>}>
    <p className="qa-dim formal-note">{tf('ui.fundHint')}</p>
    {data.error && <Alert type="warning" showIcon message={errorText} />}
    {!data.error && !response && data.loading && <div className="formal-loading"><Spin /></div>}
    {response && <>
      {response.reason && <Alert type="info" showIcon message={tf('ui.fundReason.' + response.reason)} />}
      {response.dataset && <Descriptions size="small" column={2} bordered className="qa-mt12">
        <Descriptions.Item label={tf('ui.fundSource')}>{response.dataset.source_id} · {tf('ui.fundBasisPlrq')}</Descriptions.Item>
        <Descriptions.Item label={tf('ui.fundWindow')}>
          <span className="qa-mono">{response.dataset.start_date ?? '—'} – {response.dataset.end_date ?? '—'}</span>
        </Descriptions.Item>
        <Descriptions.Item label={tf('ui.fundDatasetId')}><span className="qa-mono">{short(response.dataset.id, 18)}</span></Descriptions.Item>
        <Descriptions.Item label={tf('ui.fundRestrictions')}>{response.dataset.restrictions.join(' · ') || '—'}</Descriptions.Item>
      </Descriptions>}
      {response.items.length > 0 && <Table<FundamentalItem> className="qa-mt12" size="small" rowKey={(row) => row.kind + row.report_period + row.disclosed_at}
        pagination={false} dataSource={response.items} columns={[
          { title: tf('ui.fundColKind'), render: (_, row) => tf('ui.fundKind.' + row.kind) },
          { title: tf('ui.fundColPeriod'), dataIndex: 'report_period', render: (value: string | null) => value ?? '—' },
          { title: tf('ui.fundColDisclosed'), dataIndex: 'disclosed_at', render: (value: string | null) => value ?? '—' },
          { title: tf('ui.fundColBasis'), dataIndex: 'disclosure_basis',
            render: (value: string) => value === 'plrq' ? tf('ui.fundBasisPlrq') : tf('ui.fundBasisNone') },
        ]} />}
    </>}
  </Panel>
}

type StockArticle = {
  id: string
  content: { title: Record<string, string>; summary: Record<string, string>; provider?: string; origin?: string }
  annotation: { label: string }
}

function StockNews({ researchKey, ready }: { researchKey: string | null; ready: boolean }) {
  const { tn, tf, t } = useLabels()
  const language = i18n.language === 'en' ? 'en' : 'zh'
  const query = researchKey ? new URLSearchParams({ instrument: researchKey, limit: '20' }) : null
  const news = useLoad<{ items: StockArticle[]; as_of: string; synthetic: boolean }>(
    ready && query ? 'news?' + query : null)
  if (!ready) return null
  if (!researchKey) return <Alert type="info" showIcon message={tf('ui.newsNonCn')} />
  return <Panel title={tf('ui.newsTitle')} testId="stock-news"
    extra={<Link to="/news">{tn('nav.news')}</Link>}>
    <Loadable {...news}>
      {news.data && <>
        <p className="qa-dim formal-note">
          {tf('ui.newsScope').replace('{{key}}', researchKey).replace('{{asOf}}', news.data.as_of)}
          {news.data.synthetic && ' · ' + tf('ui.newsSynthetic')}
        </p>
        {news.data.items.length === 0
          ? <Alert type="info" showIcon message={tf('ui.newsEmpty')} />
          : <Table<StockArticle> className="qa-table" size="small" rowKey="id" pagination={false} dataSource={news.data.items} columns={[
            { title: t('completion.article'), render: (_, row) => <>
              <strong>{row.content.title[language] ?? row.content.title.zh}</strong>
              <div className="qa-dim">{row.content.summary[language] ?? row.content.summary.zh}</div>
            </> },
            { title: t('completion.label'), render: (_, row) => <Tag>{t('completion.' + row.annotation.label)}</Tag> },
            { title: tf('ui.newsColProvider'), render: (_, row) => row.content.provider ?? '—' },
          ]} />}
      </>}
    </Loadable>
  </Panel>
}

function StockReports({ instrumentId }: { instrumentId: string }) {
  const { tn, tf } = useLabels()
  const reports = useLoad<{ items: ReportItem[] }>('reports?instrument_id=' + encodeURIComponent(instrumentId))
  return <Panel title={tf('ui.stockReportsTitle')} testId="stock-reports">
    <p className="qa-dim formal-note">{tf('ui.reportsScope')}</p>
    <Loadable {...reports}>
      <Table<ReportItem> size="small" rowKey="id" dataSource={reports.data?.items}
        locale={{ emptyText: tf('ui.reportsEmpty') }} columns={[
          { title: tf('ui.id'), render: (_, report) => <Link to={'/reports/' + report.id}>{short(report.id)}</Link> },
          { title: tn('common.createdAt'), dataIndex: 'created_at' },
        ]} />
    </Loadable>
  </Panel>
}

function StockQuantSummary({ history }: { history: BarsResponse }) {
  const { tn, tf } = useLabels()
  const recent = history.items.slice(-20)
  const closes = recent.map((row) => Number(row.close))
  const first = closes[0]
  const last = closes[closes.length - 1]
  const cumulative = closes.length > 1 && first > 0 && last > 0 ? last / first - 1 : undefined
  const changes = closes.slice(1).map((close, index) => close / closes[index] - 1)
  const mean = changes.reduce((sum, change) => sum + change, 0) / changes.length
  const volatility = changes.length > 1 && changes.every(Number.isFinite) ? Math.sqrt(
    changes.reduce((sum, change) => sum + (change - mean) ** 2, 0) / (changes.length - 1),
  ) : undefined
  const formatPercent = new Intl.NumberFormat(i18n.language, { style: 'percent', maximumFractionDigits: 2 })
  const percent = (value: number | undefined) => value === undefined ? '—' : formatPercent.format(value)

  return <Panel title={tf('ui.stockQuantTitle')} testId="stock-quant-summary"
    extra={<Link to="/quant/factors">{tn('nav.quantFactors')}</Link>}>
    <KpiRow>
      <KpiCard label={tf('ui.stockQuantReturn')} value={percent(cumulative)} />
      <KpiCard label={tf('ui.stockQuantVolatility')} value={percent(volatility)} />
      <KpiCard label={tf('ui.stockQuantBars')} value={recent.length} />
    </KpiRow>
    <p className="qa-dim formal-note">
      {history.source_id} · {history.price_basis} · {recent[0]?.trade_date ?? '—'} – {recent.at(-1)?.trade_date ?? '—'}
    </p>
    {history.price_basis === 'raw' && <p className="qa-dim formal-note">{tf('ui.quantRawWarning')}</p>}
    <Alert className="qa-mt12" type="info" showIcon message={tf('ui.predictionScopeTitle')} description={<>
      {tf('ui.predictionScope')} <Link to="/quant/models">{tn('nav.quantModels')}</Link>
    </>} />
  </Panel>
}

export function StockDetailPage() {
  const { instrumentId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const { prefs } = useFormal()
  const colors = useChartColorsFor(prefs.theme, prefs.convention)
  const [basis, setBasis] = useState<'raw' | 'br'>('raw')
  const detail = useLoad<Instrument>(instrumentId ? 'instruments/' + instrumentId : null)
  const bars = useLoad<BarsResponse>(
    instrumentId ? 'instruments/' + instrumentId + '/bars?price_basis=' + basis : null,
  )
  const barsMissing =
    bars.error === 'missing' || bars.error === 'SNAPSHOT_REQUIRED' || bars.error === 'ARTIFACT_INVALID'
  const barRows = bars.data?.instrument_id === instrumentId ? bars.data.items : []
  const latest = barRows[barRows.length - 1]
  const title = detail.data
    ? `${detail.data.local_symbol} · ${detail.data.market}`
    : `${tn('nav.market')} · ${tf('title.stockDetail')}`

  const barColumns: ColumnsType<BarsResponse['items'][number]> = [
    { title: tf('ui.tradeDate'), dataIndex: 'trade_date', width: 110 },
    { title: tf('ui.open'), dataIndex: 'open', align: 'right' },
    { title: tf('ui.high'), dataIndex: 'high', align: 'right' },
    { title: tf('ui.low'), dataIndex: 'low', align: 'right' },
    { title: tf('ui.close'), dataIndex: 'close', align: 'right' },
    { title: tf('ui.preClose'), dataIndex: 'previous_close', align: 'right' },
    { title: tf('ui.volume'), dataIndex: 'volume_shares', align: 'right' },
    { title: tf('ui.turnover'), dataIndex: 'turnover_amount', align: 'right' },
  ]

  return (
    <FormalPage
      title={title}
      desc={tf('desc.stockDetail')}
      status="live"
      actions={
        <>
          <Button size="small" icon={<ArrowLeftOutlined />} onClick={() => navigate('/market/quotes')}>
            {tn('nav.marketQuotes')}
          </Button>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => {
              detail.reload()
              bars.reload()
            }}
          >
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="snapshots.manage">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <Panel title={tf('ui.overview')} testId="stock-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={tf('ui.marketSymbol')}>{detail.data.local_symbol}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.marketExchange')}>{detail.data.market}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.marketCurrency')}>{detail.data.currency}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.marketStatus')}>{detail.data.status}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')} span={2}>
                  <span className="qa-mono">{detail.data.instrument_id}</span>
                </Descriptions.Item>
              </Descriptions>
            </Panel>
          )}
        </Loadable>
        {detail.data && (
          <Panel title={tf('ui.mappings')} flush>
            <Table<Mapping>
              className="qa-table"
              rowKey={(r) => r.alias_id}
              size="small"
              pagination={false}
              dataSource={detail.data.mappings}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                { title: tf('ui.provider'), dataIndex: 'provider', width: 140 },
                { title: tf('ui.providerSymbol'), dataIndex: 'provider_symbol' },
                {
                  title: tf('ui.validRange'),
                  render: (_v, r) => (
                    <span className="qa-mono qa-small">
                      {r.valid_from} – {r.valid_to}
                    </span>
                  ),
                },
              ]}
            />
          </Panel>
        )}
        <Tabs items={[
          { key: 'quote', label: tn('stock.tabs.quote'), children: <>
            {detail.data?.mappings.some((m) => m.provider === 'zhitu') && <StockRealtime instrumentId={instrumentId} />}
            {latest && <KpiRow>
                <KpiCard label={tf('ui.close')} value={latest.close} foot={latest.trade_date} />
                <KpiCard label={tn('common.changePct')} value={<DailyChange quote={latest} />} />
                <KpiCard label={tf('ui.volume')} value={latest.volume_shares} />
                <KpiCard label={tf('ui.turnover')} value={latest.turnover_amount} />
              </KpiRow>}
            <Panel
          title={tf('ui.stockBars')}
          extra={
            <Space size={8}>
              <Select
                size="small"
                value={basis}
                onChange={(v) => setBasis(v)}
                aria-label={tf('ui.priceBasis')}
                options={[
                  { value: 'raw', label: tf('ui.basisRaw') },
                  { value: 'br', label: tf('ui.basisBr') },
                ]}
              />
            </Space>
          }
          testId="stock-bars"
        >
          <p className="qa-dim formal-note">{tf('ui.barsHint')}</p>
          {bars.loading && (
            <div className="formal-loading">
              <Spin />
            </div>
          )}
          {bars.error && barsMissing && <Alert type="info" showIcon message={tf('ui.barsEmpty')} />}
          {bars.error && !barsMissing && <Loadable loading={false} error={bars.error} reload={bars.reload}>{null}</Loadable>}
          {bars.data && (
            <>
              {bars.data.coverage && (
                <p className="qa-dim formal-note">
                  {bars.data.price_basis} · {bars.data.currency} · {bars.data.coverage.start} – {bars.data.coverage.end} · {barRows.length}
                </p>
              )}
              {barRows.length === 0 ? (
                <Alert type="info" showIcon message={tf('ui.barsEmpty')} />
              ) : (
                <>
                  <DailyPriceChart
                    testId="stock-candles"
                    colors={colors}
                    footnote={bars.data.source_id}
                    bars={barRows.map((row) => ({
                      date: row.trade_date, open: Number(row.open), high: Number(row.high),
                      low: Number(row.low), close: Number(row.close), volume: Number(row.volume_shares),
                    }))}
                  />
                  <Table<BarsResponse['items'][number]>
                    className="qa-table"
                    rowKey="trade_date"
                    size="small"
                    columns={barColumns}
                    dataSource={[...barRows].reverse()}
                    pagination={{ pageSize: 20, hideOnSinglePage: true }}
                    locale={{ emptyText: tf('ui.empty') }}
                  />
                </>
              )}
            </>
          )}
        </Panel>
          </> },
          { key: 'fundamental', label: tn('stock.tabs.fundamental'), children: <StockFundamentals instrumentId={instrumentId} ready={!!detail.data} /> },
          { key: 'ai', label: tn('stock.tabs.ai'), children: <Alert type="info" showIcon message={tf('ui.stockAiHint')} action={<Link to={'/ai-research/new?instrument=' + encodeURIComponent(instrumentId)}>{tn('nav.aiNew')}</Link>} /> },
          { key: 'quant', label: tn('stock.tabs.quant'), children: <Loadable loading={bars.loading} error={barsMissing ? '' : bars.error} reload={bars.reload}>
            {bars.data?.instrument_id === instrumentId && !bars.error
              ? <StockQuantSummary history={bars.data} />
              : <Alert type="info" showIcon message={tf('ui.barsEmpty')} />}
          </Loadable> },
          { key: 'news', label: tn('stock.tabs.news'), children: <StockNews researchKey={cnResearchKey(detail.data?.local_symbol)} ready={!!detail.data} /> },
          { key: 'research', label: tn('stock.tabs.research'), children: <StockReports key={instrumentId} instrumentId={instrumentId} /> },
        ]} />

      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 选股运行详情                                                        */
/* ------------------------------------------------------------------ */

type ScreenCandidate = {
  instrument_id: string
  close: number
  momentum: number
  volume: number
  symbol?: string
  dataset_version_id?: string
}
type ScreenTask = {
  task_id: string
  workspace_id?: string
  operation?: string
  status: string
  created_at: string
  error_code?: string | null
  result?: { kind: string; total: number; as_of: string; candidates: ScreenCandidate[] } | null
}

export function ScreenRunDetailPage() {
  const { runId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const { api, onExpired } = useFormal()
  const navigate = useNavigate()
  const [task, setTask] = useState<ScreenTask>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let stale = false
    setLoading(true)
    setError('')
    api<ScreenTask>('tasks/' + runId)
      .then((res) => {
        if (stale) return
        if (res.task_id !== runId || res.operation !== 'screen') {
          setError('missing')
          setLoading(false)
          return
        }
        setTask(res)
        setLoading(false)
      })
      .catch((reason) => {
        if (stale) return
        if (reason === 'expired') {
          onExpired()
          return
        }
        setError(typeof reason === 'string' ? reason : 'unavailable')
        setLoading(false)
      })
    return () => {
      stale = true
    }
  }, [api, onExpired, runId, revision])

  const candidates = task?.result?.candidates ?? []

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tn('title.screenRunDetail')}`}
      desc={tf('desc.screenRunDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/screening/rules" label={tn('nav.screeningRules')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="screens.submit">
        <Loadable loading={loading} error={error} reload={() => setRevision((n) => n + 1)}>
          {task && (
            <>
              <KpiRow>
                <KpiCard label={tf('ui.status')} value={term(t, task.status)} />
                <KpiCard label={tf('ui.screenRunTotal')} value={task.result?.total ?? '—'} />
                <KpiCard label={tf('ui.screenRunAsOf')} value={task.result?.as_of ?? '—'} />
                <KpiCard label={tf('ui.createdAt')} value={<span className="formal-kpi-small">{task.created_at}</span>} />
              </KpiRow>
              <Panel title={tf('ui.screenRunCandidates')} flush testId="screen-run-candidates">
                {task.error_code && <Alert type="error" message={task.error_code} className="formal-inner-alert" />}
                {!task.result ? (
                  <Alert type="info" showIcon message={tf('ui.screenRunNotReady')} className="formal-inner-alert" />
                ) : (
                  <Table<ScreenCandidate>
                    className="qa-table"
                    rowKey="instrument_id"
                    size="small"
                    pagination={false}
                    dataSource={candidates}
                    locale={{ emptyText: t('screenNone') }}
                    columns={[
                      {
                        title: tf('ui.marketSymbol'),
                        render: (_v, row) => (
                          <Link to={'/stocks/' + row.instrument_id} className="qa-link">
                            {row.symbol ?? row.instrument_id}
                          </Link>
                        ),
                      },
                      { title: t('screenClosePrice'), dataIndex: 'close', align: 'right' },
                      { title: t('screenMomentum'), dataIndex: 'momentum', align: 'right' },
                      { title: t('screenVolume'), dataIndex: 'volume', align: 'right' },
                      {
                        title: tf('ui.actions'),
                        width: 140,
                        render: (_v, row) =>
                          row.dataset_version_id ? (
                            <Button
                              size="small"
                              onClick={() => navigate('/ai-research/new?snapshot=' + row.dataset_version_id)}
                            >
                              {t('screenResearch')}
                            </Button>
                          ) : (
                            '—'
                          ),
                      },
                    ]}
                  />
                )}
              </Panel>
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 任务 / AI 运行详情                                                  */
/* ------------------------------------------------------------------ */

type TaskEvent = { seq: number; attempt: number; type: string; created_at?: string; payload?: { node_id?: string; kind?: string } }
type TaskDetailData = {
  task_id: string
  run_id: string
  workspace_id: string
  operation: string
  status: string
  attempt: number
  error_code: string | null
  input_hash: string
  sha256: string | null
  created_at?: string
  result: Record<string, unknown> | null
  events: TaskEvent[]
}

function TaskResult({ data }: { data: TaskDetailData }) {
  const { tf, t } = useLabels()
  const navigate = useNavigate()
  const result = data.result
  if (!result) return <Alert type="info" showIcon message={t('taskNoResult')} />
  if (data.operation === 'analysis' && (result.kind === 'offline_research_report' || result.kind === 'live_research_report')) {
    return (
      <>
        <Alert type={result.kind === 'live_research_report' ? 'info' : 'warning'} showIcon
          message={result.kind === 'live_research_report' ? 'DeepSeek Flash' : t('offlineReport')} />
        <p className="qa-dim formal-note">{t('reportUncertainty')}</p>
        <Descriptions column={1} size="small" bordered>
          <Descriptions.Item label={t('reportFacts')}>
            <pre className="formal-pre">{JSON.stringify(result.facts ?? null, null, 2)}</pre>
          </Descriptions.Item>
        </Descriptions>
        <div className="formal-row-actions">
          <Button size="small" type="primary" onClick={() => navigate('/reports/' + data.task_id)}>
            {t('reportOpen')}
          </Button>
        </div>
      </>
    )
  }
  if (data.operation === 'data_sync' && typeof result.snapshot_id === 'string') {
    return (
      <Descriptions column={1} size="small" bordered>
        <Descriptions.Item label={t('taskSnapshot')}>
          <Link to="/data/snapshots" className="qa-link">
            {result.snapshot_id}
          </Link>
        </Descriptions.Item>
        <Descriptions.Item label={t('taskVersion')}>{String(result.version ?? '—')}</Descriptions.Item>
        {typeof result.rows === 'number' && (
          <Descriptions.Item label={t('snapshots')}>{t('rows', { n: result.rows })}</Descriptions.Item>
        )}
      </Descriptions>
    )
  }
  if (data.operation === 'login_summary' && typeof result.logins === 'number' && typeof result.accounts === 'number') {
    return <p>{t('numbers', { logins: result.logins, accounts: result.accounts })}</p>
  }
  return (
    <>
      <p className="qa-dim formal-note">{tf('ui.rawResult')}</p>
      <pre className="formal-pre">{JSON.stringify(result, null, 2)}</pre>
    </>
  )
}

function TaskDetailView({ id }: { id: string }) {
  const { tf, t } = useLabels()
  const { space } = useFormal()
  const { data, loading, error, reload } = useLoad<TaskDetailData>(id ? 'tasks/' + id : null)
  const mismatch = data && (data.task_id !== id || data.workspace_id !== space)
  const steps = useMemo(() => {
    const rows = new Map<string, { key: string; node: string; status: string; started?: string; ended?: string }>()
    for (const event of data?.events ?? []) {
      if (event.attempt !== data?.attempt || !event.payload?.node_id || !['step.started', 'step.completed'].includes(event.type)) continue
      const key = event.payload.node_id
      const row = rows.get(key) ?? { key, node: key, status: 'running' }
      if (event.type === 'step.started') row.started = event.created_at
      else { row.status = 'succeeded'; row.ended = event.created_at }
      rows.set(key, row)
    }
    for (const row of rows.values()) {
      if (row.status === 'running' && ['failed', 'cancelled'].includes(data?.status ?? '')) row.status = data!.status
    }
    return [...rows.values()]
  }, [data])
  // Keep details current even after reconnecting or opening a running task directly.
  // Poll only nonterminal tasks; useLoad owns request and workspace isolation.
  useEffect(() => {
    if (!data || mismatch || loading || error || !['queued', 'running', 'cancel_requested'].includes(data.status)) return
    const timer = window.setTimeout(reload, 3000)
    return () => window.clearTimeout(timer)
  }, [data, mismatch, loading, error, reload])
  return (
    <Loadable loading={loading} error={mismatch ? 'missing' : error} reload={reload}>
      {data && !mismatch && (
        <>
          <KpiRow>
            <KpiCard label={tf('ui.status')} value={term(t, data.status)} />
            <KpiCard label={tf('ui.taskOperation')} value={term(t, data.operation)} />
            <KpiCard label={tf('ui.attemptLabel')} value={t('attempt', { n: data.attempt })} />
            <KpiCard label={tf('ui.createdAt')} value={<span className="formal-kpi-small">{data.created_at ?? '—'}</span>} />
          </KpiRow>
          <Panel title={t('taskDetails')}>
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={t('taskIdentifier')}>
                <span className="qa-mono">{data.task_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('taskRun')}>
                <span className="qa-mono">{data.run_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('taskInputHash')}>
                <span className="qa-mono qa-small">{data.input_hash}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('taskResultHash')}>
                <span className="qa-mono qa-small">{data.sha256 ?? '—'}</span>
              </Descriptions.Item>
            </Descriptions>
            {data.error_code && <Alert type="error" showIcon message={term(t, data.error_code)} className="formal-inner-alert" />}
          </Panel>
          {data.operation === 'analysis' && <Panel title={tf('progress.title')} testId="analysis-progress">
            <Table rowKey="key" size="small" pagination={false} dataSource={steps}
              locale={{ emptyText: tf('progress.empty') }} columns={[
                { title: tf('progress.title'), dataIndex: 'node' },
                { title: tf('ui.status'), dataIndex: 'status', render: (value: string) => term(t, value) },
                { title: tf('progress.started'), dataIndex: 'started', render: (value?: string) => value ?? '—' },
                { title: tf('progress.ended'), dataIndex: 'ended', render: (value?: string) => value ?? '—' },
              ]} />
          </Panel>}
          <div className="formal-grid-2">
            <Panel title={t('taskResult')} testId="task-result">
              <TaskResult data={data} />
            </Panel>
            <Panel title={t('taskEvents')} testId="task-events">
              {data.events.length === 0 ? (
                <p className="qa-dim formal-note">{t('taskNoEvents')}</p>
              ) : (
                <ol className="formal-event-list">
                  {data.events.map((event) => (
                    <li key={event.seq}>
                      <span className="qa-mono">#{event.seq}</span> · {t('attempt', { n: event.attempt })} ·{' '}
                      {event.type.startsWith('step.') ? tf('progress.' + event.type) : term(t, event.type)}
                      {event.payload?.node_id && <> · <span className="qa-mono">{event.payload.node_id}</span> · {event.payload.kind}</>}
                      {event.created_at && <> · <time>{event.created_at}</time></>}
                    </li>
                  ))}
                </ol>
              )}
            </Panel>
          </div>
        </>
      )}
    </Loadable>
  )
}

export function TaskDetailPage() {
  const { taskId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const [revision, setRevision] = useState(0)
  return (
    <FormalPage
      title={`${tn('nav.tasks')} · ${tf('title.taskDetail')}`}
      desc={tf('desc.taskDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/tasks" label={tn('nav.tasks')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="audit.summary">
        <TaskDetailView key={revision + taskId} id={taskId} />
      </Guard>
    </FormalPage>
  )
}

export function AiRunDetailPage() {
  const { analysisId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const [revision, setRevision] = useState(0)
  return (
    <FormalPage
      title={`${tn('nav.aiResearch')} · ${tf('title.aiRunDetail')}`}
      desc={tf('desc.aiRunDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/ai-research/runs" label={tn('nav.aiRuns')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="analyses.submit">
        <TaskDetailView key={revision + analysisId} id={analysisId} />
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 策略详情                                                            */
/* ------------------------------------------------------------------ */

type Strategy = {
  id: string
  name: string
  kind: string
  params: Record<string, unknown>
  input_hash: string
  created_at: string
  version_id: string
  provenance: { report_id?: string; [key: string]: unknown }
}
type StrategyVersion = {
  id: string
  family_id: string
  ordinal: number
  parent_version_id: string | null
  config: Record<string, unknown>
  sha256: string
  created_at: string
}

export function StrategyDetailPage() {
  const { strategyId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const list = useLoad<{ items: Strategy[] }>('strategies')
  const versions = useLoad<{ items: StrategyVersion[] }>(strategyId ? 'strategies/' + strategyId + '/versions' : null)
  const strategy = list.data?.items.find((s) => s.id === strategyId)

  return (
    <FormalPage
      title={`${tn('nav.strategies')} · ${tf('title.strategyDetail')}`}
      desc={tf('desc.strategyDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/strategies" label={tn('nav.strategies')} />
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => {
              list.reload()
              versions.reload()
            }}
          >
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="strategies.read">
        <Loadable loading={list.loading} error={list.error} reload={list.reload}>
          {!strategy && !list.loading && <Alert type="warning" showIcon message={tf('ui.recordMissing')} />}
          {strategy && (
            <Panel title={tf('ui.overview')} testId="strategy-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={t('strategyName')}>{strategy.name}</Descriptions.Item>
                <Descriptions.Item label={t('strategyKind')}>{strategy.kind}</Descriptions.Item>
                <Descriptions.Item label={t('strategyWindow')}>
                  {String(strategy.params.window ?? JSON.stringify(strategy.params))}
                </Descriptions.Item>
                <Descriptions.Item label={tf('ui.createdAt')}>{strategy.created_at}</Descriptions.Item>
                <Descriptions.Item label={t('strategySource')} span={2}>
                  {strategy.provenance?.report_id ? (
                    <Link to={'/reports/' + strategy.provenance.report_id} className="qa-link">
                      {strategy.provenance.report_id}
                    </Link>
                  ) : (
                    tf('ui.unknown')
                  )}
                </Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')} span={2}>
                  <span className="qa-mono">{strategy.id}</span>
                </Descriptions.Item>
              </Descriptions>
              <div className="formal-row-actions">
                <Button
                  size="small"
                  onClick={() =>
                    navigate(
                      '/backtests/new?strategy=' + strategy.id + (strategy.kind === 'valuation_value' ? '&engine=pit' : ''),
                    )
                  }
                >
                  {t('strategyBacktest')}
                </Button>
              </div>
            </Panel>
          )}
        </Loadable>
        <Panel title={tf('ui.strategyVersions')} flush testId="strategy-versions">
          <Loadable loading={versions.loading} error={versions.error} reload={versions.reload}>
            <Table<StrategyVersion>
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={versions.data?.items ?? []}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                { title: tf('ui.versionOrdinal'), dataIndex: 'ordinal', width: 70 },
                {
                  title: tf('ui.versionHash'),
                  dataIndex: 'sha256',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.versionConfig'),
                  render: (_v, row) => <code className="formal-code">{JSON.stringify(row.config.params ?? row.config)}</code>,
                },
                {
                  title: tf('ui.versionParent'),
                  dataIndex: 'parent_version_id',
                  render: (v: string | null) => <span className="qa-mono qa-small">{short(v, 8)}</span>,
                },
                { title: tf('ui.versionCreated'), dataIndex: 'created_at', width: 190 },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 回测详情                                                            */
/* ------------------------------------------------------------------ */

type BacktestResult = {
  kind?: string
  mode?: string
  synthetic?: boolean
  input_evidence?: {
    dataset_version_id?: string
    dataset_sha256?: string
    as_of?: string
    pit_dataset_id?: string
    instrument_count?: number
    valuation_source?: string | null
  }
  risks?: string[]
  uncertainties?: string[]
  execution?: Record<string, unknown>
  metrics?: { orders: number; sessions: number; final_cash: number; return_rate: number; final_equity?: number }
  orders?: { side: string; instrument_id: string; date: string; price: number; shares: number; fee: number }[]
  equity?: { date: string; cash: number; equity?: number }[]
  strategy?: Record<string, unknown>
}
type BacktestDetail = {
  run_id: string
  kind: string
  status: string
  result: BacktestResult | null
  result_sha256: string | null
  reproducible: boolean
  reason: string | null
}

export function BacktestDetailPage() {
  const { backtestId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const detail = useLoad<BacktestDetail>(backtestId ? 'backtests/' + backtestId : null)
  const view = detail.data?.result
  const m = view?.metrics

  useEffect(() => {
    if (!detail.data || !['queued', 'running', 'cancel_requested'].includes(detail.data.status)) return
    const timer = window.setTimeout(() => detail.reload(), 3000)
    return () => window.clearTimeout(timer)
  }, [detail.data])

  function exportJson() {
    if (!view) return
    const url = URL.createObjectURL(new Blob([JSON.stringify(view, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'backtest-result.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tf('title.backtestDetail')}`}
      desc={tf('desc.backtestDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/backtests" label={tn('nav.backtests')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={detail.reload}>
            {t('reload')}
          </Button>
          {view && (
            <Button size="small" onClick={exportJson}>
              {t('backtestExport')}
            </Button>
          )}
        </>
      }
    >
      <Guard perm="backtests.submit">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <>
              <KpiRow>
                <KpiCard
                  label={tf('ui.status')}
                  value={term(t, detail.data.status)}
                  foot={<span className="qa-mono qa-small">{short(detail.data.run_id)}</span>}
                />
                <KpiCard label={t('backtestReturn')} value={m ? m.return_rate : '—'} />
                <KpiCard label={t('backtestFinalEquity')} value={m ? (m.final_equity ?? '—') : '—'} />
                <KpiCard label={t('backtestFinalCash')} value={m ? m.final_cash : '—'} />
                <KpiCard label={t('backtestOrders')} value={m ? m.orders : '—'} />
                <KpiCard label={t('backtestSessions')} value={m ? m.sessions : '—'} />
              </KpiRow>
              {!view && !detail.loading && (
                <Alert type="info" showIcon message={detail.data.status === 'failed' ? t('failed') : tf('ui.empty')} />
              )}
              {view && (
                <>
                  <Alert
                    type="warning"
                    showIcon
                    message={view.mode === 'point_in_time' ? t('backtestPitScope') : t('backtestExploratory')}
                  />
                  {[...(view.risks ?? []), ...(view.uncertainties ?? [])].length > 0 && (
                    <p className="qa-dim formal-note">
                      {[...(view.risks ?? []), ...(view.uncertainties ?? [])].map((r) => term(t, r)).join(' · ')}
                    </p>
                  )}
                  <div className="formal-grid-2">
                    <Panel title={t('backtestEquity')} flush testId="backtest-equity">
                      <Table<NonNullable<BacktestResult['equity']>[number]>
                        className="qa-table"
                        rowKey="date"
                        size="small"
                        pagination={{ pageSize: 10, hideOnSinglePage: true }}
                        dataSource={view.equity ?? []}
                        locale={{ emptyText: tf('ui.empty') }}
                        columns={[
                          { title: tf('ui.tradeDate'), dataIndex: 'date' },
                          { title: t('backtestFinalCash'), dataIndex: 'cash', align: 'right' },
                          { title: t('backtestFinalEquity'), dataIndex: 'equity', align: 'right', render: (v) => v ?? '—' },
                        ]}
                      />
                    </Panel>
                    <Panel title={t('backtestOrders')} flush testId="backtest-orders">
                      <Table<NonNullable<BacktestResult['orders']>[number]>
                        className="qa-table"
                        rowKey={(r, i) => `${r.date}-${r.instrument_id}-${i}`}
                        size="small"
                        pagination={{ pageSize: 10, hideOnSinglePage: true }}
                        dataSource={view.orders ?? []}
                        locale={{ emptyText: tf('ui.empty') }}
                        columns={[
                          { title: t('ui.orderInstrument'), dataIndex: 'instrument_id' },
                          { title: t('ui.orderSide'), dataIndex: 'side', render: (v: string) => term(t, v) },
                          { title: tf('ui.tradeDate'), dataIndex: 'date' },
                          { title: t('backtestMetrics'), dataIndex: 'price', align: 'right' },
                          { title: t('paperFilled'), dataIndex: 'shares', align: 'right' },
                        ]}
                      />
                    </Panel>
                  </div>
                  <Panel title={t('backtestEvidence')}>
                    {view.input_evidence?.pit_dataset_id && (
                      <p className="qa-dim formal-note">
                        {t('backtestPitEvidence')}:{' '}
                        <span className="qa-mono qa-small">
                          {view.input_evidence.pit_dataset_id} · {view.input_evidence.instrument_count ?? '—'} ·{' '}
                          {view.input_evidence.as_of ?? '—'} · {view.input_evidence.valuation_source ?? '—'}
                        </span>
                      </p>
                    )}
                    {view.input_evidence && !view.input_evidence.pit_dataset_id && (
                      <p className="qa-dim formal-note">
                        {t('backtestInputEvidence')}:{' '}
                        <span className="qa-mono qa-small">
                          {view.input_evidence.dataset_version_id} · {view.input_evidence.dataset_sha256} ·{' '}
                          {view.input_evidence.as_of}
                        </span>
                      </p>
                    )}
                    {typeof view.strategy?.id === 'string' && (
                      <p className="formal-note">
                        <Link to={'/strategies/' + view.strategy.id} className="qa-link">
                          {t('backtestOpenStrategy')}
                        </Link>
                      </p>
                    )}
                    <pre className="formal-pre">{JSON.stringify({ result_sha256: detail.data?.result_sha256, reproducible: detail.data?.reproducible, reason: detail.data?.reason, strategy: view.strategy }, null, 2)}</pre>
                  </Panel>
                </>
              )}
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 报告详情                                                            */
/* ------------------------------------------------------------------ */

type ReportDetail = {
  id: string
  run_id: string
  created_at: string
  sha256: string
  report: {
    engine?: string
    workflow_execution?: { steps: { id?: string; node: string; output: Record<string, unknown> }[] }
    engine_result?: {
      commit: string
      model?: string
      usage: { inputTokens: number; outputTokens: number }
      events: { seq: number; type: string }[]
    } | null
    inputs: { dataset_version_id: string; model_config_version_id: string; as_of: string }
    facts: { code: string; snapshot_id: string; sha256: string }[]
    inferences: string[]
    risks: string[]
    uncertainties: string[]
  }
}

export function ReportDetailPage() {
  const { reportId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const { api, onExpired } = useFormal()
  const [evidence, setEvidence] = useState<string>()
  const detail = useLoad<ReportDetail>(reportId ? 'reports/' + reportId : null)
  const report = detail.data?.report
  const mismatch = detail.data && detail.data.id !== reportId
  return (
    <FormalPage
      title={`${tn('nav.reports')} · ${tf('title.reportDetail')}`}
      desc={tf('desc.reportDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/reports" label={tn('nav.reports')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={detail.reload}>
            {t('reload')}
          </Button>
          {detail.data && (
            <Button size="small" href={'/api/v1/reports/' + reportId + '/download'}>
              {t('reportDownload')}
            </Button>
          )}
        </>
      }
    >
      <Guard perm="models.read">
        <Loadable loading={detail.loading} error={mismatch ? 'missing' : detail.error} reload={detail.reload}>
          {report && detail.data && (
            <>
              <Alert type="warning" showIcon message={t('reportsHint')} />
              <Panel title={tf('ui.reportInputs')} testId="report-inputs">
                <Descriptions column={2} size="small" bordered>
                  <Descriptions.Item label={t('reportSnapshot')}>{report.inputs.dataset_version_id}</Descriptions.Item>
                  <Descriptions.Item label={t('reportModel')}>{report.inputs.model_config_version_id}</Descriptions.Item>
                  <Descriptions.Item label={t('reportAsOf')}>{report.inputs.as_of}</Descriptions.Item>
                  <Descriptions.Item label={tf('ui.createdAt')}>{detail.data.created_at}</Descriptions.Item>
                  <Descriptions.Item label={t('reportHash')} span={2}>
                    <span className="qa-mono qa-small" style={{ overflowWrap: 'anywhere' }}>
                      {detail.data.sha256}
                    </span>
                  </Descriptions.Item>
                </Descriptions>
              </Panel>
              <div className="formal-row-actions">
                <Button size="small" onClick={() => setEvidence(report.inputs.dataset_version_id)}>
                  {t('historyTitle')}
                </Button>
              </div>
              {report.workflow_execution && <Panel title={tf('workflow.execution')} testId="workflow-report">
                {report.workflow_execution.steps.map((step) => <div key={step.id ?? step.node}>
                  <strong>{tf('workflow.node.' + step.node)}</strong>
                  <pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(step.output, null, 2)}</pre>
                </div>)}
              </Panel>}
              {report.engine_result && (
                <Panel title={t('reportEngine')} testId="report-engine">
                  <p className="qa-dim formal-note">{t('reportEngineHint')}</p>
                  <Descriptions column={2} size="small" bordered>
                    <Descriptions.Item label={t('reportEngine')}>{report.engine ?? '—'}{report.engine_result.model && ` · ${report.engine_result.model}`}</Descriptions.Item>
                    <Descriptions.Item label="commit">
                      <span className="qa-mono qa-small">{report.engine_result.commit}</span>
                    </Descriptions.Item>
                    <Descriptions.Item label={t('reportInputTokens')}>
                      {report.engine_result.usage.inputTokens}
                    </Descriptions.Item>
                    <Descriptions.Item label={t('reportOutputTokens')}>
                      {report.engine_result.usage.outputTokens}
                    </Descriptions.Item>
                  </Descriptions>
                  <ol className="formal-event-list">
                    {report.engine_result.events.map((event) => (
                      <li key={event.seq}>
                        <span className="qa-mono">#{event.seq}</span> · {event.type}
                      </li>
                    ))}
                  </ol>
                </Panel>
              )}
              <Panel title={t('reportFacts')} flush testId="report-facts">
                <Table<ReportDetail['report']['facts'][number]>
                  className="qa-table"
                  rowKey={(r, i) => `${r.code}-${i}`}
                  size="small"
                  pagination={false}
                  dataSource={report.facts}
                  locale={{ emptyText: t('reportNone') }}
                  columns={[
                    { title: tf('ui.code'), dataIndex: 'code', render: (v: string) => term(t, v) },
                    { title: t('reportSnapshot'), dataIndex: 'snapshot_id' },
                    {
                      title: t('reportHash'),
                      dataIndex: 'sha256',
                      render: (v: string) => (
                        <span className="qa-mono qa-small" title={v}>
                          {short(v)}
                        </span>
                      ),
                    },
                  ]}
                />
              </Panel>
              <div className="formal-grid-3">
                {(
                  [
                    [t('reportInferences'), report.inferences],
                    [t('reportRisks'), report.risks],
                    [t('reportUncertainties'), report.uncertainties],
                  ] as [string, string[]][]
                ).map(([title, list]) => (
                  <Panel key={title} title={title}>
                    {list.length === 0 ? (
                      <p className="qa-dim formal-note">{t('reportNone')}</p>
                    ) : (
                      <ul className="formal-bullet-list">
                        {list.map((item, i) => (
                          <li key={i}>{term(t, item)}</li>
                        ))}
                      </ul>
                    )}
                  </Panel>
                ))}
              </div>
            </>
          )}
        </Loadable>
        {evidence && (
          <EvidenceDetails
            snapshotId={evidence}
            api={api}
            onExpired={onExpired}
            onClose={() => setEvidence(undefined)}
          />
        )}
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 数据中心 · 快照 / 同步                                              */
/* ------------------------------------------------------------------ */

type Snapshot = {
  id: string
  version: number
  source_id: string
  instrument_id: string | null
  alias_id: string | null
  calendar_version_id: string | null
  artifact_id: string
  task_id: string
  current: boolean
  created_at: string
  manifest: { instrument: string; rows: number; start_date: string; end_date: string } | null
}

export function DataSnapshotsPage() {
  const { tn, tf, t } = useLabels()
  const { api, onExpired } = useFormal()
  const { data, loading, error, reload } = useLoad<{ zhitu: boolean; items: Snapshot[] }>('snapshots')
  const rows = data?.items ?? []
  const current = rows.find((r) => r.current && r.manifest && r.instrument_id && r.calendar_version_id)
  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSnapshots')}`}
      desc={tf('desc.dataSnapshots')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="snapshots.manage">
        <Alert type="info" showIcon message={t('restricted')} />
        <Panel title={t('snapshots')} flush testId="data-snapshots-panel">
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<Snapshot>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={rows}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('emptySnapshots') }}
              columns={[
                {
                  title: tf('ui.version'),
                  dataIndex: 'version',
                  width: 100,
                  render: (v: number, row) => (
                    <span>
                      v{v} {row.current && <Tag color="success">{t('currentVersion')}</Tag>}
                    </span>
                  ),
                },
                { title: tf('ui.source'), dataIndex: 'source_id', width: 110, render: (v: string) => term(t, v) },
                {
                  title: tf('ui.snapshotInstrument'),
                  dataIndex: 'manifest',
                  render: (v: Snapshot['manifest'], row) =>
                    v ? (
                      <span>
                        <strong>{v.instrument}</strong> · {t('rows', { n: v.rows })}
                        <div className="qa-dim formal-note">
                          {v.start_date} – {v.end_date}
                        </div>
                      </span>
                    ) : (
                      <Link to={'/stocks/' + row.instrument_id} className="qa-link">
                        {short(row.instrument_id, 8)}
                      </Link>
                    ),
                },
                {
                  title: tf('ui.taskId'),
                  dataIndex: 'task_id',
                  width: 150,
                  render: (v: string) => (
                    <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                      {short(v, 8)}
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
                {
                  title: tf('ui.actions'),
                  width: 140,
                  render: (_v, row) => (
                    <a className="qa-link" href={'/api/v1/artifacts/' + row.artifact_id + '/download'}>
                      {t('download')}
                    </a>
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>
        {current && (
          <Panel title={t('showReference')} testId="snapshot-reference">
            <MarketReference snapshot={current} api={api} onExpired={onExpired} />
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

type SyncTask = {
  task_id: string
  status: string
  attempt: number
  source_id: string | null
  created_at: string
  error_code: string | null
}
type QualityRecord = {
  task_id: string
  attempt: number
  outcome: string
  code: string
  source_id: string
  rule_version: string | null
  diagnostic: { row: number | null; fields: string[] } | null
  snapshot_id: string | null
  created_at: string
}

function QualityDetailModal({ path, onClose }: { path: string; onClose: () => void }) {
  const { tf, t } = useLabels()
  const { data: report, error, reload } = useLoad<QualityRecord>('data-quality/' + path)
  return (
    <Modal open title={t('qualityDetails')} footer={null} onCancel={onClose} width={640}>
      <div className="formal-row-actions" style={{ marginBottom: 12, justifyContent: 'space-between' }}>
        <Button size="small" onClick={onClose}>
          {t('qualityClose')}
        </Button>
        {report && (
          <a className="qa-link" href={'/api/v1/data-quality/' + path + '/download'}>
            {t('qualityExport')}
          </a>
        )}
      </div>
      <Loadable loading={!report && !error} error={error} reload={reload}>
        {report && (
          <>
            <p className="qa-dim formal-note">{t('qualityCoverage')}</p>
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={tf('ui.taskId')}>
                <span className="qa-mono">
                  {report.task_id} · {t('attempt', { n: report.attempt })}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label={tf('ui.source')}>{term(t, report.source_id)}</Descriptions.Item>
              <Descriptions.Item label={tf('ui.outcome')}>{term(t, report.outcome)}</Descriptions.Item>
              <Descriptions.Item label={tf('ui.createdAt')}>{report.created_at}</Descriptions.Item>
              <Descriptions.Item label={t('qualityRuleVersion')}>
                <code>{report.rule_version ?? t('qualityRuleUnknown')}</code>
              </Descriptions.Item>
              {report.snapshot_id && (
                <Descriptions.Item label={t('snapshotKey')}>
                  <span className="qa-mono qa-small">{report.snapshot_id}</span>
                </Descriptions.Item>
              )}
              {report.code && (
                <Descriptions.Item label={tf('ui.code')}>{term(t, report.code)}</Descriptions.Item>
              )}
              {report.diagnostic && (
                <Descriptions.Item label={t('qualityFields')}>
                  {report.diagnostic.row ? t('qualityRow', { n: report.diagnostic.row }) + ' · ' : ''}
                  <code>{report.diagnostic.fields.join(', ')}</code>
                </Descriptions.Item>
              )}
            </Descriptions>
          </>
        )}
      </Loadable>
    </Modal>
  )
}

export function DataSyncsPage() {
  const { tn, tf, t } = useLabels()
  const { data: taskData, loading, error, reload } = useLoad<{ items: SyncTask[] }>('tasks?operation=data_sync')
  const [outcome, setOutcome] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const qualityQuery = 'data-quality?' + new URLSearchParams({ limit: '20', ...(outcome ? { outcome } : {}) }).toString()
  const quality = useLoad<{ items: QualityRecord[] }>(qualityQuery)
  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSyncs')}`}
      desc={tf('desc.dataSyncs')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={() => {
            reload()
            quality.reload()
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="snapshots.manage">
        <div className="formal-grid-2">
          <Panel title={tf('ui.syncTasks')} flush testId="data-sync-tasks">
            <Loadable loading={loading} error={error} reload={reload}>
              <Table<SyncTask>
                className="qa-table"
                rowKey="task_id"
                size="small"
                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                dataSource={taskData?.items ?? []}
                locale={{ emptyText: tf('ui.empty') }}
                columns={[
                  {
                    title: tf('ui.taskId'),
                    dataIndex: 'task_id',
                    render: (v: string) => (
                      <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                        {short(v, 8)}
                      </Link>
                    ),
                  },
                  { title: tf('ui.status'), dataIndex: 'status', render: (v: string) => term(t, v) },
                  {
                    title: tf('ui.source'),
                    dataIndex: 'source_id',
                    render: (v: string | null) => (v ? term(t, v) : '—'),
                  },
                  { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
                ]}
              />
            </Loadable>
          </Panel>
          <Panel
            title={tf('ui.qualityRecords')}
            flush
            testId="data-sync-quality"
            extra={
              <Select
                size="small"
                style={{ width: 160 }}
                aria-label={t('qualityOutcome')}
                value={outcome}
                onChange={setOutcome}
                options={[
                  { value: '', label: t('qualityAll') },
                  { value: 'succeeded', label: t('succeeded') },
                  { value: 'failed', label: t('failed') },
                ]}
              />
            }
          >
            <p className="qa-dim formal-note formal-inner-note">{tf('ui.qualityHint')}</p>
            <Loadable loading={quality.loading} error={quality.error} reload={quality.reload}>
              <Table<QualityRecord>
                className="qa-table"
                rowKey={(r) => `${r.task_id}-${r.attempt}`}
                size="small"
                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                dataSource={quality.data?.items ?? []}
                locale={{ emptyText: t('qualityEmpty') }}
                columns={[
                  { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
                  {
                    title: tf('ui.taskId'),
                    dataIndex: 'task_id',
                    render: (v: string) => (
                      <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                        {short(v, 8)}
                      </Link>
                    ),
                  },
                  {
                    title: tf('ui.outcome'),
                    dataIndex: 'outcome',
                    render: (v: string) => <Tag color={v === 'succeeded' ? 'success' : 'error'}>{term(t, v)}</Tag>,
                  },
                  { title: tf('ui.code'), dataIndex: 'code', render: (v: string) => term(t, v) },
                  {
                    title: tf('ui.source'),
                    dataIndex: 'source_id',
                    render: (v: string) => term(t, v),
                  },
                  {
                    title: t('qualityRuleVersion'),
                    dataIndex: 'rule_version',
                    render: (v: string | null) => <code>{v ?? t('qualityRuleUnknown')}</code>,
                  },
                  {
                    title: tf('ui.actions'),
                    width: 150,
                    render: (_v, row) => (
                      <Button size="small" onClick={() => setSelected(row.task_id + '/' + row.attempt)}>
                        {t('qualityDetails')}
                      </Button>
                    ),
                  },
                ]}
              />
            </Loadable>
          </Panel>
        </div>
        {selected && <QualityDetailModal path={selected} onClose={() => setSelected(null)} />}
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 模拟交易 · 委托 / 账本                                              */
/* ------------------------------------------------------------------ */

type PaperAccount = { id: string; name: string; integrity_valid: boolean }
type PaperOrder = {
  id: string
  sequence: number
  instrument: string
  side: string
  quantity: number
  filled: number
  limit_price: string
  tif: string
  status: string
  reserved_cash: string
}
type LedgerEntry = {
  sha256: string
  payload: {
    seq: number
    kind: string
    session: number
    cash_delta: string
    reserve_delta: string
    quantity_delta: number
    sell_reserve_delta: number
    order_id: string | null
  }
}

function useAccountSelection() {
  const accounts = useLoad<{ items: PaperAccount[] }>('paper-accounts?limit=50')
  const [accountId, setAccountId] = useState('')
  useEffect(() => {
    if (!accountId && accounts.data?.items.length) setAccountId(accounts.data.items[0].id)
  }, [accountId, accounts.data])
  return { accounts, accountId, setAccountId }
}

function AccountPicker({
  accounts,
  value,
  onChange,
}: {
  accounts: { id: string; name: string }[]
  value: string
  onChange: (v: string) => void
}) {
  const { tf } = useLabels()
  return (
    <Select
      value={value || undefined}
      onChange={onChange}
      placeholder={tf('ui.selectPlaceholder')}
      style={{ minWidth: 220 }}
      aria-label={tf('ui.selectAccount')}
      options={accounts.map((a) => ({ value: a.id, label: a.name }))}
    />
  )
}

export function PaperOrdersPage() {
  const { tn, tf, t } = useLabels()
  const { accounts, accountId, setAccountId } = useAccountSelection()
  const orders = useLoad<{ items: PaperOrder[] }>(
    accountId ? 'paper-accounts/' + accountId + '/orders?limit=50' : null,
  )
  return (
    <FormalPage
      title={`${tn('nav.paper')} · ${tn('nav.paperOrders')}`}
      desc={tf('desc.paperOrders')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={() => {
            accounts.reload()
            orders.reload()
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="paper.manage">
        <Alert type="info" showIcon message={tf('ui.paperOrdersHint')} />
        <Panel
          title={tf('ui.selectAccount')}
          extra={<AccountPicker accounts={accounts.data?.items ?? []} value={accountId} onChange={setAccountId} />}
          testId="paper-orders-panel"
        >
          <Loadable loading={accounts.loading || orders.loading} error={accounts.error || orders.error} reload={() => {
            accounts.reload()
            orders.reload()
          }}>
            {!accounts.loading && (accounts.data?.items.length ?? 0) === 0 ? (
              <Alert type="info" showIcon message={t('paperEmpty')} />
            ) : (
              <Table<PaperOrder>
                className="qa-table"
                rowKey="id"
                size="small"
                dataSource={orders.data?.items ?? []}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                locale={{ emptyText: t('paperEmptyOrders') }}
                columns={[
                  { title: tf('ui.orderSequence'), dataIndex: 'sequence', width: 70 },
                  {
                    title: t('paperOrderId'),
                    dataIndex: 'id',
                    render: (v: string) => (
                      <span className="qa-mono qa-small" title={v}>
                        {short(v, 8)}
                      </span>
                    ),
                  },
                  { title: tf('ui.orderInstrument'), dataIndex: 'instrument' },
                  {
                    title: tf('ui.orderSide'),
                    dataIndex: 'side',
                    render: (v: string) => term(t, v === 'buy' ? 'ui.orderSideBuy' : 'ui.orderSideSell'),
                  },
                  { title: tf('ui.orderQty'), dataIndex: 'quantity', align: 'right' },
                  { title: tf('ui.orderFilled'), dataIndex: 'filled', align: 'right' },
                  { title: tf('ui.orderPrice'), dataIndex: 'limit_price', align: 'right' },
                  { title: tf('ui.orderTif'), dataIndex: 'tif' },
                  {
                    title: tf('ui.status'),
                    dataIndex: 'status',
                    render: (v: string) => <Tag>{term(t, 'paper_' + v)}</Tag>,
                  },
                ]}
              />
            )}
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

export function PaperLedgerPage() {
  const { tn, tf, t } = useLabels()
  const { accounts, accountId, setAccountId } = useAccountSelection()
  const ledger = useLoad<{ items: LedgerEntry[] }>(
    accountId ? 'paper-accounts/' + accountId + '/ledger?limit=50' : null,
  )
  return (
    <FormalPage
      title={`${tn('nav.paper')} · ${tn('nav.paperLedger')}`}
      desc={tf('desc.paperLedger')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={() => {
            accounts.reload()
            ledger.reload()
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="paper.manage">
        <Alert type="info" showIcon message={tf('ui.paperLedgerHint')} />
        <Panel
          title={tf('ui.selectAccount')}
          extra={<AccountPicker accounts={accounts.data?.items ?? []} value={accountId} onChange={setAccountId} />}
          testId="paper-ledger-panel"
        >
          <Loadable loading={accounts.loading || ledger.loading} error={accounts.error || ledger.error} reload={() => {
            accounts.reload()
            ledger.reload()
          }}>
            {!accounts.loading && (accounts.data?.items.length ?? 0) === 0 ? (
              <Alert type="info" showIcon message={t('paperEmpty')} />
            ) : (
              <Table<LedgerEntry>
                className="qa-table"
                rowKey={(r) => String(r.payload.seq)}
                size="small"
                dataSource={ledger.data?.items ?? []}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                locale={{ emptyText: tf('ui.empty') }}
                columns={[
                  { title: tf('ui.ledgerSeq'), dataIndex: ['payload', 'seq'], width: 80 },
                  {
                    title: tf('ui.ledgerKind'),
                    dataIndex: ['payload', 'kind'],
                    render: (v: string) => term(t, v),
                  },
                  { title: t('paperSession'), dataIndex: ['payload', 'session'], width: 80 },
                  { title: tf('ui.ledgerCash'), dataIndex: ['payload', 'cash_delta'], align: 'right' },
                  { title: tf('ui.ledgerReserve'), dataIndex: ['payload', 'reserve_delta'], align: 'right' },
                  { title: tf('ui.ledgerQty'), dataIndex: ['payload', 'quantity_delta'], align: 'right' },
                  { title: tf('ui.ledgerSell'), dataIndex: ['payload', 'sell_reserve_delta'], align: 'right' },
                  {
                    title: tf('ui.ledgerOrder'),
                    dataIndex: ['payload', 'order_id'],
                    render: (v: string | null) => (v ? short(v, 8) : '—'),
                  },
                  {
                    title: tf('ui.ledgerHash'),
                    dataIndex: 'sha256',
                    render: (v: string) => (
                      <span className="qa-mono qa-small" title={v}>
                        {short(v)}
                      </span>
                    ),
                  },
                ]}
              />
            )}
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 组合详情 / 再平衡                                                   */
/* ------------------------------------------------------------------ */

type Portfolio = { id: string; name: string; account_id: string; account_name: string; latest_target_id: string | null }
type PortfolioTarget = {
  id: string
  ordinal: number
  integrity_valid: boolean
  version: {
    id: string
    ordinal: number
    sha256: string
    config: { weights: Record<string, string>; max_weight: string; max_turnover: string; cash_weight: string }
  } | null
}
type RebalancePlan = { id: string; status: string; integrity_valid: boolean }

function PortfolioHeader({ portfolioId }: { portfolioId: string }) {
  const { tn, tf, t } = useLabels()
  const detail = useLoad<Portfolio>('portfolios/' + portfolioId)
  const targets = useLoad<{ items: PortfolioTarget[] }>('portfolios/' + portfolioId + '/targets')
  const plans = useLoad<{ items: RebalancePlan[] }>('portfolios/' + portfolioId + '/plans')
  const latest = targets.data?.items.find((t) => t.version?.id === detail.data?.latest_target_id) ?? targets.data?.items[0]

  return (
    <FormalPage
      title={`${tn('nav.portfolios')} · ${tf('title.portfolioDetail')}`}
      desc={tf('desc.portfolioDetail')}
      status="live"
      actions={<Space><BackLink to="/portfolios" label={tn('nav.portfolios')} /><Link to={'/portfolios/' + portfolioId + '/rebalance'}>{tf('title.portfolioRebalance')}</Link></Space>}
    >
      <Guard perm="portfolios.manage">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <Panel title={tf('ui.overview')} testId="portfolio-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={tf('ui.portfolioName')}>{detail.data.name}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.portfolioAccount')}>{detail.data.account_name}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')} span={2}>
                  <span className="qa-mono">{detail.data.id}</span>
                </Descriptions.Item>
              </Descriptions>
            </Panel>
          )}
        </Loadable>
          <Panel title={tf('ui.portfolioTargets')} flush testId="portfolio-targets">
            <Loadable loading={targets.loading} error={targets.error} reload={targets.reload}>
              {!latest ? (
                <Alert type="info" showIcon message={tf('ui.portfolioNoTarget')} className="formal-inner-alert" />
              ) : (
                <Table<{ symbol: string; weight: string }>
                  className="qa-table"
                  rowKey="symbol"
                  size="small"
                  pagination={false}
                  dataSource={Object.entries(latest.version?.config.weights ?? {}).map(([symbol, weight]) => ({ symbol, weight }))}
                  locale={{ emptyText: tf('ui.empty') }}
                  columns={[
                    { title: tf('ui.marketSymbol'), dataIndex: 'symbol' },
                    { title: tf('ui.portfolioWeights'), dataIndex: 'weight', align: 'right' },
                  ]}
                />
              )}
            </Loadable>
          </Panel>
        <Panel title={tf('ui.portfolioPlans')} flush testId="portfolio-plans">
          <Loadable loading={plans.loading} error={plans.error} reload={plans.reload}>
            <Table<RebalancePlan>
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={plans.data?.items ?? []}
              locale={{ emptyText: tf('ui.portfolioNoPlan') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v, 8)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.portfolioPlanStatus'),
                  dataIndex: 'status',
                  render: (v: string) => <Tag color={v === 'ready' ? 'success' : v === 'confirmed' ? 'blue' : undefined}>{term(t, 'portfolio_' + v)}</Tag>,
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

export function PortfolioDetailPage() {
  const { portfolioId = '' } = useParams()
  return <PortfolioHeader key={portfolioId} portfolioId={portfolioId} />
}

/* ------------------------------------------------------------------ */
/* 因子版本                                                            */
/* ------------------------------------------------------------------ */

type Dataset = {
  id: string
  name: string
  factor_version: string
  factor_spec: { expressions: Record<string, string>; window_sessions: number; available_at: string; source: string }
  created_at: string
}
type FactorRow = { dataset: string; name: string; formula: string; window: number; available_at: string; source: string }

export function QuantFactorsPage() {
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: Dataset[] }>('datasets')
  return (
    <FormalPage
      title={`${tn('nav.quant')} · ${tn('nav.quantFactors')}`}
      desc={tf('desc.quantFactors')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="datasets.read">
        <Loadable loading={loading} error={error} reload={reload}>
          <Panel title={tf('ui.factorList')} flush testId="quant-factors-panel">
            <Table<FactorRow>
              className="qa-table"
              rowKey={(r) => r.dataset + '-' + r.name}
              size="small"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={(data?.items ?? []).flatMap((d) =>
                Object.entries(d.factor_spec.expressions).map(([name, formula]) => ({
                  dataset: d.name,
                  name,
                  formula,
                  window: d.factor_spec.window_sessions,
                  available_at: d.factor_spec.available_at,
                  source: d.factor_spec.source,
                })),
              )}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                { title: tf('ui.datasetName'), dataIndex: 'dataset' },
                { title: t('factorTitle'), dataIndex: 'name' },
                { title: tf('ui.formula'), dataIndex: 'formula', render: (v: string) => <code className="formal-code">{v}</code> },
                { title: t('factorWindow'), dataIndex: 'window', width: 120 },
                { title: t('factorAvailable'), dataIndex: 'available_at', width: 130 },
                { title: t('factorSource'), dataIndex: 'source', width: 130 },
              ]}
            />
          </Panel>
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 原型表格化：策略中心 / 研究报告 / 量化数据集                          */
/* ------------------------------------------------------------------ */

export function StrategiesListPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const { data, loading, error, reload } = useLoad<{ items: Strategy[] }>('strategies')
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'close_momentum' | 'valuation_value'>('close_momentum')
  const [window_, setWindow] = useState('1')
  const [field, setField] = useState('pe_ttm')
  const [topN, setTopN] = useState('1')
  const [holdDays, setHoldDays] = useState('5')
  const [source, setSource] = useState(search.get('source') ?? '')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  async function create() {
    setBusy(true)
    setActionError('')
    try {
      const body =
        kind === 'valuation_value'
          ? {
              name: name.trim(),
              kind,
              params: {
                field,
                top_n: Number(topN) || 1,
                hold_days: Number(holdDays) || 5,
              },
            }
          : {
              name: name.trim(),
              kind: 'close_momentum' as const,
              params: { window: Number(window_) || 1 },
              ...(source.trim() ? { source_report_id: source.trim() } : {}),
            }
      await api('strategies', body)
      setName('')
      setSource('')
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={tn('nav.strategies')}
      desc={tf('desc.strategies')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="strategies.read">
        <Loadable loading={loading} error={error} reload={reload}>
          <Panel title={t('strategiesTitle')} flush testId="strategies-panel">
            <p className="qa-dim formal-note formal-inner-note">{t('strategiesHint')}</p>
            <Table<Strategy>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('strategiesEmpty') }}
              columns={[
                {
                  title: t('strategyName'),
                  dataIndex: 'name',
                  render: (_v, row) => (
                    <Link to={'/strategies/' + row.id} className="qa-link">
                      <strong>{row.name}</strong>
                    </Link>
                  ),
                },
                { title: t('strategyKind'), dataIndex: 'kind', width: 160 },
                {
                  title: t('strategyParams'),
                  width: 220,
                  render: (_v, row) =>
                    row.kind === 'valuation_value'
                      ? `${row.params.field} · top ${row.params.top_n} · hold ${row.params.hold_days}`
                      : String(row.params.window ?? '—'),
                },
                {
                  title: t('strategySource'),
                  render: (_v, row) =>
                    row.provenance?.report_id ? (
                      <Link to={'/reports/' + row.provenance.report_id} className="qa-link qa-mono qa-small">
                        {short(row.provenance.report_id, 8)}
                      </Link>
                    ) : (
                      tf('ui.unknown')
                    ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
                {
                  title: tf('ui.actions'),
                  width: 170,
                  render: (_v, row) => (
                    <Space size={10}>
                      <Link to={'/strategies/' + row.id} className="qa-link">
                        {tf('ui.view')}
                      </Link>
                      {can('backtests.submit') && (
                        <a
                          className="qa-link"
                          onClick={() =>
                            navigate(
                              '/backtests/new?strategy=' +
                                row.id +
                                (row.kind === 'valuation_value' ? '&engine=pit' : ''),
                            )
                          }
                        >
                          {t('strategyBacktest')}
                        </a>
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          </Panel>
        </Loadable>
        {can('strategies.manage') && (
          <Panel title={t('strategyCreate')} testId="strategy-create-panel">
            {source && kind === 'close_momentum' && (
              <p className="qa-dim formal-note">
                {t('strategySource')}: <span className="qa-mono qa-small">{source}</span>
              </p>
            )}
            <div className="formal-toolbar">
              <Input
                placeholder={t('strategyName')}
                aria-label={t('strategyName')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 200 }}
              />
              <Select
                style={{ width: 170 }}
                aria-label={t('strategyKind')}
                value={kind}
                onChange={setKind}
                options={[
                  { value: 'close_momentum', label: t('strategyKindMomentum') },
                  { value: 'valuation_value', label: t('strategyKindValuation') },
                ]}
              />
              {kind === 'close_momentum' ? (
                <>
                  <Input
                    placeholder={t('strategyWindow')}
                    aria-label={t('strategyWindow')}
                    type="number"
                    min={1}
                    max={30}
                    value={window_}
                    onChange={(e) => setWindow(e.target.value)}
                    style={{ width: 120 }}
                  />
                  <Input
                    placeholder={t('strategySource')}
                    aria-label={t('strategySource')}
                    value={source}
                    onChange={(e) => setSource(e.target.value)}
                    style={{ width: 280 }}
                  />
                </>
              ) : (
                <>
                  <Select
                    style={{ width: 130 }}
                    aria-label={t('strategyValuationField')}
                    value={field}
                    onChange={setField}
                    options={['pe_ttm', 'pb_mrq', 'ps_ttm', 'pcf_ncf_ttm'].map((f) => ({
                      value: f,
                      label: f,
                    }))}
                  />
                  <Input
                    placeholder={t('strategyTopN')}
                    aria-label={t('strategyTopN')}
                    type="number"
                    min={1}
                    max={20}
                    value={topN}
                    onChange={(e) => setTopN(e.target.value)}
                    style={{ width: 100 }}
                  />
                  <Input
                    placeholder={t('strategyHoldDays')}
                    aria-label={t('strategyHoldDays')}
                    type="number"
                    min={1}
                    max={20}
                    value={holdDays}
                    onChange={(e) => setHoldDays(e.target.value)}
                    style={{ width: 110 }}
                  />
                </>
              )}
              <Button type="primary" disabled={busy || !name.trim()} onClick={() => void create()}>
                {t('strategyCreate')}
              </Button>
            </div>
            {kind === 'valuation_value' && (
              <p className="qa-dim formal-note">{t('strategyValuationNote')}</p>
            )}
            {actionError && <Alert type="error" showIcon message={term(t, actionError)} />}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

type ReportItem = { id: string; created_at: string; sha256: string }
export function ReportsListPage() {
  const { tn, tf, t } = useLabels()
  const [cursor, setCursor] = useState<string | null>(null)
  const [history, setHistory] = useState<(string | null)[]>([])
  const path = 'reports' + (cursor ? '?cursor=' + encodeURIComponent(cursor) : '')
  const { data, loading, error, reload } = useLoad<{ items: ReportItem[]; next_cursor: string | null }>(path)
  return (
    <FormalPage
      title={tn('nav.reports')}
      desc={tf('desc.reports')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="models.read">
        <Panel title={t('reportsTitle')} flush testId="reports-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('reportsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<ReportItem>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={false}
              locale={{ emptyText: t('reportsEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (_v, row) => (
                    <Link to={'/reports/' + row.id} className="qa-link">
                      <span className="qa-mono qa-small">{row.id}</span>
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 200 },
                {
                  title: t('reportHash'),
                  dataIndex: 'sha256',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.actions'),
                  width: 280,
                  render: (_v, row) => (
                    <Space size={10}>
                      <Link to={'/reports/' + row.id} className="qa-link">
                        {t('reportOpen')}
                      </Link>
                      <a className="qa-link" href={'/api/v1/reports/' + row.id + '/download'}>
                        {t('reportDownload')}
                      </a>
                      <Link to={'/strategies?source=' + row.id} className="qa-link">
                        {t('reportStrategy')}
                      </Link>
                    </Space>
                  ),
                },
              ]}
            />
          </Loadable>
          <div className="formal-pager">
            <Button
              size="small"
              disabled={!history.length}
              onClick={() => {
                setCursor(history[history.length - 1])
                setHistory(history.slice(0, -1))
              }}
            >
              {t('qualityPrevious')}
            </Button>
            <Button
              size="small"
              disabled={!data?.next_cursor}
              onClick={() => {
                setHistory([...history, cursor])
                setCursor(data?.next_cursor ?? null)
              }}
            >
              {t('qualityNext')}
            </Button>
          </div>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

type QuantDataset = {
  id: string
  name: string
  config: { securities: number; sessions: number; seed: number }
  created_at: string
  factor_version: string
  factor_spec: { window_sessions: number; available_at: string; source: string; expressions: Record<string, string> }
}
export function QuantDatasetsTablePage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: QuantDataset[] }>('datasets')
  const [name, setName] = useState('')
  const [securities, setSecurities] = useState('5')
  const [sessions, setSessions] = useState('60')
  const [seed, setSeed] = useState('42')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  async function create() {
    setBusy(true)
    setActionError('')
    try {
      await api('datasets', {
        name: name.trim(),
        kind: 'synthetic_multi',
        config: { securities: Number(securities), sessions: Number(sessions), seed: Number(seed) },
      })
      setName('')
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.quant')} · ${tn('nav.quantDatasets')}`}
      desc={tf('desc.quantDatasets')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="datasets.read">
        <Panel title={t('datasetsTitle')} flush testId="datasets-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('datasetsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<QuantDataset>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('datasetsEmpty') }}
              columns={[
                { title: t('datasetName'), dataIndex: 'name' },
                { title: t('datasetSecurities'), dataIndex: ['config', 'securities'], width: 90 },
                { title: t('datasetSessions'), dataIndex: ['config', 'sessions'], width: 90 },
                { title: t('datasetSeed'), dataIndex: ['config', 'seed'], width: 80 },
                {
                  title: t('factorTitle'),
                  render: (_v, row) => (
                    <Link to="/quant/factors" className="qa-link qa-mono qa-small">
                      {row.factor_version}
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
              ]}
            />
          </Loadable>
        </Panel>
        {can('datasets.manage') && (
          <Panel title={t('datasetCreate')} testId="dataset-create-panel">
            <div className="formal-toolbar">
              <Input
                placeholder={t('datasetName')}
                aria-label={t('datasetName')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 220 }}
              />
              <Input
                type="number"
                min={3}
                max={20}
                aria-label={t('datasetSecurities')}
                value={securities}
                onChange={(e) => setSecurities(e.target.value)}
                addonBefore={t('datasetSecurities')}
                style={{ width: 180 }}
              />
              <Input
                type="number"
                min={20}
                max={120}
                aria-label={t('datasetSessions')}
                value={sessions}
                onChange={(e) => setSessions(e.target.value)}
                addonBefore={t('datasetSessions')}
                style={{ width: 190 }}
              />
              <Input
                type="number"
                aria-label={t('datasetSeed')}
                value={seed}
                onChange={(e) => setSeed(e.target.value)}
                addonBefore={t('datasetSeed')}
                style={{ width: 160 }}
              />
              <Button type="primary" disabled={busy || !name.trim()} onClick={() => void create()}>
                {t('datasetCreate')}
              </Button>
            </div>
            {actionError && <Alert type="error" showIcon message={term(t, actionError)} />}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 新建回测                                                            */
/* ------------------------------------------------------------------ */

type StrategyOption = { id: string; name: string; kind: string }
type PitDataset = { id: string; instrument_count: number; start_date: string; end_date: string }

export function BacktestNewPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const strategies = useLoad<{ items: StrategyOption[] }>('strategies')
  const [strategyId, setStrategyId] = useState(search.get('strategy') ?? '')
  const [engine, setEngine] = useState<'baseline' | 'qlib' | 'pit'>(
    search.get('engine') === 'pit' ? 'pit' : 'baseline',
  )
  const [pitDatasetId, setPitDatasetId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pitDatasets = useLoad<{ items: PitDataset[] }>(engine === 'pit' ? 'pit-datasets' : null)
  const [codes, setCodes] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [preparing, setPreparing] = useState(false)
  const [prepareMsg, setPrepareMsg] = useState('')
  const strategyOptions = (strategies.data?.items ?? []).filter((s) =>
    engine === 'pit' ? s.kind === 'close_momentum' || s.kind === 'valuation_value' : s.kind === 'close_momentum',
  )

  async function submit() {
    if (!strategyId || (engine === 'pit' && !pitDatasetId)) return
    setBusy(true)
    setError('')
    try {
      const body: Record<string, unknown> = { strategy_id: strategyId, engine }
      if (engine === 'pit') body.pit_dataset_id = pitDatasetId
      const task = await api<{ task_id: string }>('backtests', body, crypto.randomUUID(), 'POST')
      navigate('/backtests/' + task.task_id)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  async function prepareDataset() {
    const codeList = codes.split(/[\n,，\s]+/).map((s) => s.trim()).filter(Boolean)
    if (!codeList.length || !startDate || !endDate) return
    setPreparing(true)
    setPrepareMsg('')
    try {
      await api<{ task_id: string }>(
        'pit-datasets',
        { codes: codeList, start_date: startDate, end_date: endDate },
        crypto.randomUUID(),
        'POST',
      )
      setPrepareMsg(t('backtestPitPreparing'))
      pitDatasets.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setPrepareMsg(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setPreparing(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tn('nav.backtestsNew')}`}
      desc={tf('desc.backtestsNew')}
      status="live"
      actions={<BackLink to="/backtests" label={tn('nav.backtests')} />}
    >
      <Guard perm="backtests.submit">
        <Alert type="warning" showIcon message={t('backtestExploratory')} />
        <Panel title={t('backtestsTitle')} testId="backtest-new-panel">
          <p className="qa-dim formal-note">{t('backtestsHint')}</p>
          <Loadable loading={strategies.loading} error={strategies.error} reload={strategies.reload}>
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 260 }}
                value={strategyId || undefined}
                onChange={setStrategyId}
                aria-label={t('backtestSelect')}
                placeholder={t('backtestSelect')}
                options={strategyOptions.map((s) => ({ value: s.id, label: `${s.name} · ${s.kind}` }))}
              />
              <Select
                style={{ width: 220 }}
                value={engine}
                onChange={(v) => {
                  setEngine(v)
                  const current = (strategies.data?.items ?? []).find((s) => s.id === strategyId)
                  const compatible = current && (v === 'pit'
                    ? current.kind === 'close_momentum' || current.kind === 'valuation_value'
                    : current.kind === 'close_momentum')
                  if (!compatible) setStrategyId('')
                }}
                aria-label={t('backtestEngine')}
                options={[
                  { value: 'baseline', label: t('backtestBaseline') },
                  { value: 'qlib', label: t('backtestQlib') },
                  { value: 'pit', label: t('backtestPit') },
                ]}
              />
              <Button
                type="primary"
                disabled={busy || !strategyId || (engine === 'pit' && !pitDatasetId)}
                onClick={() => void submit()}
              >
                {t('backtestRun')}
              </Button>
            </div>
            {!strategies.loading && strategyOptions.length === 0 && (
              <Alert
                type="info"
                showIcon
                message={t('backtestNoStrategy')}
                action={
                  <Button size="small" onClick={() => navigate('/strategies')}>
                    {t('backtestGoStrategies')}
                  </Button>
                }
              />
            )}
          </Loadable>
          {engine === 'pit' && <Alert type="info" showIcon message={t('backtestPitScope')} />}
          {engine === 'pit' && (
            <Panel title={t('backtestPitDataset')} flush>
              <div style={{ padding: 12 }}>
                <Loadable loading={pitDatasets.loading} error={pitDatasets.error} reload={pitDatasets.reload}>
                  <Select
                    style={{ width: '100%' }}
                    value={pitDatasetId || undefined}
                    onChange={setPitDatasetId}
                    aria-label={t('backtestPitSelect')}
                    placeholder={t('backtestPitSelect')}
                    options={(pitDatasets.data?.items ?? []).map((d) => ({
                      value: d.id,
                      label: `${d.instrument_count} · ${d.start_date} → ${d.end_date} · ${d.id.slice(0, 8)}`,
                    }))}
                  />
                  {(pitDatasets.data?.items ?? []).length === 0 && !pitDatasets.loading && (
                    <p className="qa-dim">{t('backtestPitEmpty')}</p>
                  )}
                </Loadable>
              </div>
              <div style={{ padding: '0 12px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
                <Input.TextArea
                  rows={3}
                  value={codes}
                  onChange={(e) => setCodes(e.target.value)}
                  placeholder={t('backtestPitCodes')}
                />
                <Space wrap>
                  <Input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} aria-label={t('backtestPitStart')} />
                  <Input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} aria-label={t('backtestPitEnd')} />
                  <Button disabled={preparing} onClick={() => void prepareDataset()}>
                    {t('backtestPitSubmit')}
                  </Button>
                </Space>
                {prepareMsg && <p className="qa-dim">{prepareMsg}</p>}
              </div>
            </Panel>
          )}
          {error && <Alert type="error" showIcon message={term(t, error)} />}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

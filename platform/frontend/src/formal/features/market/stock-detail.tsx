import { useTranslation } from 'react-i18next'
import { useLoad, Panel, Loadable, KpiRow, KpiCard } from '../../kit'
import i18n from '../../i18n'
import { Button, Alert, Spin, Descriptions, Table, Tag, Tabs, Space, Select } from 'antd'
import { ReloadOutlined, ArrowLeftOutlined } from '@ant-design/icons'
import { Link, useParams, useNavigate } from 'react-router-dom'
import { useFormal } from '../../context'
import { useChartColorsFor, DailyPriceChart } from '@/components/price-chart'
import { useState } from 'react'
import type { ColumnsType } from 'antd/es/table'
import { FormalPage, Guard } from '../../components'
import { BarsResponse, DailyChange, Instrument, Mapping, ReportItem, short } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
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

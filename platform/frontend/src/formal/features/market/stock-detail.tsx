import { useTranslation } from 'react-i18next'
import { useLoad, Panel, Loadable, KpiRow, KpiCard } from '../../kit'
import { Button, Alert, Spin, Descriptions, Table, Tabs, Space, Select } from 'antd'
import { ReloadOutlined, ArrowLeftOutlined } from '@ant-design/icons'
import { Link, useParams, useNavigate } from 'react-router-dom'
import { useFormal } from '../../context'
import { useChartColorsFor, DailyPriceChart } from '@/components/price-chart'
import { useState } from 'react'
import type { ColumnsType } from 'antd/es/table'
import { FormalPage, Guard } from '../../components'
import { BarsResponse, DailyChange, Instrument, Mapping } from '../shared'
import {
  StockFundamentals,
  StockNews,
  StockQuantSummary,
  StockRealtime,
  StockReports,
} from './stock-panels'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

// Mirrors the server's A-share identity so the page can ask for CN-only evidence without guessing.
const cnSymbolPattern = /^(?:(?:60|68)\d{4}\.SH|(?:00|30)\d{4}\.SZ|(?:4\d{5}|8\d{5}|92\d{4})\.BJ)$/
const exchangeToMkt: Record<string, string> = { XSHG: 'SH', XSHE: 'SZ', XBSE: 'BJ', SH: 'SH', SZ: 'SZ', BJ: 'BJ' }

export function cnResearchKey(localSymbol: string | undefined, market?: string): string | null {
  if (!localSymbol) return null
  const upper = localSymbol.trim().toUpperCase()
  if (cnSymbolPattern.test(upper)) {
    const [code, mkt] = upper.split('.')
    return `CN:${mkt}:${code}`
  }
  const mkt = market ? exchangeToMkt[market.toUpperCase()] : undefined
  if (mkt && /^\d{6}$/.test(upper)) {
    const full = `${upper}.${mkt}`
    if (cnSymbolPattern.test(full)) return `CN:${mkt}:${upper}`
  }
  return null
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
    ? [detail.data.local_symbol, detail.data.name, detail.data.market].filter(Boolean).join(' · ')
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
      <Guard perm="market.read">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <Panel title={tf('ui.overview')} testId="stock-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={tf('ui.marketSymbol')}>{detail.data.local_symbol}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.instrumentName')}>{detail.data.name || '—'}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.marketExchange')}>{detail.data.market}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.marketCurrency')}>{detail.data.currency}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.marketStatus')}>{detail.data.status}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')}>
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
            {detail.data && ['XSHG', 'XSHE', 'XBSE'].includes(detail.data.market) && <StockRealtime instrumentId={instrumentId} />}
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
          { key: 'news', label: tn('stock.tabs.news'), children: <StockNews researchKey={cnResearchKey(detail.data?.local_symbol, detail.data?.market)} ready={!!detail.data} /> },
          { key: 'research', label: tn('stock.tabs.research'), children: <StockReports key={instrumentId} instrumentId={instrumentId} /> },
        ]} />

      </Guard>
    </FormalPage>
  )
}

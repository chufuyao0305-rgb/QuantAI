import { useTranslation } from 'react-i18next'
import { useState, useMemo } from 'react'
import { useLoad, Panel, Loadable } from '../../kit'
import type { ColumnsType } from 'antd/es/table'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { Alert, Button, Input, Select, Table } from 'antd'
import { ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { DailyChange, DailyQuote, Instrument } from '../shared'
import { MarketOverviewPanel } from './market-overview-panel'
import { LiveTickerBar } from './live-ticker-bar'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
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
      <Guard perm="market.read">
        <LiveTickerBar />
        <MarketOverviewPanel />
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

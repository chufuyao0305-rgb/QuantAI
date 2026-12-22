import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import { useLoad, Panel, Loadable } from '../../kit'
import type { ColumnsType } from 'antd/es/table'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { Alert, Button, Input, Select, Table } from 'antd'
import { CloudDownloadOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { DailyChange, DailyQuote, Instrument } from '../shared'
import { MarketOverviewPanel } from './market-overview-panel'
import { LiveTickerBar } from './live-ticker-bar'

type InstrumentsPageResponse = {
  items: Instrument[]
  total?: number
  page?: number
  page_size?: number
  markets?: string[]
}

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

export function MarketQuotesPage() {
  const { tn, tf, t } = useLabels()
  const { api, can, onExpired } = useFormal()
  const [input, setInput] = useState('')
  const [query, setQuery] = useState('')
  const [market, setMarket] = useState('')
  const [page, setPage] = useState(1)
  const [syncing, setSyncing] = useState(false)
  const [syncMsg, setSyncMsg] = useState<{ type: 'success' | 'error'; text: string } | null>(null)
  const pageSize = 20

  const params = new URLSearchParams({
    query,
    page: String(page),
    page_size: String(pageSize),
  })
  if (market) params.set('market', market)
  const path = 'instruments?' + params.toString()
  const { data, loading, error, reload } = useLoad<InstrumentsPageResponse>(path)
  const rows = data?.items ?? []
  const total = data?.total ?? rows.length
  const markets = data?.markets ?? Array.from(new Set(rows.map((i) => i.market))).sort()

  const quoteParams = new URLSearchParams(rows.map((row) => ['ids', row.instrument_id]))
  const quotes = useLoad<{ items: Record<string, DailyQuote> }>(
    rows.length ? 'instruments/daily-quotes?' + quoteParams : null,
  )
  const quoteFor = (row: Instrument) => quotes.loading || quotes.error ? undefined : quotes.data?.items[row.instrument_id]

  function search() {
    setPage(1)
    setQuery(input.trim())
  }

  async function syncCatalog() {
    setSyncing(true)
    setSyncMsg(null)
    try {
      const res = await api<{ source: string; total: number; inserted: number; updated: number }>(
        'instruments/sync-catalog',
        { source: 'auto' },
      )
      setSyncMsg({
        type: 'success',
        text: tf('ui.syncCatalogDone', {
          source: res.source,
          total: res.total,
          inserted: res.inserted,
          updated: res.updated,
        }),
      })
      setPage(1)
      reload()
      quotes.reload()
    } catch (e) {
      if (e === 'expired') onExpired()
      else setSyncMsg({ type: 'error', text: String(e) })
    } finally {
      setSyncing(false)
    }
  }

  const columns: ColumnsType<Instrument> = [
    {
      title: tf('ui.marketSymbol'),
      dataIndex: 'local_symbol',
      width: 100,
      render: (_v, row) => (
        <Link to={'/stocks/' + row.instrument_id} className="qa-link">
          <strong>{row.local_symbol}</strong>
        </Link>
      ),
    },
    {
      title: tf('ui.instrumentName'),
      dataIndex: 'name',
      width: 130,
      render: (_v, row) => (
        <Link to={'/stocks/' + row.instrument_id} className="qa-link">
          {row.name || '—'}
        </Link>
      ),
    },
    { title: tf('ui.marketExchange'), dataIndex: 'market', width: 90 },
    { title: tf('ui.tradeDate'), width: 110, render: (_, row) => quoteFor(row)?.trade_date ?? '—' },
    { title: tf('ui.close'), align: 'right', render: (_, row) => quoteFor(row)?.close ?? '—' },
    { title: tn('common.changePct'), align: 'right', render: (_, row) => <DailyChange quote={quoteFor(row)} /> },
    { title: tf('ui.volume'), align: 'right', render: (_, row) => quoteFor(row)?.volume_shares ?? '—' },
    { title: tf('ui.turnover'), align: 'right', render: (_, row) => quoteFor(row)?.turnover_amount ?? '—' },
    { title: tf('ui.marketCurrency'), dataIndex: 'currency', width: 80 },
    { title: tf('ui.marketStatus'), dataIndex: 'status', width: 90 },
    {
      title: tf('ui.marketProviders'),
      render: (_v, row) => (
        <span className="qa-dim">{row.mappings.map((m) => m.provider + ':' + m.provider_symbol).join(' · ')}</span>
      ),
    },
    {
      title: tf('ui.actions'),
      width: 80,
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
        {syncMsg && (
          <Alert
            type={syncMsg.type}
            showIcon
            closable
            onClose={() => setSyncMsg(null)}
            message={syncMsg.text}
          />
        )}
        <Panel
          title={tf('ui.instrumentList')}
          extra={
            <span className="qa-dim">
              {tf('ui.instrumentCount', { n: total })}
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
            {can('snapshots.manage') && (
              <Button
                icon={<CloudDownloadOutlined />}
                loading={syncing}
                onClick={syncCatalog}
                data-testid="sync-catalog-btn"
              >
                {tf('ui.syncCatalog')}
              </Button>
            )}
          </div>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<Instrument>
              className="qa-table"
              rowKey="instrument_id"
              size="small"
              columns={columns}
              loading={rows.length > 0 && quotes.loading}
              scroll={{ x: 1180 }}
              dataSource={rows}
              pagination={{
                current: page,
                pageSize,
                total,
                showSizeChanger: false,
                hideOnSinglePage: true,
                onChange: setPage,
              }}
              locale={{ emptyText: tf('ui.empty') }}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

import { useTranslation } from 'react-i18next'
import { useEffect, useRef, useState } from 'react'
import { useLoad, Panel, Loadable } from '../../kit'
import type { ColumnsType } from 'antd/es/table'
import { Link, useSearchParams } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { Alert, Button, Checkbox, Input, Select, Space, Table } from 'antd'
import { CloudDownloadOutlined, ReloadOutlined, SearchOutlined, SwapOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { MarketOverviewPanel, type MarketSummary } from './market-overview-panel'
import { CompareModal } from './compare-modal'
import {
  amount, Change, Flow, LicenseNote, num, pct, percentPoints, StatusTags, StockLink, tone, useIndustry, useMarketError,
  useMkt, useWatchlists, wan, WatchButton, yi, type Num, type Quote, type QuotePage,
} from './market-shared'

const PAGE_SIZE = 30

function QuotesBody({ summary }: { summary: ReturnType<typeof useLoad<MarketSummary>> }) {
  const { t: tf } = useTranslation('formal')
  const m = useMkt()
  const ind = useIndustry()
  const fail = useMarketError()
  const { api, can } = useFormal()
  const [search, setSearch] = useSearchParams()
  const get = (k: string, d = '') => search.get(k) ?? d
  const query = get('q'), market = get('market'), board = get('board'), industry = get('industry')
  const sort = get('sort', 'turnover'), order = get('order', 'desc')
  const page = Math.max(1, Number(get('page', '1')) || 1)
  const excludeSt = get('nost') === '1', delisted = get('delisted') === '1'
  const [input, setInput] = useState(query)
  useEffect(() => setInput(query), [query])
  const tableRef = useRef<HTMLDivElement>(null)
  const [syncing, setSyncing] = useState(false)
  const [notice, setNotice] = useState<{ type: 'success' | 'error'; text: string }>()
  const [selected, setSelected] = useState<Quote[]>([])
  const [comparing, setComparing] = useState(false)
  const watch = useWatchlists()

  function update(patch: Record<string, string>) {
    const next = new URLSearchParams(search)
    next.delete('page')
    for (const [k, v] of Object.entries(patch)) {
      if (v) next.set(k, v)
      else next.delete(k)
    }
    setSearch(next, { replace: true })
  }

  const params = new URLSearchParams({ query, sort, order, page: String(page), page_size: String(PAGE_SIZE) })
  if (market) params.set('market', market)
  if (board) params.set('board', board)
  if (industry) params.set('industry', industry)
  if (excludeSt) params.set('exclude_st', 'true')
  if (delisted) params.set('include_delisted', 'true')
  const quotes = useLoad<QuotePage>('market/quotes?' + params)
  const data = quotes.data
  const filtered = Boolean(query || market || board || industry || excludeSt || delisted)
  const hasFlow = Boolean(data?.moneyflow_date) && data?.moneyflow_date === data?.as_of
  const hasCap = (data?.items ?? []).some((r) => r.mcap_yi != null) || sort === 'mcap_yi'

  async function syncCatalog() {
    setSyncing(true)
    setNotice(undefined)
    try {
      const res = await api<{ source: string; total: number; inserted: number; updated: number }>('instruments/sync-catalog', { source: 'auto' })
      setNotice({ type: 'success', text: tf('ui.syncCatalogDone', res) })
      quotes.reload()
    } catch (e) {
      const text = fail(e)
      if (text) setNotice({ type: 'error', text })
    } finally {
      setSyncing(false)
    }
  }

  const col = (key: string, title: string, render: (v: Num, r: Quote) => unknown): ColumnsType<Quote>[number] => ({
    key, dataIndex: key, title, align: 'right', sorter: true, showSorterTooltip: false, sortDirections: ['descend', 'ascend'],
    sortOrder: sort === key ? (order === 'asc' ? 'ascend' : 'descend') : null,
    render: (v: Num, r: Quote) => render(v, r) as string,
  })

  const columns: ColumnsType<Quote> = [
    {
      key: 'local_symbol', dataIndex: 'local_symbol', title: m('symbol'), width: 88, fixed: 'left', sorter: true, showSorterTooltip: false,
      sortOrder: sort === 'local_symbol' ? (order === 'asc' ? 'ascend' : 'descend') : null,
      render: (v: string, r) => <span className="qa-mono"><StockLink id={r.instrument_id}>{v}</StockLink></span>,
    },
    { title: m('name'), dataIndex: 'name', width: 130, fixed: 'left', render: (v: string, r) => <span className="qa-nowrap"><StockLink id={r.instrument_id}>{v || '—'}</StockLink><StatusTags q={r} /></span> },
    col('close', m('close'), (v, r) => <span className={'qa-tabnum ' + tone(r.return_1)}>{num(v)}</span>),
    col('return_1', m('changePct'), (v) => <Change value={v} />),
    col('turnover', m('turnover'), (v) => <span className="qa-tabnum">{amount(v)}</span>),
    col('return_5', m('ret5'), (v) => <Change value={v} />),
    col('return_20', m('ret20'), (v) => <Change value={v} />),
    hasFlow ? col('turnover_pct', m('turnoverRate'), (v) => pct(percentPoints(v), 2, false)) : col('volume_ratio_5', m('volumeRatio'), (v) => num(v)),
    hasFlow ? col('main_net_wan', m('mainFlow'), (v) => <Flow value={wan(v)} />) : col('rsi_14', m('rsi'), (v) => num(v, 1)),
    col('pe_ttm', m('pe'), (v) => num(v)),
    hasCap ? col('mcap_yi', m('mcap'), (v) => amount(yi(v))) : col('pb_mrq', m('pb'), (v) => num(v)),
    { title: m('industry'), dataIndex: 'industry', width: 96, render: (v: string) => <button type="button" className="mkt-linkbtn" onClick={() => update({ industry: v })}>{ind(v)}</button> },
    ...(can('watchlists.manage') ? [{ title: '', key: 'watch', width: 44, render: (_: unknown, r: Quote) => <WatchButton w={watch} id={r.instrument_id} compact /> }] : []),
  ]

  return (
    <>
      {watch.holder}
      <div className="mkt-meta">
        <span className="qa-small">{data?.as_of && data.source_id === 'pit_lake' ? m('asOf', { date: data.as_of }) : data?.items.length ? m('snapshotSource') : ''}</span>
        <LicenseNote />
      </div>
      <MarketOverviewPanel summary={summary} onIndustry={(v) => {
        update({ industry: v })
        tableRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      }} />
      {notice && <Alert className="qa-mb12" type={notice.type} showIcon closable onClose={() => setNotice(undefined)} message={notice.text} />}
      <div ref={tableRef}>
        <Panel title={m('quoteTable')} testId="market-quotes-panel"
          extra={
            <Space size={8}>
              <span className="qa-dim qa-small">{m('count', { n: data?.total ?? 0 })}</span>
              <Button size="small" icon={<SwapOutlined />} disabled={!selected.length} onClick={() => setComparing(true)}>
                {m('compare')}{selected.length ? ` (${selected.length})` : ''}
              </Button>
              {can('snapshots.manage') && (
                <Button size="small" icon={<CloudDownloadOutlined />} loading={syncing} onClick={() => void syncCatalog()} data-testid="sync-catalog-btn">
                  {m('syncCatalog')}
                </Button>
              )}
            </Space>
          }>
          <div className="mkt-toolbar">
            <Input.Search allowClear prefix={<SearchOutlined />} placeholder={m('search')} aria-label={m('search')} value={input}
              onChange={(e) => setInput(e.target.value)} onSearch={(v) => update({ q: v.trim() })} style={{ width: 240 }} />
            <Select aria-label={m('allMarkets')} value={market} onChange={(v) => update({ market: v })} style={{ width: 120 }}
              options={[{ value: '', label: m('allMarkets') }, ...['XSHG', 'XSHE', 'XBSE'].map((v) => ({ value: v, label: m('ex.' + v) }))]} />
            <Select aria-label={m('allBoards')} value={board} onChange={(v) => update({ board: v })} style={{ width: 120 }}
              options={[{ value: '', label: m('allBoards') }, ...['main', 'chinext', 'star', 'bj'].map((v) => ({ value: v, label: m('board.' + v) }))]} />
            <Select aria-label={m('allIndustries')} showSearch optionFilterProp="label" value={industry} onChange={(v) => update({ industry: v })} style={{ width: 150 }}
              options={[{ value: '', label: m('allIndustries') }, ...(data?.industries ?? (industry ? [industry] : [])).map((v) => ({ value: v, label: ind(v) }))]} />
            <Checkbox checked={excludeSt} onChange={(e) => update({ nost: e.target.checked ? '1' : '' })}>{m('excludeSt')}</Checkbox>
            <Checkbox checked={delisted} onChange={(e) => update({ delisted: e.target.checked ? '1' : '' })}>{m('includeDelisted')}</Checkbox>
            {filtered && <Button size="small" type="link" onClick={() => setSearch(new URLSearchParams(), { replace: true })}>{m('clearFilters')}</Button>}
          </div>
          <Loadable loading={quotes.loading && !data} error={quotes.error} reload={quotes.reload}>
            {data && data.total === 0 && !filtered ? (
              <Alert type="info" showIcon message={m('emptyCatalog')} action={(can('snapshots.manage') || can('pit.manage')) && <Link to="/data/syncs">{m('dataCenter')}</Link>} />
            ) : (
              <Table<Quote> className="qa-table" size="small" rowKey="instrument_id" columns={columns} dataSource={data?.items ?? []}
                loading={quotes.loading} scroll={{ x: 1280 }} locale={{ emptyText: m('noMatch') }}
                rowSelection={{
                  selectedRowKeys: selected.map((s) => s.instrument_id), preserveSelectedRowKeys: true, hideSelectAll: true, columnWidth: 32,
                  getCheckboxProps: (r) => ({ disabled: !r.lake_id || (selected.length >= 6 && !selected.some((s) => s.instrument_id === r.instrument_id)) }),
                  onChange: (keys, rows) => {
                    const known = new Map([...selected, ...rows.filter(Boolean)].map((r) => [r.instrument_id, r]))
                    setSelected(keys.map((k) => known.get(String(k))).filter((r): r is Quote => !!r))
                  },
                }}
                pagination={{ current: page, pageSize: PAGE_SIZE, total: data?.total ?? 0, showSizeChanger: false, hideOnSinglePage: true, showQuickJumper: true }}
                onChange={(pg, _f, s, extra) => {
                  if (extra.action === 'sort') {
                    const one = Array.isArray(s) ? s[0] : s
                    update(one?.order ? { sort: String(one.columnKey), order: one.order === 'ascend' ? 'asc' : 'desc' } : { sort: '', order: '' })
                  } else if (extra.action === 'paginate') {
                    update({ page: pg.current && pg.current > 1 ? String(pg.current) : '' })
                  }
                }} />
            )}
          </Loadable>
        </Panel>
      </div>
      <CompareModal open={comparing} initial={selected} onClose={() => setComparing(false)} />
    </>
  )
}

export function MarketQuotesPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  const summary = useLoad<MarketSummary>('market/summary?top_n=10', 'market.read')
  const [revision, setRevision] = useState(0)
  return (
    <FormalPage title={`${tn('nav.market')} · ${tn('nav.marketQuotes')}`} desc={tf('desc.marketQuotes')} status="live"
      actions={<Button size="small" icon={<ReloadOutlined />} onClick={() => { summary.reload(); setRevision((n) => n + 1) }}>{t('reload')}</Button>}>
      <Guard perm="market.read">
        <QuotesBody key={revision} summary={summary} />
      </Guard>
    </FormalPage>
  )
}

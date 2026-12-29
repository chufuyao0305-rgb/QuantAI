import { useTranslation } from 'react-i18next'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useLoad, Panel, Loadable } from '../../kit'
import { Button, Alert, Descriptions, Table, Tabs, Space, Segmented, Switch, Collapse, Tag, Dropdown } from 'antd'
import { ReloadOutlined, ArrowLeftOutlined, SwapOutlined, ThunderboltOutlined, DownOutlined } from '@ant-design/icons'
import { Link, useParams, useNavigate } from 'react-router-dom'
import { useFormal } from '../../context'
import { useChartColorsFor, DailyPriceChart } from '@/components/price-chart'
import { FormalPage, Guard } from '../../components'
import { fmtCnTime, type Mapping } from '../shared'
import { StockNews, StockReports } from './stock-panels'
import { CompareModal } from './compare-modal'
import { FinancialPanel, FlowPanel, PeersPanel, QuantPanel, ValuationPanel, providerCode, type Bar, type Kline, type Profile } from './stock-sections'
import {
  amount, Change, Flow, LicenseNote, num, pct, percentPoints, StatusTags, stockPath, tone, useIndustry, useMarketError,
  useMkt, useWatchlists, wan, WatchButton, yi, type LiveResponse, type Num,
} from './market-shared'

const RANGES = { '1m': 20, '3m': 60, '6m': 120, '1y': 250, '3y': 750, all: 100000 } as const
type Range = keyof typeof RANGES
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function Stat({ label, children }: { label: string; children: ReactNode }) {
  return <div><div className="mkt-stat-label">{label}</div><div className="mkt-stat-value">{children}</div></div>
}

export function StockDetailPage() {
  const { instrumentId = '' } = useParams()
  const navigate = useNavigate()
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const isId = UUID_RE.test(instrumentId)
  const resolved = useLoad<{ instrument_id: string }>(!isId && instrumentId ? 'market/resolve?key=' + encodeURIComponent(instrumentId) : null, 'market.read')
  const target = resolved.data?.instrument_id
  useEffect(() => {
    if (!isId && target) navigate(stockPath(target), { replace: true })
  }, [isId, target, navigate])

  if (isId) return <StockDetail key={instrumentId} id={instrumentId} />
  return (
    <FormalPage title={`${tn('nav.market')} · ${tf('title.stockDetail')}`} desc={tf('desc.stockDetail')} status="live">
      <Guard perm="market.read">
        <Loadable loading={!resolved.error} error={resolved.error} reload={resolved.reload}>{null}</Loadable>
      </Guard>
    </FormalPage>
  )
}

function StockDetail({ id }: { id: string }) {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  const m = useMkt()
  const ind = useIndustry()
  const fail = useMarketError()
  const navigate = useNavigate()
  const { api, prefs, can } = useFormal()
  const colors = useChartColorsFor(prefs.theme, prefs.convention)
  const [basis, setBasis] = useState<'qfq' | 'hfq' | 'raw'>('qfq')
  const [range, setRange] = useState<Range>(prefs.defaultDateRange ?? '6m')
  const [showEvents, setShowEvents] = useState(true)
  const [tab, setTab] = useState('quote')
  const [comparing, setComparing] = useState(false)
  const [live, setLive] = useState<LiveResponse['items'][string]>()
  const [liveState, setLiveState] = useState<{ busy?: boolean; error?: string }>({})
  const profile = useLoad<Profile>('market/stocks/' + id, 'market.read')
  const kline = useLoad<Kline>(`market/stocks/${id}/kline?basis=${basis}`, 'market.read')
  const p = profile.data
  const k = kline.error ? undefined : kline.data
  const barsMissing = ['missing', 'SNAPSHOT_REQUIRED', 'ARTIFACT_INVALID'].includes(kline.error)

  async function refreshLive() {
    setLiveState({ busy: true })
    try {
      const r = await api<LiveResponse>('market/live-quotes?ids=' + id)
      const q = r.items[id]
      if (q) {
        setLive(q)
        setLiveState(q.as_of && profile.data?.quote.trade_date && q.as_of.slice(0, 10) <= profile.data.quote.trade_date ? { error: m('liveStale') } : {})
      } else setLiveState({ error: m('liveUnavailable') })
    } catch (e) {
      const text = fail(e)
      setLiveState({ error: text ? m('liveUnavailable') : undefined })
    }
  }

  const q = p?.quote
  const lakeId = p?.instrument.lake_id ?? null
  const key = lakeId ?? ''
  const chartBars = useMemo(() => (k?.items ?? []).map((b) => ({
    date: b.trade_date, open: b.open, high: b.high, low: b.low, close: b.close, volume: b.volume_shares,
  })), [k])

  const events = useMemo(() => {
    if (!k) return []
    const days = k.items.map((b) => b.trade_date)
    const snap = (d: string) => days.find((x) => x >= d)
    const out: { date: string; mark: string; text: string }[] = k.events.map((e) => e.kind === 'ex_rights'
      ? { date: e.date, mark: m('exRights'), text: `${m('exRightsLabel')} · ${m('exRatio', { ratio: e.ratio?.toFixed(4) })}` }
      : { date: e.date, mark: m('codeChange'), text: m('codeChangeLabel', { code: e.predecessor?.split(':').pop() }) })
    for (const f of p?.fundamentals ?? []) {
      if (!days.length || !f.disclosed_at || f.disclosed_at < days[0]) continue
      const d = snap(f.disclosed_at)
      if (d) out.push({ date: d, mark: m('disclosure'), text: m('disclosureLabel', { period: f.report_period }) })
    }
    return out.sort((a, b) => b.date.localeCompare(a.date))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [k, p, prefs.locale])
  const markers = useMemo(() => (showEvents ? events.map((e) => ({ date: e.date, text: e.mark })) : []), [events, showEvents])

  const liveOn = Boolean(live && live.as_of && live.as_of.slice(0, 10) > (q?.trade_date ?? ''))
  const view = liveOn && live
    ? { price: live.price, change: live.change, ret: percentPoints(live.change_pct), open: live.open, high: live.high, low: live.low,
        prev: live.prev_close, volume: live.volume, turnover: live.amount, rate: live.turnover_pct, pe: live.pe_ttm || q?.pe_ttm, cap: live.mcap_yi || q?.mcap_yi }
    : { price: q?.close, change: q?.change, ret: q?.return_1, open: q?.open, high: q?.high, low: q?.low,
        prev: q?.prev_close, volume: q?.volume, turnover: q?.turnover, rate: q?.turnover_pct, pe: q?.pe_ttm, cap: q?.mcap_yi }
  const amplitude = view.high != null && view.low != null && view.prev ? (view.high - view.low) / view.prev : null
  const rel = (v: Num) => (v != null && view.prev ? tone(v - view.prev) : 'flat')

  const title = q ? `${q.name || q.local_symbol} ${q.name ? q.local_symbol : ''}`.trim() : `${tn('nav.market')} · ${tf('title.stockDetail')}`
  const research = '/ai-research/new?instrument=' + encodeURIComponent(id)
  const jumps = [
    ...(can('analyses.submit') ? [{ key: 'ai', path: research, label: m('newResearch') }] : []),
    ...(key && can('alerts.manage') ? [{ key: 'alert', path: '/alerts/rules?instrument=' + encodeURIComponent(key), label: m('alert') }] : []),
    ...(can('strategies.read') ? [{ key: 'intraday', path: '/alerts/intraday', label: m('intraday') }] : []),
    ...(key && can('backtests.submit') ? [{ key: 'bt', path: '/backtests/new?engine=pit_lake&symbols=' + providerCode(key), label: m('backtest') }] : []),
  ]

  const barsBlock = (
    <Panel title={m('kline')} testId="stock-bars"
      extra={
        <Space size={8} wrap>
          <Segmented size="small" value={range} onChange={(v) => setRange(v as Range)}
            options={(Object.keys(RANGES) as Range[]).map((r) => ({ value: r, label: m('range.' + r) }))} />
          <Segmented size="small" value={basis} onChange={(v) => setBasis(v as typeof basis)}
            options={(['qfq', 'hfq', 'raw'] as const).map((b) => ({ value: b, label: m('basis.' + b) }))} />
          {events.length > 0 && <Space size={4}><Switch size="small" checked={showEvents} onChange={setShowEvents} aria-label={m('markers')} /><span className="qa-small">{m('markers')}</span></Space>}
        </Space>
      }>
      {barsMissing ? <Alert type="info" showIcon message={m('noBars')} /> : (
        <Loadable loading={kline.loading && !k} error={kline.error} reload={kline.reload}>
          {k && (k.items.length === 0 ? <Alert type="info" showIcon message={m('noBars')} /> : (
            <>
              <DailyPriceChart testId="stock-candles" height={380} colors={colors} bars={chartBars} visibleBars={RANGES[range]} markers={markers}
                footnote={[
                  k.coverage ? m('coverage', { count: k.items.length, start: k.coverage.start, end: k.coverage.end }) : '',
                  k.snapshot_id ? m('snapshotBars') : k.adjustment === 'local_prev_close' ? m('localAdj') : '',
                ].filter(Boolean).join(' · ')} />
              <Collapse ghost size="small" className="qa-mt8" items={[{
                key: 'rows', label: m('barsDetail'),
                children: <Table<Bar> className="qa-table" size="small" rowKey="trade_date" dataSource={[...k.items].reverse()} scroll={{ x: 760 }}
                  pagination={{ pageSize: 20, hideOnSinglePage: true, showSizeChanger: false }}
                  columns={[
                    { title: m('dates'), dataIndex: 'trade_date', width: 104 },
                    { title: m('open'), dataIndex: 'open', align: 'right', render: (v) => num(v) },
                    { title: m('high'), dataIndex: 'high', align: 'right', render: (v) => num(v) },
                    { title: m('low'), dataIndex: 'low', align: 'right', render: (v) => num(v) },
                    { title: m('close'), dataIndex: 'close', align: 'right', render: (v) => num(v) },
                    { title: m('changePct'), dataIndex: 'change', align: 'right', render: (v) => <Change value={v} /> },
                    { title: m('volume'), dataIndex: 'volume_shares', align: 'right', render: (v) => amount(v) },
                    { title: m('turnover'), dataIndex: 'turnover_amount', align: 'right', render: (v) => amount(v) },
                  ]} />,
              }]} />
            </>
          ))}
        </Loadable>
      )}
    </Panel>
  )

  return (
    <FormalPage title={title} desc={tf('desc.stockDetail')} status="live"
      actions={
        <Space size={8} wrap>
          <Button size="small" icon={<ArrowLeftOutlined />} onClick={() => (window.history.state?.idx > 0 ? navigate(-1) : navigate('/market/quotes'))}>{tn('nav.marketQuotes')}</Button>
          {key && <Button size="small" icon={<SwapOutlined />} onClick={() => setComparing(true)}>{m('compare')}</Button>}
          {jumps.length > 0 && (
            <Dropdown trigger={['click']} menu={{ items: jumps.map((j) => ({ key: j.key, label: j.label, onClick: () => navigate(j.path) })) }}>
              <Button size="small" data-testid="stock-jumps">{tf('ui.actions')} <DownOutlined /></Button>
            </Dropdown>
          )}
          <Button size="small" icon={<ReloadOutlined />} onClick={() => { profile.reload(); kline.reload(); setLive(undefined) }}>{t('reload')}</Button>
        </Space>
      }>
      <Guard perm="market.read">
        <Loadable loading={profile.loading && !p} error={profile.error} reload={profile.reload}>
          {p && q && (
            <Panel testId="stock-overview">
              <div className="qa-flex-between mkt-badges">
                <Space size={6} wrap>
                  <Tag>{p.instrument.lake_id ? m('ex.' + q.market) : q.market}</Tag>
                  {q.board !== 'other' && <Tag>{m('board.' + q.board)}</Tag>}
                  {q.industry !== 'UNKNOWN' && <Link to={'/market/quotes?industry=' + encodeURIComponent(q.industry)}><Tag color="blue">{ind(q.industry)}</Tag></Link>}
                  <StatusTags q={q} />
                  <span className="qa-dim qa-small">{liveOn ? m('liveNote', { time: fmtCnTime(live!.as_of!) }) : q.trade_date ? m('asOf', { date: q.trade_date }) : ''}</span>
                </Space>
                <Space size={8}>
                  {p.live_available && q.status !== 'delisted' && q.status !== 'migrated' && (
                    <Button size="small" icon={<ThunderboltOutlined />} loading={liveState.busy} onClick={() => void refreshLive()}>{m('refreshLive')}</Button>
                  )}
                  <StockWatch id={id} />
                </Space>
              </div>
              {liveState.error && <Alert className="qa-mb8" type="warning" showIcon message={liveState.error} />}
              {p.lifecycle.status === 'migrated' && p.lifecycle.successor && (
                <Alert className="qa-mb8" type="warning" showIcon message={m('migratedTo', { code: p.lifecycle.successor.split(':').pop() })}
                  action={<Link to={stockPath(p.lifecycle.successor_id ?? p.lifecycle.successor)}>{m('viewSuccessor')}</Link>} />
              )}
              {p.lifecycle.status === 'delisted' && <Alert className="qa-mb8" type="warning" showIcon message={m('delistedNote', { date: p.lifecycle.last_date })} />}
              <div className="mkt-head">
                <div>
                  <div className={'mkt-price ' + tone(view.ret)} data-testid="stock-price">{num(view.price)}</div>
                  <div className={'qa-tabnum ' + tone(view.ret)}>{view.change != null ? (view.change > 0 ? '+' : '') + num(view.change) : ''} <Change value={view.ret} /></div>
                </div>
                <div className="mkt-stats">
                  <Stat label={m('open')}><span className={rel(view.open)}>{num(view.open)}</span></Stat>
                  <Stat label={m('high')}><span className={rel(view.high)}>{num(view.high)}</span></Stat>
                  <Stat label={m('low')}><span className={rel(view.low)}>{num(view.low)}</span></Stat>
                  <Stat label={m('prevClose')}>{num(view.prev)}</Stat>
                  <Stat label={m('turnover')}>{amount(view.turnover)}</Stat>
                  <Stat label={m('volume')}>{amount(view.volume)}</Stat>
                  <Stat label={m('amplitude')}>{pct(amplitude, 2, false)}</Stat>
                  {view.rate != null && <Stat label={m('turnoverRate')}>{pct(percentPoints(view.rate), 2, false)}</Stat>}
                  {key && <Stat label={m('pe')}>{num(view.pe)}</Stat>}
                  {view.cap != null && <Stat label={m('mcap')}>{amount(yi(view.cap))}</Stat>}
                  {q.main_net_wan != null && <Stat label={m('mainFlow')}><Flow value={wan(q.main_net_wan)} /></Stat>}
                </div>
              </div>
            </Panel>
          )}
        </Loadable>

        <Tabs activeKey={tab} onChange={setTab} items={[
          { key: 'quote', label: tn('stock.tabs.quote'), children: (
            <>
              {barsBlock}
              {p && (events.length > 0 || p.peers.length > 0) && (
                <div className="mkt-split">
                  <PeersPanel p={p} />
                  {events.length > 0 && (
                    <Panel title={m('events')} testId="stock-events">
                      <ul className="mkt-events">
                        {events.slice(0, 6).map((e, i) => <li key={i}><span className="qa-mono qa-dim">{e.date}</span><span>{e.text}</span></li>)}
                      </ul>
                    </Panel>
                  )}
                </div>
              )}
            </>
          ) },
          { key: 'fundamental', label: tn('stock.tabs.fundamental'), children: p ? <>{key && <ValuationPanel p={p} />}<FinancialPanel p={p} /></> : null },
          { key: 'flow', label: m('tabFlow'), children: p ? <FlowPanel p={p} /> : null },
          { key: 'quant', label: tn('stock.tabs.quant'), children: barsMissing ? <Alert type="info" showIcon message={m('noBars')} /> : (
            <Loadable loading={kline.loading && !k} error={kline.error} reload={kline.reload}>
              {k && <QuantPanel p={p} kline={k} windowSize={range === 'all' ? 750 : RANGES[range]} />}
            </Loadable>
          ) },
          { key: 'news', label: tn('stock.tabs.news'), children: <StockNews researchKey={lakeId} ready={!!p} /> },
          { key: 'research', label: m('tabResearch'), children: (
            <>
              {can('analyses.submit') && <Alert className="qa-mb12" type="info" showIcon message={tf('ui.stockAiHint')} action={<Link to={research}>{m('newResearch')}</Link>} />}
              <StockReports instrumentId={id} />
            </>
          ) },
        ]} />

        {p && (
          <Collapse ghost size="small" className="qa-mt12" items={[{
            key: 'info', label: m('securityInfo'),
            children: (
              <>
                <Descriptions column={{ xs: 1, md: 2 }} size="small" bordered>
                  <Descriptions.Item label={tf('ui.marketExchange')}>{p.instrument.market}</Descriptions.Item>
                  <Descriptions.Item label={tf('ui.marketStatus')}>{m('status.' + p.quote.status)}</Descriptions.Item>
                  <Descriptions.Item label={tf('ui.marketCurrency')}>{p.instrument.currency}</Descriptions.Item>
                  <Descriptions.Item label="Lake ID"><span className="qa-mono">{lakeId ?? '—'}</span></Descriptions.Item>
                  <Descriptions.Item label={tf('ui.id')}><span className="qa-mono">{id}</span></Descriptions.Item>
                </Descriptions>
                <Table<Mapping> className="qa-table qa-mt8" rowKey="alias_id" size="small" pagination={false} dataSource={p.instrument.mappings}
                  columns={[
                    { title: tf('ui.provider'), dataIndex: 'provider', width: 140 },
                    { title: tf('ui.providerSymbol'), dataIndex: 'provider_symbol' },
                    { title: tf('ui.validRange'), render: (_v, r) => <span className="qa-mono qa-small">{r.valid_from} – {r.valid_to}</span> },
                  ]} />
              </>
            ),
          }]} />
        )}
        <div className="qa-mt8"><LicenseNote /></div>
        {q && <CompareModal open={comparing} initial={[q]} onClose={() => setComparing(false)} />}
      </Guard>
    </FormalPage>
  )
}

function StockWatch({ id }: { id: string }) {
  const w = useWatchlists()
  return <>{w.holder}<WatchButton w={w} id={id} /></>
}

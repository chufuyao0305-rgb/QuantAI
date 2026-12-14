import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Drawer, Segmented, Select, Spin } from 'antd'
import { createChart, ColorType } from 'lightweight-charts'
import { useTranslation } from 'react-i18next'
import './history.css'
import Watchlists, { type Api } from './Watchlists'

export const dailyZh = {
  historyTitle: '历史行情与股票详情', chooseSymbol: '搜索证券或供应商代码', chooseVersion: '快照版本',
  rawPrice: '不复权', adjustedPrice: '等比后复权', fromDay: '开始日期', toDay: '结束日期',
  dayColumn: '交易日', openPrice: '开盘', highPrice: '最高', lowPrice: '最低', closePrice: '收盘',
  priorPrice: '昨收', shares: '成交量（股）', turnover: '成交额（元）', changePct: '较昨收',
  emptyRange: '所选日期没有日线记录。', noSymbols: '没有匹配的可用快照', dailyChart: '日 K 线与成交量',
  trace: '数据来源与限制', stored: '入库时间', retrieved: '采集时间', fileHash: '文件 SHA-256',
  responseHash: '原始响应 SHA-256', syntheticBars: '合成数据，仅供功能测试。两种价格口径使用相同测试值。',
  limitedBars: '个人历史样本。成交量单位为推断值，历史可得时间和复权锚点未知。不可用于回测。',
  dayReset: '完整区间', rangeError: '开始日期不能晚于结束日期。', closeHistory: '关闭详情',
  snapshotKey: '快照 ID', chartDirection: '红涨绿跌，按收盘与开盘比较', basisLabel: '价格口径',
}
export const dailyEn: Record<keyof typeof dailyZh, string> = {
  historyTitle: 'Daily history and stock details', chooseSymbol: 'Search symbol or provider code', chooseVersion: 'Snapshot version',
  rawPrice: 'Unadjusted', adjustedPrice: 'Ratio back-adjusted', fromDay: 'Start date', toDay: 'End date',
  dayColumn: 'Trading day', openPrice: 'Open', highPrice: 'High', lowPrice: 'Low', closePrice: 'Close',
  priorPrice: 'Prev. close', shares: 'Volume (shares)', turnover: 'Turnover (CNY)', changePct: 'vs. prev. close',
  emptyRange: 'No daily bars in this range.', noSymbols: 'No matching snapshots', dailyChart: 'Daily candles and volume',
  trace: 'Source and limitations', stored: 'Ingested', retrieved: 'Fetched', fileHash: 'File SHA-256',
  responseHash: 'Response SHA-256', syntheticBars: 'Synthetic test data. Both price bases use the same test values.',
  limitedBars: 'Personal historical sample. Volume units inferred. Availability times and adjustment anchor unknown. No backtesting.',
  dayReset: 'Full range', rangeError: 'Start date must precede or equal end date.', closeHistory: 'Close details',
  snapshotKey: 'Snapshot ID', chartDirection: 'Red up, green down, relative to the open', basisLabel: 'Price basis',
}

type Bar = { trade_date: string; open: string; high: string; low: string; close: string; previous_close: string
  volume_shares: string; turnover_amount: string }
type History = { snapshot_id: string; market: string; local_symbol: string; provider_symbol: string
  version: string; source_id: string; source_sha256: string | null; artifact_sha256: string; fetched_at: string | null
  ingested_at: string; currency: string; items: Bar[] }
type Snapshot = { id: string; instrument_id: string | null; source_id: string; version: string; current: boolean
  manifest: { instrument: string; start_date: string; end_date: string; provenance: { capture?: { provider_code: string } } } | null }
type Props = { space: string; snapshots: Snapshot[]; api: Api; onExpired: () => void }

function Candles({ rows }: { rows: Bar[] }) {
  const ref = useRef<HTMLDivElement>(null)
  const { t, i18n } = useTranslation()
  useEffect(() => {
    if (!ref.current) return
    const styles = getComputedStyle(document.documentElement)
    const color = (key: string) => styles.getPropertyValue('--qa-' + key).trim()
    const grid = { color: color('grid') }
    const chart = createChart(ref.current, {
      autoSize: true, localization: { locale: i18n.language, dateFormat: 'yyyy-MM-dd' },
      layout: { background: { type: ColorType.Solid, color: color('chart-bg') }, textColor: color('text-2') },
      grid: { vertLines: grid, horzLines: grid },
      rightPriceScale: { scaleMargins: { top: .1, bottom: .32 } },
      timeScale: { fixLeftEdge: true, fixRightEdge: true },
    })
    const precision = Math.min(8, Math.max(2, ...rows.flatMap(b => [b.open,b.close,b.high,b.low]
      .map(price => price.split('.')[1]?.length ?? 0))))
    const candle = chart.addCandlestickSeries({
      priceFormat: { type: 'price', precision, minMove: 10 ** -precision }, priceLineVisible: false,
    })
    const volume = chart.addHistogramSeries({ priceScaleId: 'volume', priceFormat: { type: 'volume' }, priceLineVisible: false })
    chart.priceScale('volume').applyOptions({ scaleMargins: { top: .78, bottom: 0 } })
    const points = rows.map(b => {
      const open = Number(b.open), close = Number(b.close)
      const fill = color(close > open ? 'up' : close < open ? 'down' : 'flat')
      return { time: b.trade_date, open, close, high: Number(b.high), low: Number(b.low),
        color: fill, borderColor: fill, wickColor: fill }
    })
    candle.setData(points)
    volume.setData(points.map((p,i) => ({ time: p.time, value: Number(rows[i].volume_shares), color: p.color })))
    chart.timeScale().fitContent()
    return () => chart.remove()
  }, [rows, i18n.language])
  return <div role="img" aria-label={t('dailyChart')} ref={ref} className="daily-chart" />
}

function Report({ data }: { data: History }) {
  const { t } = useTranslation()
  const last = data.items[data.items.length - 1]
  const change = last && (Number(last.close) / Number(last.previous_close) - 1) * 100
  const columns = ['dayColumn','openPrice','highPrice','lowPrice','closePrice','priorPrice','shares','turnover']
  return <>
    <h3>{data.local_symbol} · {data.market} · {data.currency}</h3>
    <Alert type="info" message={t(data.source_id === 'fixture' ? 'syntheticBars' : 'limitedBars')} />
    {last ? <>
      <div className="daily-price"><span>{last.trade_date} · {t('closePrice')}</span>
        <b>{last.close}</b><span>{t('changePct')} {change > 0 ? '+' : ''}{change.toFixed(2)}%</span>
      </div>
      <Candles rows={data.items} />
      <small>{t('dailyChart')} · {t('chartDirection')} · Lightweight Charts</small>
      <div className="daily-grid"><table>
        <thead><tr>{columns.map(key => <th key={key}>{t(key)}</th>)}</tr></thead>
        <tbody>{[...data.items].reverse().map(b => <tr key={b.trade_date}>
          {[b.trade_date,b.open,b.high,b.low,b.close,b.previous_close,b.volume_shares,b.turnover_amount]
            .map((v,i) => <td key={columns[i]}>{v}</td>)}
        </tr>)}</tbody>
      </table></div>
    </> : <p>{t('emptyRange')}</p>}
    <details><summary>{t('trace')} · {t(data.source_id)} · {data.provider_symbol}</summary>
      <dl>{[
        ['snapshotKey', data.snapshot_id], ['chooseVersion', data.version], ['fileHash', data.artifact_sha256],
        ['responseHash', data.source_sha256], ['retrieved', data.fetched_at], ['stored', data.ingested_at],
      ].map(([key, value]) => key && value && <div key={key}><dt>{t(key)}</dt><dd>{value}</dd></div>)}</dl>
    </details>
  </>
}

function Query({ path, api, onExpired }: Pick<Props,'api'|'onExpired'> & {path: string}) {
  const { t } = useTranslation()
  const [data, setData] = useState<History>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let stale = false
    api<History>(path).then(value => { if (!stale) setData(value) }).catch(e => {
      if (stale) return
      if (e === 'expired') onExpired()
      else setError(['ARTIFACT_INVALID','missing','forbidden'].includes(e) ? e : 'unavailable')
    })
    return () => { stale = true }
  }, [path, retry, api])
  if (error) return <Alert type="error" message={t(error)} action={<Button onClick={() => {
    setError(''); setRetry(n => n+1)
  }}>{t('retry')}</Button>} />
  return data ? <Report data={data} /> : <Spin />
}

export default function DailyHistory({ snapshots, api, onExpired, space }: Props) {
  const { t } = useTranslation()
  const [selection, select] = useState('')
  const [basis, setBasis] = useState('raw')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const options = snapshots.filter(s => s.instrument_id && s.manifest).map(s => ({
    value: s.id, label: [s.manifest!.instrument, s.manifest!.provenance.capture?.provider_code,
      t(s.source_id), s.version.slice(0,10), s.current && t('currentVersion')].filter(Boolean).join(' · '),
  }))
  const selected = snapshots.find(s => s.id === selection && s.instrument_id && s.manifest)
  const params = new URLSearchParams({ snapshot_id: selection, price_basis: basis, frequency: '1d' })
  if (start) params.set('start', start)
  if (end) params.set('end', end)
  const path = 'instruments/' + selected?.instrument_id + '/bars?' + params
  function choose(id: string) {
    select(id); setStart(''); setEnd(''); setBasis('raw')
  }
  return <>
    <Button block type="primary" disabled={!options.length} onClick={() => choose(options[0].value)}>{t('historyTitle')}</Button>
    <Watchlists space={space} api={api} onExpired={onExpired} open={choose}
      options={snapshots.filter(s => s.current && s.instrument_id && s.manifest).map(s => ({
        id: s.instrument_id!, snapshot: s.id, label: s.manifest!.instrument + ' · ' + t(s.source_id),
      }))} />
    <Drawer open={!!selection} onClose={() => select('')} title={t('historyTitle')} width="min(920px,100vw)"
      closeIcon={null} extra={<Button onClick={() => select('')}>{t('closeHistory')}</Button>}>
      {selection && <div className="daily-history">
        <Select showSearch optionFilterProp="label" aria-label={t('chooseSymbol')} value={selection}
          options={options} onChange={choose} notFoundContent={t('noSymbols')} style={{width:'100%'}} />
        <div className="daily-controls">
          <Segmented aria-label={t('basisLabel')} value={basis} onChange={v => setBasis(String(v))}
            options={[{label:t('rawPrice'),value:'raw'}, {label:t('adjustedPrice'),value:'br'}]} />
          <label>{t('fromDay')}<input type="date" value={start} onChange={e => setStart(e.target.value)} /></label>
          <label>{t('toDay')}<input type="date" value={end} onChange={e => setEnd(e.target.value)} /></label>
          <Button onClick={() => { setStart(''); setEnd('') }}>{t('dayReset')}</Button>
        </div>
        {!selected ? <Alert type="error" message={t('missing')} /> : start && end && start > end
          ? <Alert type="warning" message={t('rangeError')} />
          : <Query key={path} path={path} api={api} onExpired={onExpired} />}
      </div>}
    </Drawer>
  </>
}

import { useEffect, useState } from 'react'
import { Modal, Segmented, Table, Tag } from 'antd'
import { Loadable, useLoad } from '../../kit'
import { amount, Change, LineSeries, num, pct, quoteLabel, StockLink, StockPicker, tone, useMkt, type Num, type Quote } from './market-shared'

type Picked = Pick<Quote, 'instrument_id' | 'local_symbol' | 'name'>
type CompareItem = Quote & { roe: Num; net_profit_yoy: Num; points: { date: string; value: number }[] }

export function CompareModal({ open, initial, onClose }: { open: boolean; initial: Picked[]; onClose: () => void }) {
  const m = useMkt()
  const [picked, setPicked] = useState<Picked[]>(initial)
  const [days, setDays] = useState(120)
  useEffect(() => { if (open) setPicked(initial.slice(0, 6)) }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  const params = new URLSearchParams(picked.map((p) => ['ids', p.instrument_id]))
  params.set('days', String(days))
  const res = useLoad<{ items: CompareItem[] }>(open && picked.length >= 2 ? 'market/compare?' + params : null)
  const items = picked.length >= 2 ? res.data?.items ?? [] : []

  return (
    <Modal open={open} onCancel={onClose} footer={null} width={960} title={m('compareTitle')} destroyOnClose>
      <div data-testid="stock-compare">
        <div className="mkt-toolbar">
          {picked.length < 6 && (
            <StockPicker onChange={() => undefined} onPick={(q) => {
              if (q.lake_id && !picked.some((p) => p.instrument_id === q.instrument_id)) setPicked([...picked, q])
            }} />
          )}
          <Segmented value={days} onChange={(v) => setDays(Number(v))} options={[
            { value: 20, label: m('range.1m') }, { value: 60, label: m('range.3m') },
            { value: 120, label: m('range.6m') }, { value: 250, label: m('range.1y') },
          ]} />
        </div>
        <div className="mkt-badges">
          {picked.map((p) => (
            <Tag key={p.instrument_id} closable onClose={() => setPicked(picked.filter((x) => x.instrument_id !== p.instrument_id))}>{quoteLabel(p)}</Tag>
          ))}
        </div>
        <p className="qa-dim formal-note">{m('compareHint')}</p>
        {picked.length >= 2 && (
          <Loadable loading={res.loading && !res.data} error={res.error} reload={res.reload}>
            <LineSeries height={240} format={(v) => pct(v, 1)}
              series={items.map((i) => ({ key: i.instrument_id, label: i.name || i.local_symbol, points: i.points }))} />
            <Table<CompareItem> className="qa-table qa-mt12" size="small" rowKey="instrument_id" pagination={false} dataSource={items} scroll={{ x: 760 }}
              columns={[
                { title: m('name'), render: (_, r) => <span onClick={onClose}><StockLink id={r.instrument_id}>{quoteLabel(r)}</StockLink></span> },
                { title: m('close'), dataIndex: 'close', align: 'right', render: (v) => num(v) },
                { title: m('rangeReturn'), align: 'right', render: (_, r) => <Change value={r.points[r.points.length - 1]?.value} /> },
                { title: m('turnover'), dataIndex: 'turnover', align: 'right', render: (v) => amount(v) },
                { title: m('pe'), dataIndex: 'pe_ttm', align: 'right', render: (v) => num(v) },
                { title: m('pb'), dataIndex: 'pb_mrq', align: 'right', render: (v) => num(v) },
                { title: m('roe'), dataIndex: 'roe', align: 'right', render: (v) => pct(v, 2, false) },
                { title: m('npYoy'), dataIndex: 'net_profit_yoy', align: 'right', render: (v: Num) => <span className={tone(v)}>{pct(v, 1)}</span> },
              ]} />
          </Loadable>
        )}
      </div>
    </Modal>
  )
}

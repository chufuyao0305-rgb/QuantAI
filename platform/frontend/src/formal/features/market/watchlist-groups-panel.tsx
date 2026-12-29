import { useState } from 'react'
import { Alert, Button, Empty, Input, Modal, Popconfirm, Space, Table, Tabs, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { DeleteOutlined, EditOutlined, PlusOutlined, ReloadOutlined, SwapOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { CompareModal } from './compare-modal'
import {
  amount, Change, Flow, LicenseNote, num, percentPoints, quoteLabel, StockLink, StockPicker, tone, useIndustry,
  useMarketError, useMkt, wan, type LiveQuote, type LiveResponse, type Num, type Quote, type QuotePage, type WatchGroup, type WatchItem,
} from './market-shared'

type Row = WatchItem & { q?: Quote; live?: LiveQuote; price: Num; ret: Num }

function toRow(item: WatchItem, q?: Quote, live?: LiveQuote): Row {
  let price: Num = q?.close ?? (item.quote ? Number(item.quote.close) : null)
  let ret: Num = q?.return_1
  if (ret == null && item.quote && Number(item.quote.previous_close) > 0) ret = Number(item.quote.close) / Number(item.quote.previous_close) - 1
  const day = q?.trade_date ?? item.quote?.trade_date ?? ''
  if (live?.as_of && live.as_of.slice(0, 10) > day) {
    price = live.price
    ret = percentPoints(live.change_pct)
    return { ...item, q, live, price, ret }
  }
  return { ...item, q, price, ret }
}

export function WatchlistGroupsPanel() {
  const m = useMkt()
  const ind = useIndustry()
  const fail = useMarketError()
  const { t } = useTranslation()
  const { api, can } = useFormal()
  const editable = can('watchlists.manage')
  const groups = useLoad<{ items: WatchGroup[] }>('watchlists')
  const [activeId, setActiveId] = useState('')
  const [groupModal, setGroupModal] = useState<{ mode: 'create' | 'rename'; name: string }>()
  const [noteEdit, setNoteEdit] = useState<{ item: WatchItem; note: string }>()
  const [pick, setPick] = useState<string>()
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [live, setLive] = useState<Record<string, LiveQuote>>({})
  const [comparing, setComparing] = useState(false)

  const list = groups.data?.items ?? []
  const current = list.find((g) => g.id === activeId) ?? list[0]
  const ids = (current?.items ?? []).map((i) => i.instrument_id)
  const quotes = useLoad<QuotePage>(ids.length
    ? 'market/quotes?' + new URLSearchParams([['page_size', '100'], ...ids.slice(0, 100).map((id) => ['ids', id])])
    : null)
  const byId = new Map((ids.length ? quotes.data?.items ?? [] : []).map((q) => [q.instrument_id, q]))
  const rows = (current?.items ?? []).map((i) => toRow(i, byId.get(i.instrument_id), live[i.instrument_id]))
  const rated = rows.filter((r) => r.ret != null)
  const avg = rated.length ? rated.reduce((s, r) => s + (r.ret ?? 0), 0) / rated.length : null
  const best = rated.reduce<Row | undefined>((b, r) => (!b || (r.ret ?? 0) > (b.ret ?? 0) ? r : b), undefined)
  const hasFlow = rows.some((r) => r.q?.main_net_wan != null)

  async function run(task: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await task()
      return true
    } catch (e) {
      setError(fail(e))
      return false
    } finally {
      setBusy(false)
      groups.reload()
    }
  }

  async function saveGroup() {
    if (!groupModal?.name.trim()) return
    const name = groupModal.name.trim()
    const done = await run(async () => {
      if (groupModal.mode === 'create') {
        const g = await api<WatchGroup>('watchlists', { name })
        setActiveId(g.id)
      } else if (current) {
        await api(`watchlists/${current.id}`, { name }, undefined, 'PATCH')
      }
    })
    if (done) setGroupModal(undefined)
  }

  async function addMember() {
    if (!current || !pick) return
    if (current.items.some((i) => i.instrument_id === pick)) {
      setError(m('duplicate'))
      return
    }
    if (await run(() => api(`watchlists/${current.id}/items/${pick}`, { note: note.trim() }, undefined, 'PUT'))) {
      setPick(undefined)
      setNote('')
    }
  }

  async function saveNote() {
    if (!current || !noteEdit) return
    const { item } = noteEdit
    await run(() => api(`watchlists/${current.id}/items/${item.instrument_id}`, { note: noteEdit.note.trim() }, undefined, 'PUT', item.etag))
    setNoteEdit(undefined)
  }

  async function refreshLive() {
    setBusy(true)
    setError('')
    try {
      const r = await api<LiveResponse>('market/live-quotes?' + new URLSearchParams(ids.slice(0, 50).map((id) => ['ids', id])))
      if (!r.available || !Object.keys(r.items).length) setError(m('liveUnavailable'))
      else setLive((old) => ({ ...old, ...r.items }))
    } catch (e) {
      if (fail(e)) setError(m('liveUnavailable'))
    } finally {
      setBusy(false)
    }
  }

  const label = (r: WatchItem) => quoteLabel({ local_symbol: r.local_symbol, name: r.name ?? '' })
  const numSort = (f: (r: Row) => Num) => (a: Row, b: Row) => (f(a) ?? -Infinity) - (f(b) ?? -Infinity)
  const columns: ColumnsType<Row> = [
    { title: m('name'), fixed: 'left', width: 150, render: (_, r) => (
      <div><StockLink id={r.instrument_id}><strong>{r.name || r.q?.name || r.local_symbol}</strong></StockLink>
        <div className="qa-dim qa-small qa-mono">{r.local_symbol}</div></div>
    ) },
    { title: m('price'), align: 'right', sorter: numSort((r) => r.price), render: (_, r) => <span className={'qa-tabnum ' + tone(r.ret)}>{num(r.price)}</span> },
    { title: m('changePct'), align: 'right', sorter: numSort((r) => r.ret), render: (_, r) => <Change value={r.ret} /> },
    { title: m('ret5'), align: 'right', sorter: numSort((r) => r.q?.return_5), render: (_, r) => <Change value={r.q?.return_5} /> },
    { title: m('ret20'), align: 'right', sorter: numSort((r) => r.q?.return_20), render: (_, r) => <Change value={r.q?.return_20} /> },
    { title: m('turnover'), align: 'right', render: (_, r) => amount(r.live?.amount ?? r.q?.turnover ?? (r.quote ? Number(r.quote.turnover_amount) : null)) },
    ...(hasFlow ? [{ title: m('mainFlow'), align: 'right' as const, render: (_: unknown, r: Row) => <Flow value={wan(r.q?.main_net_wan)} /> }] : []),
    { title: m('pe'), align: 'right', sorter: numSort((r) => r.q?.pe_ttm), render: (_, r) => num(r.q?.pe_ttm) },
    { title: m('industry'), render: (_, r) => ind(r.q?.industry ?? r.industry) },
    { title: m('note'), width: 160, render: (_, r) => (r.note ? <span>{r.note}</span> : <span className="qa-dim">—</span>) },
    { title: m('addedAt'), width: 96, render: (_, r) => <span className="qa-dim qa-small">{r.added_at?.slice(0, 10) ?? '—'}</span> },
    { title: '', key: 'ops', width: 100, fixed: 'right', align: 'right', render: (_, r) => (
      <Space size={2}>
        {can('analyses.submit') && <Link className="qa-small" title={m('newResearch')} to={'/ai-research/new?instrument=' + r.instrument_id}>AI</Link>}
        {editable && <Button size="small" type="text" icon={<EditOutlined />} title={m('editNote')} aria-label={m('editNote')} onClick={() => setNoteEdit({ item: r, note: r.note })} />}
        {editable && (
          <Popconfirm title={m('confirmRemove')} okText={m('remove')} cancelText={m('cancel')}
            onConfirm={() => void run(() => api(`watchlists/${current!.id}/items/${r.instrument_id}`, {}, undefined, 'DELETE', r.etag))}>
            <Button size="small" type="text" danger icon={<DeleteOutlined />} title={m('remove')} aria-label={m('remove')} />
          </Popconfirm>
        )}
      </Space>
    ) },
  ]
  const liveTime = rows.find((r) => r.live)?.live?.as_of
  const real = rows.filter((r) => r.lake_id)

  return (
    <>
      <div className="mkt-meta">
        <span className="qa-small">{liveTime ? m('liveNote', { time: liveTime.slice(0, 19).replace('T', ' ') }) : quotes.data?.as_of ? m('asOf', { date: quotes.data.as_of }) : ''}</span>
        <Space>
          <LicenseNote />
          {real.length > 0 && <Button size="small" icon={<ThunderboltOutlined />} disabled={busy} onClick={() => void refreshLive()}>{m('refreshLive')}</Button>}
          {real.length >= 2 && <Button size="small" icon={<SwapOutlined />} onClick={() => setComparing(true)}>{m('compare')}</Button>}
          <Button size="small" icon={<ReloadOutlined />} onClick={() => { groups.reload(); quotes.reload(); setLive({}) }}>{t('reload')}</Button>
        </Space>
      </div>
      {!editable && <Alert className="qa-mb12" type="info" showIcon message={m('readonly')} />}
      {error && <Alert className="qa-mb12" type="error" showIcon closable onClose={() => setError('')} message={error} />}
      {rows.length > 0 && (
        <KpiRow>
          <KpiCard label={m('groupCount')} value={rows.length} />
          <KpiCard label={m('groupUpDown')} value={<><span className="up">{rated.filter((r) => (r.ret ?? 0) > 0).length}</span> / <span className="down">{rated.filter((r) => (r.ret ?? 0) < 0).length}</span></>} />
          <KpiCard label={m('groupAvg')} value={<Change value={avg} />} />
          <KpiCard label={m('groupBest')} value={best ? best.name || best.local_symbol : '—'} foot={best && <Change value={best.ret} />} />
        </KpiRow>
      )}
      <Panel title={m('groups')} testId="watchlist-groups-panel"
        extra={editable && <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setGroupModal({ mode: 'create', name: '' })}>{m('createGroup')}</Button>}>
        <Loadable loading={groups.loading && !groups.data} error={groups.error} reload={groups.reload}>
          {!current ? (
            <Empty description={<><div>{m('noGroups')}</div><div className="qa-dim qa-small">{m('noGroupsHint')}</div></>}>
              <Link to="/market/quotes"><Button type="link">{m('quoteTable')}</Button></Link>
            </Empty>
          ) : (
            <>
              <Tabs size="small" activeKey={current.id} onChange={(k) => { setActiveId(k); setError('') }}
                items={list.map((g) => ({ key: g.id, label: <span>{g.name} <Tag className="mkt-tag">{g.items.length}</Tag></span> }))}
                tabBarExtraContent={editable && (
                  <Space size={6}>
                    <Button size="small" icon={<EditOutlined />} onClick={() => setGroupModal({ mode: 'rename', name: current.name })}>{m('rename')}</Button>
                    <Popconfirm title={m('confirmDeleteGroup', { name: current.name })} onConfirm={() => void run(() => api(`watchlists/${current.id}`, {}, undefined, 'DELETE'))}>
                      <Button size="small" danger icon={<DeleteOutlined />} disabled={busy}>{m('deleteGroup')}</Button>
                    </Popconfirm>
                  </Space>
                )} />
              {editable && (
                <div className="mkt-toolbar">
                  <StockPicker value={pick} onChange={setPick} />
                  <Input style={{ width: 240 }} maxLength={500} placeholder={m('note')} aria-label={m('note')} value={note}
                    onChange={(e) => setNote(e.target.value)} onPressEnter={() => void addMember()} />
                  <Button type="primary" icon={<PlusOutlined />} disabled={busy || !pick} onClick={() => void addMember()}>{m('addWatch')}</Button>
                </div>
              )}
              <Table<Row> className="qa-table" size="small" rowKey="instrument_id" columns={columns} dataSource={rows}
                loading={quotes.loading && rows.length > 0 && !quotes.data} scroll={{ x: 980 }} showSorterTooltip={false}
                pagination={{ pageSize: 50, hideOnSinglePage: true, showSizeChanger: false }} locale={{ emptyText: m('emptyGroup') }} />
            </>
          )}
        </Loadable>
      </Panel>

      <Modal open={!!groupModal} title={groupModal?.mode === 'rename' ? m('rename') : m('createGroup')} onCancel={() => setGroupModal(undefined)}
        onOk={() => void saveGroup()} okText={m('save')} cancelText={m('cancel')} confirmLoading={busy} okButtonProps={{ disabled: !groupModal?.name.trim() }} destroyOnClose>
        <Input autoFocus maxLength={64} placeholder={m('newGroup')} aria-label={m('newGroup')} value={groupModal?.name}
          onChange={(e) => setGroupModal((g) => g && { ...g, name: e.target.value })} onPressEnter={() => void saveGroup()} />
      </Modal>
      <Modal open={!!noteEdit} title={noteEdit ? `${m('editNote')} · ${label(noteEdit.item)}` : ''} onCancel={() => setNoteEdit(undefined)}
        onOk={() => void saveNote()} okText={m('save')} cancelText={m('cancel')} confirmLoading={busy} destroyOnClose>
        <Input.TextArea rows={4} maxLength={500} showCount aria-label={m('editNote')} value={noteEdit?.note}
          onChange={(e) => setNoteEdit((n) => n && { ...n, note: e.target.value })} />
      </Modal>
      <CompareModal open={comparing} onClose={() => setComparing(false)}
        initial={real.map((r) => ({ instrument_id: r.instrument_id, local_symbol: r.local_symbol, name: r.name ?? '' }))} />
    </>
  )
}

import { useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Button, Input, Pagination, Popconfirm, Space, Table, Tag } from 'antd'
import { Link, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { useFormal } from '../../context'
import { ACTIVE, term } from '../shared'

import { ReviewSignal } from './compare'

type Run = {
  task_id: string; instrument_id: string; name: string; local_symbol: string
  status: string; as_of: string; created_at: string; mode: string; execution_mode: string
  excerpt: string | null; review: string | null; focus: string | null
}
type History = {
  scope: string; items: Run[]
  total?: number; page?: number | null; page_size?: number | null
  stats?: { total: number; instruments: number; active: number }
}
type TrackingItem = { instrument_id: string; date: string; note: string; updated_at?: string }
type Tracking = { scope: string; items: TrackingItem[] }
type Watch = Record<string, { date: string; note: string }>

function toWatch(data: Tracking): Watch {
  const result: Watch = {}
  for (const item of data.items) result[item.instrument_id] = { date: item.date || '', note: item.note || '' }
  return result
}

export function ResearchDesk({ archive, tracking }: { archive?: boolean; tracking?: boolean }) {
  const { t, i18n } = useTranslation()
  const { t: tn } = useTranslation('translation')
  const zh = i18n.language !== 'en'
  const [params] = useSearchParams()
  const instrumentId = params.get('instrument') || ''
  const [page, setPage] = useState(1)
  const [input, setInput] = useState('')
  const [query, setQuery] = useState('')
  const archivePath = useMemo(() => {
    if (!archive) return 'research-archive?latest=true'
    const search = new URLSearchParams()
    search.set('page', String(page))
    search.set('page_size', '10')
    if (query.trim()) search.set('query', query.trim())
    if (instrumentId) search.set('instrument_id', instrumentId)
    return 'research-archive?' + search.toString()
  }, [archive, page, query, instrumentId])
  const runs = useLoad<History>(archivePath, 'analyses.submit')
  const tracked = useLoad<Tracking>('research-tracking', 'analyses.submit')
  useEffect(() => { setPage(1) }, [archive, query, instrumentId])
  const ready = Boolean(runs.data && tracked.data)
  const reload = () => { runs.reload(); tracked.reload() }
  return <FormalPage title={tracking ? tn('nav.aiTracking') : archive ? tn('nav.aiArchive') : tn('nav.aiDesk')}
    desc={zh ? '按标的回顾研究结论、核查证据并安排下一次复盘。' : 'Review findings, inspect evidence and plan follow-ups.'}
    status="live" actions={<Space><Button onClick={reload}>{t('reload')}</Button>
      <Link to="/ai-research/new"><Button type="primary">{tn('nav.aiNew')}</Button></Link></Space>}>
    <Guard perm="analyses.submit">
      <Loadable error={runs.error || tracked.error} loading={(runs.loading || tracked.loading) && !ready} reload={reload}>
        {runs.data && tracked.data && <HistoryView key={tracked.data.scope} data={runs.data} tracked={tracked.data}
          archive={archive} tracking={tracking} page={page} setPage={setPage} input={input} setInput={setInput}
          applySearch={(value) => { setInput(value); setQuery(value); setPage(1) }} reloadTracking={tracked.reload} />}
      </Loadable>
    </Guard>
  </FormalPage>
}

function HistoryView({ data, tracked, archive, tracking, page, setPage, input, setInput, applySearch, reloadTracking }: {
  data: History; tracked: Tracking; archive?: boolean; tracking?: boolean
  page: number; setPage: (page: number) => void; input: string; setInput: (value: string) => void
  applySearch: (value: string) => void; reloadTracking: () => void
}) {
  const { t, i18n } = useTranslation()
  const { t: tn } = useTranslation('translation')
  const l = (zh: string, en: string) => i18n.language === 'en' ? en : zh
  const { can, api } = useFormal()
  const [params] = useSearchParams()
  const id = params.get('instrument')
  const [watch, setWatch] = useState<Watch>(() => toWatch(tracked))
  const [saveError, setSaveError] = useState(false)
  const [notice, setNotice] = useState('')
  const [selected, setSelected] = useState<Run[]>([])
  const pending = useRef<Record<string, { timer: number; value: { date: string; note: string } }>>({})
  const versions = useRef(new Map(tracked.items.map(item => [item.instrument_id, item.updated_at])))
  const queues = useRef(new Map<string, Promise<void>>())
  const [states, setStates] = useState<Record<string, string>>({})
  const migrated = useRef(false)
  useEffect(() => {
    const remote = toWatch(tracked)
    const active = new Set([...Object.keys(pending.current), ...queues.current.keys()])
    for (const item of tracked.items) {
      if (!active.has(item.instrument_id)) versions.current.set(item.instrument_id, item.updated_at)
    }
    setWatch(prev => {
      for (const id of active) if (prev[id]) remote[id] = prev[id]
      return remote
    })
    setStates({})
  }, [tracked])
  useEffect(() => {
    if (migrated.current) return
    migrated.current = true
    const legacyKey = 'quantai.research.watch.' + tracked.scope
    let legacy: Watch | null = null
    try { legacy = JSON.parse(localStorage.getItem(legacyKey) || 'null') } catch { legacy = null }
    if (!legacy || typeof legacy !== 'object') return
    const items = Object.entries(legacy)
      .filter(([, value]) => value && typeof value === 'object')
      .map(([instrument_id, value]) => ({
        instrument_id,
        date: typeof value.date === 'string' ? value.date : '',
        note: typeof value.note === 'string' ? value.note.slice(0, 500) : '',
      }))
    if (!items.length) return
    void api<{ imported: number; skipped: number }>('research-tracking/import', { items })
      .then((result) => {
        try { localStorage.removeItem(legacyKey) } catch { /* ignore unavailable storage */ }
        setNotice(l(`${result.imported} 条本机跟踪计划已导入`, `${result.imported} local review plans imported`))
        if (result.imported > 0) reloadTracking()
      })
      .catch(() => setSaveError(true))
  }, [])
  useEffect(() => () => {
    for (const [symbol, entry] of Object.entries(pending.current)) {
      window.clearTimeout(entry.timer)
      persist(symbol, entry.value)
    }
    pending.current = {}
  }, [])
  function mark(symbol: string, state: string) {
    setStates(prev => ({ ...prev, [symbol]: state }))
  }
  function persist(symbol: string, value?: Watch[string]) {
    const queue = queues.current
    mark(symbol, 'saving')
    const job = (queue.get(symbol) ?? Promise.resolve()).then(async () => {
      const version = versions.current.get(symbol)
      const path = 'research-tracking/' + symbol
      if (value) {
        const saved = await api<TrackingItem>(path, { ...value, expected_version: version }, undefined, 'PUT')
        versions.current.set(symbol, saved.updated_at)
      } else {
        if (!version) throw 'TRACKING_CONFLICT'
        await api(path + '?expected_version=' + encodeURIComponent(version), {}, undefined, 'DELETE')
        versions.current.delete(symbol)
        setWatch(prev => { const next = { ...prev }; delete next[symbol]; return next })
      }
    }).then(() => {
      if (queue.get(symbol) === job && !pending.current[symbol]) mark(symbol, 'saved')
    }).catch(reason => {
      mark(symbol, reason === 'TRACKING_CONFLICT' ? 'conflict' : value ? 'failed' : 'deleteFailed')
    }).finally(() => {
      if (queue.get(symbol) === job) queue.delete(symbol)
    })
    queue.set(symbol, job)
  }
  function schedule(symbol: string, value: { date: string; note: string }) {
    setWatch((prev) => ({ ...prev, [symbol]: value }))
    const existing = pending.current[symbol]
    if (existing) window.clearTimeout(existing.timer)
    mark(symbol, 'saving')
    const timer = window.setTimeout(() => {
      const entry = pending.current[symbol]
      if (!entry) return
      delete pending.current[symbol]
      persist(symbol, entry.value)
    }, 400)
    pending.current[symbol] = { timer, value }
  }
  function flush(symbol: string) {
    const entry = pending.current[symbol]
    if (!entry) return
    window.clearTimeout(entry.timer)
    delete pending.current[symbol]
    persist(symbol, entry.value)
  }
  function change(symbol: string, patch: Partial<{ date: string; note: string }>) {
    schedule(symbol, { ...(watch[symbol] || { date: '', note: '' }), ...patch })
  }
  function update(symbol: string, value?: { date: string; note: string }) {
    const existing = pending.current[symbol]
    if (existing) { window.clearTimeout(existing.timer); delete pending.current[symbol] }
    setSaveError(false)
    if (value) setWatch(prev => ({ ...prev, [symbol]: value }))
    persist(symbol, value)
  }
  const today = new Date(Date.now() + 28800000).toISOString().slice(0, 10)
  const due = (r: Run) => !!watch[r.instrument_id]?.date && watch[r.instrument_id].date <= today
  const entries = Object.entries(watch)
  const followed = entries.length
  const dueCount = entries.filter(([, value]) => value.date && value.date <= today).length
  const unique = new Map<string, Run>()
  for (const row of data.items) if (!unique.has(row.instrument_id)) unique.set(row.instrument_id, row)
  const symbols = [...unique.values()]
  const watched = symbols.filter(r => watch[r.instrument_id])
  const rows = tracking ? watched.sort((a, b) => Number(due(b)) - Number(due(a))) : symbols
  const archiveRows = data.items
  const label = (r: Run) => [r.local_symbol, r.name].filter(Boolean).join(' ') || r.instrument_id
  const query = input.trim().toLowerCase()
  const visible = archive ? archiveRows : rows.filter(r => (!id || r.instrument_id === id) && label(r).toLowerCase().includes(query))
  const instrumentsCount = data.stats ? data.stats.instruments : symbols.length
  const activeCount = data.stats ? data.stats.active : data.items.filter(r => ACTIVE.includes(r.status)).length
  const focus = (r: Run) => ({ comparison: l('联合研究','Peer study'), earnings: l('盈利质量', 'Earnings'), risk: l('风险排查', 'Risk'), trend: l('价格趋势', 'Trend') }[r.focus || ''] || l('综合研判', 'Overview'))
  return <>
    <KpiRow>
      <KpiCard label={l('研究标的', 'Securities')} value={instrumentsCount} />
      <KpiCard label={l('跟踪标的', 'Following')} value={followed} />
      <KpiCard label={l('到期复盘', 'Reviews due')} value={dueCount} />
      <KpiCard label={l('执行中', 'Active')} value={activeCount} />
    </KpiRow>
    {!archive && <ReminderInbox />}
    {notice && <Alert type="info" closable onClose={() => setNotice('')} message={notice} />}
    {Object.values(states).includes('conflict') && <Alert type="warning" message={l('其他页面已修改此计划。草稿未覆盖服务器，请先复制笔记，再刷新核对。','Plan changed elsewhere. Copy your draft before reloading.')} />}
    {Object.entries(states).filter(([,state]) => state === 'failed' || state === 'deleteFailed').map(([symbol, state]) =>
      <Alert key={symbol} type="error" message={l('保存失败，当前草稿尚未同步。','Save failed. Draft is not synced.')}
        action={<Button onClick={() => persist(symbol, state === 'deleteFailed' ? undefined : watch[symbol])}>{t('retry')}</Button>} />)}
    {saveError && <Alert type="warning" message={l('跟踪设置保存失败，请重试。', 'Could not save the review plan. Please retry.')} />}
    <Panel title={tracking ? l('复盘计划', 'Review plans') : archive ? l('全部研究 · 勾选两份报告对比摘录', 'History · Select two reports to compare excerpts') : l('各标的最新研究', 'Latest research per security')}>
      <Space wrap style={{ marginBottom: 16 }}>
        <Input.Search allowClear placeholder={l('搜索名称或代码', 'Search name or code')} value={input}
          onChange={e => { setInput(e.target.value); if (archive && e.target.value === '') applySearch('') }}
          onSearch={value => { if (archive) applySearch(value) }} />
        <Link to="/ai-research/compare">{tn('nav.aiCompare')}</Link>
        <Link to="/ai-research/archive">{tn('nav.aiArchive')}</Link>
        <Link to="/ai-research/tracking">{tn('nav.aiTracking')} ({dueCount})</Link>
        <Link to="/ai-research/runs">{tn('nav.aiRuns')}</Link>
        {selected.length > 0 && <Button onClick={() => setSelected([])}>{l('清除对比', 'Clear selection')}</Button>}
      </Space>
      {tracking && <p>{l('提醒按北京时间计算，打开本页时查看。复盘计划保存在当前账号的工作区，可在其他设备查看。', 'Review dates use Beijing time. Plans and notes are saved to your account in this workspace.')}</p>}
      {archive && selected.length === 2 && <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(260px,1fr))', gap: 16, marginBottom: 16 }}>
        {selected[0].instrument_id !== selected[1].instrument_id && <Link style={{gridColumn:'1/-1'}} to={'/ai-research/compare?instrument=' + selected[0].instrument_id + '&instrument=' + selected[1].instrument_id}>{tn('nav.aiCompare')}</Link>}
        {selected.map(r => <article key={r.task_id} style={{ padding: 16, border: '1px solid #899aaa55', borderRadius: 8 }}>
          <Link to={'/reports/' + r.task_id}>{label(r)} · {r.as_of} · {focus(r)}</Link>
          <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{r.excerpt}</p>
          <Tag>{term(t, r.review || '') || '—'}</Tag>{r.mode === 'replay' && <Tag>{l('回放', 'Replay')}</Tag>}
        </article>)}
      </div>}
      <Table<Run> className="qa-table" size="small" rowKey="task_id" dataSource={visible} scroll={{ x: 850 }}
        pagination={archive ? false : { pageSize: 10, showSizeChanger: false }}
        rowSelection={archive ? {
          selectedRowKeys: selected.map(r => r.task_id), hideSelectAll: true,
          getCheckboxProps: r => ({ disabled: !r.excerpt || (selected.length >= 2 && !selected.some(x => x.task_id === r.task_id)) }),
          onSelect: (r, checked) => setSelected(checked ? [...selected, r] : selected.filter(x => x.task_id !== r.task_id)),
        } : undefined}
        columns={[
          { title: l('标的 / 截止日', 'Security / as of'), width: 176, render: (_, r) => <>
            <Link to={'/ai-research/archive?instrument=' + r.instrument_id}>{label(r)}</Link><br />{r.as_of}
          </> },
          { title: l('研究重点', 'Focus'), width: 130, render: (_, r) => <>{focus(r)}<br />
            <Tag>{r.mode === 'replay' ? l('回放', 'Replay') : r.execution_mode === 'multi_agent' ? l('多智能体', 'Multi-agent') : l('单智能体', 'Single agent')}</Tag></> },
          { title: tracking ? l('复盘日期与笔记', 'Review date and notes') : l('研究摘录', 'Excerpt'), render: (_, r) => {
            const w = watch[r.instrument_id]
            return tracking && w ? <Space direction="vertical">
              {states[r.instrument_id] === 'saving' && <small>{l('保存中…','Saving…')}</small>}
              {states[r.instrument_id] === 'saved' && <small>{l('已保存','Saved')}</small>}
              <ReviewSignal id={r.instrument_id} />
              {due(r) && <Tag color="orange">{l('待复盘', 'Due')}</Tag>}
              <Input type="date" value={w.date} onChange={e => change(r.instrument_id, { date: e.target.value })} onBlur={() => flush(r.instrument_id)} />
              <Input.TextArea maxLength={500} placeholder={l('观点、失效条件、待核实指标', 'Thesis and review criteria')} value={w.note}
                onChange={e => change(r.instrument_id, { note: e.target.value })} onBlur={() => flush(r.instrument_id)} />
            </Space> : <div style={{ display: '-webkit-box', WebkitLineClamp: 3, WebkitBoxOrient: 'vertical', overflow: 'hidden', overflowWrap: 'anywhere' }}>{r.excerpt || '—'}</div>
          } },
          { title: l('状态 / 发起时间', 'Status / started'), width: 150, render: (_, r) => <>
            <Link to={'/ai-research/runs/' + r.task_id}>{term(t, r.status)}</Link><br />
            {new Date(r.created_at).toLocaleString()}
          </> },
          { title: l('操作', 'Actions'), width: 170, render: (_, r) => <Space wrap>
            {r.status === 'succeeded' && can('models.read') && <Link to={'/reports/' + r.task_id}>{l('报告', 'Report')}</Link>}
            <Link to={'/ai-research/new?instrument=' + r.instrument_id}>{l('再研究', 'Research')}</Link>
            {watch[r.instrument_id] ? <Popconfirm title={l('取消跟踪并删除复盘笔记？', 'Unfollow and delete notes?')} onConfirm={() => update(r.instrument_id)}>
              <Button size="small">{l('取消跟踪', 'Unfollow')}</Button>
            </Popconfirm> : <Button size="small" onClick={() => update(r.instrument_id, { date: '', note: '' })}>{l('跟踪', 'Follow')}</Button>}
          </Space> },
        ]} />
      {archive && <Pagination style={{ marginTop: 12, textAlign: 'right' }} current={page} pageSize={10}
        total={data.total ?? data.items.length} showSizeChanger={false} onChange={setPage} />}
    </Panel>
  </>
}

function ReminderInbox() {
  type Signal = { key:string; instrument_id:string; code:string; name:string; due?:string; disclosure?:string; latest?:string }
  const { api, onExpired } = useFormal()
  const { i18n } = useTranslation()
  const l = (zh:string,en:string) => i18n.language === 'en' ? en : zh
  const { data, error, reload } = useLoad<{items:Signal[]}>('research-reminders','analyses.submit')
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const timer = window.setInterval(() => { if (!document.hidden) reload() }, 60000)
    return () => window.clearInterval(timer)
  }, [reload])
  async function read(row: Signal) {
    setFailed(false)
    setBusy(true)
    try {
      await api('research-reminders/' + row.instrument_id + '/read?key=' + row.key, {})
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setFailed(true)
    } finally { setBusy(false) }
  }
  if (error) return <Button onClick={reload}>{l('重试读取复研提醒','Retry reminders')}</Button>
  if (!data?.items.length) return null
  return <Panel title={l('复研提醒','Follow-up inbox') + ' · ' + data.items.length} testId="research-reminders">
    {failed && <Alert type="warning" message={l('提醒可能已变化，请刷新后重试。','Reminder may have changed. Refresh to retry.')} action={<Button onClick={reload}>{l('刷新','Refresh')}</Button>} />}
    <Table<Signal> rowKey="instrument_id" size="small" dataSource={data.items} pagination={{pageSize:5, hideOnSinglePage:true}} columns={[
      { title:l('标的','Security'), render:(_,r) => r.code + ' ' + (r.name || '') },
      { title:l('本地证据与计划','Evidence and schedule'), render:(_,r) => <Space wrap>
        {r.due && <Tag color="orange">{l('复盘到期 ','Review due ')}{r.due}</Tag>}
        {r.disclosure && <Tag color="blue">{l('财报披露 ','Filing ')}{r.disclosure}</Tag>}
        {r.latest && <Tag>{l('新日线 ','New close ')}{r.latest}</Tag>}
      </Space> },
      { title:l('操作','Actions'), render:(_,r) => <Space>
        <Link to={'/ai-research/new?instrument=' + r.instrument_id + '&focus=' + (r.disclosure ? 'earnings' : r.latest ? 'trend' : 'general')}>{l('准备复研','Prepare review')}</Link>
        <Button size="small" disabled={busy} onClick={() => read(r)}>{l('标为已读','Mark read')}</Button>
      </Space> },
    ]} />
  </Panel>
}

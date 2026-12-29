import { useState } from 'react'
import { Alert, Button, Input, Popconfirm, Space, Table, Tag } from 'antd'
import { Link, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { useFormal } from '../../context'
import { ACTIVE, term } from '../shared'

type Run = {
  task_id: string; instrument_id: string; name: string; local_symbol: string
  status: string; as_of: string; created_at: string; mode: string; execution_mode: string
  excerpt: string | null; review: string | null; focus: string | null
}
type History = { scope: string; items: Run[] }
type Watch = Record<string, { date: string; note: string }>

export function ResearchDesk({ archive, tracking }: { archive?: boolean; tracking?: boolean }) {
  const { t, i18n } = useTranslation()
  const zh = i18n.language !== 'en'
  const { data, error, loading, reload } = useLoad<History>('research-archive', 'analyses.submit')
  return <FormalPage title={t(tracking ? 'nav.aiTracking' : archive ? 'nav.aiArchive' : 'nav.aiDesk')}
    desc={zh ? '按标的回顾研究结论、核查证据并安排下一次复盘。' : 'Review findings, inspect evidence and plan follow-ups.'}
    status="live" actions={<Space><Button onClick={reload}>{t('reload')}</Button>
      <Link to="/ai-research/new"><Button type="primary">{t('nav.aiNew')}</Button></Link></Space>}>
    <Guard perm="analyses.submit">
      <Loadable error={error} loading={loading} reload={reload}>
        {data && <HistoryView key={data.scope} data={data} tracking={tracking} archive={archive} />}
      </Loadable>
    </Guard>
  </FormalPage>
}

function HistoryView({ data, archive, tracking }: { data: History; archive?: boolean; tracking?: boolean }) {
  const { t, i18n } = useTranslation()
  const l = (zh: string, en: string) => i18n.language === 'en' ? en : zh
  const { can } = useFormal()
  const [params] = useSearchParams()
  const id = params.get('instrument')
  const key = 'quantai.research.watch.' + data.scope
  const [watch, setWatch] = useState<Watch>(() => {
    try { return JSON.parse(localStorage.getItem(key) || '{}') ?? {} } catch { return {} }
  })
  const [failed, setFailed] = useState(false)
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState<Run[]>([])
  function update(symbol: string, value?: Watch[string]) {
    const next = { ...watch }
    if (value) next[symbol] = value
    else delete next[symbol]
    setWatch(next)
    try { localStorage.setItem(key, JSON.stringify(next)); setFailed(false) } catch { setFailed(true) }
  }
  const today = new Date(Date.now() + 28800000).toISOString().slice(0, 10)
  const due = (r: Run) => !!watch[r.instrument_id]?.date && watch[r.instrument_id].date <= today
  const unique = new Map<string, Run>()
  for (const row of data.items) if (!unique.has(row.instrument_id)) unique.set(row.instrument_id, row)
  const symbols = [...unique.values()]
  const watched = symbols.filter(r => watch[r.instrument_id])
  const rows = tracking ? watched.sort((a,b) => Number(due(b)) - Number(due(a))) : archive ? data.items : symbols
  const label = (r: Run) => [r.local_symbol, r.name].filter(Boolean).join(' ') || r.instrument_id
  const visible = rows.filter(r => (!id || r.instrument_id === id) && label(r).toLowerCase().includes(query.trim().toLowerCase()))
  const focus = (r: Run) => ({ earnings: l('盈利质量','Earnings'), risk: l('风险排查','Risk'), trend: l('价格趋势','Trend') }[r.focus || ''] || l('综合研判','Overview'))
  return <>
    <KpiRow>
      <KpiCard label={l('研究标的','Securities')} value={symbols.length} />
      <KpiCard label={l('跟踪标的','Following')} value={watched.length} />
      <KpiCard label={l('到期复盘','Reviews due')} value={watched.filter(due).length} />
      <KpiCard label={l('执行中','Active')} value={data.items.filter(r => ACTIVE.includes(r.status)).length} />
    </KpiRow>
    {failed && <Alert type="warning" message={l('浏览器无法保存跟踪设置，刷新后可能丢失。','Browser storage unavailable. Changes may be lost.')} />}
    <Panel title={tracking ? l('复盘计划','Review plans') : archive ? l('全部研究 · 勾选两份报告对比摘录','History · Select two reports to compare excerpts') : l('各标的最新研究','Latest research per security')}>
      <Space wrap style={{ marginBottom: 16 }}>
        <Input.Search allowClear placeholder={l('搜索名称或代码','Search name or code')} value={query} onChange={e => setQuery(e.target.value)} />
        <Link to="/ai-research/archive">{t('nav.aiArchive')}</Link>
        <Link to="/ai-research/tracking">{t('nav.aiTracking')} ({watched.filter(due).length})</Link>
        <Link to="/ai-research/runs">{t('nav.aiRuns')}</Link>
        {selected.length > 0 && <Button onClick={() => setSelected([])}>{l('清除对比','Clear selection')}</Button>}
      </Space>
      {tracking && <p>{l('提醒按北京时间计算，打开本页时查看。计划和笔记仅保存在当前浏览器。','Review dates use Beijing time. Plans and notes are local to this browser.')}</p>}
      {archive && selected.length === 2 && <div style={{ display:'grid', gridTemplateColumns:'repeat(auto-fit,minmax(260px,1fr))', gap:16, marginBottom:16 }}>
        {selected.map(r => <article key={r.task_id} style={{ padding:16, border:'1px solid #899aaa55', borderRadius:8 }}>
          <Link to={'/reports/' + r.task_id}>{label(r)} · {r.as_of} · {focus(r)}</Link>
          <p style={{ whiteSpace:'pre-wrap', overflowWrap:'anywhere' }}>{r.excerpt}</p>
          <Tag>{r.review || '—'}</Tag>{r.mode === 'replay' && <Tag>{l('回放','Replay')}</Tag>}
        </article>)}
      </div>}
      <Table<Run> className="qa-table" size="small" rowKey="task_id" dataSource={visible} scroll={{ x: 850 }}
        pagination={{ pageSize:10, showSizeChanger:false }}
        rowSelection={archive ? {
          selectedRowKeys:selected.map(r => r.task_id), hideSelectAll:true,
          getCheckboxProps:r => ({ disabled: !r.excerpt || (selected.length >= 2 && !selected.some(x => x.task_id === r.task_id)) }),
          onSelect:(r, checked) => setSelected(checked ? [...selected,r] : selected.filter(x => x.task_id !== r.task_id)),
        } : undefined}
        columns={[
          { title:l('标的 / 截止日','Security / as of'), width:176, render:(_,r) => <>
            <Link to={'/ai-research/archive?instrument=' + r.instrument_id}>{label(r)}</Link><br/>{r.as_of}
          </> },
          { title:l('研究重点','Focus'), width:130, render:(_,r) => <>{focus(r)}<br/>
            <Tag>{r.mode === 'replay' ? l('回放','Replay') : r.execution_mode === 'multi_agent' ? l('多智能体','Multi-agent') : l('单智能体','Single agent')}</Tag></> },
          { title:tracking ? l('复盘日期与笔记','Review date and notes') : l('研究摘录','Excerpt'), render:(_,r) => {
            const w = watch[r.instrument_id]
            return tracking && w ? <Space direction="vertical">
              {due(r) && <Tag color="orange">{l('待复盘','Due')}</Tag>}
              <Input type="date" value={w.date} onChange={e => update(r.instrument_id,{...w,date:e.target.value})} />
              <Input.TextArea maxLength={500} placeholder={l('观点、失效条件、待核实指标','Thesis and review criteria')} value={w.note} onChange={e => update(r.instrument_id,{...w,note:e.target.value})} />
            </Space> : <div style={{ display:'-webkit-box', WebkitLineClamp:3, WebkitBoxOrient:'vertical', overflow:'hidden', overflowWrap:'anywhere' }}>{r.excerpt || '—'}</div>
          }},
          { title:l('状态 / 发起时间','Status / started'), width:150, render:(_,r) => <>
            <Link to={'/ai-research/runs/' + r.task_id}>{term(t,r.status)}</Link><br/>
            {new Date(r.created_at).toLocaleString()}
          </> },
          { title:l('操作','Actions'), width:170, render:(_,r) => <Space wrap>
            {r.status === 'succeeded' && can('models.read') && <Link to={'/reports/' + r.task_id}>{l('报告','Report')}</Link>}
            <Link to={'/ai-research/new?instrument=' + r.instrument_id}>{l('再研究','Research')}</Link>
            {watch[r.instrument_id] ? <Popconfirm title={l('取消跟踪并删除复盘笔记？','Unfollow and delete notes?')} onConfirm={() => update(r.instrument_id)}>
              <Button size="small">{l('取消跟踪','Unfollow')}</Button>
            </Popconfirm> : <Button size="small" onClick={() => update(r.instrument_id,{date:'',note:''})}>{l('跟踪','Follow')}</Button>}
          </Space> },
        ]} />
    </Panel>
  </>
}

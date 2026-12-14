import { useEffect, useState } from 'react'
import { Alert, Button, Input, Popconfirm, Spin } from 'antd'
import { useTranslation } from 'react-i18next'

export const watchZh = {
  watchTitle: '我的自选股', newGroup: '新分组名称', createGroup: '新建分组', activeGroup: '自选分组',
  noGroups: '新建分组后，可添加已导入的证券。', noMembers: '此组暂无自选股。', addStock: '加入自选',
  watchSymbol: '选择证券', noOptions: '暂无可添加的证券', stockNote: '备注', editNote: '编辑备注',
  saveNote: '保存备注', discard: '取消编辑', removeStock: '移除', keepStock: '保留', removeAsk: '仅从当前分组移除？',
  removeConfirm: '确认移除', watchReload: '刷新自选', noQuote: '暂无可用行情', watchDaily: '查看日线',
  watchHint: '当前快照最近一日 · 不复权收盘价及较昨收涨跌幅，非实时行情。',
  GROUP_EXISTS: '分组名称已存在。', VERSION_CONFLICT: '自选记录已变化，请刷新后重试。',
  watchSaved: '自选已更新', watchError: '未能读取或保存自选，请重试。',
}
export const watchEn: Record<keyof typeof watchZh, string> = {
  watchTitle: 'My watchlists', newGroup: 'New group name', createGroup: 'Create group', activeGroup: 'Watchlist group',
  noGroups: 'Create a group to add imported securities.', noMembers: 'This group is empty.', addStock: 'Add to watchlist',
  watchSymbol: 'Select security', noOptions: 'No securities to add', stockNote: 'Note', editNote: 'Edit note',
  saveNote: 'Save note', discard: 'Discard edit', removeStock: 'Remove', keepStock: 'Keep', removeAsk: 'Remove from this group only?',
  removeConfirm: 'Confirm removal', watchReload: 'Refresh watchlists', noQuote: 'No quote available', watchDaily: 'View history',
  watchHint: 'Last day in the current snapshot. Unadjusted close and change from previous close. Not live.',
  GROUP_EXISTS: 'Group name already exists.', VERSION_CONFLICT: 'This entry changed. Refresh and retry.',
  watchSaved: 'Watchlist updated', watchError: 'Could not load or save the watchlist. Please retry.',
}

export type Api = <T>(path: string, body?: object, key?: string, method?: 'POST'|'PUT'|'DELETE', tag?: string) => Promise<T>
type Quote = { snapshot_id: string; source_id: string; trade_date: string; close: string; previous_close: string; currency: string }
type Item = { instrument_id: string; market: string; local_symbol: string; note: string; etag: string; quote: Quote | null }
type Group = { id: string; name: string; items: Item[] }
type Props = { api: Api; space: string; onExpired: () => void; open: (snapshot: string) => void
  options: {id: string; label: string; snapshot: string}[] }

function QuoteLine({ quote }: { quote: Quote }) {
  const { t } = useTranslation()
  const pct = (Number(quote.close) / Number(quote.previous_close) - 1) * 100
  return <>
    <small>{t(quote.source_id)} · {quote.trade_date}</small>
    <p><b>{quote.close} {quote.currency}</b>
      <span style={{ color: 'var(--qa-' + (pct > 0 ? 'up' : pct < 0 ? 'down' : 'flat') + ')' }}>
        {pct > 0 ? '+' : ''}{pct.toFixed(2)}%
      </span>
    </p>
  </>
}

export default function Watchlists({api, space, onExpired, open, options}: Props) {
  const { t } = useTranslation()
  const [groups, setGroups] = useState<Group[]>([])
  const [name, setName] = useState('')
  const [selected, select] = useState('')
  const [symbol, setSymbol] = useState('')
  const [editing, edit] = useState<Item>()
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)
  const [revision, reload] = useState(0)
  const group = groups.find(g => g.id === selected) ?? groups[0]
  const choices = options.filter(o => !group?.items.some(i => i.instrument_id === o.id))
  const chosen = choices.find(o => o.id === symbol) ?? choices[0]
  const versions = options.map(o => o.snapshot).join(',')
  const itemPath = (id: string) => 'watchlists/' + group.id + '/items/' + id

  function fail(e: unknown) {
    if (e === 'expired') onExpired()
    else setError(typeof e === 'string' && ['GROUP_EXISTS','VERSION_CONFLICT','forbidden','missing','invalid'].includes(e)
      ? e : 'watchError')
    setBusy(false)
  }

  useEffect(() => {
    let stale = false
    setBusy(true)
    setError('')
    api<{workspace_id: string; items: Group[]}>('watchlists').then(data => {
      if (stale) return
      if (data.workspace_id !== space) throw 'missing'
      setGroups(data.items)
      setBusy(false)
    }).catch(e => { if (!stale) { setGroups([]); fail(e) } })
    return () => { stale = true }
  }, [api, space, revision, versions])

  async function save(action: 'create'|'put'|'remove', item?: Item) {
    setBusy(true)
    setError('')
    setSaved(false)
    try {
      if (action === 'create') {
        const created = await api<Group>('watchlists', { workspace_id: space, name: name.trim() })
        select(created.id)
        setName('')
      } else if (action === 'remove' && item) {
        await api(itemPath(item.instrument_id), {}, undefined, 'DELETE', item.etag)
      } else {
        await api(itemPath(item?.instrument_id ?? chosen.id), {note: item ? note : ''}, undefined, 'PUT', item?.etag)
      }
      edit(undefined)
      setSaved(true)
      reload(n => n+1)
    } catch (e) { fail(e) }
  }

  return <section className="watch" aria-label={t('watchTitle')}>
    <header><h3>{t('watchTitle')}</h3>
      <Button type="link" disabled={busy} onClick={() => { edit(undefined); setSaved(false); reload(n => n+1) }}>{t('watchReload')}</Button>
    </header>
    <div className="watch-row">
      <Input aria-label={t('newGroup')} placeholder={t('newGroup')} value={name} maxLength={64}
        disabled={busy || !!editing} onChange={e => setName(e.target.value)} />
      <Button disabled={busy || !!editing || !name.trim()} onClick={() => save('create')}>{t('createGroup')}</Button>
    </div>
    <div aria-live="polite">
      {busy ? <Spin size="small" /> : error ? <Alert type="error" message={t(error)} /> : saved && <small>{t('watchSaved')}</small>}
    </div>
    {!group && !busy && !error && <p>{t('noGroups')}</p>}
    {group && <>
      <label>{t('activeGroup')}<select disabled={busy || !!editing} value={group.id} onChange={e => {
        select(e.target.value); setSaved(false); setError('')
      }}>{groups.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}</select></label>
      <div className="watch-row">
        <select aria-label={t('watchSymbol')} disabled={busy || !!editing || !chosen} value={chosen?.id ?? ''}
          onChange={e => setSymbol(e.target.value)}>
          {!chosen && <option value="">{t('noOptions')}</option>}
          {choices.map(o => <option value={o.id} key={o.id}>{o.label}</option>)}
        </select>
        <Button type="primary" disabled={busy || !!editing || !chosen} onClick={() => save('put')}>{t('addStock')}</Button>
      </div>
      {!group.items.length ? <p>{t('noMembers')}</p> : <small>{t('watchHint')}</small>}
      {group.items.map(item => <article key={item.instrument_id}>
        <header><strong>{item.local_symbol} · {item.market}</strong>
          <Button type="link" disabled={!item.quote || busy || !options.some(o => o.snapshot === item.quote?.snapshot_id)} onClick={() => item.quote && open(item.quote.snapshot_id)}>{t('watchDaily')}</Button>
        </header>
        {item.quote ? <QuoteLine quote={item.quote} /> : <Alert type="warning" message={t('noQuote')} />}
        {editing?.instrument_id === item.instrument_id ? <>
          <Input.TextArea aria-label={t('stockNote')} value={note} maxLength={500} disabled={busy} onChange={e => setNote(e.target.value)} />
          <Button disabled={busy} onClick={() => save('put', editing)}>{t('saveNote')}</Button>
          <Button disabled={busy} type="text" onClick={() => edit(undefined)}>{t('discard')}</Button>
        </> : <>
          {item.note && <div className="watch-note">{item.note}</div>}
          <Button disabled={busy || !!editing} type="text" onClick={() => {
            edit(item); setNote(item.note); setSaved(false)
          }}>{t('editNote')}</Button>
          <Popconfirm title={t('removeAsk')} okText={t('removeConfirm')} cancelText={t('keepStock')}
            onConfirm={() => save('remove', item)}>
            <Button disabled={busy || !!editing} danger type="text">{t('removeStock')}</Button>
          </Popconfirm>
        </>}
      </article>)}
    </>}
  </section>
}

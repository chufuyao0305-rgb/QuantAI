import { useEffect, useState } from 'react'
import { Alert, Button, Spin } from 'antd'
import { useTranslation } from 'react-i18next'
import type { Api } from './Watchlists'

export const auditZh = { auditTitle: '工作区审计', auditAction: '操作筛选', auditAll: '全部操作',
  auditDownloads: '质量报告下载', auditLogin: '登录', auditEmpty: '暂无匹配的审计记录',
  auditActor: '操作者 ID', auditRequest: '请求 ID', auditError: '审计记录读取失败，请重试。',
  auditHint: '仅显示当前工作区的事件；未关联工作区的登录失败记录不在此列表。' }
export const auditEn: Record<keyof typeof auditZh, string> = { auditTitle: 'Workspace audit', auditAction: 'Action filter',
  auditAll: 'All actions', auditDownloads: 'Quality report download', auditLogin: 'Login',
  auditEmpty: 'No matching audit events', auditActor: 'Actor ID', auditRequest: 'Request ID',
  auditError: 'Could not load audit events. Please retry.',
  auditHint: 'Current workspace events only. Failed sign-ins without a workspace are excluded.' }

type Event = {id: string; actor_id: string | null; action: string; request_id: string; created_at: string}
export default function Audit({api, onExpired}: {api: Api; onExpired: () => void}) {
  const {t} = useTranslation()
  const [action, setAction] = useState('')
  const [cursor, setCursor] = useState<string | null>(null)
  const [next, setNext] = useState<string | null>(null)
  const [history, setHistory] = useState<(string | null)[]>([])
  const [items, setItems] = useState<Event[]>()
  const [error, setError] = useState(false)
  const [revision, refresh] = useState(0)
  function reset() {setCursor(null); setHistory([]); refresh(n => n+1)}
  useEffect(() => {
    let active = true
    setItems(undefined); setNext(null); setError(false)
    const query = new URLSearchParams({limit:'20', ...(action ? {action} : {}), ...(cursor ? {cursor} : {})})
    api<{items:Event[]; next_cursor: string | null}>('audit-events?' + query).then(r => {
      if(active) {setItems(r.items); setNext(r.next_cursor)}
    }).catch(e => {if(active) {setError(true); if(e === 'expired') onExpired()}})
    return () => {active = false}
  }, [api, action, cursor, revision, onExpired])
  return <section><h3>{t('auditTitle')}</h3><p>{t('auditHint')}</p>
    <Button onClick={reset}>{t('reload')}</Button>
    <label>{t('auditAction')} <select value={action} onChange={e => {setAction(e.target.value); reset()}}>
      <option value="">{t('auditAll')}</option><option value="login">{t('auditLogin')}</option>
      <option value="quality_report_download">{t('auditDownloads')}</option></select></label>
    {error && <Alert type="error" message={t('auditError')} />}
    {!items && !error && <Spin />}{items?.length === 0 && <p>{t('auditEmpty')}</p>}
    {items?.map(e => <article key={e.id}><p><time>{e.created_at}</time> · <code>{e.action}</code></p>
      <p>{t('auditActor')}: <code>{e.actor_id ?? '—'}</code></p>
      <p>{t('auditRequest')}: <code>{e.request_id}</code></p></article>)}
    <Button disabled={!items || !history.length} onClick={() => {setCursor(history[history.length-1]); setHistory(history.slice(0,-1))}}>{t('qualityPrevious')}</Button>
    <Button disabled={!items || !next} onClick={() => {setHistory([...history,cursor]); setCursor(next)}}>{t('qualityNext')}</Button>
  </section>
}

import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert, Button, Spin } from 'antd'
import type { Api } from './Watchlists'
export default function Quality({api, space, onExpired}: {api: Api; space: string; onExpired: () => void}) {
  const {t} = useTranslation()
  const [items, setItems] = useState<{task_id: string; attempt: number; rule_version: string | null; diagnostic: {row: number | null; fields: string[]} | null; source_id: string; outcome: string; code: string | null; snapshot_id: string | null}[]>()
  const [selected, setSelected] = useState<string | null>(null)
  const [error, setError] = useState(false)
  const [revision, refresh] = useState(0)
  const [outcome, setOutcome] = useState('')
  const [cursor, setCursor] = useState<string | null>(null)
  const [next, setNext] = useState<string | null>(null)
  const [history, setHistory] = useState<(string | null)[]>([])
  function reset() {setSelected(null); setCursor(null); setHistory([]); refresh(n => n+1)}
  useEffect(() => {
    let active = true
    setItems(undefined); setError(false); setNext(null)
    api<{items: NonNullable<typeof items>; next_cursor: string | null}>('data-quality?' + new URLSearchParams({limit:'20', ...(outcome ? {outcome} : {}), ...(cursor ? {cursor} : {})})).then(r => { if(active) {setItems(r.items); setNext(r.next_cursor)} }).catch(e => { if(active) {setError(true); if(e === 'expired') onExpired()} })
    return () => {active = false}
  }, [api, space, revision, onExpired, outcome, cursor])
  return <section><h3>{t('quality')}</h3><Button onClick={reset}>{t('reload')}</Button>
    <label>{t('qualityOutcome')} <select value={outcome} onChange={e => {setOutcome(e.target.value); reset()}}><option value="">{t('qualityAll')}</option><option value="succeeded">{t('succeeded')}</option><option value="failed">{t('failed')}</option></select></label>
    {error && <Alert type="error" message={t('taskError')} />}
    {!items && !error && <Spin />}
    {items?.length === 0 && <p>{t('qualityEmpty')}</p>}
    {items?.map(q => <article key={q.task_id + q.attempt}><p>{t(q.source_id)} · {t(q.outcome)} · {t('attempt', {n:q.attempt})}</p>
      <p><code>{q.task_id}</code></p><p>{t('qualityRuleVersion')}: <code>{q.rule_version ?? t('qualityRuleUnknown')}</code></p>{q.snapshot_id && <code>{q.snapshot_id}</code>}
      {q.diagnostic && <p>{q.diagnostic.row && <span>{t('qualityRow', {n: q.diagnostic.row})} · </span>}{t('qualityFields')}: <code>{q.diagnostic.fields.join(', ')}</code></p>}
      <Button onClick={() => setSelected(q.task_id + '/' + q.attempt)}>{t('qualityDetails')}</Button>
      {q.code && <Alert type="error" message={t(q.code)} />}</article>)}
    {selected && <QualityDetail key={selected} api={api} path={selected} onClose={() => setSelected(null)} onExpired={onExpired} />}
    <Button disabled={!items || history.length === 0} onClick={() => {setCursor(history[history.length-1]); setHistory(history.slice(0,-1))}}>{t('qualityPrevious')}</Button>
    <Button disabled={!items || !next} onClick={() => {setHistory([...history, cursor]); setCursor(next)}}>{t('qualityNext')}</Button>
  </section>
}

function QualityDetail({api, path, onClose, onExpired}: {api: Api; path: string; onClose: () => void; onExpired: () => void}) {
  const {t} = useTranslation()
  const [report, setReport] = useState<{task_id: string; attempt: number; source_id: string; outcome: string; code: string | null; rule_version: string | null; diagnostic: {row: number | null; fields: string[]} | null; snapshot_id: string | null; created_at: string}>()
  const [error, setError] = useState(false)
  const [revision, retry] = useState(0)
  useEffect(() => {
    let active = true
    setReport(undefined); setError(false)
    api<NonNullable<typeof report>>('data-quality/' + path).then(r => {if(active) setReport(r)}).catch(e => {if(active) {setError(true); if(e === 'expired') onExpired()}})
    return () => {active = false}
  }, [api, path, revision, onExpired])
  return <div role="dialog" aria-label={t('qualityDetails')}><h4>{t('qualityDetails')}</h4>
    <Button onClick={onClose}>{t('qualityClose')}</Button>
    {!report && !error && <Spin />}
    {error && <><Alert type="error" message={t('taskError')} /><Button onClick={() => retry(n => n+1)}>{t('reload')}</Button></>}
    {report && <><p>{t('qualityCoverage')}</p><p><code>{report.task_id}</code> · {t('attempt', {n:report.attempt})}</p>
      <p>{t(report.source_id)} · {t(report.outcome)} · <time>{report.created_at}</time></p>
      <p>{t('qualityRuleVersion')}: <code>{report.rule_version ?? t('qualityRuleUnknown')}</code></p>
      {report.snapshot_id && <p><code>{report.snapshot_id}</code></p>}
      {report.code && <Alert type="error" message={t(report.code)} />}
      {report.diagnostic && <p>{report.diagnostic.row && t('qualityRow', {n:report.diagnostic.row})} · {t('qualityFields')}: <code>{report.diagnostic.fields.join(', ')}</code></p>}
      <a href={'/api/v1/data-quality/' + path + '/download'}>{t('qualityExport')}</a></>}
  </div>
}

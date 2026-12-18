import { useState } from 'react'
import { Alert, Button, Input, Select, Table } from 'antd'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from './kit'
import { fmtCnTime } from './features/shared'

export function ModelConnectivity() {
  const { api, onExpired, can } = useFormal()
  const { t } = useTranslation('formal')
  const [provider, setProvider] = useState('offline-fixture')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<{ ok: boolean; code: string }>()
  async function check() {
    setBusy(true); setResult(undefined)
    try { setResult(await api('model-connectivity/' + provider, {})) }
    catch (e) { if (e === 'expired') onExpired(); else setResult({ ok: false, code: 'PROVIDER_UNAVAILABLE' }) }
    finally { setBusy(false) }
  }
  return <Panel title={t('model.test')} testId="model-connectivity">
    <p>{t('model.testHint')}</p>
    <Select value={provider} disabled={busy} onChange={value => { setProvider(value); setResult(undefined) }}
      options={['offline-fixture', 'deepseek'].map(value => ({ value, label: value }))} />
    <Button loading={busy} disabled={!can('models.manage')} onClick={() => void check()}>{t('model.test')}</Button>
    {result && <Alert showIcon type={result.ok ? 'success' : 'error'} message={t('model.' + result.code)} />}
  </Panel>
}

type Usage = { items: { task_id: string; member_id: string; model: string; model_id: string; status: string; actual: string; pending: string; created_at: string }[];
  next_offset: number | null; live_cap: { actual: string; pending: string; remaining: string } }
export function ModelUsage() {
  const { t } = useTranslation('formal')
  const [draft, setDraft] = useState({ model: '', member: '', task: '' })
  const [filter, setFilter] = useState(draft)
  const [offset, setOffset] = useState(0)
  const params = new URLSearchParams({ offset: String(offset), ...Object.fromEntries(Object.entries(filter).filter(([, value]) => value)) })
  const { data, loading, error, reload } = useLoad<Usage>('model-usage?' + params)
  return <Panel title={t('model.usage')} testId="model-usage">
    <p>{t('model.capHint')}</p>
    {data && <KpiRow>
      <KpiCard label={t('model.cap')} value="20 CNY" />
      <KpiCard label={t('model.actual')} value={data.live_cap.actual + ' CNY'} />
      <KpiCard label={t('model.pending')} value={data.live_cap.pending + ' CNY'} />
      <KpiCard label={t('model.remaining')} value={data.live_cap.remaining + ' CNY'} />
    </KpiRow>}
    <div className="formal-toolbar">{(['model', 'member', 'task'] as const).map(key => <Input key={key}
      aria-label={t('model.' + key)} placeholder={t('model.' + key)} value={draft[key]}
      onChange={e => setDraft({ ...draft, [key]: e.target.value })} style={{ width: 240 }} />)}
      <Button onClick={() => { setOffset(0); setFilter({ model: draft.model.trim(), member: draft.member.trim(), task: draft.task.trim() }); reload() }}>{t('model.filter')}</Button>
    </div>
    <Loadable loading={loading} error={error} reload={reload}>
      <Table rowKey="task_id" size="small" pagination={false} dataSource={data?.items ?? []} columns={[
        { title: t('model.task'), dataIndex: 'task_id', render: (id: string) => <Link to={'/ai-research/runs/' + id}>{id}</Link> },
        { title: t('model.member'), dataIndex: 'member_id' }, { title: t('model.model'), dataIndex: 'model' },
        { title: t('ui.versionHash'), dataIndex: 'model_id' },
        { title: t('ui.status'), dataIndex: 'status' }, { title: t('model.actual'), dataIndex: 'actual' },
        { title: t('model.pending'), dataIndex: 'pending' }, { title: t('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
      ]} />
      <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>{t('model.previous')}</Button>
      <Button disabled={data?.next_offset == null} onClick={() => setOffset(data!.next_offset!)}>{t('model.next')}</Button>
    </Loadable>
  </Panel>
}

import { useState } from 'react'
import { Alert, Button, Input, Progress, Select, Space, Table, Tag } from 'antd'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import i18n from './i18n'
import { useFormal } from './context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from './kit'
import { fmtCnTime } from './features/shared'

export function ModelConnectivity() {
  const { api, onExpired, can } = useFormal()
  const { t } = useTranslation('formal')
  const catalog = useLoad<{ providers: { id: string; label: string }[] }>('model-catalog').data
  const providers = catalog?.providers ?? []
  const [chosen, setChosen] = useState('')
  const provider = chosen || providers[0]?.id || ''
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
    <Select value={provider || undefined} disabled={busy} style={{ minWidth: 160 }}
      onChange={value => { setChosen(value); setResult(undefined) }}
      options={providers.map(p => ({ value: p.id, label: p.label }))} />
    <Button loading={busy} disabled={!can('models.manage') || !provider} onClick={() => void check()}>{t('model.test')}</Button>
    {result && <Alert showIcon type={result.ok ? 'success' : 'error'} message={t('model.' + result.code)} />}
  </Panel>
}

type LiveCap = { limit: string; actual: string; pending: string; remaining: string }

function capPercent(cap: LiveCap) {
  const limit = Number(cap.limit)
  return limit > 0 ? Math.min(100, ((Number(cap.actual) + Number(cap.pending)) / limit) * 100) : 0
}

function CapProgress({ cap }: { cap: LiveCap }) {
  const percent = capPercent(cap)
  return <Progress percent={Number(percent.toFixed(1))} size="small"
    status={percent >= 90 ? 'exception' : percent >= 70 ? 'active' : 'normal'}
    success={{ percent: Number(Math.min(100, (Number(cap.actual) / Math.max(Number(cap.limit), 1e-9)) * 100).toFixed(1)) }} />
}

type Usage = { items: { task_id: string; member_id: string; model: string; model_id: string; status: string; actual: string; pending: string; created_at: string; settlement: string | null; mode?: string }[];
  next_offset: number | null; live_cap: LiveCap }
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
      <KpiCard label={t('model.cap')} value={data.live_cap.limit + ' CNY'} foot={<CapProgress cap={data.live_cap} />} />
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
        { title: t('model.member'), dataIndex: 'member_id' },
        { title: t('model.model'), dataIndex: 'model', render: (v: string, row) => <>{v} {modeTag(t, row.mode)}</> },
        { title: t('ui.versionHash'), dataIndex: 'model_id' },
        { title: t('ui.status'), dataIndex: 'status' },
        { title: t('model.actual'), dataIndex: 'actual', render: (v: string, row) => row.settlement === 'peak_hold'
          ? <span title={t('usage.peakHoldHint')}>{v} <Tag color="orange">{t('usage.peakHold')}</Tag></span> : v },
        { title: t('model.pending'), dataIndex: 'pending' }, { title: t('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
      ]} />
      <Button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 50))}>{t('model.previous')}</Button>
      <Button disabled={data?.next_offset == null} onClick={() => setOffset(data!.next_offset!)}>{t('model.next')}</Button>
    </Loadable>
  </Panel>
}

type SourceRow = { source: string; calls: number; pending_calls: number; peak_hold_calls: number; actual: string; pending: string; input_tokens: number; output_tokens: number }
type Summary = {
  currency: string
  price_version: string
  totals: { calls: number; actual: string; pending: string; input_tokens: number; output_tokens: number }
  by_source: SourceRow[]
  daily: { day: string; calls: number; amount: string }[]
  stale_pending: { count: number; amount: string; threshold_minutes: number; oldest_at: string | null }
  live_cap: LiveCap
  external_calls_enabled: { analysis: boolean; assistant: boolean }
  replay?: { recordings: Record<string, number>; analysis_replays: number }
  endpoint_overridden?: boolean
}

function modeTag(t: (key: string) => string, mode?: string) {
  if (mode === 'replay') return <Tag color="purple">{t('usage.modeReplay')}</Tag>
  if (mode === 'offline_contract') return <Tag title={t('usage.modeLegacyHint')}>{t('usage.modeLegacy')}</Tag>
  return null
}

function sourceLabel(t: (key: string) => string, source: string) {
  const key = 'usage.source.' + source.replace(':', '__')
  if (i18n.exists(key, { ns: 'formal' })) return t(key)
  if (source.startsWith('task:')) return t('usage.source.task') + ' · ' + source.slice(5)
  return source
}

const tokens = new Intl.NumberFormat()

/** 当前工作区本月实网模型调用汇总：按功能来源、按日；共享上限只给总额。 */
export function AiUsageSummary() {
  const { t } = useTranslation('formal')
  const { data, loading, error, reload } = useLoad<Summary>('model-usage/summary', 'budgets.read')
  const maxDay = Math.max(0, ...(data?.daily ?? []).map(d => Number(d.amount)))
  return <Panel title={t('usage.title')} testId="model-usage-summary"
    extra={<Button size="small" onClick={reload}>{t('model.filter')}</Button>}>
    <p className="qa-dim formal-note">{t('usage.hint')}</p>
    <Loadable loading={loading} error={error} reload={reload}>
      {data && <>
        <KpiRow>
          <KpiCard label={t('usage.calls')} value={data.totals.calls} />
          <KpiCard label={t('usage.actual')} value={data.totals.actual + ' CNY'} />
          <KpiCard label={t('usage.pending')} value={data.totals.pending + ' CNY'} />
          <KpiCard label={t('usage.tokens')} value={tokens.format(data.totals.input_tokens) + ' / ' + tokens.format(data.totals.output_tokens)}
            foot={t('usage.tokensFoot')} />
          <KpiCard label={t('usage.switches')} value={<Space size={4}>
            <Tag color={data.external_calls_enabled.analysis ? 'green' : 'default'}>{t('usage.switchAnalysis')}</Tag>
            <Tag color={data.external_calls_enabled.assistant ? 'green' : 'default'}>{t('usage.switchAssistant')}</Tag>
          </Space>} foot={data.price_version} />
          {data.replay && <KpiCard label={t('usage.replay')}
            value={Object.values(data.replay.recordings).reduce((sum, n) => sum + n, 0)}
            foot={t('usage.replayFoot', { runs: data.replay.analysis_replays })} />}
        </KpiRow>
        {data.endpoint_overridden && <Alert type="warning" showIcon message={t('usage.endpointOverridden')} />}
        {data.stale_pending.count > 0 && <Alert type="warning" showIcon
          message={t('usage.stale').replace('{{count}}', String(data.stale_pending.count))
            .replace('{{amount}}', data.stale_pending.amount).replace('{{minutes}}', String(data.stale_pending.threshold_minutes))}
          description={data.stale_pending.oldest_at ? <>{t('usage.staleOldest')} {fmtCnTime(data.stale_pending.oldest_at)}</> : undefined} />}
        <div className="qa-grid-2">
          <Table<SourceRow> className="qa-table" rowKey="source" size="small" pagination={false} dataSource={data.by_source}
            locale={{ emptyText: t('usage.empty') }} columns={[
              { title: t('usage.source'), dataIndex: 'source', render: (v: string) => <span title={v}>{sourceLabel(t, v)}</span> },
              { title: t('usage.calls'), dataIndex: 'calls', align: 'right', width: 80 },
              { title: t('usage.actual'), dataIndex: 'actual', align: 'right', render: (v: string, row) => <>{v}
                {row.peak_hold_calls > 0 && <Tag color="orange" title={t('usage.peakHoldHint')} style={{ marginLeft: 4 }}>
                  {t('usage.peakHold')} ×{row.peak_hold_calls}</Tag>}</> },
              { title: t('usage.pending'), dataIndex: 'pending', align: 'right' },
              { title: t('usage.tokens'), align: 'right', render: (_v, row) =>
                <span className="qa-mono qa-small">{tokens.format(row.input_tokens)} / {tokens.format(row.output_tokens)}</span> },
            ]} />
          <Table className="qa-table" rowKey="day" size="small" pagination={false} dataSource={data.daily}
            locale={{ emptyText: t('usage.empty') }} columns={[
              { title: t('usage.day'), dataIndex: 'day', width: 110 },
              { title: t('usage.calls'), dataIndex: 'calls', align: 'right', width: 80 },
              { title: t('usage.amount'), dataIndex: 'amount', align: 'right', width: 110 },
              { title: '', render: (_v, row: Summary['daily'][number]) =>
                <Progress size="small" showInfo={false} percent={maxDay > 0 ? (Number(row.amount) / maxDay) * 100 : 0} /> },
            ]} />
        </div>
      </>}
    </Loadable>
  </Panel>
}

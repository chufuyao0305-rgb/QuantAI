import { useEffect, useRef, useState } from 'react'
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Spin,
  Table,
  Tag,
} from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { useNavigate, useParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import * as echarts from 'echarts'
import { useFormal } from './context'
import { FormalPage, Guard } from './components'
import { KpiCard, KpiRow, Panel } from './kit'
import i18n from './i18n'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

function term(t: (key: string) => string, value: string): string {
  return i18n.exists(value, { ns: 'identity' }) ? t(value) : value
}

function errorKey(e: unknown, onExpired: () => void, fallback: string): string {
  if (e === 'expired') {
    onExpired()
    return ''
  }
  return typeof e === 'string' && i18n.exists(e, { ns: 'identity' }) ? e : fallback
}

function short(value: string | null | undefined, n = 12): string {
  if (!value) return '—'
  return value.length > n ? value.slice(0, n) + '…' : value
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'confirmed' || status === 'ready') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'blocked' || status === 'stale' || status === 'invalid')
    return 'error'
  if (['queued', 'running', 'cancel_requested', 'evaluating', 'partial', 'retry_wait'].includes(status)) return 'processing'
  return undefined
}

/* ------------------------------------------------------------------ */
/* AI + 量化联合选股                                                    */
/* ------------------------------------------------------------------ */

type MapVersion = {
  id: string
  sha256: string
  config: {
    name: string
    quant_weight: string
    up_session: number
    down_session: number
    flat_session: number
    formula_version: string
  }
}
type JointModel = { id: string; name: string; max_output_tokens: number }
type Prediction = { id: string; as_of: string }
type JointCandidate = {
  assessment?: string
  instrument: string
  raw_score: number
  quant_rank: number
  quant_score: number
  selected: boolean
  ai_status: string
  reason: string | null
  label: string | null
  joint_score: number | null
  joint_rank: number | null
  child_task_id: string | null
  evidence_sha256: string
  citations: Record<string, unknown>[]
  evidence: { available_at: string; bars: { date: string; open: number; close: number }[] }
}
type JointResult = {
  mode?: string
  parent_task_id: string
  as_of: string
  mapping: MapVersion
  prediction_id: string
  counts: { total: number; selected: number; evaluated: number; unassessed: number }
  completion: 'complete' | 'partial' | 'unassessed'
  candidates: JointCandidate[]
  joint_order: string[]
  restrictions: string[]
}
type JointDetail = {
  task_id: string
  status: string
  error_code: string | null
  result: JointResult | null
  request: { as_of: string; candidate_limit: number }
  children: { task_id: string; status: string; reason: string | null; quant_rank: number }[]
  input_sha256: string
}
type JointEntry = {
  task_id: string
  status: string
  phase: string
  completion: string | null
  integrity_valid: boolean
  can_cancel: boolean
}
type JointQuote = {
  precheck_token: string
  candidate_count: number
  output_token_upper: number
  estimated_amount: string
  currency: string
  candidates: JointCandidate[]
  mapping: MapVersion
}
type JointDraft = {
  id: string
  parent_task_id: string
  as_of: string
  executable: false
  instruments: string[]
  report_sha256: string
  candidates: JointCandidate[]
  mapping: MapVersion
}
type DraftIndex = { id: string; parent_task_id: string; integrity_valid: boolean }

export function JointScreensPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const i18nInstance = instance
  const canMap = can('joint.mapping.manage')
  const [predictions, setPredictions] = useState<Prediction[]>([])
  const [maps, setMaps] = useState<MapVersion[]>([])
  const [models, setModels] = useState<JointModel[]>([])
  const [prediction, setPrediction] = useState('')
  const [map, setMap] = useState('')
  const [model, setModel] = useState('')
  const [limit, setLimit] = useState(3)
  const [language, setLanguage] = useState('zh')
  const [name, setName] = useState('')
  const [weight, setWeight] = useState('0.8')
  const [up, setUp] = useState(75)
  const [down, setDown] = useState(25)
  const [flat, setFlat] = useState(50)
  const [revision, refresh] = useState(0)
  const [items, setItems] = useState<JointEntry[]>()
  const [cursor, setCursor] = useState<string | null>(null)
  const [drafts, setDrafts] = useState<DraftIndex[]>([])
  const [draftCursor, setDraftCursor] = useState<string | null>(null)
  const [quote, setQuote] = useState<JointQuote>()
  const [view, setView] = useState<JointDetail>()
  const [draftView, setDraftView] = useState<JointDraft>()
  const [selection, setSelection] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState('offline_contract')
  const [error, setError] = useState('')
  const submitKey = useRef(crypto.randomUUID())
  const draftKeys = useRef(new Map<string, string>())
  const asOf = predictions.find((p) => p.id === prediction)?.as_of ?? ''
  const body = {
    prediction_id: prediction,
    mapping_version_id: map,
    model_config_version_id: model,
    as_of: asOf,
    candidate_limit: limit,
    language,
    mode,
  }
  const signature = JSON.stringify(body)
  const reason = (code: string | null) => (code && i18n.exists(code, { ns: 'identity' }) ? t(code) : t('jointMissing'))
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'jointError')
    if (code) setError(code)
  }

  useEffect(() => {
    setQuote(undefined)
    submitKey.current = crypto.randomUUID()
  }, [signature])

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: Prediction[] }>('predictions'),
      api<{ items: MapVersion[] }>('joint-mappings'),
      api<{ items: JointModel[] }>('model-configs'),
      api<{ items: JointEntry[]; next_cursor: string | null }>('joint-screens'),
      api<{ items: DraftIndex[]; next_cursor: string | null }>('joint-drafts'),
    ])
      .then(([p, m, c, r, d]) => {
        if (!active) return
        setPredictions(p.items)
        setMaps(m.items)
        setModels(c.items)
        setItems(r.items)
        setCursor(r.next_cursor)
        setDrafts(d.items)
        setDraftCursor(d.next_cursor)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  useEffect(() => {
    if (!items?.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))) return
    const timer = setTimeout(() => refresh((n) => n + 1), 2500)
    return () => clearTimeout(timer)
  }, [items])

  useEffect(() => {
    const reload = () => refresh((n) => n + 1)
    window.addEventListener('quantai-ml-refresh', reload)
    return () => window.removeEventListener('quantai-ml-refresh', reload)
  }, [])

  async function saveMap() {
    setBusy(true)
    setError('')
    try {
      const saved = await api<MapVersion>('joint-mappings', {
        name,
        quant_weight: weight,
        up_session: up,
        down_session: down,
        flat_session: flat,
      })
      setMap(saved.id)
      setName('')
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function precheck() {
    setBusy(true)
    setError('')
    setQuote(undefined)
    try {
      setQuote(await api<JointQuote>('joint-screens/precheck', body))
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function submit() {
    if (!quote) return
    setBusy(true)
    setError('')
    try {
      await api('joint-screens', { ...body, precheck_token: quote.precheck_token }, submitKey.current)
      submitKey.current = crypto.randomUUID()
      setQuote(undefined)
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function open(id: string) {
    setBusy(true)
    setError('')
    try {
      setView(await api<JointDetail>('joint-screens/' + id))
      setSelection([])
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    const inspect = (event: Event) => {
      const id = (event as CustomEvent<string>).detail
      if (typeof id === 'string') void open(id)
    }
    window.addEventListener('quantai-joint-open', inspect)
    return () => window.removeEventListener('quantai-joint-open', inspect)
  }, [api, onExpired])

  async function cancel(id: string) {
    setBusy(true)
    setError('')
    try {
      await api('joint-screens/' + id + '/cancel', { reason: 'user_request' })
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function createDraft() {
    if (!view?.result) return
    const instruments = view.result.joint_order.filter((s) => selection.includes(s))
    const draftSignature = view.task_id + instruments.join(',')
    const key = draftKeys.current.get(draftSignature) ?? crypto.randomUUID()
    draftKeys.current.set(draftSignature, key)
    setBusy(true)
    setError('')
    try {
      const draft = await api<JointDraft>('joint-screens/' + view.task_id + '/drafts', { instruments }, key)
      draftKeys.current.delete(draftSignature)
      setView(undefined)
      setDraftView(draft)
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function openDraft(id: string) {
    setBusy(true)
    setError('')
    try {
      setDraftView(await api<JointDraft>('joint-drafts/' + id))
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function download(id: string) {
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/v1/joint-screens/' + id + '/export')
      if (response.status === 401) throw 'expired'
      if (!response.ok) throw 'jointError'
      const url = URL.createObjectURL(await response.blob())
      const a = document.createElement('a')
      a.href = url
      a.download = 'joint-screen.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  const numeric = (value: number | null) =>
    value === null
      ? '—'
      : new Intl.NumberFormat(i18nInstance.language === 'zh' ? 'zh-CN' : 'en-US', { maximumFractionDigits: 6 }).format(value)

  const mapDetails = (m: MapVersion) => (
    <Descriptions column={2} size="small" bordered>
      <Descriptions.Item label={t('jointMappingName')}>{m.config.name}</Descriptions.Item>
      <Descriptions.Item label={t('jointWeight')}>{m.config.quant_weight}</Descriptions.Item>
      <Descriptions.Item label={t('jointUp')}>{m.config.up_session}</Descriptions.Item>
      <Descriptions.Item label={t('jointDown')}>{m.config.down_session}</Descriptions.Item>
      <Descriptions.Item label={t('jointFlat')}>{m.config.flat_session}</Descriptions.Item>
      <Descriptions.Item label={tf('ui.id')}>
        <span className="qa-mono qa-small">{m.id}</span>
      </Descriptions.Item>
      <Descriptions.Item label="SHA-256" span={2}>
        <span className="qa-mono qa-small">{m.sha256}</span>
      </Descriptions.Item>
    </Descriptions>
  )

  const runs = items ?? []
  const done = runs.filter((r) => r.status === 'succeeded').length
  const active = runs.filter((r) => ['queued', 'running', 'cancel_requested'].includes(r.status)).length
  const canSubmit = !busy && !!prediction && !!map && !!model && Number.isInteger(limit) && limit >= 1 && limit <= 5

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tn('nav.screeningJoint')}`}
      desc={tf('desc.screeningJoint')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={busy}
          onClick={() => {
            setError('')
            refresh((n) => n + 1)
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="joint.manage">
        <Alert type="warning" showIcon message={mode === 'deepseek_live'
          ? (language === 'zh' ? '入选候选的合成日线将发送给 DeepSeek，共用上海自然月 20 元共享预算。' : 'Selected candidates’ synthetic bars are sent to DeepSeek under the shared CNY 20 monthly budget (Asia/Shanghai).')
          : t('jointHint')} />
        <Select aria-label="Model transport" value={mode} onChange={setMode} disabled={busy} options={[
          { value: 'offline_contract', label: language === 'zh' ? '离线测试' : 'Offline test' },
          { value: 'deepseek_live', label: 'DeepSeek Flash' },
        ]} />
        {error && <Alert type="error" showIcon message={term(t, error)} />}
        <KpiRow>
          <KpiCard label={t('jointPrediction')} value={predictions.length} testId="joint-predictions-kpi" />
          <KpiCard label={t('jointMapping')} value={maps.length} />
          <KpiCard label={t('jointEmpty')} value={runs.length} foot={tf('ui.createdAt')} />
          <KpiCard label={tf('ui.runDone')} value={done} testId="joint-runs-kpi" />
          <KpiCard label={tf('ui.runActive')} value={active} />
          <KpiCard label={t('jointDrafts')} value={drafts.length} />
        </KpiRow>
        <div className="formal-grid-2">
          <Panel title={t('jointTitle')} testId="joint-submit-panel">
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 240 }}
                aria-label={t('jointPrediction')}
                placeholder={t('jointEmptySource')}
                disabled={busy}
                value={prediction || undefined}
                onChange={setPrediction}
                options={predictions.map((p) => ({ value: p.id, label: `${p.id} · ${p.as_of}` }))}
              />
              <Select
                style={{ minWidth: 190 }}
                aria-label={t('jointMapping')}
                placeholder={t('jointMapping')}
                disabled={busy}
                value={map || undefined}
                onChange={setMap}
                options={maps.map((m) => ({ value: m.id, label: m.config.name }))}
              />
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('jointModel')}
                placeholder={t('jointModel')}
                disabled={busy}
                value={model || undefined}
                onChange={setModel}
                options={models.map((m) => ({ value: m.id, label: `${m.name} · ${m.max_output_tokens}` }))}
              />
              <Space size={6}>
                <span className="qa-dim">{t('jointLimit')}</span>
                <Input
                  type="number"
                  min={1}
                  max={5}
                  step={1}
                  style={{ width: 80 }}
                  aria-label={t('jointLimit')}
                  disabled={busy}
                  value={limit}
                  onChange={(e) => setLimit(Number(e.target.value))}
                />
              </Space>
              <Select
                style={{ width: 110 }}
                aria-label={t('jointLanguage')}
                disabled={busy}
                value={language}
                onChange={setLanguage}
                options={[
                  { value: 'zh', label: t('jointZh') },
                  { value: 'en', label: t('jointEn') },
                ]}
              />
              <Button type="primary" disabled={!canSubmit} loading={busy} onClick={() => void precheck()}>
                {t('jointPrecheck')}
              </Button>
            </div>
            <p className="qa-dim formal-note">
              {t('jointAsOf')}: <span className="qa-mono">{asOf || '—'}</span>
            </p>
            {maps.length === 0 && <Alert type="info" showIcon message={t('jointMapEmpty')} />}
            {quote && (
              <>
                <h4 className="formal-subhead">{t('jointQuote')}</h4>
                <p className="qa-dim formal-note">
                  {t('jointCount')}: {quote.candidate_count} · {t('jointTokens')}: {quote.output_token_upper} ·{' '}
                  {t('jointCost')}: {quote.estimated_amount} {quote.currency}
                </p>
                {mode === 'offline_contract' && <p className="qa-dim formal-note">{t('jointNoExternal')}</p>}
                <Table<JointCandidate>
                  className="qa-table"
                  rowKey="instrument"
                  size="small"
                  pagination={false}
                  dataSource={quote.candidates}
                  columns={[
                    { title: t('jointSymbol'), dataIndex: 'instrument' },
                    { title: t('jointQuantRank'), dataIndex: 'quant_rank', width: 110 },
                    {
                      title: t('jointOriginal'),
                      dataIndex: 'raw_score',
                      width: 140,
                      render: (v: number) => numeric(v),
                    },
                    {
                      title: t('jointStatus'),
                      width: 160,
                      render: (_v, row) => (row.selected ? t('jointEvaluating') : t('TOP_N_LIMIT')),
                    },
                  ]}
                />
                <div className="formal-row-actions">
                  <Button type="primary" disabled={busy} onClick={() => void submit()}>
                    {t('jointSubmit')}
                  </Button>
                </div>
              </>
            )}
          </Panel>
          {canMap ? (
            <Panel title={t('jointMappingCreate')} testId="joint-mapping-panel">
              <div className="formal-toolbar">
                <Input
                  placeholder={t('jointMappingName')}
                  aria-label={t('jointMappingName')}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  style={{ width: 200 }}
                />
                <Input
                  type="number"
                  min={0}
                  max={1}
                  step={0.001}
                  aria-label={t('jointWeight')}
                  addonBefore={t('jointWeight')}
                  value={weight}
                  onChange={(e) => setWeight(e.target.value)}
                  style={{ width: 170 }}
                />
                {(
                  [
                    ['jointUp', up, setUp],
                    ['jointDown', down, setDown],
                    ['jointFlat', flat, setFlat],
                  ] as const
                ).map(([key, value, set]) => (
                  <Input
                    key={key}
                    type="number"
                    min={0}
                    max={100}
                    step={1}
                    aria-label={t(key)}
                    addonBefore={t(key)}
                    value={value}
                    onChange={(e) => set(Number(e.target.value))}
                    style={{ width: 190 }}
                  />
                ))}
                <Button
                  type="primary"
                  disabled={busy || !name.trim()}
                  onClick={() => void saveMap()}
                >
                  {t('jointMappingCreate')}
                </Button>
              </div>
              <p className="qa-dim formal-note">{t('jointFormula')}</p>
            </Panel>
          ) : (
            <Panel title={t('jointMapping')}>
              <p className="qa-dim formal-note">{t('jointMapEmpty')}</p>
              {maps.length > 0 && maps.map((m) => <div key={m.id}>{mapDetails(m)}</div>)}
            </Panel>
          )}
        </div>
        <Panel
          title={t('jointEmpty')}
          flush
          testId="joint-runs-panel"
          extra={
            cursor ? (
              <Button
                size="small"
                disabled={busy}
                onClick={async () => {
                  try {
                    const next = await api<{ items: JointEntry[]; next_cursor: string | null }>(
                      'joint-screens?before=' + cursor,
                    )
                    setItems((old) => [
                      ...(old ?? []),
                      ...next.items.filter((n) => !old?.some((o) => o.task_id === n.task_id)),
                    ])
                    setCursor(next.next_cursor)
                  } catch (e) {
                    fail(e)
                  }
                }}
              >
                {t('jointMore')}
              </Button>
            ) : null
          }
        >
          {!items && !error && (
            <div className="formal-loading">
              <Spin />
            </div>
          )}
          {items && (
            <Table<JointEntry>
              className="qa-table"
              rowKey="task_id"
              size="small"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={runs}
              locale={{ emptyText: t('jointEmpty') }}
              columns={[
                {
                  title: tf('ui.taskId'),
                  dataIndex: 'task_id',
                  render: (v: string) => (
                    <a className="qa-link qa-mono qa-small" onClick={() => void open(v)}>
                      {short(v, 16)}
                    </a>
                  ),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 150,
                  render: (v: string, row) => (
                    <Tag color={statusColor(row.phase === 'evaluating' ? 'running' : v)}>
                      {row.phase === 'evaluating' ? t('jointEvaluating') : term(t, v)}
                    </Tag>
                  ),
                },
                {
                  title: t('jointStatus'),
                  width: 170,
                  render: (_v, row) =>
                    row.completion
                      ? t(
                          row.completion === 'complete'
                            ? 'jointComplete'
                            : row.completion === 'partial'
                              ? 'jointPartial'
                              : 'jointUnassessed',
                        )
                      : '—',
                },
                {
                  title: tf('ui.status'),
                  width: 120,
                  render: (_v, row) =>
                    row.integrity_valid ? (
                      <Tag color="success">{tf('ui.enabled')}</Tag>
                    ) : (
                      <Tag color="error">{t('jointIntegrity')}</Tag>
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 190,
                  render: (_v, row) => (
                    <Space size={8}>
                      <a className="qa-link" onClick={() => void open(row.task_id)}>
                        {t('jointView')}
                      </a>
                      {row.can_cancel && (
                        <Popconfirm
                          title={t('confirmText')}
                          okText={t('confirm')}
                          cancelText={t('keep')}
                          onConfirm={() => cancel(row.task_id)}
                        >
                          <a className="qa-link">{t('cancelTask')}</a>
                        </Popconfirm>
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          )}
        </Panel>
        <Panel
          title={t('jointDrafts')}
          flush
          testId="joint-drafts-panel"
          extra={
            draftCursor ? (
              <Button
                size="small"
                disabled={busy}
                onClick={async () => {
                  try {
                    const next = await api<{ items: DraftIndex[]; next_cursor: string | null }>(
                      'joint-drafts?before=' + draftCursor,
                    )
                    setDrafts((old) => [...old, ...next.items.filter((n) => !old.some((o) => o.id === n.id))])
                    setDraftCursor(next.next_cursor)
                  } catch (e) {
                    fail(e)
                  }
                }}
              >
                {t('jointMoreDrafts')}
              </Button>
            ) : null
          }
        >
          <p className="qa-dim formal-note formal-inner-note">{t('jointDraftHint')}</p>
          <Table<DraftIndex>
            className="qa-table"
            rowKey="id"
            size="small"
            pagination={false}
            dataSource={drafts}
            locale={{ emptyText: t('jointNoDrafts') }}
            columns={[
              {
                title: tf('ui.id'),
                dataIndex: 'id',
                render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
              },
              {
                title: t('jointSource'),
                dataIndex: 'parent_task_id',
                render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
              },
              {
                title: tf('ui.status'),
                dataIndex: 'integrity_valid',
                width: 160,
                render: (v: boolean) =>
                  v ? <Tag color="success">{tf('ui.enabled')}</Tag> : <Tag color="error">{t('jointIntegrity')}</Tag>,
              },
              {
                title: tf('ui.actions'),
                width: 150,
                render: (_v, row) => (
                  <a className="qa-link" onClick={() => void openDraft(row.id)}>
                    {t('jointDraftView')}
                  </a>
                ),
              },
            ]}
          />
        </Panel>
        {view && (
          <Modal
            width={1180}
            open
            title={t('jointView')}
            onCancel={() => setView(undefined)}
            footer={<Button onClick={() => setView(undefined)}>{t('jointClose')}</Button>}
          >
            <Alert type="warning" showIcon message={view.result?.mode === 'deepseek_live' ? 'DeepSeek Flash' : t('jointHint')} />
            {error && <Alert type="error" showIcon message={term(t, error)} className="formal-inner-alert" />}
            <p className="qa-dim formal-note" style={{ marginTop: 10 }}>
              <span className="qa-mono">{view.task_id}</span> · {term(t, view.status)} · {t('jointAsOf')}:{' '}
              {view.request.as_of}
            </p>
            <p className="qa-dim formal-note">
              <span className="qa-mono qa-small">{view.input_sha256}</span>
            </p>
            {view.result && (
              <>
                <Alert
                  type={view.result.completion === 'complete' ? 'info' : 'warning'}
                  showIcon
                  message={t(
                    view.result.completion === 'complete'
                      ? 'jointComplete'
                      : view.result.completion === 'partial'
                        ? 'jointPartial'
                        : 'jointUnassessed',
                  )}
                />
                <KpiRow>
                  <KpiCard
                    label={t('jointCount')}
                    value={`${view.result.counts.evaluated} / ${view.result.counts.selected} / ${view.result.counts.total}`}
                  />
                  <KpiCard label={t('jointQuantScore')} value={view.result.prediction_id} />
                </KpiRow>
                {mapDetails(view.result.mapping)}
                <h4 className="formal-subhead">{t('jointAll')}</h4>
                <Table<JointCandidate>
                  className="qa-table"
                  rowKey="instrument"
                  size="small"
                  pagination={{ pageSize: 20, hideOnSinglePage: true }}
                  dataSource={view.result.candidates}
                  columns={[
                    {
                      title: t('jointSelect'),
                      width: 70,
                      render: (_v, row) => (
                        <Checkbox
                          aria-label={t('jointSelect') + ' ' + row.instrument}
                          disabled={busy || row.ai_status !== 'evaluated'}
                          checked={selection.includes(row.instrument)}
                          onChange={(e) =>
                            setSelection((old) =>
                              e.target.checked ? [...old, row.instrument] : old.filter((x) => x !== row.instrument),
                            )
                          }
                        />
                      ),
                    },
                    { title: t('jointSymbol'), dataIndex: 'instrument' },
                    { title: t('jointOriginal'), dataIndex: 'raw_score', render: (v: number) => numeric(v) },
                    { title: t('jointQuantRank'), dataIndex: 'quant_rank', width: 100 },
                    { title: t('jointQuantScore'), dataIndex: 'quant_score', render: (v: number) => numeric(v) },
                    {
                      title: t('jointStatus'),
                      width: 150,
                      render: (_v, row) =>
                        t(
                          row.ai_status === 'evaluated'
                            ? (view.result?.mode === 'deepseek_live' ? 'jointEvaluatedLive' : 'jointEvaluated')
                            : row.ai_status === 'not_selected'
                              ? 'jointNotSelected'
                              : 'jointMissing',
                        ),
                    },
                    {
                      title: t('jointLabel'),
                      dataIndex: 'label',
                      render: (v: string | null) => (v ? term(t, v) : '—'),
                    },
                    { title: t('jointScore'), dataIndex: 'joint_score', render: (v: number | null) => numeric(v) },
                    {
                      title: t('jointRank'),
                      dataIndex: 'joint_rank',
                      width: 90,
                      render: (v: number | null) => v ?? '—',
                    },
                    {
                      title: t('jointReason'),
                      dataIndex: 'reason',
                      render: (v: string | null) => (v ? reason(v) : '—'),
                    },
                  ]}
                  expandable={{
                    rowExpandable: (row) => row.selected,
                    expandedRowRender: (row) => (
                      <div>
                        <p className="qa-dim formal-note">
                          {t('jointChildEvidence')}: <span className="qa-mono qa-small">{row.evidence_sha256}</span> ·{' '}
                          {view.result?.as_of} · <span className="qa-mono qa-small">{row.child_task_id}</span>
                        </p>
                        <p className="qa-dim formal-note">{row.evidence.available_at}</p>
                        {row.assessment && <p>{row.assessment}</p>}
                        <Table
                          className="qa-table"
                          rowKey="date"
                          size="small"
                          pagination={false}
                          dataSource={row.evidence.bars}
                          columns={[
                            { title: t('dayColumn'), dataIndex: 'date' },
                            { title: t('openPrice'), dataIndex: 'open', render: (v: number) => numeric(v) },
                            { title: t('closePrice'), dataIndex: 'close', render: (v: number) => numeric(v) },
                          ]}
                        />
                        <pre className="formal-pre">{JSON.stringify(row.citations, null, 2)}</pre>
                      </div>
                    ),
                  }}
                />
                <div className="formal-row-actions">
                  <Button disabled={busy || selection.length === 0} onClick={() => void createDraft()}>
                    {t('jointDraft')}
                  </Button>
                  <Button disabled={busy} onClick={() => void download(view.task_id)}>
                    {t('jointExport')}
                  </Button>
                  <span className="qa-dim formal-note">{t('jointDraftHint')}</span>
                </div>
              </>
            )}
            <h4 className="formal-subhead">{t('jointChildren')}</h4>
            <Table
              className="qa-table"
              rowKey="task_id"
              size="small"
              pagination={false}
              dataSource={view.children}
              columns={[
                { title: t('jointQuantRank'), dataIndex: 'quant_rank', width: 100 },
                {
                  title: tf('ui.taskId'),
                  dataIndex: 'task_id',
                  render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
                },
                { title: tf('ui.status'), dataIndex: 'status', render: (v: string) => term(t, v) },
                {
                  title: t('jointReason'),
                  dataIndex: 'reason',
                  render: (v: string | null) => (v ? reason(v) : '—'),
                },
              ]}
            />
          </Modal>
        )}
        {draftView && (
          <Modal
            open
            title={t('jointDraftView')}
            onCancel={() => setDraftView(undefined)}
            footer={<Button onClick={() => setDraftView(undefined)}>{t('jointClose')}</Button>}
          >
            <Alert type="warning" showIcon message={t('jointDraftHint')} />
            <Descriptions column={1} size="small" bordered style={{ marginTop: 10 }}>
              <Descriptions.Item label={tf('ui.id')}>
                <span className="qa-mono">{draftView.id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('jointSource')}>
                <span className="qa-mono">{draftView.parent_task_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('jointAsOf')}>{draftView.as_of}</Descriptions.Item>
              <Descriptions.Item label={t('jointSelect')}>{draftView.instruments.join(' → ')}</Descriptions.Item>
              <Descriptions.Item label="SHA-256">
                <span className="qa-mono qa-small">{draftView.report_sha256}</span>
              </Descriptions.Item>
            </Descriptions>
            <div style={{ marginTop: 10 }}>{mapDetails(draftView.mapping)}</div>
            <div className="formal-row-actions">
              <Button
                onClick={() => {
                  const parent = draftView.parent_task_id
                  setDraftView(undefined)
                  void open(parent)
                }}
              >
                {t('jointSource')}
              </Button>
            </div>
          </Modal>
        )}
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 策略版本与回测比较                                                   */
/* ------------------------------------------------------------------ */

type Family = { id: string; name: string; kind: string }
type StrategyVersion = {
  id: string
  family_id: string
  ordinal: number
  parent_version_id: string | null
  sha256: string
  config: {
    name: string
    kind: string
    params: { window?: number; topk?: number; n_drop?: number }
    provenance: Record<string, unknown>
  }
}
type Metric = { value: number | null; reason: string | null; unit: string }
type Metrics = {
  values: Record<string, Metric>
  initial_point?: { equity: number; drawdown: number }
  curve: { date: string; equity: number; drawdown: number }[]
}
type Manifest = { strategy?: StrategyVersion['config']; currency?: string; [key: string]: unknown }
type CompareRef = { kind: 'backtest' | 'prediction_backtest'; run_id: string }
type CompareRun = {
  task_id: string
  kind: CompareRef['kind']
  status: string
  can_cancel: boolean
  result?: {
    manifest?: Manifest
    standard_metrics?: Metrics
    strategy_version_id?: string
    reproduced_from?: string | null
    orders?: unknown[]
  }
}
type CompareReport = {
  comparison_id: string
  members: (CompareRef & {
    manifest: Manifest | null
    strategy_version_id: string | null
    reproduced_from: string | null
    metrics: Metrics
    result_sha256: string
    reason: string | null
    original_metrics?: Record<string, unknown>
  })[]
  comparability: {
    comparable: boolean
    differences: { field: string; reason: string; values: unknown[] }[]
  }
  restrictions: string[]
}
type ReportIndex = { id: string; created_at: string; members: number; comparable: boolean; integrity_valid?: boolean }

function Curves({
  report,
  field,
  label,
  initial,
}: {
  report: CompareReport
  field: 'equity' | 'drawdown'
  label: string
  initial: string
}) {
  const container = useRef<HTMLDivElement>(null)
  const { i18n: instance } = useTranslation()
  useEffect(() => {
    if (!container.current) return
    const chart = echarts.init(container.current, undefined, { locale: instance.language === 'zh' ? 'ZH' : 'EN' })
    const dates = [...new Set(report.members.flatMap((m) => m.metrics.curve.map((p) => p.date)))].sort()
    const axis = [initial, ...dates]
    chart.setOption({
      animation: false,
      aria: { enabled: true, description: label },
      tooltip: { trigger: 'axis' },
      legend: { type: 'scroll' },
      grid: { left: 75, right: 20, bottom: 50, top: 45 },
      xAxis: { type: 'category', data: axis },
      yAxis: {
        type: 'value',
        scale: true,
        name: field === 'drawdown' ? '%' : String(report.members[0].manifest?.currency ?? 'CNY'),
        axisLabel: {
          formatter: (value: number) =>
            new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', field === 'drawdown'
              ? { style: 'percent', maximumFractionDigits: 1 }
              : { maximumFractionDigits: 0 }).format(value),
        },
      },
      series: report.members.map((m, i) => {
        const points = new Map(m.metrics.curve.map((p) => [p.date, p[field]]))
        return {
          name: (m.manifest?.strategy?.name ?? m.run_id.slice(0, 8)) + ' · ' + m.run_id.slice(0, 6),
          type: 'line',
          connectNulls: false,
          symbol: ['circle', 'rect', 'triangle'][i % 3],
          lineStyle: { type: i % 2 ? 'dashed' : 'solid' },
          data: [m.metrics.initial_point?.[field] ?? null, ...dates.map((d) => points.get(d) ?? null)],
        }
      }),
    })
    const resize = () => chart.resize()
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('resize', resize)
      chart.dispose()
    }
  }, [report, field, initial, label, instance.language])
  return <div role="img" aria-label={label} ref={container} style={{ height: 300, width: '100%' }} />
}

export function BacktestComparePage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const canManage = can('strategies.manage')
  const [revision, refresh] = useState(0)
  const [families, setFamilies] = useState<Family[]>([])
  const [family, setFamily] = useState('')
  const [versions, setVersions] = useState<StrategyVersion[]>([])
  const [version, setVersion] = useState('')
  const [predictions, setPredictions] = useState<{ id: string }[]>([])
  const [prediction, setPrediction] = useState('')
  const [kind, setKind] = useState('close_momentum')
  const [name, setName] = useState('')
  const [windowSize, setWindow] = useState(1)
  const [topk, setTopk] = useState(2)
  const [drop, setDrop] = useState(1)
  const [engine, setEngine] = useState('qlib')
  const [runs, setRuns] = useState<CompareRun[]>()
  const [selected, setSelected] = useState<string[]>([])
  const [reports, setReports] = useState<ReportIndex[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [report, setReport] = useState<CompareReport>()
  const [detail, setDetail] = useState<unknown>()
  const [versionDetail, setVersionDetail] = useState<StrategyVersion>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const keys = useRef(new Map<string, string>())
  const chosen = families.find((f) => f.id === family)
  const rank = chosen?.kind === 'prediction_topk_dropout'
  const selectedVersion = versions.find((v) => v.id === version)
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'm3bError')
    if (code) setError(code)
  }

  useEffect(() => {
    setVersions([])
  }, [family])

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: Family[] }>('strategies'),
      api<{ items: { id: string }[] }>('predictions'),
      api<{ items: CompareRun[] }>('backtests'),
      api<{ items: CompareRun[] }>('prediction-backtests'),
      api<{ items: ReportIndex[]; next_cursor: string | null }>('backtest-comparisons'),
    ])
      .then(([f, p, b, r, c]) => {
        if (!active) return
        setFamilies(f.items)
        setPredictions(p.items)
        setRuns([
          ...b.items.map((x) => ({ ...x, kind: 'backtest' as const })),
          ...r.items.map((x) => ({ ...x, kind: 'prediction_backtest' as const })),
        ])
        setReports(c.items)
        setCursor(c.next_cursor)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  useEffect(() => {
    let active = true
    if (family)
      api<{ items: StrategyVersion[] }>('strategies/' + family + '/versions')
        .then((r) => {
          if (active) {
            setVersions(r.items)
            setVersion((v) => (r.items.some((x) => x.id === v) ? v : r.items[0]?.id ?? ''))
          }
        })
        .catch((e) => {
          if (active) fail(e)
        })
    else setVersion('')
    return () => {
      active = false
    }
  }, [api, onExpired, family, revision])

  useEffect(() => {
    const v = selectedVersion
    if (v) {
      setWindow(v.config.params.window ?? 1)
      setTopk(v.config.params.topk ?? 2)
      setDrop(v.config.params.n_drop ?? 1)
      setPrediction(String(v.config.provenance.prediction_id ?? ''))
    }
  }, [version, selectedVersion?.sha256])

  useEffect(() => {
    if (!runs?.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))) return
    const timer = setTimeout(() => refresh((n) => n + 1), 3000)
    return () => clearTimeout(timer)
  }, [runs])

  useEffect(() => {
    const reload = () => refresh((n) => n + 1)
    window.addEventListener('quantai-ml-refresh', reload)
    return () => window.removeEventListener('quantai-ml-refresh', reload)
  }, [])

  async function action(signature: string, fn: (key: string) => Promise<void>) {
    setBusy(true)
    setError('')
    const key = keys.current.get(signature) ?? crypto.randomUUID()
    keys.current.set(signature, key)
    try {
      await fn(key)
      keys.current.delete(signature)
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function createFamily() {
    const body = {
      name,
      kind,
      params: kind === 'close_momentum' ? { window: windowSize } : { topk, n_drop: drop },
      ...(kind === 'prediction_topk_dropout' ? { prediction_id: prediction } : {}),
    }
    await action('family:' + JSON.stringify(body), async () => {
      const f = await api<Family>('strategies', body)
      setFamily(f.id)
      setName('')
    })
  }

  async function derive() {
    const body = {
      parent_version_id: version,
      params: rank ? { topk, n_drop: drop } : { window: windowSize },
      ...(rank && prediction ? { prediction_id: prediction } : {}),
    }
    await action('derive:' + family + JSON.stringify(body), async (key) => {
      const v = await api<StrategyVersion>('strategies/' + family + '/versions', body, key)
      setVersion(v.id)
    })
  }

  const route = (r: CompareRef) => (r.kind === 'backtest' ? 'backtests' : 'prediction-backtests')

  const parameters = (isRank: boolean) => (
    <>
      {isRank ? (
        <>
          <Input
            type="number"
            min={1}
            max={20}
            addonBefore={t('m3bTopk')}
            aria-label={t('m3bTopk')}
            disabled={busy}
            value={topk}
            onChange={(e) => setTopk(Number(e.target.value))}
            style={{ width: 170 }}
          />
          <Input
            type="number"
            min={0}
            max={topk}
            addonBefore={t('m3bDrop')}
            aria-label={t('m3bDrop')}
            disabled={busy}
            value={drop}
            onChange={(e) => setDrop(Number(e.target.value))}
            style={{ width: 190 }}
          />
        </>
      ) : (
        <Input
          type="number"
          min={1}
          max={30}
          addonBefore={t('m3bWindow')}
          aria-label={t('m3bWindow')}
          disabled={busy}
          value={windowSize}
          onChange={(e) => setWindow(Number(e.target.value))}
          style={{ width: 170 }}
        />
      )}
    </>
  )

  const predictionSelect = (
    <Select
      aria-label={t('m3bPrediction')}
      disabled={busy}
      style={{ minWidth: 200 }}
      value={prediction || undefined}
      placeholder={t('m3bEmpty')}
      onChange={setPrediction}
      options={predictions.map((p) => ({ value: p.id, label: p.id }))}
    />
  )

  function number(m?: Metric) {
    if (!m || m.value === null) return '— (' + t(m?.reason ?? 'MISSING_EQUITY') + ')'
    return new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', m.unit === 'ratio'
      ? { style: 'percent', maximumFractionDigits: 4 }
      : m.unit === 'CNY'
        ? { style: 'currency', currency: 'CNY', maximumFractionDigits: 2 }
        : { maximumFractionDigits: 6 }).format(m.value)
  }

  async function downloadReport(id: string) {
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/v1/backtest-comparisons/' + id + '/export')
      if (response.status === 401) throw 'expired'
      if (!response.ok) throw 'unavailable'
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'backtest-comparison.json'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function openRun(ref: CompareRef) {
    try {
      setDetail(await api(route(ref) + '/' + ref.run_id))
    } catch (e) {
      fail(e)
    }
  }
  async function openVersion(id: string) {
    try {
      setVersionDetail(await api<StrategyVersion>('strategy-versions/' + id))
    } catch (e) {
      fail(e)
    }
  }
  async function openReport(id: string) {
    try {
      setReport(await api<CompareReport>('backtest-comparisons/' + id))
    } catch (e) {
      fail(e)
    }
  }

  const runItems = runs ?? []
  const succeeded = runItems.filter((r) => r.status === 'succeeded').length
  const activeRuns = runItems.filter((r) => ['queued', 'running', 'cancel_requested'].includes(r.status)).length

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tn('nav.backtestsCompare')}`}
      desc={tf('desc.backtestsCompare')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={busy}
          onClick={() => {
            setError('')
            refresh((n) => n + 1)
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="comparisons.manage">
        <Alert type="warning" showIcon message={t('m3bHint')} />
        {error && <Alert type="error" showIcon message={term(t, error)} />}
        <KpiRow>
          <KpiCard label={t('m3bFamily')} value={families.length} testId="compare-families-kpi" />
          <KpiCard label={t('m3bVersion')} value={versions.length} />
          <KpiCard label={t('m3bRuns')} value={runItems.length} testId="compare-runs-kpi" />
          <KpiCard label={tf('ui.runDone')} value={succeeded} />
          <KpiCard label={tf('ui.runActive')} value={activeRuns} />
          <KpiCard label={t('m3bReports')} value={reports.length} />
        </KpiRow>
        <div className="formal-grid-2">
          <Panel title={t('m3bFamily')} testId="compare-family-panel">
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('m3bFamily')}
                disabled={busy}
                value={family || undefined}
                placeholder={t('m3bFamily')}
                onChange={(v) => {
                  setFamily(v)
                  setVersion('')
                }}
                options={families.map((f) => ({ value: f.id, label: f.name }))}
              />
              <Button
                disabled={busy}
                onClick={() => {
                  setFamily('')
                  setVersion('')
                  setName('')
                }}
              >
                {t('m3bNewFamily')}
              </Button>
            </div>
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 240 }}
                aria-label={t('m3bVersion')}
                disabled={busy}
                value={version || undefined}
                placeholder={t('m3bVersion')}
                onChange={setVersion}
                options={versions.map((v) => ({ value: v.id, label: `${v.config.name} · ${v.ordinal}` }))}
              />
              <Button disabled={busy || !version} onClick={() => version && void openVersion(version)}>
                {t('m3bViewVersion')}
              </Button>
            </div>
            {!versions.length && <p className="qa-dim formal-note">{t('m3bVersionsEmpty')}</p>}
            {family && canManage && (
              <>
                <h4 className="formal-subhead">{t('m3bNewParams')}</h4>
                <div className="formal-toolbar">
                  {parameters(rank)}
                  {rank && predictionSelect}
                  <Button type="primary" disabled={busy || !version} onClick={() => void derive()}>
                    {t('m3bDerive')}
                  </Button>
                </div>
              </>
            )}
            <h4 className="formal-subhead">{t('m3bRun')}</h4>
            <div className="formal-toolbar">
              {!rank && (
                <Select
                  style={{ width: 190 }}
                  aria-label={t('backtestEngine')}
                  disabled={busy}
                  value={engine}
                  onChange={setEngine}
                  options={[
                    { value: 'qlib', label: t('backtestQlib') },
                    { value: 'baseline', label: t('backtestBaseline') },
                  ]}
                />
              )}
              <Button
                type="primary"
                disabled={busy || !version}
                onClick={() =>
                  void action('run:' + version + engine, async (key) => {
                    await api(rank ? 'prediction-backtests' : 'backtests', {
                      strategy_version_id: version,
                      ...(!rank ? { engine } : {}),
                    }, key)
                  })
                }
              >
                {t('m3bRun')}
              </Button>
            </div>
          </Panel>
          {canManage ? (
            <Panel title={t('m3bCreate')} testId="compare-create-panel">
              <div className="formal-toolbar">
                <Input
                  placeholder={t('m3bFamilyName')}
                  aria-label={t('m3bFamilyName')}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  style={{ width: 220 }}
                />
                <Select
                  style={{ width: 220 }}
                  aria-label={t('m3bKind')}
                  value={kind}
                  onChange={setKind}
                  options={[
                    { value: 'close_momentum', label: t('m3bRule') },
                    { value: 'prediction_topk_dropout', label: t('m3bRank') },
                  ]}
                />
                {!family && parameters(kind === 'prediction_topk_dropout')}
                {kind === 'prediction_topk_dropout' && !family && predictionSelect}
                <Button
                  type="primary"
                  disabled={!name.trim() || busy || (kind === 'prediction_topk_dropout' && !prediction)}
                  onClick={() => void createFamily()}
                >
                  {t('m3bCreate')}
                </Button>
              </div>
            </Panel>
          ) : (
            <Panel title={t('m3bVersion')}>
              {selectedVersion ? (
                <Descriptions column={1} size="small" bordered>
                  <Descriptions.Item label={t('m3bFamilyName')}>{selectedVersion.config.name}</Descriptions.Item>
                  <Descriptions.Item label={t('m3bKind')}>{term(t, selectedVersion.config.kind)}</Descriptions.Item>
                  <Descriptions.Item label={t('m3bHash')}>
                    <span className="qa-mono qa-small">{selectedVersion.sha256}</span>
                  </Descriptions.Item>
                </Descriptions>
              ) : (
                <p className="qa-dim formal-note">{t('m3bVersionsEmpty')}</p>
              )}
            </Panel>
          )}
        </div>
        <Panel
          title={t('m3bRuns')}
          flush
          testId="compare-runs-panel"
          extra={
            <Space size={8}>
              <span className="qa-dim formal-note">{t('m3bSelection')}</span>
              <Button
                type="primary"
                size="small"
                disabled={busy || selected.length < 2 || selected.length > 8}
                onClick={() =>
                  void action('compare:' + selected.join(','), async (key) => {
                    const refs = selected.map((id) => ({
                      kind: runItems.find((r) => r.task_id === id)!.kind,
                      run_id: id,
                    }))
                    setReport(await api<CompareReport>('backtest-comparisons', { runs: refs }, key))
                  })
                }
              >
                {t('m3bCompare')}
              </Button>
            </Space>
          }
        >
          {!runs && !error && (
            <div className="formal-loading">
              <Spin />
            </div>
          )}
          {runs && (
            <Table<CompareRun>
              className="qa-table"
              rowKey="task_id"
              size="small"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={runItems}
              locale={{ emptyText: t('m3bRunsEmpty') }}
              columns={[
                {
                  title: t('m3bSelect'),
                  width: 90,
                  render: (_v, row) => (
                    <Checkbox
                      aria-label={t('m3bSelect') + ' ' + row.task_id}
                      checked={selected.includes(row.task_id)}
                      disabled={row.status !== 'succeeded' || (!selected.includes(row.task_id) && selected.length >= 8)}
                      onChange={(e) =>
                        setSelected((ids) =>
                          e.target.checked ? [...ids, row.task_id] : ids.filter((id) => id !== row.task_id),
                        )
                      }
                    />
                  ),
                },
                {
                  title: tf('ui.taskId'),
                  dataIndex: 'task_id',
                  render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
                },
                {
                  title: t('m3bKind'),
                  dataIndex: 'kind',
                  width: 140,
                  render: (v: string) =>
                    v === 'backtest' ? tf('ui.backtestKind') : tf('ui.predictionBacktestKind'),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 120,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: t('m3bVersion'),
                  dataIndex: ['result', 'strategy_version_id'],
                  render: (v: string | undefined) =>
                    v ? (
                      <a className="qa-link qa-mono qa-small" onClick={() => void openVersion(v)}>
                        {short(v, 12)}
                      </a>
                    ) : (
                      '—'
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 320,
                  render: (_v, row) => {
                    const ref: CompareRef = { kind: row.kind, run_id: row.task_id }
                    return (
                      <Space size={8} wrap>
                        <a className="qa-link" onClick={() => void openRun(ref)}>
                          {t('m3bViewRun')}
                        </a>
                        {row.result?.strategy_version_id && (
                          <a className="qa-link" onClick={() => void openVersion(row.result!.strategy_version_id!)}>
                            {t('m3bViewVersion')}
                          </a>
                        )}
                        <a
                          className={busy || !row.result?.manifest || row.status !== 'succeeded' ? 'qa-dim' : 'qa-link'}
                          onClick={() => {
                            if (busy || !row.result?.manifest || row.status !== 'succeeded') return
                            void action('reproduce:' + row.task_id, async (key) => {
                              await api(route(ref) + '/' + row.task_id + '/reproductions', {}, key)
                            })
                          }}
                        >
                          {t('m3bReproduce')}
                        </a>
                        {row.can_cancel && (
                          <Popconfirm
                            title={t('confirmText')}
                            okText={t('confirm')}
                            cancelText={t('keep')}
                            onConfirm={() =>
                              action('cancel:' + row.task_id, async () => {
                                await api(route(ref) + '/' + row.task_id + '/cancel', { reason: 'user_request' })
                              })
                            }
                          >
                            <a className="qa-link">{t('cancelTask')}</a>
                          </Popconfirm>
                        )}
                      </Space>
                    )
                  },
                },
              ]}
              expandable={{
                rowExpandable: (row) => !!row.result && !row.result.manifest,
                expandedRowRender: () => <p className="qa-dim formal-note">{t('m3bLegacy')}</p>,
              }}
            />
          )}
        </Panel>
        <Panel
          title={t('m3bReports')}
          flush
          testId="compare-reports-panel"
          extra={
            cursor ? (
              <Button
                size="small"
                disabled={busy}
                onClick={async () => {
                  try {
                    const page = await api<{ items: ReportIndex[]; next_cursor: string | null }>(
                      'backtest-comparisons?before=' + cursor,
                    )
                    setReports((old) => [...old, ...page.items.filter((x) => !old.some((o) => o.id === x.id))])
                    setCursor(page.next_cursor)
                  } catch (e) {
                    fail(e)
                  }
                }}
              >
                {t('m3bMore')}
              </Button>
            ) : null
          }
        >
          <Table<ReportIndex>
            className="qa-table"
            rowKey="id"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={reports}
            locale={{ emptyText: t('m3bReportsEmpty') }}
            columns={[
              {
                title: tf('ui.id'),
                dataIndex: 'id',
                render: (v: string) => <span className="qa-mono qa-small">{short(v, 18)}</span>,
              },
              {
                title: tf('ui.createdAt'),
                dataIndex: 'created_at',
                width: 200,
                render: (v: string) =>
                  new Intl.DateTimeFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', {
                    dateStyle: 'medium',
                    timeStyle: 'short',
                    timeZone: 'Asia/Shanghai',
                  }).format(new Date(v)),
              },
              { title: tf('ui.memberCount'), dataIndex: 'members', width: 110 },
              {
                title: tf('ui.status'),
                width: 230,
                render: (_v, row) => (
                  <Tag color={row.integrity_valid === false ? 'error' : row.comparable ? 'success' : 'warning'}>
                    {t(row.integrity_valid === false ? 'm3bIntegrity' : row.comparable ? 'm3bComparable' : 'm3bNotComparable')}
                  </Tag>
                ),
              },
              {
                title: tf('ui.actions'),
                width: 210,
                render: (_v, row) => (
                  <Space size={10}>
                    <a className="qa-link" onClick={() => void openReport(row.id)}>
                      {t('m3bOpen')}
                    </a>
                    <a className="qa-link" onClick={() => void downloadReport(row.id)}>
                      {t('m3bExport')}
                    </a>
                  </Space>
                ),
              },
            ]}
          />
        </Panel>
        {report && (
          <Modal
            width={1180}
            open
            title={t('m3bReport')}
            onCancel={() => setReport(undefined)}
            footer={<Button onClick={() => setReport(undefined)}>{t('m3bClose')}</Button>}
          >
            <Alert type="warning" showIcon message={t('m3bHint')} />
            <p className="qa-dim formal-note" style={{ marginTop: 8 }}>
              {t('m3bShort')}
            </p>
            <Alert
              type={report.comparability.comparable ? 'info' : 'warning'}
              showIcon
              message={t(report.comparability.comparable ? 'm3bComparable' : 'm3bNotComparable')}
            />
            <h4 className="formal-subhead">{t('m3bDifferences')}</h4>
            {report.comparability.differences.map((d) => (
              <details key={d.field}>
                <summary>
                  {t('m3bField_' + d.field)}: {term(t, d.reason)}
                </summary>
                <pre className="formal-pre">{JSON.stringify(d.values, null, 2)}</pre>
              </details>
            ))}
            <h4 className="formal-subhead">{t('m3bMetrics')}</h4>
            <Table
              className="qa-table"
              rowKey="metric"
              size="small"
              pagination={false}
              dataSource={[...new Set(report.members.flatMap((m) => Object.keys(m.metrics.values)))].map((key) => ({
                metric: key,
              }))}
              columns={[
                {
                  title: t('m3bMetrics'),
                  dataIndex: 'metric',
                  width: 200,
                  render: (v: string) => term(t, 'm3bMetric_' + v),
                },
                ...report.members.map((m) => ({
                  title: `${m.manifest?.strategy?.name ?? m.run_id.slice(0, 8)} · ${m.run_id.slice(0, 6)}`,
                  key: m.run_id,
                  render: (_v: unknown, row: { metric: string }) => number(m.metrics.values[row.metric]),
                })),
              ]}
            />
            <h4 className="formal-subhead">{t('m3bEquity')}</h4>
            <Curves report={report} field="equity" label={t('m3bEquity')} initial={t('m3bInitial')} />
            <h4 className="formal-subhead">{t('m3bDrawdown')}</h4>
            <Curves report={report} field="drawdown" label={t('m3bDrawdown')} initial={t('m3bInitial')} />
            <h4 className="formal-subhead">{t('m3bSource')}</h4>
            {report.members.map((m) => (
              <div key={m.run_id} className="formal-row-actions" style={{ marginTop: 6 }}>
                <span className="qa-dim formal-note" style={{ margin: 0 }}>
                  {t('m3bRunId')}: <span className="qa-mono qa-small">{m.run_id}</span> · {m.reproduced_from ?? '—'}
                </span>
                <span className="qa-mono qa-small">{t('m3bHash')}: {m.result_sha256}</span>
                <Button
                  size="small"
                  onClick={() => {
                    setReport(undefined)
                    void openRun(m)
                  }}
                >
                  {t('m3bViewRun')}
                </Button>
                {m.strategy_version_id && (
                  <Button
                    size="small"
                    onClick={() => {
                      setReport(undefined)
                      void openVersion(m.strategy_version_id!)
                    }}
                  >
                    {t('m3bViewVersion')}
                  </Button>
                )}
                {m.reason && <span className="qa-dim formal-note">{term(t, m.reason)}</span>}
                {m.reason && m.original_metrics && (
                  <details>
                    <summary>{t('m3bLegacyValues')}</summary>
                    <pre className="formal-pre">{JSON.stringify(m.original_metrics, null, 2)}</pre>
                  </details>
                )}
              </div>
            ))}
            {error && <Alert type="error" showIcon message={term(t, error)} />}
            <div className="formal-row-actions">
              <Button disabled={busy} onClick={() => void downloadReport(report.comparison_id)}>
                {t('m3bExport')}
              </Button>
            </div>
          </Modal>
        )}
        {detail !== undefined && (
          <Modal
            open
            width={900}
            title={t('m3bViewRun')}
            onCancel={() => setDetail(undefined)}
            footer={<Button onClick={() => setDetail(undefined)}>{t('m3bClose')}</Button>}
          >
            <Alert type="warning" showIcon message={t('m3bHint')} />
            <pre className="formal-pre" style={{ maxHeight: 500, marginTop: 10 }}>
              {JSON.stringify(detail, null, 2)}
            </pre>
          </Modal>
        )}
        {versionDetail && (
          <Modal
            open
            title={t('m3bViewVersion')}
            onCancel={() => setVersionDetail(undefined)}
            footer={<Button onClick={() => setVersionDetail(undefined)}>{t('m3bClose')}</Button>}
          >
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={t('m3bVersion')}>
                {versionDetail.config.name} · {versionDetail.ordinal}
              </Descriptions.Item>
              <Descriptions.Item label={t('m3bParent')}>
                <span className="qa-mono qa-small">{versionDetail.parent_version_id ?? '—'}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('m3bHash')}>
                <span className="qa-mono qa-small">{versionDetail.sha256}</span>
              </Descriptions.Item>
            </Descriptions>
            <pre className="formal-pre" style={{ marginTop: 10 }}>
              {JSON.stringify(versionDetail.config, null, 2)}
            </pre>
            {Boolean(versionDetail.config.provenance.prediction_id) && (
              <div className="formal-row-actions">
                <Button
                  onClick={() => {
                    setVersionDetail(undefined)
                    document.getElementById('ml-predictions')?.scrollIntoView({ behavior: 'smooth' })
                  }}
                >
                  {t('trainingPredictions')}
                </Button>
              </div>
            )}
          </Modal>
        )}
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 组合与再平衡                                                        */
/* ------------------------------------------------------------------ */

const SYNTH_SYMBOLS = ['SYNTH_0', 'SYNTH_1', 'SYNTH_2', 'SYNTH_3']

type PortfolioVersion = {
  id: string
  ordinal: number
  sha256: string
  config: {
    weights: Record<string, string>
    max_weight: string
    max_turnover: string
    cash_weight: string
    source_draft_id: string | null
    excluded_instruments: string[]
    acknowledge_cross_dataset: boolean
    source: { draft_id: string; parent_task_id: string; as_of: string } | null
  }
}
type RebalanceDetail = {
  id: string
  portfolio_id: string
  sha256: string
  status: string
  can_confirm: boolean
  target: PortfolioVersion
  report: {
    account: { account_id: string; session: number; ledger_sha256: string }
    as_of: string
    equity: string
    available_cash: string
    cash_weight: string
    buy_reserve: string
    turnover_ratio: string
    violations: string[]
    orders: unknown[]
    rows: {
      instrument: string
      weight: string
      price: string
      held: number
      target_quantity: number
      delta: number
      buy_reserve: string
      known_session_capacity: number
    }[]
    source: PortfolioVersion['config']['source']
  }
  confirmation: { orders: { order_id: string; instrument: string }[] } | null
}
type PortfolioDraft = { id: string; as_of: string; instruments: string[] }

export function PortfolioRebalancePage() {
  const { portfolioId = '' } = useParams()
  return <PortfoliosPage key={portfolioId} initialPortfolio={portfolioId} />
}

export function PortfoliosPage({ initialPortfolio = '' }: { initialPortfolio?: string }) {
  const { api, onExpired } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const navigate = useNavigate()
  const [accounts, setAccounts] = useState<{ id: string; name: string; integrity_valid: boolean }[]>([])
  const [items, setItems] = useState<
    { id: string; name: string; account_id: string; integrity_valid: boolean }[] | undefined
  >()
  const [sources, setSources] = useState<{ id: string; integrity_valid: boolean }[]>([])
  const [name, setName] = useState('')
  const [account, setAccount] = useState('')
  const [portfolio, setPortfolio] = useState(initialPortfolio)
  const [versions, setVersions] = useState<
    { id: string; ordinal: number; integrity_valid: boolean; version: PortfolioVersion | null }[]
  >([])
  const [selected, setSelected] = useState('')
  const [weights, setWeights] = useState<Record<string, string>>({ SYNTH_0: '.25', SYNTH_1: '.25' })
  const [maxWeight, setMaxWeight] = useState('.6')
  const [turnover, setTurnover] = useState('1')
  const [draft, setDraft] = useState<PortfolioDraft>()
  const [excluded, setExcluded] = useState<string[]>([])
  const [ack, setAck] = useState(false)
  const [plans, setPlans] = useState<{ id: string; status: string; integrity_valid: boolean }[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [view, setView] = useState<RebalanceDetail>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, refresh] = useState(0)
  const keys = useRef(new Map<string, string>())
  const key = (s: string) => {
    let k = keys.current.get(s)
    if (!k) {
      k = crypto.randomUUID()
      keys.current.set(s, k)
    }
    return k
  }
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'portfolioError')
    if (code) setError(code)
  }
  const fmt = (v: string | number) =>
    new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', { maximumFractionDigits: 6 }).format(
      Number(v),
    )
  const reason = (code: string) => t(i18n.exists(code, { ns: 'identity' }) ? code : 'portfolioError')
  async function action(f: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await f()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: { id: string; name: string; integrity_valid: boolean }[] }>('paper-accounts'),
      api<{ items: { id: string; name: string; account_id: string; integrity_valid: boolean }[] }>('portfolios'),
      api<{ items: { id: string; integrity_valid: boolean }[] }>('joint-drafts'),
    ])
      .then(([a, p, s]) => {
        if (!active) return
        setAccounts(a.items)
        setItems(p.items)
        setSources(s.items)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  useEffect(() => {
    if (!initialPortfolio) return
    let active = true
    Promise.all([
      api<{ items: typeof versions }>('portfolios/' + initialPortfolio + '/targets'),
      api<{ items: typeof plans; next_cursor: string | null }>('portfolios/' + initialPortfolio + '/plans'),
    ]).then(([targets, proposals]) => {
      if (!active) return
      setVersions(targets.items)
      setSelected(targets.items.find((version) => version.integrity_valid)?.id ?? '')
      setPlans(proposals.items)
      setCursor(proposals.next_cursor)
    }).catch((reason) => {
      if (active) fail(reason)
    })
    return () => { active = false }
  }, [api, onExpired, initialPortfolio])

  async function reload(id: string) {
    const [v, p] = await Promise.all([
      api<{ items: typeof versions }>('portfolios/' + id + '/targets'),
      api<{ items: typeof plans; next_cursor: string | null }>('portfolios/' + id + '/plans'),
    ])
    setVersions(v.items)
    setPlans(p.items)
    setCursor(p.next_cursor)
    return v.items
  }

  async function choose(id: string) {
    setPortfolio(id)
    setSelected('')
    setDraft(undefined)
    setExcluded([])
    setAck(false)
    setView(undefined)
    if (id) {
      const list = await reload(id)
      setSelected(list.find((v) => v.integrity_valid)?.id ?? '')
    } else {
      setVersions([])
      setPlans([])
    }
  }

  async function create() {
    const body = { name, account_id: account }
    const s = 'create:' + JSON.stringify(body)
    await action(async () => {
      const p = await api<{ id: string }>('portfolios', body, key(s))
      keys.current.delete(s)
      refresh((n) => n + 1)
      await choose(p.id)
    })
  }

  async function loadDraft(id: string) {
    setAck(false)
    setExcluded([])
    if (!id) {
      setDraft(undefined)
      setWeights({ SYNTH_0: '.25', SYNTH_1: '.25' })
      return
    }
    const d = await api<PortfolioDraft>('joint-drafts/' + id)
    setDraft(d)
    const known = d.instruments.filter((s) => SYNTH_SYMBOLS.includes(s))
    setWeights(Object.fromEntries(known.map((s) => [s, (0.8 / known.length).toFixed(6)])))
  }

  async function save() {
    const body = {
      parent_version_id: versions[0]?.id ?? null,
      weights: Object.fromEntries(
        SYNTH_SYMBOLS.filter((s) => Number(weights[s] ?? 0) > 0).map((s) => [s, weights[s]]),
      ),
      max_weight: maxWeight,
      max_turnover: turnover,
      source_draft_id: draft?.id ?? null,
      excluded_instruments: excluded,
      acknowledge_cross_dataset: ack,
    }
    const s = portfolio + ':target:' + JSON.stringify(body)
    await action(async () => {
      const v = await api<PortfolioVersion>('portfolios/' + portfolio + '/targets', body, key(s))
      keys.current.delete(s)
      await reload(portfolio)
      setSelected(v.id)
    })
  }

  async function generate() {
    await action(async () => {
      const p = items?.find((p) => p.id === portfolio)
      if (!p) return
      const a = await api<{ session: number; ledger_sha256: string }>('paper-accounts/' + p.account_id)
      const body = {
        target_version_id: selected,
        expected_session: a.session,
        expected_ledger_sha256: a.ledger_sha256,
      }
      const s = portfolio + ':plan:' + JSON.stringify(body)
      const v = await api<RebalanceDetail>('portfolios/' + portfolio + '/plans', body, key(s))
      keys.current.delete(s)
      setView(v)
      await reload(portfolio)
    })
  }

  async function openPlan(id: string) {
    await action(async () => setView(await api<RebalanceDetail>('rebalance-plans/' + id)))
  }

  async function confirm() {
    if (!view) return
    const s = view.id + ':confirm'
    await action(async () => {
      await api('rebalance-plans/' + view.id + '/confirm', { plan_sha256: view.sha256 }, key(s))
      keys.current.delete(s)
      setView(await api<RebalanceDetail>('rebalance-plans/' + view.id))
      await reload(portfolio)
    })
  }

  async function download() {
    if (!view) return
    await action(async () => {
      const response = await fetch('/api/v1/rebalance-plans/' + view.id + '/export')
      if (!response.ok) throw response.status === 401 ? 'expired' : 'portfolioError'
      const url = URL.createObjectURL(await response.blob())
      const a = document.createElement('a')
      a.href = url
      a.download = 'rebalance-plan.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    })
  }

  const current = versions.find((v) => v.id === selected)?.version
  const selectedPortfolio = items?.find((p) => p.id === portfolio)
  const weightsInvalid =
    Object.values(weights).some((v) => !Number.isFinite(Number(v)) || Number(v) < 0) ||
    Object.values(weights).reduce((n, v) => n + Number(v), 0) > 1.0000000001 ||
    (!!draft && !ack)

  const closeReview = <Button onClick={() => setView(undefined)}>{t('portfolioClose')}</Button>
  const review = view && (
    <>
      <Alert type="warning" showIcon message={t('portfolioHint')} />
      {error && <Alert type="error" showIcon message={term(t, error)} style={{ marginTop: 8 }} />}
      <p className="qa-dim formal-note" style={{ marginTop: 10 }}>
        <span className="qa-mono qa-small">{view.id}</span> · {t('portfolioStatus')}:{' '}
        <Tag color={statusColor(view.status)}>{term(t, 'portfolio_' + view.status)}</Tag> · {view.report.as_of}
      </p>
      <KpiRow>
        <KpiCard label={t('portfolioEquity')} value={`${fmt(view.report.equity)} CNY`} />
        <KpiCard label={t('portfolioAvailable')} value={fmt(view.report.available_cash)} />
        <KpiCard label={t('portfolioCash')} value={view.report.cash_weight} />
        <KpiCard label={t('portfolioTurnover')} value={view.report.turnover_ratio} />
        <KpiCard label={t('portfolioOrders')} value={view.report.orders.length} />
        <KpiCard label={t('portfolioReserve')} value={fmt(view.report.buy_reserve)} />
      </KpiRow>
      <p className="qa-dim formal-note">
        v{view.target.ordinal} · <span className="qa-mono qa-small">{view.target.id}</span> ·{' '}
        <span className="qa-mono qa-small">{view.sha256}</span>
      </p>
      <p className="qa-dim formal-note">{t('portfolioPlanHint')}</p>
      {view.report.violations.map((v) => (
        <Alert key={v} type="error" showIcon message={reason(v)} style={{ marginBottom: 6 }} />
      ))}
      <h4 className="formal-subhead">{t('portfolioRows')}</h4>
      <Table
        className="qa-table"
        rowKey="instrument"
        size="small"
        pagination={false}
        dataSource={view.report.rows}
        columns={[
          { title: t('paperSymbol'), dataIndex: 'instrument' },
          { title: t('portfolioWeight'), dataIndex: 'weight', width: 110 },
          {
            title: t('portfolioPrice'),
            dataIndex: 'price',
            width: 120,
            render: (v: string) => fmt(v),
          },
          { title: t('portfolioHeld'), dataIndex: 'held', width: 100 },
          { title: t('portfolioTargetQty'), dataIndex: 'target_quantity', width: 110 },
          { title: t('portfolioDelta'), dataIndex: 'delta', width: 100 },
          {
            title: t('portfolioReserve'),
            dataIndex: 'buy_reserve',
            width: 130,
            render: (v: string) => fmt(v),
          },
          { title: t('portfolioCapacity'), dataIndex: 'known_session_capacity', width: 150 },
        ]}
      />
      <div className="formal-row-actions">
        <Popconfirm
          title={t('portfolioConfirmAsk')}
          okText={t('portfolioConfirm')}
          cancelText={t('keepSession')}
          onConfirm={() => void confirm()}
          disabled={busy || !view.can_confirm}
        >
          <Button type="primary" disabled={busy || !view.can_confirm}>
            {t('portfolioConfirmReview')}
          </Button>
        </Popconfirm>
        <Button disabled={busy} onClick={() => void download()}>
          {t('portfolioExport')}
        </Button>
        <Button
          disabled={busy}
          onClick={() => {
            const id = view.report.account.account_id
            setView(undefined)
            navigate('/paper/accounts/' + id)
          }}
        >
          {t('portfolioPaper')}
        </Button>
      </div>
      {view.confirmation && (
        <>
          <h4 className="formal-subhead">{t('portfolioReceipt')}</h4>
          {view.confirmation.orders.map((o) => (
            <p className="qa-mono qa-small" key={o.order_id}>
              {o.instrument} · {o.order_id}
            </p>
          ))}
        </>
      )}
      {view.report.source && (
        <>
          <h4 className="formal-subhead">{t('portfolioSource')}</h4>
          <p className="qa-mono qa-small">
            {view.report.source.draft_id} · {view.report.source.parent_task_id} · {view.report.source.as_of}
          </p>
          <Button
            size="small"
            onClick={() => {
              const id = view.report.source!.parent_task_id
              setView(undefined)
              window.dispatchEvent(new CustomEvent('quantai-joint-open', { detail: id }))
              navigate('/screening/joint')
            }}
          >
            {t('portfolioJoint')}
          </Button>
        </>
      )}
    </>
  )

  return (
    <FormalPage
      title={initialPortfolio ? tf('title.portfolioRebalance') : tn('nav.portfolios')}
      desc={tf(initialPortfolio ? 'desc.portfolioRebalance' : 'desc.portfolios')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={busy}
          onClick={() =>
            void action(async () => {
              refresh((n) => n + 1)
              if (portfolio) await reload(portfolio)
            })
          }
        >
          {t('portfolioRefresh')}
        </Button>
      }
    >
      <Guard perm="portfolios.manage">
        <Alert type="warning" showIcon message={t('portfolioHint')} />
        {error && !view && <Alert type="error" showIcon message={term(t, error)} />}
        <KpiRow>
          <KpiCard label={t('portfolioTitle')} value={items?.length ?? '—'} testId="portfolios-count-kpi" />
          <KpiCard label={t('portfolioVersion')} value={versions.length} />
          <KpiCard label={t('portfolioEmptyPlans')} value={plans.length} testId="portfolios-plans-kpi" />
          <KpiCard
            label={t('portfolioAccount')}
            value={selectedPortfolio ? short(selectedPortfolio.account_id, 10) : '—'}
            foot={selectedPortfolio?.name}
          />
        </KpiRow>
        <div className="formal-grid-2">
          {!initialPortfolio && <Panel title={t('portfolioCreate')} testId="portfolio-create-panel">
            <div className="formal-toolbar">
              <Input
                placeholder={t('portfolioName')}
                aria-label={t('portfolioName')}
                value={name}
                maxLength={80}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 220 }}
              />
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioAccount')}
                placeholder={t('portfolioAccount')}
                value={account || undefined}
                onChange={setAccount}
                options={accounts.map((a) => ({ value: a.id, label: a.name, disabled: !a.integrity_valid }))}
              />
              <Button type="primary" disabled={busy || !name.trim() || !account} onClick={() => void create()}>
                {t('portfolioCreate')}
              </Button>
            </div>
            {items?.length === 0 && <p className="qa-dim formal-note">{t('portfolioEmpty')}</p>}
          </Panel>}
          <Panel title={t('portfolioSelect')} testId="portfolio-select-panel">
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioSelect')}
                disabled={busy || !!initialPortfolio}
                value={portfolio || undefined}
                placeholder={t('portfolioSelect')}
                onChange={(v) => void action(() => choose(v))}
                options={(items ?? []).map((p) => ({
                  value: p.id,
                  label: p.name,
                  disabled: !p.integrity_valid,
                }))}
              />
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioVersion')}
                disabled={busy || !portfolio}
                value={selected || undefined}
                placeholder={t('portfolioVersion')}
                onChange={setSelected}
                options={versions.map((v) => ({
                  value: v.id,
                  label: `v${v.ordinal} · ${short(v.id, 12)}`,
                  disabled: !v.integrity_valid,
                }))}
              />
              <Button type="primary" disabled={busy || !selected} onClick={() => void generate()}>
                {t('portfolioGenerate')}
              </Button>
            </div>
            {current && (
              <p className="qa-dim formal-note">
                v{current.ordinal} · <span className="qa-mono qa-small">{current.sha256}</span> · {t('portfolioCash')}:{' '}
                {current.config.cash_weight}
              </p>
            )}
            {portfolio && !initialPortfolio && (
              <>
                <h4 className="formal-subhead">{t('portfolioSave')}</h4>
                <p className="qa-dim formal-note">{t('portfolioWeightsHint')}</p>
                <div className="formal-toolbar">
                  {SYNTH_SYMBOLS.map((s) => (
                    <Input
                      key={s}
                      type="number"
                      min="0"
                      max="1"
                      step="0.000001"
                      addonBefore={`${t('portfolioWeight')} ${s}`}
                      aria-label={t('portfolioWeight') + ' ' + s}
                      disabled={busy}
                      value={weights[s] ?? '0'}
                      onChange={(e) => setWeights((old) => ({ ...old, [s]: e.target.value }))}
                      style={{ width: 210 }}
                    />
                  ))}
                </div>
                <div className="formal-toolbar">
                  <Input
                    aria-label={t('portfolioMaxWeight')}
                    addonBefore={t('portfolioMaxWeight')}
                    type="number"
                    min="0.000001"
                    max="1"
                    step="0.000001"
                    disabled={busy}
                    value={maxWeight}
                    onChange={(e) => setMaxWeight(e.target.value)}
                    style={{ width: 230 }}
                  />
                  <Input
                    aria-label={t('portfolioTurnoverCap')}
                    addonBefore={t('portfolioTurnoverCap')}
                    type="number"
                    min="0.000001"
                    max="2"
                    step="0.000001"
                    disabled={busy}
                    value={turnover}
                    onChange={(e) => setTurnover(e.target.value)}
                    style={{ width: 230 }}
                  />
                  <Select
                    style={{ minWidth: 260 }}
                    aria-label={t('portfolioDraft')}
                    disabled={busy}
                    value={draft?.id ?? ''}
                    onChange={(v) => void action(() => loadDraft(v))}
                    options={[
                      { value: '', label: t('portfolioManual') },
                      ...sources.map((d) => ({ value: d.id, label: d.id, disabled: !d.integrity_valid })),
                    ]}
                  />
                  <Button
                    type="primary"
                    disabled={busy || weightsInvalid}
                    onClick={() => void save()}
                  >
                    {t('portfolioSave')}
                  </Button>
                </div>
                {draft && (
                  <>
                    <p className="qa-dim formal-note">
                      {t('portfolioCutoff')}: {draft.as_of}
                    </p>
                    <p className="qa-dim formal-note">{t('portfolioSourceHint')}</p>
                    <div className="formal-toolbar">
                      {draft.instruments.map((s) => (
                        <Checkbox
                          key={s}
                          checked={excluded.includes(s)}
                          onChange={(e) => {
                            setExcluded((old) =>
                              e.target.checked ? [...old, s] : old.filter((x) => x !== s),
                            )
                            if (e.target.checked && SYNTH_SYMBOLS.includes(s))
                              setWeights((old) => ({ ...old, [s]: '0' }))
                          }}
                        >
                          {t('portfolioExclude')} {s}
                        </Checkbox>
                      ))}
                    </div>
                    <Checkbox checked={ack} onChange={(e) => setAck(e.target.checked)}>
                      {t('portfolioSourceAck')}
                    </Checkbox>
                  </>
                )}
                <p className="qa-dim formal-note formal-inner-note">{t('portfolioNoIndustry')}</p>
                {versions.some((v) => !v.integrity_valid) && (
                  <Alert type="error" showIcon message={t('portfolioIntegrity')} />
                )}
              </>
            )}
          </Panel>
        </div>
        {review && initialPortfolio && (
          <Panel title={t('portfolioView')} extra={closeReview} testId="rebalance-review">
            {review}
          </Panel>
        )}
        <Panel
          title={t('portfolioEmptyPlans')}
          flush
          testId="portfolio-plans-panel"
          extra={
            cursor ? (
              <Button
                size="small"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    const next = await api<{ items: typeof plans; next_cursor: string | null }>(
                      'portfolios/' + portfolio + '/plans?before=' + cursor,
                    )
                    setPlans((old) => [...old, ...next.items])
                    setCursor(next.next_cursor)
                  })
                }
              >
                {t('portfolioMore')}
              </Button>
            ) : null
          }
        >
          <Table
            className="qa-table"
            rowKey="id"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={plans}
            locale={{ emptyText: t('portfolioEmptyPlans') }}
            columns={[
              {
                title: tf('ui.id'),
                dataIndex: 'id',
                render: (v: string) => <span className="qa-mono qa-small">{short(v, 18)}</span>,
              },
              {
                title: t('portfolioStatus'),
                dataIndex: 'status',
                width: 180,
                render: (v: string) => <Tag color={statusColor(v)}>{term(t, 'portfolio_' + v)}</Tag>,
              },
              {
                title: tf('ui.status'),
                dataIndex: 'integrity_valid',
                width: 170,
                render: (v: boolean) =>
                  v ? <Tag color="success">{tf('ui.enabled')}</Tag> : <Tag color="error">{t('portfolioIntegrity')}</Tag>,
              },
              {
                title: tf('ui.actions'),
                width: 190,
                render: (_v, row) => (
                  <a className="qa-link" onClick={() => void openPlan(row.id)}>
                    {t('portfolioView')}
                  </a>
                ),
              },
            ]}
          />
        </Panel>
        {review && !initialPortfolio && (
          <Modal
            width={1180}
            open
            title={t('portfolioView')}
            onCancel={() => setView(undefined)}
            footer={closeReview}
          >
            {review}
          </Modal>
        )}
      </Guard>
    </FormalPage>
  )
}

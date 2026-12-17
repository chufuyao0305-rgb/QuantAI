import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useState, useRef, useEffect } from 'react'
import i18n from '../../i18n'
import { Descriptions, Button, Alert, Select, Space, Input, Table, Spin, Tag, Popconfirm, Modal, Checkbox } from 'antd'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { KpiRow, KpiCard, Panel } from '../../kit'
import { errorKey, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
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

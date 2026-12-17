import { useEffect, useRef, useState } from 'react'
import { ModelConnectivity, ModelUsage } from './modelManagement'
import { Alert, Button, Descriptions, Input, Popconfirm, Select, Space, Table, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useFormal } from './context'
import type { Person } from './context'
import { FormalPage, Guard } from './components'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from './kit'
import { HealthPanel } from './extra'
import { OnlineHistoryForm } from '../identity/OnlineHistoryForm'
import i18n from './i18n'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

function term(t: (key: string) => string, value: string): string {
  return i18n.exists(value, { ns: 'identity' }) ? t(value) : value
}

function errorLabel(t: (key: string) => string, code: string, fallback: string): string {
  return code && i18n.exists(code, { ns: 'identity' }) ? t(code) : fallback
}

function short(value: string | null | undefined, n = 12): string {
  if (!value) return '—'
  return value.length > n ? value.slice(0, n) + '…' : value
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'error') return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial'].includes(status)) return 'processing'
  return undefined
}

const ACTIVE = ['queued', 'running', 'cancel_requested', 'retry_wait']

/** 仅在页面挂载期间轮询真实任务状态。 */
function useAutoReload(reload: () => void, active: boolean, ms: number) {
  const ref = useRef(reload)
  ref.current = reload
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => ref.current(), ms)
    return () => clearInterval(timer)
  }, [active, ms])
}

function downloadJson(name: string, payload: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/* ------------------------------------------------------------------ */
/* 条件选股：运行表单 + 运行记录表                                      */
/* ------------------------------------------------------------------ */

type ScreenCandidate = { instrument_id: string; close: number; momentum: number; volume: number; dataset_version_id?: string; symbol?: string }
type ScreenResult = { kind: string; total: number; as_of: string; candidates: ScreenCandidate[] }
type ScreenTask = { task_id: string; status: string; created_at: string; result?: ScreenResult | null }

export function ScreeningRulesPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: ScreenTask[] }>('screens', 'screens.submit')
  const inputs = useLoad<{ items: { id: string; manifest: { instrument: string } }[] }>(
    can('analyses.submit') ? 'research-inputs' : null,
  )
  const [snapshot, setSnapshot] = useState('')
  const [minMomentum, setMinMomentum] = useState('0')
  const [minVolume, setMinVolume] = useState('0')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
  }, [snapshot, minMomentum, minVolume])

  const items = data?.items ?? []
  const active = items.some((r) => ACTIVE.includes(r.status))
  useAutoReload(reload, active, 3000)

  async function run() {
    setBusy(true)
    setActionError('')
    try {
      await api(
        'screens',
        {
          min_momentum: Number(minMomentum) || 0,
          min_volume: Number(minVolume) || 0,
          ...(snapshot ? { dataset_version_id: snapshot } : {}),
        },
        submitKey.current,
      )
      submitKey.current = crypto.randomUUID()
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('screenError')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tn('nav.screeningRules')}`}
      desc={tf('desc.screeningRules')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="screens.submit">
        <KpiRow>
          <KpiCard label={tf('ui.runTotal')} value={items.length} />
          <KpiCard label={tf('ui.runDone')} value={items.filter((r) => r.status === 'succeeded').length} />
          <KpiCard label={tf('ui.runActive')} value={items.filter((r) => ACTIVE.includes(r.status)).length} />
        </KpiRow>
        <Panel title={t('screenRun')} testId="screen-run-panel">
          <p className="qa-dim formal-note">{t('screensHint')}</p>
          <div className="formal-toolbar">
            <Select
              style={{ minWidth: 280 }}
              aria-label={t('screenEvidence')}
              value={snapshot}
              onChange={setSnapshot}
              disabled={busy}
              options={[
                { value: '', label: t('screenUniverse') },
                ...(inputs.data?.items ?? []).map((s) => ({
                  value: s.id,
                  label: `${s.manifest.instrument} · ${s.id}`,
                })),
              ]}
            />
            <Input
              type="number"
              step="0.01"
              min={-1}
              max={1}
              aria-label={t('screenMinMomentum')}
              addonBefore={t('screenMinMomentum')}
              value={minMomentum}
              onChange={(e) => setMinMomentum(e.target.value)}
              style={{ width: 210 }}
            />
            <Input
              type="number"
              min={0}
              aria-label={t('screenMinVolume')}
              addonBefore={t('screenMinVolume')}
              value={minVolume}
              onChange={(e) => setMinVolume(e.target.value)}
              style={{ width: 230 }}
            />
            <Button type="primary" disabled={busy} onClick={() => void run()}>
              {t('screenRun')}
            </Button>
          </div>
          {actionError && <Alert type="error" showIcon message={actionError} />}
        </Panel>
        <Panel title={t('screensTitle')} flush testId="screens-panel">
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<ScreenTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('screensEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'task_id',
                  render: (v: string) => (
                    <Link to={'/screening/runs/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
                {
                  title: t('screenCandidates'),
                  width: 100,
                  render: (_v, row) => row.result?.total ?? '—',
                },
                {
                  title: tf('ui.actions'),
                  width: 130,
                  render: (_v, row) =>
                    row.status === 'succeeded' && row.result ? (
                      <Link to={'/screening/runs/' + row.task_id} className="qa-link">
                        {t('screenView')}
                      </Link>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* AI 研究：预检与提交                                                  */
/* ------------------------------------------------------------------ */

type ResearchInput = {
  id: string
  source_id: string
  instrument_id: string | null
  manifest: { instrument: string; end_date: string } | null
}
type ModelOption = { id: string; name: string }

export function AiNewPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const [search] = useSearchParams()
  const instrument = search.get('instrument')
  const workflows = useLoad<{ active: string }>('analysis-workflows')
  const requestedWorkflow = search.get('workflow') ?? workflows.data?.active
  const workflow = requestedWorkflow || 'offline-evidence-v2'
  const inputs = useLoad<{ items: ResearchInput[] }>('research-inputs')
  const models = useLoad<{ items: ModelOption[] }>('model-configs')
  const [snapshot, setSnapshot] = useState(search.get('snapshot') ?? '')
  const [model, setModel] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [hash, setHash] = useState('')
  const [token, setToken] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [mode, setMode] = useState('offline_contract')
  const [estimatedAmount, setEstimatedAmount] = useState('')
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    setHash('')
    setToken('')
    setSubmitted(false)
    setActionError('')
  }, [snapshot, model, mode, workflow])

  // Only the built-in v2 workflow has a live contract; any other selection falls back to offline.
  useEffect(() => {
    if (workflow !== 'offline-evidence-v2') setMode('offline_contract')
  }, [workflow])

  const snapshots = (inputs.data?.items ?? []).filter((v) => (mode === 'deepseek_live' || v.source_id === 'fixture') && v.manifest && v.instrument_id && (!instrument || v.instrument_id === instrument))
  const modelItems = models.data?.items ?? []
  const selected = snapshots.find((s) => s.id === snapshot)
  const language = i18n.language === 'en' ? 'en' : 'zh'
  const reloadAll = () => {
    inputs.reload()
    models.reload()
  }

  async function precheck() {
    if (!selected || !selected.manifest || !selected.instrument_id) return
    setBusy(true)
    setActionError('')
    setHash('')
    setToken('')
    setSubmitted(false)
    try {
      const result = await api<{ input_hash: string; precheck_token: string; estimated_amount: string }>('analyses/precheck', {
        instrument_id: selected.instrument_id,
        dataset_version_id: snapshot,
        model_config_version_id: model,
        as_of: selected.manifest.end_date,
        language,
        mode,
        workflow_version_id: workflow,
      })
      setHash(result.input_hash)
      setEstimatedAmount(result.estimated_amount)
      setToken(result.precheck_token)
      submitKey.current = crypto.randomUUID()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('admissionError')))
    } finally {
      setBusy(false)
    }
  }

  async function submit() {
    if (!selected || !selected.manifest || !selected.instrument_id) return
    setBusy(true)
    setActionError('')
    try {
      await api(
        'analyses',
        {
          instrument_id: selected.instrument_id,
          dataset_version_id: snapshot,
          model_config_version_id: model,
          as_of: selected.manifest.end_date,
          language,
          mode,
          workflow_version_id: workflow,
          precheck_token: token,
        },
        submitKey.current,
      )
      setSubmitted(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('admissionError')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiResearch')} · ${tn('nav.aiNew')}`}
      desc={tf('desc.aiNew')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reloadAll}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="analyses.submit">
        <Panel title={t('admissionTitle')} testId="ai-new-panel">
          <p className="qa-dim formal-note">{mode === 'deepseek_live'
            ? (language === 'zh' ? '所选快照日线将发送给 DeepSeek，共用上海自然月 20 元共享预算。' : 'The selected daily bars are sent to DeepSeek under the shared CNY 20 monthly budget (Asia/Shanghai).')
            : t('admissionHint')}</p>
          <Select aria-label="Model transport" value={mode} onChange={setMode} disabled={busy} options={[
            { value: 'offline_contract', label: language === 'zh' ? '离线测试' : 'Offline test' },
            { value: 'deepseek_live', label: 'DeepSeek Flash', disabled: workflow !== 'offline-evidence-v2' },
          ]} />
          <Loadable loading={inputs.loading || models.loading} error={inputs.error || models.error} reload={reloadAll}>
            {snapshots.length === 0 || modelItems.length === 0 ? (
              <Alert type="info" showIcon message={t('admissionEmpty')} />
            ) : (
              <>
                <div className="formal-toolbar">
                  <Select
                    style={{ minWidth: 320 }}
                    aria-label={t('admissionSnapshot')}
                    placeholder={t('admissionSelect')}
                    value={snapshot || undefined}
                    onChange={setSnapshot}
                    disabled={busy}
                    options={snapshots.map((s) => ({
                      value: s.id,
                      label: `${s.manifest?.instrument ?? s.id} · ${s.id}`,
                    }))}
                  />
                  <Select
                    style={{ minWidth: 300 }}
                    aria-label={mode === 'deepseek_live' ? (language === 'zh' ? '输出限制配置' : 'Output limit configuration') : t('admissionModel')}
                    placeholder={t('admissionSelect')}
                    value={model || undefined}
                    onChange={setModel}
                    disabled={busy}
                    options={modelItems.map((m) => ({ value: m.id, label: `${m.name} · ${m.id}` }))}
                  />
                  <Button
                    type="primary"
                    disabled={workflows.loading || busy || !selected || !modelItems.some((m) => m.id === model)}
                    onClick={() => void precheck()}
                  >
                    {t('admissionRun')}
                  </Button>
                  {token && (
                    <Button disabled={busy || submitted} onClick={() => void submit()}>
                      {t('analysisSubmit')}
                    </Button>
                  )}
                </div>
                {selected && (
                  <p className="qa-dim formal-note">
                    {t('admissionAsOf')}: {selected.manifest?.end_date}
                  </p>
                )}
              </>
            )}
          </Loadable>
          {actionError && <Alert type="error" showIcon message={actionError} />}
          {hash && (
            <Alert
              type="success"
              showIcon
              message={t('admissionReady')}
              description={
                <p className="qa-mono qa-small">
                  {t('admissionHash')}: {hash}{mode === 'deepseek_live' && ` · ≤ ${estimatedAmount} CNY`}
                </p>
              }
            />
          )}
          {submitted && (
            <Alert
              type="success"
              showIcon
              message={t('analysisSubmitted')}
              action={
                <Link to="/ai-research/runs" className="qa-link">
                  {tn('nav.aiRuns')}
                </Link>
              }
            />
          )}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* AI 研究：运行记录                                                    */
/* ------------------------------------------------------------------ */

type AnalysisTask = { task_id: string; status: string; can_cancel: boolean; error_code: string | null }

export function AiRunsPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: AnalysisTask[] }>('analyses', 'analyses.submit')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  useAutoReload(reload, true, 3000)

  const items = data?.items ?? []

  async function cancel(id: string) {
    setBusy(true)
    setActionError('')
    try {
      await api('analyses/' + id + '/cancel', { reason: 'user_request' })
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('taskError')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiResearch')} · ${tn('nav.aiRuns')}`}
      desc={tf('desc.aiRuns')}
      status="live"
      actions={
        <Space size={8}>
          <Link to="/ai-research/new" className="qa-link">
            {tn('nav.aiNew')}
          </Link>
          <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
            {t('reload')}
          </Button>
        </Space>
      }
    >
      <Guard perm="analyses.submit">
        <KpiRow>
          <KpiCard label={tf('ui.runTotal')} value={items.length} />
          <KpiCard label={tf('ui.runDone')} value={items.filter((r) => r.status === 'succeeded').length} />
          <KpiCard label={tf('ui.runActive')} value={items.filter((r) => ACTIVE.includes(r.status)).length} />
        </KpiRow>
        <Panel title={t('researchTasks')} flush testId="ai-runs-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('researchTasksHint')}</p>
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-inner-alert" />}
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<AnalysisTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('researchTasksEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'task_id',
                  render: (v: string) => (
                    <Link to={'/ai-research/runs/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: tf('ui.code'),
                  dataIndex: 'error_code',
                  width: 220,
                  render: (v: string | null) => (v ? <span className="qa-mono qa-small">{term(t, v)}</span> : '—'),
                },
                {
                  title: tf('ui.actions'),
                  width: 220,
                  render: (_v, row) => (
                    <Space size={10}>
                      <Link to={'/ai-research/runs/' + row.task_id} className="qa-link">
                        {tf('ui.view')}
                      </Link>
                      {row.status === 'succeeded' && (
                        <Link to={'/reports/' + row.task_id} className="qa-link">
                          {t('reportOpen')}
                        </Link>
                      )}
                      {row.can_cancel && (
                        <Popconfirm
                          title={t('researchCancelAsk')}
                          okText={t('confirm')}
                          cancelText={t('keep')}
                          onConfirm={() => void cancel(row.task_id)}
                        >
                          <Button size="small" type="link" disabled={busy} style={{ padding: 0, height: 'auto' }}>
                            {t('researchCancel')}
                          </Button>
                        </Popconfirm>
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 量化研究：训练实验                                                   */
/* ------------------------------------------------------------------ */

type Segments = { train: number[]; valid: number[]; test: number[] }
type TrainingResult = {
  kind: string
  model_id: string
  prediction_id: string
  metrics: { train_rows: number; valid_rows: number; test_rows: number; orders: number; fills: number }
  score_semantics: string
  windows?: { index: number; model_id: string; prediction_id: string }[]
}
type TrainingTask = { task_id: string; status: string; created_at: string; can_cancel?: boolean; result?: TrainingResult }
type DatasetOption = { id: string; name: string; config: { securities: number; sessions: number; seed: number } }

function segmentsFor(sessions: number): Segments {
  const v = Math.floor(sessions * 0.5)
  const tt = Math.floor(sessions * 0.7)
  return { train: [3, v - 1], valid: [v, tt - 1], test: [tt, sessions - 2] }
}

export function QuantExperimentsPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const trainings = useLoad<{ items: TrainingTask[] }>('trainings')
  const datasets = useLoad<{ items: DatasetOption[] }>('datasets')
  const [datasetId, setDatasetId] = useState('')
  const [mode, setMode] = useState<'fixed' | 'rolling'>('fixed')
  const [segments, setSegments] = useState<Segments>(() => segmentsFor(60))
  const [windowSize, setWindowSize] = useState('24')
  const [step, setStep] = useState('10')
  const [numWindows, setNumWindows] = useState('2')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [view, setView] = useState<TrainingResult>()
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
  }, [datasetId, mode, JSON.stringify(segments), windowSize, step, numWindows])

  const items = trainings.data?.items ?? []
  const active = items.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))
  useAutoReload(trainings.reload, active, 4000)

  function pickDataset(id: string) {
    setDatasetId(id)
    const sessions = datasets.data?.items.find((d) => d.id === id)?.config.sessions
    if (sessions) setSegments(segmentsFor(sessions))
  }

  async function run() {
    if (!datasetId) return
    setBusy(true)
    setActionError('')
    try {
      const body = {
        dataset_id: datasetId,
        ...(mode === 'rolling'
          ? { rolling: { window_size: Number(windowSize), step: Number(step), num_windows: Number(numWindows) } }
          : { segments }),
      }
      await api('trainings', body, submitKey.current)
      submitKey.current = crypto.randomUUID()
      setDatasetId('')
      trainings.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('trainingError')))
    } finally {
      setBusy(false)
    }
  }

  async function cancel(id: string) {
    setBusy(true)
    setActionError('')
    try {
      await api('trainings/' + id + '/cancel', { reason: 'user_request' })
      trainings.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('trainingError')))
    } finally {
      setBusy(false)
    }
  }

  const segmentLabels: { key: keyof Segments; label: string }[] = [
    { key: 'train', label: 'trainingtrain' },
    { key: 'valid', label: 'trainingvalid' },
    { key: 'test', label: 'trainingtest' },
  ]

  return (
    <FormalPage
      title={`${tn('nav.quant')} · ${tn('nav.quantExperiments')}`}
      desc={tf('desc.quantExperiments')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={trainings.reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="trainings.submit">
        <Panel title={t('trainingRun')} testId="training-form">
          <p className="qa-dim formal-note">{t('trainingsHint')}</p>
          <div className="formal-toolbar">
            <Select
              style={{ minWidth: 260 }}
              aria-label={t('trainingSelect')}
              placeholder={t('trainingSelect')}
              value={datasetId || undefined}
              onChange={pickDataset}
              disabled={busy}
              options={(datasets.data?.items ?? []).map((d) => ({ value: d.id, label: d.name }))}
            />
            <Select
              style={{ width: 190 }}
              aria-label={t('trainingMode')}
              value={mode}
              onChange={(v) => setMode(v)}
              disabled={busy}
              options={[
                { value: 'fixed', label: t('trainingFixed') },
                { value: 'rolling', label: t('trainingRolling') },
              ]}
            />
            <Button type="primary" disabled={busy || !datasetId} onClick={() => void run()}>
              {t('trainingRun')}
            </Button>
          </div>
          {mode === 'rolling' ? (
            <div className="formal-toolbar">
              {( [
                ['trainingWindow', windowSize, setWindowSize],
                ['trainingStep', step, setStep],
                ['trainingWindows', numWindows, setNumWindows],
              ] as const).map(([key, value, set]) => (
                <Input
                  key={key}
                  type="number"
                  min={1}
                  aria-label={t(key)}
                  addonBefore={t(key)}
                  value={value}
                  disabled={busy}
                  onChange={(e) => set(e.target.value)}
                  style={{ width: 210 }}
                />
              ))}
            </div>
          ) : (
            <div className="formal-toolbar">
              {segmentLabels.map(({ key, label }) => (
                <Space key={key} size={8}>
                  {([0, 1] as const).map((i) => (
                    <Input
                      key={i}
                      type="number"
                      min={3}
                      aria-label={t(label) + ' ' + t(i === 0 ? 'trainingStart' : 'trainingEnd')}
                      addonBefore={t(label) + ' ' + t(i === 0 ? 'trainingStart' : 'trainingEnd')}
                      value={segments[key][i]}
                      disabled={busy}
                      onChange={(e) =>
                        setSegments((old) => ({
                          ...old,
                          [key]: old[key].map((v, j) => (j === i ? Number(e.target.value) : v)),
                        }))
                      }
                      style={{ width: 260 }}
                    />
                  ))}
                </Space>
              ))}
            </div>
          )}
          {actionError && <Alert type="error" showIcon message={actionError} />}
        </Panel>
        {view && (
          <Panel
            title={t('trainingMetrics')}
            extra={
              <Button size="small" onClick={() => setView(undefined)}>
                {t('trainingClose')}
              </Button>
            }
            testId="training-result"
          >
            <Alert type="warning" showIcon message={t('trainingScoreHint')} className="formal-note" />
            <KpiRow>
              <KpiCard label={t('trainingTrainRows')} value={view.metrics.train_rows} />
              <KpiCard label={t('trainingValidRows')} value={view.metrics.valid_rows} />
              <KpiCard label={t('trainingTestRows')} value={view.metrics.test_rows} />
              <KpiCard label={t('trainingOrders')} value={view.metrics.orders} />
              <KpiCard label={t('trainingFills')} value={view.metrics.fills} />
            </KpiRow>
            <Descriptions column={1} size="small" bordered style={{ marginTop: 12 }}>
              <Descriptions.Item label={t('trainingModelId')}>
                <span className="qa-mono qa-small">{view.model_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('trainingPredictionId')}>
                <span className="qa-mono qa-small">{view.prediction_id}</span>
              </Descriptions.Item>
            </Descriptions>
            {view.windows && view.windows.length > 0 && (
              <Table<{ index: number; model_id: string; prediction_id: string }>
                className="qa-table"
                rowKey="index"
                size="small"
                style={{ marginTop: 12 }}
                pagination={false}
                dataSource={view.windows}
                columns={[
                  { title: t('trainingWindowIndex'), dataIndex: 'index', width: 90 },
                  { title: t('trainingModelId'), dataIndex: 'model_id', render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
                  { title: t('trainingPredictionId'), dataIndex: 'prediction_id', render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
                ]}
              />
            )}
            <div className="formal-row-actions">
              <Link to="/quant/models" className="qa-link">
                {t('trainingPredictions')}
              </Link>
            </div>
          </Panel>
        )}
        <Panel title={t('trainingsTitle')} flush testId="trainings-panel">
          <Loadable loading={trainings.loading} error={trainings.error} reload={trainings.reload}>
            <Table<TrainingTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('trainingsEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'task_id',
                  render: (v: string) => (
                    <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: tf('ui.actions'),
                  width: 200,
                  render: (_v, row) => (
                    <Space size={10}>
                      {row.status === 'succeeded' && row.result && (
                        <a className="qa-link" onClick={() => setView(row.result)}>
                          {t('trainingView')}
                        </a>
                      )}
                      {row.can_cancel && (
                        <Popconfirm
                          title={t('trainingCancelAsk')}
                          okText={t('confirm')}
                          cancelText={t('keep')}
                          onConfirm={() => void cancel(row.task_id)}
                        >
                          <Button size="small" type="link" disabled={busy} style={{ padding: 0, height: 'auto' }}>
                            {t('trainingCancel')}
                          </Button>
                        </Popconfirm>
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 量化研究：模型登记与预测登记                                         */
/* ------------------------------------------------------------------ */

type RegisteredModel = { id: string; training_task_id: string; artifact_sha256: string; created_at: string }
type RegisteredPrediction = { id: string; model_id: string; artifact_sha256: string; as_of: string; created_at: string }
type PredictionReport = {
  prediction_id: string
  prediction_sha256: string
  model_sha256: string
  snapshot_version: string
  feature_version: string
  strategy: Record<string, unknown>
  metrics: { orders: number; sessions: number; final_cash: number; final_equity: number; return_rate: number }
  equity: { date: string; cash: number; equity: number }[]
  orders: { side: string; instrument_id: string; date: string; shares: number; price: number; fee: number; signal_available_at: string }[]
  risks: string[]
}
type PredictionTask = { task_id: string; status: string; result?: PredictionReport; can_cancel: boolean }

export function QuantModelsPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const models = useLoad<{ items: RegisteredModel[] }>('models')
  const predictions = useLoad<{ items: RegisteredPrediction[] }>('predictions')
  const canSubmit = can('prediction_backtests.submit')
  const runs = useLoad<{ items: PredictionTask[] }>(canSubmit ? 'prediction-backtests' : null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [view, setView] = useState<PredictionReport>()
  const keys = useRef(new Map<string, string>())

  const runItems = runs.data?.items ?? []
  const active = runItems.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))
  useAutoReload(runs.reload, active, 3000)

  async function runPrediction(id: string) {
    setBusy(true)
    setActionError('')
    try {
      const key = keys.current.get(id) ?? crypto.randomUUID()
      keys.current.set(id, key)
      await api('prediction-backtests', { prediction_id: id }, key)
      keys.current.delete(id)
      runs.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('predictionError')))
    } finally {
      setBusy(false)
    }
  }

  async function cancel(id: string) {
    setBusy(true)
    setActionError('')
    try {
      await api('prediction-backtests/' + id + '/cancel', { reason: 'user_request' })
      runs.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('predictionError')))
    } finally {
      setBusy(false)
    }
  }

  const reloadAll = () => {
    models.reload()
    predictions.reload()
    runs.reload()
  }

  return (
    <FormalPage
      title={`${tn('nav.quant')} · ${tn('nav.quantModels')}`}
      desc={tf('desc.quantModels')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reloadAll}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="ml_models.read">
        <Panel title={t('modelsRegTitle')} flush testId="quant-models-panel">
          <Loadable loading={models.loading} error={models.error} reload={models.reload}>
            <Table<RegisteredModel>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={models.data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('modelsRegEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
                },
                {
                  title: t('predictionTraining'),
                  dataIndex: 'training_task_id',
                  render: (v: string) => (
                    <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                {
                  title: t('modelsRegHash'),
                  dataIndex: 'artifact_sha256',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
      <Guard perm="ml_predictions.read">
        <Alert type="warning" showIcon message={t('predictionMode')} />
        <Panel title={t('predsRegTitle')} flush testId="quant-predictions-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('predictionStrategyHint')}</p>
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-inner-alert" />}
          <Loadable loading={predictions.loading} error={predictions.error} reload={predictions.reload}>
            <Table<RegisteredPrediction>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={predictions.data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('predsRegEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
                },
                { title: t('predsRegModel'), dataIndex: 'model_id', render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
                { title: t('predsRegAsOf'), dataIndex: 'as_of', width: 130 },
                {
                  title: t('predsRegHash'),
                  dataIndex: 'artifact_sha256',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.actions'),
                  width: 170,
                  render: (_v, row) =>
                    canSubmit ? (
                      <Button size="small" disabled={busy} onClick={() => void runPrediction(row.id)}>
                        {t('predictionRun')}
                      </Button>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
        </Panel>
        {canSubmit && (
          <Panel title={t('predictionTitle')} flush testId="prediction-runs-panel">
            <Loadable loading={runs.loading} error={runs.error} reload={runs.reload}>
              <Table<PredictionTask>
                className="qa-table"
                rowKey="task_id"
                size="small"
                dataSource={runItems}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                locale={{ emptyText: t('predictionEmpty') }}
                columns={[
                  {
                    title: tf('ui.id'),
                    dataIndex: 'task_id',
                    render: (v: string) => (
                      <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                        {v}
                      </Link>
                    ),
                  },
                  {
                    title: tf('ui.status'),
                    dataIndex: 'status',
                    width: 130,
                    render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                  },
                  {
                    title: tf('ui.actions'),
                    width: 240,
                    render: (_v, row) => (
                      <Space size={10}>
                        {row.result && row.status === 'succeeded' && (
                          <a className="qa-link" onClick={() => setView(row.result)}>
                            {t('predictionReport')}
                          </a>
                        )}
                        {row.can_cancel && (
                          <Button size="small" type="link" disabled={busy} style={{ padding: 0, height: 'auto' }} onClick={() => void cancel(row.task_id)}>
                            {t('cancelTask')}
                          </Button>
                        )}
                      </Space>
                    ),
                  },
                ]}
              />
            </Loadable>
          </Panel>
        )}
        {view && (
          <Panel
            title={t('predictionTitle')}
            extra={
              <Space size={8}>
                <Button size="small" onClick={() => downloadJson('prediction-backtest-report.json', view)}>
                  {t('predictionExport')}
                </Button>
                <Button size="small" onClick={() => setView(undefined)}>
                  {t('backtestClose')}
                </Button>
              </Space>
            }
            testId="prediction-report-panel"
          >
            <Alert type="warning" showIcon message={t('predictionMode')} className="formal-note" />
            <KpiRow>
              <KpiCard label={t('backtestOrders')} value={view.metrics.orders} />
              <KpiCard label={t('backtestSessions')} value={view.metrics.sessions} />
              <KpiCard label={t('backtestFinalCash')} value={view.metrics.final_cash} />
              <KpiCard label={t('backtestFinalEquity')} value={view.metrics.final_equity} />
              <KpiCard label={t('backtestReturn')} value={view.metrics.return_rate} />
            </KpiRow>
            <h4 className="formal-subhead">{t('predictionLineage')}</h4>
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={t('trainingPredictionId')}>
                <span className="qa-mono qa-small">{view.prediction_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={tf('ui.versionHash')}>
                <span className="qa-mono qa-small" style={{ overflowWrap: 'anywhere' }}>
                  {view.prediction_sha256} · {view.model_sha256} · {view.snapshot_version} · {view.feature_version}
                </span>
              </Descriptions.Item>
            </Descriptions>
            <h4 className="formal-subhead">{t('backtestEquity')}</h4>
            <Table<{ date: string; cash: number; equity: number }>
              className="qa-table"
              rowKey="date"
              size="small"
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              dataSource={view.equity}
              columns={[
                { title: tf('ui.tradeDate'), dataIndex: 'date' },
                { title: t('paperCash'), dataIndex: 'cash', align: 'right' },
                { title: t('paperEquity'), dataIndex: 'equity', align: 'right' },
              ]}
            />
            <h4 className="formal-subhead">{t('backtestOrders')}</h4>
            <Table<PredictionReport['orders'][number]>
              className="qa-table"
              rowKey={(_v, i) => String(i)}
              size="small"
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              dataSource={view.orders}
              columns={[
                { title: tf('ui.orderInstrument'), dataIndex: 'instrument_id' },
                {
                  title: tf('ui.orderSide'),
                  dataIndex: 'side',
                  render: (v: string) => t(v === 'buy' ? 'predictionBuy' : 'predictionSell'),
                },
                { title: tf('ui.orderQty'), dataIndex: 'shares', align: 'right' },
                { title: tf('ui.orderPrice'), dataIndex: 'price', align: 'right' },
                {
                  title: t('backtestTiming'),
                  render: (_v, row) => `${row.signal_available_at} / ${row.date}`,
                },
              ]}
            />
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 回测中心：运行列表                                                   */
/* ------------------------------------------------------------------ */

type BacktestTask = { task_id: string; status: string; created_at: string }

export function BacktestsPage() {
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: BacktestTask[] }>('backtests', 'backtests.submit')
  const items = data?.items ?? []
  const active = items.some((r) => ACTIVE.includes(r.status))
  useAutoReload(reload, active, 3000)

  return (
    <FormalPage
      title={tn('nav.backtests')}
      desc={tf('desc.backtests')}
      status="live"
      actions={
        <Space size={8}>
          <Link to="/backtests/new">
            <Button size="small" type="primary">
              {tn('nav.backtestsNew')}
            </Button>
          </Link>
          <Link to="/backtests/compare">
            <Button size="small">{tn('nav.backtestsCompare')}</Button>
          </Link>
          <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
            {t('reload')}
          </Button>
        </Space>
      }
    >
      <Guard perm="backtests.submit">
        <KpiRow>
          <KpiCard label={tf('ui.runTotal')} value={items.length} />
          <KpiCard label={tf('ui.runDone')} value={items.filter((r) => r.status === 'succeeded').length} />
          <KpiCard label={tf('ui.runActive')} value={items.filter((r) => ACTIVE.includes(r.status)).length} />
        </KpiRow>
        <Panel title={t('backtestsTitle')} flush testId="backtests-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('backtestsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<BacktestTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('backtestsEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'task_id',
                  render: (v: string) => (
                    <Link to={'/backtests/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 190 },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: tf('ui.actions'),
                  width: 130,
                  render: (_v, row) => (
                    <Link to={'/backtests/' + row.task_id} className="qa-link">
                      {t('backtestView')}
                    </Link>
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* AI 管理：模型配置                                                    */
/* ------------------------------------------------------------------ */

type ModelConf = { id: string; name: string; model: string; max_output_tokens: number; input_hash: string }

export function AiAdminModelsPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: ModelConf[] }>('model-configs')
  const [name, setName] = useState('')
  const [tokens, setTokens] = useState('512')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [saved, setSaved] = useState(false)
  const manage = can('models.manage')
  const tokenValue = Number(tokens)
  const tokenValid = Number.isInteger(tokenValue) && tokenValue >= 64 && tokenValue <= 4096

  async function save() {
    setBusy(true)
    setActionError('')
    setSaved(false)
    try {
      await api('model-configs', { name: name.trim(), max_output_tokens: tokenValue })
      setName('')
      setSaved(true)
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('modelsFailure')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiAdmin')} · ${tn('nav.aiAdminModels')}`}
      desc={tf('desc.aiAdminModels')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="models.read">
        <ModelConnectivity />
        <Panel title={t('modelsTitle')} flush testId="model-configs-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('modelsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<ModelConf>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('modelsEmpty') }}
              columns={[
                { title: t('modelsName'), dataIndex: 'name' },
                {
                  title: t('modelsOffline'),
                  width: 180,
                  render: (_v, row) => (
                    <Space size={6}>
                      <Tag color="blue">{t('modelsOffline')}</Tag>
                      <span className="qa-mono qa-small">{row.model}</span>
                    </Space>
                  ),
                },
                { title: t('modelsTokens'), dataIndex: 'max_output_tokens', width: 150, align: 'right' },
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
                },
                {
                  title: tf('ui.versionHash'),
                  dataIndex: 'input_hash',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
              ]}
            />
          </Loadable>
          <p className="qa-dim formal-note formal-inner-note">{t('modelsLimit')}</p>
        </Panel>
        {manage && (
          <Panel title={t('modelsSave')} testId="model-config-create-panel">
            <div className="formal-toolbar">
              <Input
                aria-label={t('modelsName')}
                placeholder={t('modelsName')}
                maxLength={80}
                value={name}
                disabled={busy}
                onChange={(e) => {
                  setName(e.target.value)
                  setSaved(false)
                }}
                style={{ width: 260 }}
              />
              <Input
                aria-label={t('modelsTokens')}
                addonBefore={t('modelsTokens')}
                type="number"
                min={64}
                max={4096}
                step={1}
                value={tokens}
                disabled={busy}
                onChange={(e) => {
                  setTokens(e.target.value)
                  setSaved(false)
                }}
                style={{ width: 250 }}
              />
              <Button type="primary" disabled={busy || !name.trim() || !tokenValid} onClick={() => void save()}>
                {t('modelsSave')}
              </Button>
            </div>
            {actionError && <Alert type="error" showIcon message={actionError} />}
            {saved && <Alert type="success" showIcon message={t('modelsSaved')} />}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* AI 管理：研究预算                                                    */
/* ------------------------------------------------------------------ */

type Budget = {
  configured: boolean
  monthly_limit: string
  concurrency: number
  version: number
  usage: { actual: string; pending: string; active: number }
}

export function AiAdminUsagePage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload, setData } = useLoad<Budget>('budgets')
  const [amount, setAmount] = useState('0')
  const [concurrency, setConcurrency] = useState('1')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [saved, setSaved] = useState(false)
  const manage = can('budgets.manage')

  useEffect(() => {
    if (!data) return
    setAmount(String(data.monthly_limit))
    setConcurrency(String(data.concurrency))
  }, [data])

  const amountValid = amount.trim() !== '' && Number.isFinite(Number(amount)) && Number(amount) >= 0
  const concValue = Number(concurrency)
  const concValid = Number.isInteger(concValue) && concValue >= 1 && concValue <= 4

  async function save() {
    if (!data) return
    setBusy(true)
    setActionError('')
    setSaved(false)
    try {
      const updated = await api<Budget>(
        'budgets',
        { monthly_limit: amount, concurrency: concValue, expected_version: data.version },
        undefined,
        'PUT',
      )
      setData(updated)
      setSaved(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(reason === 'BUDGET_VERSION_CONFLICT' ? t('BUDGET_VERSION_CONFLICT') : t('budgetError'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiAdmin')} · ${tn('nav.aiAdminUsage')}`}
      desc={tf('desc.aiAdminUsage')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="budgets.read">
        <ModelUsage />
        <Loadable loading={loading} error={error} reload={reload}>
          {data && (
            <>
              <KpiRow>
                <KpiCard label={t('budgetAmount')} value={data.configured ? `${data.monthly_limit} CNY` : '—'} />
                <KpiCard label={t('budgetActual')} value={`${data.usage.actual} CNY`} />
                <KpiCard label={t('budgetPending')} value={`${data.usage.pending} CNY`} />
                <KpiCard label={t('budgetActive')} value={data.usage.active} />
                <KpiCard label={t('budgetConcurrency')} value={data.concurrency} />
              </KpiRow>
              {!data.configured && <Alert type="warning" showIcon message={t('budgetUnconfigured')} />}
              <Panel title={t('budgetTitle')} testId="budget-panel">
                <p className="qa-dim formal-note">{t('budgetHint')}</p>
                {manage ? (
                  <div className="formal-toolbar">
                    <Input
                      aria-label={t('budgetAmount')}
                      addonBefore={t('budgetAmount')}
                      type="number"
                      min="0"
                      max="1000000"
                      step="0.000001"
                      value={amount}
                      disabled={busy}
                      onChange={(e) => {
                        setAmount(e.target.value)
                        setSaved(false)
                      }}
                      style={{ width: 280 }}
                    />
                    <Input
                      aria-label={t('budgetConcurrency')}
                      addonBefore={t('budgetConcurrency')}
                      type="number"
                      min="1"
                      max="4"
                      step="1"
                      value={concurrency}
                      disabled={busy}
                      onChange={(e) => {
                        setConcurrency(e.target.value)
                        setSaved(false)
                      }}
                      style={{ width: 240 }}
                    />
                    <Button type="primary" disabled={busy || !amountValid || !concValid} onClick={() => void save()}>
                      {t('budgetSave')}
                    </Button>
                  </div>
                ) : (
                  <Descriptions column={2} size="small" bordered>
                    <Descriptions.Item label={t('budgetAmount')}>{data.monthly_limit} CNY</Descriptions.Item>
                    <Descriptions.Item label={t('budgetConcurrency')}>{data.concurrency}</Descriptions.Item>
                  </Descriptions>
                )}
                {actionError && <Alert type="error" showIcon message={actionError} />}
                {saved && <Alert type="success" showIcon message={t('budgetSaved')} />}
              </Panel>
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 数据中心：数据源配置                                                 */
/* ------------------------------------------------------------------ */

type SourceItem = { source_id: string; enabled: boolean; version: number; authorized: boolean }

export function DataSourcesPage() {
  const { api, space, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: SourceItem[] }>('data-sources', 'snapshots.manage')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [fixtureSubmitted, setFixtureSubmitted] = useState(false)
  const [snapshotSubmitted, setSnapshotSubmitted] = useState(false)
  const fixtureKey = useRef(crypto.randomUUID())
  const snapshotKey = useRef(crypto.randomUUID())

  const items = data?.items ?? []
  const fixtureReady = items.some((s) => s.source_id === 'fixture' && s.enabled)
  const onlineReady = items.some((s) => s.source_id === 'zhitu' && s.authorized && s.enabled)

  async function toggle(source: SourceItem) {
    setBusy(true)
    setActionError('')
    try {
      await api(
        'data-sources/' + source.source_id,
        { enabled: !source.enabled, expected_version: source.version },
        undefined,
        'PUT',
      )
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  async function importFixture() {
    setBusy(true)
    setActionError('')
    try {
      await api(
        'data-syncs',
        { workspace_id: space, source_id: 'fixture', fixture_version: 'fixture-v2' },
        fixtureKey.current,
      )
      fixtureKey.current = crypto.randomUUID()
      setFixtureSubmitted(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  async function importSnapshot() {
    setBusy(true)
    setActionError('')
    try {
      await api('data-syncs', { workspace_id: space, source_id: 'fixture' }, snapshotKey.current)
      snapshotKey.current = crypto.randomUUID()
      setSnapshotSubmitted(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSources')}`}
      desc={tf('desc.dataSources')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="snapshots.manage">
        <Panel title={t('sourcesTitle')} flush testId="data-sources-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('sourceHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<SourceItem>
              className="qa-table"
              rowKey="source_id"
              size="small"
              dataSource={items}
              pagination={false}
              columns={[
                {
                  title: tf('ui.source'),
                  dataIndex: 'source_id',
                  render: (v: string) => <strong>{term(t, v)}</strong>,
                },
                { title: t('sourceVersion'), dataIndex: 'version', width: 120 },
                {
                  title: tf('ui.status'),
                  width: 180,
                  render: (_v, row) =>
                    row.authorized ? (
                      <Tag color={row.enabled ? 'success' : 'default'}>
                        {tf(row.enabled ? 'ui.enabled' : 'ui.disabled')}
                      </Tag>
                    ) : (
                      <Tag color="warning">{t('sourceUnauthorized')}</Tag>
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 160,
                  render: (_v, row) =>
                    row.authorized ? (
                      <Button size="small" disabled={busy} onClick={() => void toggle(row)}>
                        {t(row.enabled ? 'sourceOff' : 'sourceOn')}
                      </Button>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
        </Panel>
        <Panel title={tf('ui.syncActions')} testId="data-sync-actions-panel">
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-note" />}
          {fixtureReady && (
            <>
              <div className="formal-toolbar">
                <Button disabled={busy || snapshotSubmitted} onClick={() => void importSnapshot()}>
                  {t('sync')}
                </Button>
                {snapshotSubmitted && <Alert type="success" showIcon message={tf('ui.syncSubmitted')} />}
              </div>
              <div className="formal-toolbar">
                <Button disabled={busy || fixtureSubmitted} onClick={() => void importFixture()}>
                  {t('researchFixture')}
                </Button>
                {fixtureSubmitted && <Alert type="success" showIcon message={t('researchFixtureSubmitted')} />}
              </div>
            </>
          )}
          {onlineReady && <OnlineHistoryForm api={api} onExpired={onExpired} disabled={busy} />}
          {!fixtureReady && !onlineReady && !actionError && (
            <p className="qa-dim formal-note">{t('sourceUnauthorized')}</p>
          )}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 系统管理：审计与服务健康                                             */
/* ------------------------------------------------------------------ */

type AuditEvent = { id: string; actor_id: string | null; action: string; request_id: string; created_at: string }

export function SettingsAuditPage() {
  const { tf, t, tn } = useLabels()
  const [action, setAction] = useState('')
  const [cursor, setCursor] = useState<string | null>(null)
  const [history, setHistory] = useState<(string | null)[]>([])
  const query = new URLSearchParams({
    limit: '20',
    ...(action ? { action } : {}),
    ...(cursor ? { cursor } : {}),
  })
  const { data, loading, error, reload } = useLoad<{ items: AuditEvent[]; next_cursor: string | null }>(
    'audit-events?' + query.toString(),
  )

  function reset() {
    setCursor(null)
    setHistory([])
    reload()
  }

  return (
    <FormalPage
      title={`${tn('nav.settings')} · ${tn('nav.settingsAudit')}`}
      desc={tf('desc.settingsAudit')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reset}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="audit.read">
        <Panel title={t('auditTitle')} flush testId="audit-panel">
          <div className="formal-toolbar formal-inner-toolbar">
            <span className="qa-dim formal-note">{t('auditHint')}</span>
            <Select
              style={{ width: 220 }}
              aria-label={t('auditAction')}
              value={action}
              onChange={(value) => {
                setAction(value)
                setCursor(null)
                setHistory([])
              }}
              options={[
                { value: '', label: t('auditAll') },
                { value: 'login', label: t('auditLogin') },
                { value: 'quality_report_download', label: t('auditDownloads') },
              ]}
            />
          </div>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<AuditEvent>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={false}
              locale={{ emptyText: t('auditEmpty') }}
              columns={[
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 200 },
                {
                  title: tf('ui.actions'),
                  dataIndex: 'action',
                  render: (v: string) => <Tag>{v}</Tag>,
                },
                {
                  title: t('auditActor'),
                  dataIndex: 'actor_id',
                  render: (v: string | null) => <span className="qa-mono qa-small">{v ?? '—'}</span>,
                },
                {
                  title: t('auditRequest'),
                  dataIndex: 'request_id',
                  render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
                },
              ]}
            />
          </Loadable>
          <div className="formal-pager">
            <Button
              size="small"
              disabled={!history.length}
              onClick={() => {
                setCursor(history[history.length - 1])
                setHistory(history.slice(0, -1))
              }}
            >
              {t('qualityPrevious')}
            </Button>
            <Button
              size="small"
              disabled={!data?.next_cursor}
              onClick={() => {
                setHistory([...history, cursor])
                setCursor(data?.next_cursor ?? null)
              }}
            >
              {t('qualityNext')}
            </Button>
          </div>
        </Panel>
        <HealthPanel />
      </Guard>
    </FormalPage>
  )
}

/* ------------------------------------------------------------------ */
/* 系统管理：成员与角色                                                 */
/* ------------------------------------------------------------------ */

export function SettingsMembersPage() {
  const { api, space, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ workspace_id: string; items: Person[] }>('members', 'members.read')
  const [login, setLogin] = useState('')
  const [createLogin, setCreateLogin] = useState('')
  const [createPassword, setCreatePassword] = useState('')
  const [createRole, setCreateRole] = useState<'admin' | 'researcher' | 'viewer'>('viewer')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const manage = can('members.manage')

  const mismatch = Boolean(data && data.workspace_id !== space)
  const members = data && !mismatch ? data.items : []

  async function act(work: () => Promise<unknown>) {
    setBusy(true)
    setActionError('')
    try {
      await work()
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.settings')} · ${tn('nav.settingsMembers')}`}
      desc={tf('desc.settingsMembers')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="members.read">
        {manage && (
          <Panel title={t('memberCreate')} testId="member-create-panel">
            <p className="qa-dim formal-note formal-inner-note">{t('memberCreateHint')}</p>
            <div className="formal-toolbar">
              <Input
                aria-label={t('account')}
                placeholder={t('account')}
                value={createLogin}
                disabled={busy}
                onChange={(e) => setCreateLogin(e.target.value)}
                style={{ width: 180 }}
              />
              <Input.Password
                aria-label={t('memberPassword')}
                placeholder={t('memberPassword')}
                value={createPassword}
                disabled={busy}
                onChange={(e) => setCreatePassword(e.target.value)}
                style={{ width: 240 }}
              />
              <Select
                style={{ width: 140 }}
                aria-label={t('memberRole')}
                value={createRole}
                disabled={busy}
                onChange={setCreateRole}
                options={['admin', 'researcher', 'viewer'].map((role) => ({ value: role, label: t(role) }))}
              />
              <Button
                type="primary"
                disabled={busy || !createLogin.trim() || createPassword.length < 12}
                onClick={() =>
                  void act(async () => {
                    await api('users', {
                      login: createLogin.trim(),
                      password: createPassword,
                      role: createRole,
                    })
                    setCreateLogin('')
                    setCreatePassword('')
                    setCreateRole('viewer')
                  })
                }
              >
                {t('memberCreate')}
              </Button>
            </div>
          </Panel>
        )}
        {manage && (
          <Panel title={t('memberAdd')} testId="member-add-panel">
            <div className="formal-toolbar">
              <Input
                aria-label={t('memberLogin')}
                placeholder={t('memberLogin')}
                value={login}
                disabled={busy}
                onChange={(e) => setLogin(e.target.value)}
                style={{ width: 240 }}
              />
              <Button
                type="primary"
                disabled={busy || !login.trim()}
                onClick={() =>
                  void act(async () => {
                    await api('members', { login: login.trim(), role: 'viewer' })
                    setLogin('')
                  })
                }
              >
                {t('memberAdd')}
              </Button>
            </div>
          </Panel>
        )}
        <Panel title={tf('ui.membersTitle')} flush testId="members-panel">
          <p className="qa-dim formal-note formal-inner-note">{tf('ui.membersHint')}</p>
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-inner-alert" />}
          <Loadable loading={loading} error={mismatch ? 'missing' : error} reload={reload}>
            <Table<Person>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={members}
              pagination={false}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                {
                  title: tf('ui.member'),
                  dataIndex: 'login',
                  render: (v: string) => <strong>{v}</strong>,
                },
                {
                  title: tf('ui.role'),
                  width: 200,
                  render: (_v, row) =>
                    manage ? (
                      <Select
                        size="small"
                        style={{ width: 150 }}
                        aria-label={t('memberRole') + ' ' + row.login}
                        value={row.role}
                        disabled={busy}
                        onChange={(role: string) =>
                          void act(() =>
                            api('members/' + row.id + '/role', { role, expected_role: row.role }, undefined, 'PUT'),
                          )
                        }
                        options={['admin', 'researcher', 'viewer'].map((role) => ({ value: role, label: t(role) }))}
                      />
                    ) : (
                      <Tag>{t(row.role)}</Tag>
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 130,
                  render: (_v, row) =>
                    manage ? (
                      <Popconfirm
                        title={t('memberRemoveAsk')}
                        okText={t('memberRemove')}
                        cancelText={t('keepSession')}
                        onConfirm={() => void act(() => api('members/' + row.id, {}, undefined, 'DELETE'))}
                      >
                        <Button size="small" danger disabled={busy}>
                          {t('memberRemove')}
                        </Button>
                      </Popconfirm>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
          {members.length === 50 && <p className="qa-dim formal-note formal-inner-note">{t('more')}</p>}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

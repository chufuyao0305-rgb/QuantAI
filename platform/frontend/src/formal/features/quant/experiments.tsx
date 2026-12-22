import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, KpiRow, KpiCard, Loadable } from '../../kit'
import { useState, useRef, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Select, Input, Space, Alert, Descriptions, Table, Tag, Popconfirm } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { errorLabel, fmtCnTime, term, useAutoReload } from '../shared'
import { TrainingAdvancedConfig, TrainingInsightsBlock, type CustomExprRow, type FeatureImportanceItem, type FeatureSet, type ModelType, type OosMetrics } from './training-advanced'
import { LakeResearchPanel } from './lake-research-panel'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'error') return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial'].includes(status)) return 'processing'
  return undefined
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
  windows?: {
    index: number
    model_id: string
    prediction_id: string
    oos_metrics?: OosMetrics | null
    feature_importance?: FeatureImportanceItem[] | null
  }[]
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
  const [featureSet, setFeatureSet] = useState<FeatureSet>('basic_4')
  const [modelType, setModelType] = useState<ModelType>('lightgbm')
  const [customExprs, setCustomExprs] = useState<CustomExprRow[]>([])
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [view, setView] = useState<TrainingResult>()
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
  }, [datasetId, mode, JSON.stringify(segments), windowSize, step, numWindows, featureSet, modelType, JSON.stringify(customExprs)])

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
      const customMap: Record<string, string> = {}
      for (const row of customExprs) {
        if (row.name.trim() && row.expr.trim()) customMap[row.name.trim()] = row.expr.trim()
      }
      const body: Record<string, unknown> = {
        dataset_id: datasetId,
        feature_set: featureSet,
        model_type: modelType,
        ...(Object.keys(customMap).length > 0 ? { custom_expressions: customMap } : {}),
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
        <LakeResearchPanel />
        <div style={{ height: 16 }} />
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
          <TrainingAdvancedConfig
            featureSet={featureSet}
            onFeatureSet={setFeatureSet}
            modelType={modelType}
            onModelType={setModelType}
            customExprs={customExprs}
            onCustomExprs={setCustomExprs}
            disabled={busy}
          />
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
            <TrainingInsightsBlock
              oosMetrics={view.windows?.[0]?.oos_metrics}
              importance={view.windows?.[0]?.feature_importance}
            />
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
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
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

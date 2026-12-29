import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, KpiRow, KpiCard, Loadable } from '../../kit'
import { useState, useRef, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Tabs, Button, Select, Input, Space, Alert, Descriptions, Table, Tag, Popconfirm } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link, useSearchParams } from 'react-router-dom'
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
  synthetic?: boolean
  dataset?: { id: string; name: string }
  lineage?: { feature_set?: string; model_type?: string; label?: unknown }
  combined_oos?: OosMetrics | null
  kind: string
  model_id: string
  prediction_id: string
  metrics: { train_rows: number; valid_rows: number; test_rows: number; orders: number; fills: number }
  score_semantics: string
  windows?: {
    index: number
    segments?: { test: number[] }
    metrics?: TrainingResult['metrics']
    model_id: string
    prediction_id: string
    oos_metrics?: OosMetrics | null
    feature_importance?: FeatureImportanceItem[] | null
  }[]
}

export type TrainingTask = { task_id: string; status: string; created_at: string; can_cancel?: boolean; result?: TrainingResult }

type DatasetOption = { id: string; name: string; kind: string; config: { securities: number; sessions: number; seed: number } }

function segmentsFor(sessions: number): Segments {
  const v = Math.floor(sessions * 0.5)
  const tt = Math.floor(sessions * 0.7)
  return { train: [3, v - 1], valid: [v, tt - 1], test: [tt, sessions - 2] }
}

export function overall(r?: TrainingResult) {
  return r?.combined_oos ?? (r?.windows?.length === 1 ? r.windows[0].oos_metrics : null)
}

function comparable(r?: TrainingResult) {
  if (!r?.dataset?.id || !r.lineage?.label || !r.windows?.length || !r.windows.every(w => w.segments?.test)) return null
  return JSON.stringify([r.dataset.id, r.lineage.label, r.windows.map(w => w.segments?.test)])
}

export function QuantExperimentsPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const zh = useTranslation().i18n.language !== 'en'
  const [query, setQuery] = useSearchParams()
  const tab = ['lake','new'].includes(query.get('tab') ?? '') ? query.get('tab')! : 'history'
  const [selected, select] = useState<string[]>([])
  const [position, setPosition] = useState(0)
  const trainings = useLoad<{ items: TrainingTask[] }>('trainings?compact=true')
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
  const windowResult = view?.windows?.[position]
  const current = windowResult ?? view
  const comparison = items.filter(row => selected.includes(row.task_id))
  const base = comparable(comparison[0]?.result)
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
      setQuery({})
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
      title={`${tn('nav.quant')} · ${tn('nav.quantStudies')}`}
      desc={tf('desc.quantExperiments')}
      status="live"
      actions={
        tab !== 'lake' && <Button size="small" icon={<ReloadOutlined />} onClick={tab === 'history' ? trainings.reload : datasets.reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="trainings.submit">
        <Tabs activeKey={tab} onChange={key => setQuery({tab:key})} items={[
          {key:'history', label:zh ? '实验记录与对比' : 'History & comparison'},
          {key:'new', label:zh ? '新建实验' : 'New experiment'},
          {key:'lake', label:zh ? '全市场滚动研究' : 'Market-wide research'},
        ]}/>
        {tab === 'lake' && <LakeResearchPanel />}
        <div hidden={tab !== 'new'}>
        <Panel title={t('trainingRun')} testId="training-form">
          {datasets.error && <Alert type="error" message={datasets.error}/>}
          {datasets.data?.items.length === 0 && <Link to="/quant/datasets">{zh?'先创建研究数据集':'Create a dataset first'}</Link>}
          <p className="qa-dim formal-note">{zh ? '选择真实 PIT 数据或合成测试样本，再配置训练和验证区间。' : 'Choose a PIT or synthetic dataset and configure the splits.'}</p>
          <div className="formal-toolbar">
            <Select
              style={{ minWidth: 260 }}
              aria-label={t('trainingSelect')}
              placeholder={t('trainingSelect')}
              value={datasetId || undefined}
              onChange={pickDataset}
              disabled={busy}
              options={(datasets.data?.items ?? []).map((d) => ({ value: d.id, label: d.name + ' · ' + (d.kind === 'pit_real' ? 'PIT' : zh ? '合成测试' : 'Synthetic') }))}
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
        </div>
        {tab === 'history' && <>
        {actionError && <Alert type="error" message={actionError}/>}
        {view && current && (

          <Panel
            title={[view.dataset?.name, view.lineage?.model_type, view.lineage?.feature_set,t('trainingMetrics')].filter(Boolean).join(' · ')}
            extra={
              <Button size="small" onClick={() => setView(undefined)}>
                {t('trainingClose')}
              </Button>
            }
            testId="training-result"
          >
            <Alert type="warning" showIcon message={t('trainingScoreHint')} className="formal-note" />
            {view.windows && view.windows.length > 1 && <>
              <h4>{zh ? '整体样本外表现 · 重叠交易日采用后一个窗口' : 'Combined OOS · latest window per session'}</h4>
              {view.combined_oos ? <TrainingInsightsBlock oosMetrics={view.combined_oos}/> :
                <Alert type="info" message={zh ? '历史实验缺少整体指标，请逐窗查看。' : 'Only per-window metrics available.'}/>}
              <Select style={{minWidth:240, marginBlock:12}} value={position} onChange={setPosition}
                options={view.windows.map((w,i)=>({value:i,label:(zh?'窗口 ':'Window ')+(i+1)+' · '+(w.segments?.test.join(' – ') ?? '—')}))}/>
            </>}
            <KpiRow>
              <KpiCard label={t('trainingTrainRows')} value={(current.metrics ?? view.metrics).train_rows} />
              <KpiCard label={t('trainingValidRows')} value={(current.metrics ?? view.metrics).valid_rows} />
              <KpiCard label={t('trainingTestRows')} value={(current.metrics ?? view.metrics).test_rows} />
              <KpiCard label={t('trainingOrders')} value={(current.metrics ?? view.metrics).orders} />
              <KpiCard label={t('trainingFills')} value={(current.metrics ?? view.metrics).fills} />
            </KpiRow>
            <Descriptions column={1} size="small" bordered style={{ marginTop: 12 }}>
              <Descriptions.Item label={t('trainingModelId')}>
                <span className="qa-mono qa-small">{current.model_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('trainingPredictionId')}>
                <span className="qa-mono qa-small">{current.prediction_id}</span>
              </Descriptions.Item>
            </Descriptions>
            <TrainingInsightsBlock
              oosMetrics={windowResult?.oos_metrics}
              importance={windowResult?.feature_importance}
            />
            {view.windows && view.windows.length > 0 && (
              <Table<NonNullable<TrainingResult['windows']>[number]> scroll={{x:950}}
                className="qa-table"
                rowKey="index"
                size="small"
                style={{ marginTop: 12 }}
                pagination={false}
                dataSource={view.windows}
                columns={[
                  { title: t('trainingWindowIndex'), dataIndex: 'index', width: 90, render: (_,_w,i) => <Button type="link" onClick={()=>setPosition(i)}>{i+1}</Button> },
                  ...(['ic_mean','rank_ic_mean','icir','days'] as const).map((key,i)=>({
                    title:['IC','Rank IC','ICIR',zh?'有效日':'Days'][i],
                    render: (_:unknown,w:NonNullable<TrainingResult['windows']>[number]) => w.oos_metrics?.[key] ?? '—',
                  })),
                  { title: t('trainingModelId'), dataIndex: 'model_id', render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
                  { title: t('trainingPredictionId'), dataIndex: 'prediction_id', render: (v: string) => <span className="qa-mono qa-small">{v}</span> },
                ]}
              />
            )}
            <div className="formal-row-actions">
              {can('ml_predictions.read') && <Link to={'/quant/signals?prediction='+current.prediction_id} className="qa-link">
                {t('trainingPredictions')}
              </Link>}
            </div>
          </Panel>
        )}
        {comparison.length >= 2 && <Panel title={zh?'实验对比 · 样本外':'Experiment comparison · OOS'}
          extra={<Button onClick={()=>select([])}>{zh?'清空':'Clear'}</Button>}>
          {(!base || comparison.some(row=>comparable(row.result)!==base)) &&
            <Alert type="warning" showIcon message={zh?'数据集、标签或测试区间不同或缺失，不能直接排名。':'Dataset, label or test splits differ or are unknown. Avoid ranking.'}/>}
          <Table<TrainingTask> rowKey="task_id" size="small" pagination={false} dataSource={comparison} scroll={{x:800}}
            columns={[
              {title:tf('ui.id'),render:(_,r)=>r.task_id.slice(0,8)},
              {title:tn('nav.quantData'),render:(_,r)=>r.result?.dataset?.name ?? '—'},
              {title:zh?'模型 / 特征':'Model / features',render:(_,r)=>[r.result?.lineage?.model_type,r.result?.lineage?.feature_set].filter(Boolean).join(' / ') || '—'},
              ...(['ic_mean','rank_ic_mean','icir','days'] as const).map((k,i)=>({
                title:['IC','Rank IC','ICIR',zh?'有效日':'Days'][i],render:(_:unknown,r:TrainingTask)=>overall(r.result)?.[k] ?? '—'
              })),
            ]}/>
        </Panel>}
        <Panel title={t('trainingsTitle')} extra={zh?'勾选至少两个已完成实验进行对比':'Select two or more completed runs'} flush testId="trainings-panel">
          <Loadable loading={trainings.loading} error={trainings.error} reload={trainings.reload}>
            <Table<TrainingTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              scroll={{x:960}}
              rowSelection={{selectedRowKeys:selected,onChange:keys=>select(keys.map(String)),getCheckboxProps:r=>({disabled:!r.result || r.status!=='succeeded'})}}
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
                {title:tn('nav.quantData'),render:(_,r)=>r.result ? <>{r.result.dataset?.name} <Tag>{r.result.synthetic ? (zh?'合成':'Synthetic') : r.result.synthetic === false ? 'PIT' : '—'}</Tag></> : '—'},
                {title:'Rank IC',render:(_,r)=>overall(r.result)?.rank_ic_mean ?? '—'},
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
                        <a className="qa-link" onClick={() => {setPosition(0); setView(row.result); window.scrollTo(0,0)}}>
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
        </>}
      </Guard>
    </FormalPage>
  )
}

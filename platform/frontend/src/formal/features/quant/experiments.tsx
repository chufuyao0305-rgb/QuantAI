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
import { ResearchOptions, SelectionReport, readCombination, type Idea, type Mining, type Tuning } from './research-options'
import { DiagnosisPanel } from './diagnosis'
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
  lineage?: { mining?:Mining; project?:string; study?:{id:string}; feature_set?: string; model_type?: string; label?: unknown }
  regimes?: Record<string,OosMetrics>
  combined_oos?: OosMetrics | null
  overfit_guard?: {
    final_test?: string
    retune_from_test?: boolean
    sample?: { train_rows?: number; valid_rows?: number; test_rows?: number; purged_rows?: number }
    multiple_testing?: { total_trials?: number; mining_trials?: number; tuning_trials?: number }
    windows?: Array<{ rank_ic_decay?: number | null; test_rank_ic?: number | null; train_rank_ic?: number | null }>
  }
  kind: string
  model_id: string
  prediction_id: string
  metrics: { train_rows: number; valid_rows: number; test_rows: number; orders: number; fills: number }
  score_semantics: string
  windows?: {
    index: number
    tuning?:Tuning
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
  const { api, onExpired, can, session } = useFormal()
  const { tn, tf, t } = useLabels()
  const zh = useTranslation().i18n.language !== 'en'
  const [query, setQuery] = useSearchParams()
  const tab = ['lake','new'].includes(query.get('tab') ?? '') ? query.get('tab')! : 'history'
  const [selected, select] = useState<string[]>([])
  const [position, setPosition] = useState(0)
  const trainings = useLoad<{ items: TrainingTask[] }>('trainings?compact=true')
  const datasets = useLoad<{ items: DatasetOption[] }>('datasets')
  const [incoming]=useState(()=>readCombination(query.get('recipe'),session.workspace_id+session.user.id))
  const [datasetId, setDatasetId] = useState(incoming?.dataset??'')
  const [composite,setComposite]=useState(incoming?.composite)
  const [ideas,setIdeas]=useState<Idea[]>([])
  const [optimize,setOptimize]=useState(false)
  const [project,setProject] = useState('')
  const [controls,setControls] = useState<ModelType[]>([])
  const [task,setTask] = useState('')
  const [mode, setMode] = useState<'fixed' | 'rolling'>('fixed')
  const [segments, setSegments] = useState<Segments>(() => segmentsFor(incoming?.sessions??60))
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
  }, [optimize, ideas, composite, project, JSON.stringify(controls), datasetId, mode, JSON.stringify(segments), windowSize, step, numWindows, featureSet, modelType, JSON.stringify(customExprs)])

  const items = trainings.data?.items ?? []
  const windowResult = view?.windows?.[position]
  const current = windowResult ?? view
  const comparison = items.filter(row => selected.includes(row.task_id))
  const base = comparable(comparison[0]?.result)
  const active = items.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))
  useAutoReload(trainings.reload, active, 4000)

  function pickDataset(id: string) {
    setComposite(undefined)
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
        project: project.trim(), optimize, composite,
        candidates:ideas.map(({family,window})=>({family,window})),
        feature_set: featureSet,
        model_type: modelType,
        ...(Object.keys(customMap).length > 0 ? { custom_expressions: customMap } : {}),
        ...(mode === 'rolling'
          ? { rolling: { window_size: Number(windowSize), step: Number(step), num_windows: Number(numWindows) } }
          : { segments }),
      }
      if (controls.length) {
        const study = await api<{items:{task_id:string}[]}>('training-studies',{training:body,controls},submitKey.current)
        select(study.items.map(r=>r.task_id))
      } else {
        await api('trainings', body, submitKey.current)
        select([])
      }
      setView(undefined)
      submitKey.current = crypto.randomUUID()
      setComposite(undefined)
      setDatasetId('')
      setQuery({})
      trainings.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else if(reason==='RESEARCH_WINDOW_TOO_SHORT') setActionError(zh?'分段过短。请延长训练和验证区间，或移除长周期因子。':'Extend training and validation splits or remove long-lookback factors.')
      else if(reason==='NEED_THREE_SECURITIES') setActionError(zh?'该研究至少需要三个标的。':'At least three securities are required.')
      else if(reason==='INSUFFICIENT_EXPOSURES') setActionError(zh?'组合暴露覆盖不足，请核对行业和市值数据。':'Insufficient exposure coverage.')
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
          {query.has('recipe') && !incoming && <Alert type="warning" message={zh?'组合草稿已失效，请从因子检验重新导入。':'Draft expired. Import it again from factor research.'}/>}
          {datasets.error && <Alert type="error" message={datasets.error}/>}
          {datasets.data?.items.length === 0 && <Link to="/quant/datasets">{zh?'先创建研究数据集':'Create a dataset first'}</Link>}
          <p className="qa-dim formal-note">{zh ? '选择已核验的 A 股 PIT 数据，再配置训练和验证区间。' : 'Select a verified A-share PIT dataset and configure the splits.'}</p>
          <div className="formal-toolbar">
            <Select
              style={{ minWidth: 260 }}
              aria-label={t('trainingSelect')}
              placeholder={t('trainingSelect')}
              value={datasetId || undefined}
              onChange={pickDataset}
              disabled={busy}
              options={(datasets.data?.items ?? []).map((d) => ({ value: d.id, label: d.name + ' · PIT' }))}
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
              {controls.length ? (zh?'提交对照实验':'Submit study')+' × '+(controls.length+1) : t('trainingRun')}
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
          <div className="formal-toolbar">
            <Input style={{width:240}} value={project} maxLength={80} disabled={busy} onChange={e=>setProject(e.target.value)}
              placeholder={zh?'研究项目（选填）':'Research project (optional)'}/>
            <Select<ModelType[]> mode="multiple" disabled={busy} placeholder={zh?'添加对照模型（选填）':'Add control models'} style={{minWidth:270}}
              value={controls} onChange={setControls} options={['lightgbm','ridge','mlp'].filter(m=>m!==modelType).map(value=>({value,label:value}))}/>
            {controls.length>0 && <Tag>{zh?'保持数据、特征和分段不变，分别训练各模型。':'Same dataset, features and splits for all models.'}</Tag>}
          </div>
          <ResearchOptions ideas={ideas} setIdeas={setIdeas} optimize={optimize} setOptimize={setOptimize}
            disabled={busy} composite={composite} clear={()=>setComposite(undefined)}/>
          <TrainingAdvancedConfig
            featureSet={featureSet}
            onFeatureSet={setFeatureSet}
            modelType={modelType}
            onModelType={v=>{setModelType(v);setControls(old=>old.filter(m=>m!==v))}}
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
            <DiagnosisPanel key={task} task={task} result={view}/>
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
            {view.overfit_guard && <div style={{marginBlock:14}}>
              <h4>{tf('quant.overfitGuard')}</h4>
              <p className="formal-note">{tf('quant.sealedTest')} · {tf('quant.trialCount')} {view.overfit_guard.multiple_testing?.total_trials ?? 0}</p>
              <p className="formal-note">{tf('quant.rankIcDecay')}: {view.overfit_guard.windows?.[0]?.rank_ic_decay ?? '—'}</p>
              <p className="qa-dim">{zh ? `训练/验证/测试样本 ${view.overfit_guard.sample?.train_rows ?? '—'} / ${view.overfit_guard.sample?.valid_rows ?? '—'} / ${view.overfit_guard.sample?.test_rows ?? '—'}，跨段标签剔除 ${view.overfit_guard.sample?.purged_rows ?? '—'}` : `Train/valid/test rows ${view.overfit_guard.sample?.train_rows ?? '—'} / ${view.overfit_guard.sample?.valid_rows ?? '—'} / ${view.overfit_guard.sample?.test_rows ?? '—'}; purged labels ${view.overfit_guard.sample?.purged_rows ?? '—'}`}</p>
            </div>}
            {view.regimes && <div style={{marginBlock:14}}>
              <h4>{zh?'样本外表现 · 按信号日股票池近 20 日等权平均涨跌幅分组':'OOS by trailing 20-day mean universe return at signal close'}</h4>
              <Space wrap>{[['down','< −3%'],['flat','−3% ~ 3%'],['up','> 3%']].map(([key,label])=>{
                const v=view.regimes?.[key]
                return <Tag key={key}>{label} · Rank IC {v?.rank_ic_mean??'—'} · {v?.days??0}d</Tag>
              })}</Space>
              <p className="qa-dim">{zh?'不足 20 日的信号不分组。分组阈值仅用于描述历史表现。':'Signals without 20 days of history are excluded. Descriptive thresholds only.'}</p>
            </div>}
            <SelectionReport mining={view.lineage?.mining} tuning={windowResult?.tuning}/>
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
                {title:zh?'项目 / 对照组':'Project / study',render:(_,r)=><>{r.result?.lineage?.project || '—'} {r.result?.lineage?.study?.id.slice(0,8)}</>,
                  filters:[...new Set(items.map(r=>r.result?.lineage?.project).filter((v):v is string=>!!v))].map(value=>({value,text:value})),
                  onFilter:(v,r)=>r.result?.lineage?.project===v},
                {title:zh?'模型':'Model',render:(_,r)=>r.result?.lineage?.model_type ?? '—'},
                {title:tn('nav.quantData'),render:(_,r)=>r.result ? <>{r.result.dataset?.name} <Tag>{'PIT'}</Tag></> : '—'},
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
                        <a className="qa-link" onClick={() => {setPosition(0); setTask(row.task_id); setView(row.result); window.scrollTo(0,0)}}>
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

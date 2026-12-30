import { ModelReview, StageTags, type ReviewInfo } from './model-review'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable, KpiRow, KpiCard } from '../../kit'
import { useState, useRef } from 'react'
import { FormalPage, Guard } from '../../components'
import { Select, Button, Table, Alert, Tag, Space, Descriptions } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link, useSearchParams } from 'react-router-dom'
import { errorLabel, fmtCnTime, short, term, useAutoReload } from '../shared'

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

function downloadJson(name: string, payload: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/* ------------------------------------------------------------------ */
/* 量化研究：模型登记与预测登记                                         */
/* ------------------------------------------------------------------ */
type Lineage = {project?:string;dataset_name?:string; synthetic?:boolean; model_type?:string; feature_set?:string; oos_metrics?:{rank_ic_mean:number|null}}
type Score = {date:string; instrument:string; score:number; available_at:string}
type RegisteredModel = ReviewInfo & { lineage?:Lineage; id: string; training_task_id: string; artifact_sha256: string; created_at: string }

type RegisteredPrediction = { lineage?:Lineage; id: string; model_id: string; artifact_sha256: string; as_of: string; created_at: string }

type PredictionReport = {
  synthetic?: boolean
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
  rule_version?: string
  calendar_version?: string
  fee_breakdown?: Record<string, number>
  rejects?: unknown[]
  verification?: { verified?: boolean }
  benchmark?: { name?: string }
  execution?: { rule_version?: string; benchmark?: string }
  evaluation?: {
    schema?: Record<string, unknown>
    values?: Record<string, { value?: number | null; reason?: string | null; unit?: string }>
    by_benchmark?: Record<string, {
      name?: string
      return_basis?: string
      complete?: boolean
      missing?: { policy?: string; count?: number }
      alignment?: { start?: string; end?: string; sessions?: number }
      excess_return?: { value?: number | null; reason?: string | null }
      information_ratio?: { value?: number | null; reason?: string | null }
      tracking_error?: { value?: number | null; reason?: string | null }
    }>
    benchmarks?: { archive?: { return_basis?: string; content_sha256?: string; source?: string } }
  }
  robustness?: { trial_count?: number; quotes_frozen?: boolean }
}

type PredictionTask = { task_id: string; status: string; result?: PredictionReport; can_cancel: boolean }

export function QuantModelsPage({signals=false}:{signals?:boolean}) {
  const zh = useTranslation().i18n.language !== 'en'
  const [query,setQuery] = useSearchParams()
  const id = signals ? query.get('prediction') : null
  const [day,setDay] = useState('')
  const scores = useLoad<{prediction_id:string;items:Score[];synthetic?:boolean}>(
    id ? 'predictions/'+encodeURIComponent(id)+'/scores' : null,'ml_predictions.read')
  const rows = scores.data?.prediction_id === id ? scores.data.items : []
  const dates = [...new Set(rows.map(row=>row.date))].sort().reverse()
  const date = dates.includes(day) ? day : dates[0]
  const source = (v?:boolean) => v === false ? 'PIT' : '—'
  const warning = zh?'分数用于真实历史样本的截面排序，不代表收益概率。':'Scores rank historical observations and do not represent return probabilities.'
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const models = useLoad<{ items: RegisteredModel[] }>(signals ? null : 'models','ml_models.read')
  const predictions = useLoad<{ items: RegisteredPrediction[] }>(signals ? 'predictions' : null,'ml_predictions.read')
  const canSubmit = signals && can('prediction_backtests.submit')
  const runs = useLoad<{ items: PredictionTask[] }>(canSubmit ? 'prediction-backtests' : null)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [view, setView] = useState<PredictionReport>()
  const keys = useRef(new Map<string, string>())

  useAutoReload(models.reload, !signals && !!models.data?.items.some(r=>r.monitor?.enabled && ['pending','checking'].includes(r.monitor.status)), 10000)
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
    scores.reload()
  }

  return (
    <FormalPage
      title={`${tn('nav.quant')} · ${tn(signals?'nav.quantSignals':'nav.quantRegistry')}`}
      desc={signals ? t('trainingScoreHint') : zh?'查看模型来源、特征集及对应窗口的样本外表现。':'Model lineage and per-window performance.'}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reloadAll}>
          {t('reload')}
        </Button>
      }
    >
      {!signals && <Guard perm="ml_models.read">
        <Panel title={t('modelsRegTitle')} flush testId="quant-models-panel">
          <Loadable loading={models.loading && !models.data} error={models.error} reload={models.reload}>
            <Table<RegisteredModel>
              className="qa-table"
              scroll={{x:1080}}
              rowKey="id"
              size="small"
              loading={models.loading}
              dataSource={models.data?.items ?? []}
              expandable={{expandedRowRender:r=><ModelReview key={r.id+r.review.version} row={r} reload={models.reload}/>}}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('modelsRegEmpty') }}
              columns={[
                {title:zh?'评审与漂移 · 展开查看':'Review & drift · expand',width:220,render:(_,r)=><StageTags row={r}/>},

                {title:zh?'研究项目':'Project',render:(_,r)=>r.lineage?.project??'—'},
                {title:tn('nav.quantData'),render:(_,r)=><>{r.lineage?.dataset_name} <Tag>{source(r.lineage?.synthetic)}</Tag></>},
                {title:zh?'模型 / 特征':'Model / features',render:(_,r)=>[r.lineage?.model_type,r.lineage?.feature_set].filter(Boolean).join(' / ') || '—'},
                {title:'Rank IC',render:(_,r)=>r.lineage?.oos_metrics?.rank_ic_mean ?? '—'},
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
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>}
      {signals && <Guard perm="ml_predictions.read">
        <Alert type="warning" showIcon message={warning} />
        {id && <Panel title={(zh?'截面排名 · ':'Ranking · ')+short(id)}
          extra={<Button onClick={()=>setQuery({})}>{zh?'关闭':'Close'}</Button>}>
          <Loadable loading={scores.loading} error={scores.error} reload={scores.reload}>
            <Space wrap>
              <Tag>{source(scores.data?.prediction_id===id ? scores.data.synthetic : undefined)}</Tag>
              <Select style={{width:160}} value={date} options={dates.map(value=>({value,label:value}))} onChange={setDay}/>
              {can('strategies.manage') && can('comparisons.manage') && rows.length>0 &&
                <Link to={'/backtests/compare?prediction='+encodeURIComponent(id)}>{zh?'用该版本配置排名策略':'Configure ranking strategy'}</Link>}
            </Space>
            <Table<Score> rowKey="instrument" size="small" dataSource={rows.filter(r=>r.date===date).sort((a,b)=>b.score-a.score)}
              pagination={{pageSize:10,hideOnSinglePage:true}} columns={[
                {title:zh?'证券':'Instrument',dataIndex:'instrument'},
                {title:zh?'预测分数 ↓':'Score ↓',dataIndex:'score',render:(v:number)=>v.toFixed(6)},
                {title:zh?'可用时间':'Available at',dataIndex:'available_at'},
              ]}/>
          </Loadable>
        </Panel>}
        <Panel title={t('predsRegTitle')} flush testId="quant-predictions-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('predictionStrategyHint')}</p>
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-inner-alert" />}
          <Loadable loading={predictions.loading} error={predictions.error} reload={predictions.reload}>
            <Table<RegisteredPrediction>
              className="qa-table"
              scroll={{x:1080}}
              rowKey="id"
              size="small"
              dataSource={predictions.data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('predsRegEmpty') }}
              columns={[
                {title:zh?'研究项目':'Project',render:(_,r)=>r.lineage?.project??'—'},
                {title:tn('nav.quantData'),render:(_,r)=><>{r.lineage?.dataset_name} <Tag>{source(r.lineage?.synthetic)}</Tag></>},
                {title:zh?'模型 / 特征':'Model / features',render:(_,r)=>[r.lineage?.model_type,r.lineage?.feature_set].filter(Boolean).join(' / ') || '—'},
                {title:'Rank IC',render:(_,r)=>r.lineage?.oos_metrics?.rank_ic_mean ?? '—'},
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
                  width: 240,
                  render: (_v, row) => <Space>
                    <Button size="small" onClick={()=>{setDay('');setQuery({prediction:row.id})}}>{zh?'查看排名':'Ranking'}</Button>
                    {canSubmit && (
                      <Button size="small" disabled={busy} onClick={() => void runPrediction(row.id)}>
                        {t('predictionRun')}
                      </Button>
                    )}</Space>,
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
            <Alert type="warning" showIcon message={source(view.synthetic)+' · '+warning} className="formal-note"  />
            <KpiRow>
              <KpiCard label={t('backtestOrders')} value={view.metrics.orders} />
              <KpiCard label={t('backtestSessions')} value={view.metrics.sessions} />
              <KpiCard label={t('backtestFinalCash')} value={view.metrics.final_cash} />
              <KpiCard label={t('backtestFinalEquity')} value={view.metrics.final_equity} />
              <KpiCard label={t('backtestReturn')} value={view.metrics.return_rate} />
            </KpiRow>
            <p className="formal-note">{view.verification?.verified ? tf('quant.sourceVerified') : (view.verification ? tf('quant.sourceUnverified') : '—')}</p>
            <p className="formal-note">{tf('quant.ruleVersion')}: {String(view.rule_version || view.execution?.rule_version || '—')} · {tf('quant.calendarVersion')}: {String(view.calendar_version || '—')}</p>
            <p className="formal-note">{tf('quant.benchmarkUsed')}: {String(view.benchmark?.name || view.execution?.benchmark || 'equal_weight_universe_close_to_close')}</p>
            {view.evaluation && <>
              <h4 className="formal-subhead">{tf('quant.multiBenchmark')}</h4>
              <p className="formal-note">{tf('quant.returnBasis')}: {String(view.evaluation.benchmarks?.archive?.return_basis || 'price_index')} · {tf('quant.missingPolicy')}: no_zero_fill</p>
              <p className="formal-note">{tf('quant.metricFormula')}: {JSON.stringify(view.evaluation.schema)}</p>
              <Table<{ code: string; name?: string; return_basis?: string; complete?: boolean; excess?: number | null; ir?: number | null; te?: number | null; missing?: number; window?: string }>
                className="qa-table"
                rowKey="code"
                size="small"
                pagination={false}
                dataSource={Object.entries(view.evaluation.by_benchmark || {}).map(([code, row]) => ({
                  code,
                  name: row.name,
                  return_basis: row.return_basis,
                  complete: row.complete,
                  excess: row.excess_return?.value ?? null,
                  ir: row.information_ratio?.value ?? null,
                  te: row.tracking_error?.value ?? null,
                  missing: row.missing?.count,
                  window: `${row.alignment?.start || '—'} ~ ${row.alignment?.end || '—'}`,
                }))}
                columns={[
                  { title: tf('quant.benchmarkUsed'), dataIndex: 'name' },
                  { title: tf('quant.returnBasis'), dataIndex: 'return_basis' },
                  { title: tf('quant.alignmentWindow'), dataIndex: 'window' },
                  { title: tf('quant.excessReturn'), dataIndex: 'excess', render: (v: number | null) => v ?? '—' },
                  { title: tf('quant.informationRatio'), dataIndex: 'ir', render: (v: number | null) => v ?? '—' },
                  { title: tf('quant.trackingError'), dataIndex: 'te', render: (v: number | null) => v ?? '—' },
                  { title: tf('quant.missingPolicy'), dataIndex: 'missing' },
                ]}
              />
              <KpiRow>
                <KpiCard label={tf('quant.excessReturn')} value={view.evaluation.values?.excess_return?.value ?? view.evaluation.values?.excess_return?.reason ?? '—'} />
                <KpiCard label={tf('quant.informationRatio')} value={view.evaluation.values?.information_ratio?.value ?? view.evaluation.values?.information_ratio?.reason ?? '—'} />
                <KpiCard label={tf('quant.trackingError')} value={view.evaluation.values?.tracking_error?.value ?? view.evaluation.values?.tracking_error?.reason ?? '—'} />
                <KpiCard label={tf('quant.drawdownRecovery')} value={view.evaluation.values?.max_drawdown_recovery_sessions?.value ?? view.evaluation.values?.max_drawdown_recovery_sessions?.reason ?? '—'} />
                <KpiCard label={tf('quant.costShare')} value={view.evaluation.values?.cost_share?.value ?? view.evaluation.values?.cost_share?.reason ?? '—'} />
              </KpiRow>
            </>}
            {view.robustness && <p className="formal-note">{tf('quant.robustness')}: {tf('quant.trialCount')} {view.robustness.trial_count ?? 0}</p>}
            {view.fee_breakdown && <p className="formal-note">{tf('quant.feeBreakdown')}: {JSON.stringify(view.fee_breakdown)}</p>}
            {(view.rejects?.length ?? 0) > 0 && <p className="formal-note">{tf('quant.rejects')}: {(view.rejects ?? []).length}</p>}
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
      </Guard>}
    </FormalPage>
  )
}

import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable, KpiRow, KpiCard } from '../../kit'
import { useState, useRef } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Alert, Tag, Space, Descriptions } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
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
      status="synthetic"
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
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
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

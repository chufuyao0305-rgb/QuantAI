import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Modal, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ThunderboltOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createPrediction, createStrategy } from '@/mock/api'
import type { QuantModel, PredictionSignal } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtNum } from '@/utils/format'

export default function QuantModels() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [activeId, setActiveId] = useState(db.models[0]?.id ?? '')
  const [predictionId, setPredictionId] = useState(db.predictions[0]?.id ?? '')
  const [open, setOpen] = useState(false)
  const [datasetForPred, setDatasetForPred] = useState(db.datasets[0]?.id ?? '')
  const [busy, setBusy] = useState(false)
  const active = db.models.find((m) => m.id === activeId) ?? db.models[0]
  const prediction = db.predictions.find((p) => p.id === predictionId) ?? db.predictions[0]

  const modelColumns: ColumnsType<QuantModel> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => setActiveId(row.id)}>{row.name}</a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>{row.id} · {row.version}</div>
        </div>
      ),
    },
    { title: t('quant.trainWindow'), width: 210, render: (_v, row) => <span className="qa-mono qa-small">{row.trainWindow}</span> },
    { title: t('quant.ic'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.testMetrics.ic.toFixed(4)}</span> },
    { title: t('quant.rankIc'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.testMetrics.rankIc.toFixed(4)}</span> },
    { title: t('backtest.sharpe'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{fmtNum(row.testMetrics.sharpe, 2)}</span> },
    { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status === 'ready' ? 'succeeded' : row.status} text={t(`common.${row.status === 'ready' ? 'success' : 'disabled'}` as never)} /> },
  ]

  const signalColumns: ColumnsType<PredictionSignal> = [
    {
      title: t('common.name'),
      render: (_v, row) => {
        const ins = db.instruments.find((i) => i.id === row.instrumentId)
        return (
          <a className="qa-link" onClick={() => navigate(`/stocks/${row.instrumentId}`)}>
            {ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : row.instrumentId} ({ins?.symbol})
          </a>
        )
      },
    },
    { title: t('quant.score'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.score, 1)}</span> },
    { title: t('quant.rank'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.rank}</span> },
    { title: t('quant.percentile'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{row.quantile}%</span> },
  ]

  const runPrediction = async () => {
    if (!active) return
    setBusy(true)
    try {
      const result = await createPrediction(active.id, datasetForPred)
      setPredictionId(result.predictionId)
      setOpen(false)
      message.success(t('common.success'))
      navigate('/tasks')
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const toStrategy = async () => {
    if (!prediction) return
    setBusy(true)
    try {
      const id = await createStrategy({
        name: `预测派生策略 ${prediction.id}`,
        template: 'factor-long',
        universe: '沪深 300',
        signalSource: prediction.id,
        maxPositionPct: 6,
        maxIndustryPct: 22,
        maxDrawdownPct: 18,
        params: { topN: 20, rebalance: 'weekly', weight: 'score' },
        note: `由预测 ${prediction.id} 派生`,
      })
      message.success(t('screening.toStrategyDone', { name: `预测派生策略 ${prediction.id}` }))
      navigate(`/strategies/${id}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title={`${t('quant.title')} · ${t('quant.models')}`}
        desc={t('quant.desc')}
        actions={
          <Button size="small" type="primary" icon={<ThunderboltOutlined />} disabled={!canRun || !active} onClick={() => setOpen(true)} data-testid="button-new-prediction">
            {t('quant.newPrediction')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('quant.models')} flush>
              <DataTable rowKey="id" columns={modelColumns} dataSource={db.models} testId="table-models" onRowClick={(row) => setActiveId(row.id)} />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={`${active?.name ?? ''} · ${t('quant.testMetrics')}`}>
                {active ? (
                  <FieldGrid
                    items={[
                      { label: t('common.dataset'), value: <span className="qa-mono">{active.datasetId}</span> },
                      { label: t('common.version'), value: <span className="qa-mono">{active.version}</span> },
                      { label: t('common.createdAt'), value: <span className="qa-mono qa-small">{active.trainedAt.slice(0, 19)}</span> },
                      { label: t('quant.ic'), value: <span className="qa-mono">{active.testMetrics.ic.toFixed(4)}</span> },
                      { label: t('quant.rankIc'), value: <span className="qa-mono">{active.testMetrics.rankIc.toFixed(4)}</span> },
                      { label: t('backtest.sharpe'), value: <span className="qa-mono">{fmtNum(active.testMetrics.sharpe, 2)}</span> },
                    ]}
                  />
                ) : (
                  <div className="qa-muted qa-small">{t('common.empty')}</div>
                )}
                <div className="qa-flex qa-mt12" style={{ gap: 8 }}>
                  <Button size="small" disabled={!canRun || !prediction} onClick={toStrategy} data-testid="button-prediction-to-strategy">
                    {t('quant.signalsToStrategy')}
                  </Button>
                  <Button size="small" onClick={() => navigate('/screening/joint')} data-testid="button-prediction-to-screen">
                    {t('quant.signalsToScreen')}
                  </Button>
                </div>
              </Panel>

              <Panel title={`${t('quant.predictionSignals')} · ${prediction?.id ?? '—'}`} extra={<span className="qa-dim qa-small">{prediction?.asOf}</span>}>
                <DataTable
                  rowKey="instrumentId"
                  columns={signalColumns}
                  dataSource={prediction?.signals ?? []}
                  pagination={{ pageSize: 6 }}
                  testId="table-prediction-signals"
                  size="small"
                />
                <div className="qa-dim qa-small qa-mt8">信号为截面排序分数，不是收益概率；使用前需确认模型版本与数据时点。</div>
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('quant.newPrediction')}
        onCancel={() => setOpen(false)}
        onOk={runPrediction}
        confirmLoading={busy}
        okText={t('common.confirmRun')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <div className="qa-col">
          <div className="qa-small qa-muted">{t('common.model')}: {active?.name} · {active?.version}</div>
          <div>
            <div className="qa-small qa-muted qa-mb8">{t('common.dataset')}</div>
            <Select
              style={{ width: '100%' }}
              value={datasetForPred}
              onChange={setDatasetForPred}
              data-testid="select-prediction-dataset"
              options={db.datasets.map((d) => ({ value: d.id, label: `${d.name} · q${d.quality}` }))}
            />
          </div>
          <div className="qa-dim qa-small">{t('common.estimateOnly')}</div>
        </div>
      </Modal>
    </>
  )
}

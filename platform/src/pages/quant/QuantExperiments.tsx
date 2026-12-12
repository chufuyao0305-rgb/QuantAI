import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Form, Input, InputNumber, Modal, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { trainExperiment } from '@/mock/api'
import type { Experiment } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtNum } from '@/utils/format'

export default function QuantExperiments() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [activeId, setActiveId] = useState(db.experiments[0]?.id ?? '')
  const [form] = Form.useForm()
  const active = db.experiments.find((e) => e.id === activeId) ?? db.experiments[0]

  const submit = async () => {
    const values = await form.validateFields()
    if (values.trainEnd >= values.testStart) {
      setError(t('quant.splitError'))
      return
    }
    setError(null)
    setBusy(true)
    try {
      await trainExperiment({
        name: values.name,
        datasetId: values.datasetId,
        model: values.model,
        label: values.label,
        trainStart: values.trainStart,
        trainEnd: values.trainEnd,
        validStart: values.validStart,
        validEnd: values.validEnd,
        testStart: values.testStart,
        testEnd: values.testEnd,
        purgeDays: Number(values.purgeDays),
        seed: Number(values.seed),
      })
      message.success(t('common.success'))
      setOpen(false)
      form.resetFields()
      navigate('/tasks')
    } catch (err) {
      message.error(t(((err as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<Experiment> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => setActiveId(row.id)}>{row.name}</a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>{row.id} · seed {row.seed}</div>
        </div>
      ),
    },
    { title: t('quant.modelType'), width: 130, dataIndex: 'model' },
    { title: t('quant.label'), width: 150, dataIndex: 'label' },
    { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} /> },
    { title: t('quant.ic'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.metrics ? row.metrics.ic.toFixed(4) : '—'}</span> },
    { title: t('quant.rankIc'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.metrics ? row.metrics.rankIc.toFixed(4) : '—'}</span> },
    { title: t('backtest.sharpe'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.metrics ? fmtNum(row.metrics.sharpe, 2) : '—'}</span> },
    {
      title: t('common.actions'),
      width: 120,
      render: (_v, row) => (
        <Button size="small" type="link" onClick={() => setActiveId(row.id)}>
          {t('common.detail')}
        </Button>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('quant.title')} · ${t('quant.experiments')}`}
        desc={t('quant.desc')}
        actions={
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-experiment">
            {t('quant.train')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('quant.experiments')} flush>
              <DataTable rowKey="id" columns={columns} dataSource={db.experiments} testId="table-experiments" onRowClick={(row) => setActiveId(row.id)} />
            </Panel>

            {active ? (
              <Panel title={`${active.name} · ${t('common.detail')}`} extra={<StatusTag status={active.status} text={t(`taskStatus.${active.status}` as never)} />}>
                <FieldGrid
                  items={[
                    { label: t('quant.trainWindow'), value: <span className="qa-mono qa-small">{active.trainStart} → {active.trainEnd}</span> },
                    { label: t('quant.validStart'), value: <span className="qa-mono qa-small">{active.validStart} → {active.validEnd}</span> },
                    { label: t('quant.testStart'), value: <span className="qa-mono qa-small">{active.testStart} → {active.testEnd}</span> },
                    { label: t('quant.purgeDays'), value: <span className="qa-mono">{active.purgeDays}</span> },
                    { label: t('quant.seed'), value: <span className="qa-mono">{active.seed}</span> },
                    { label: t('quant.artifacts'), value: <span className="qa-code">{active.artifacts ?? '—'}</span> },
                  ]}
                />
                <div className="qa-mt12">
                  <div className="qa-small qa-muted qa-mb8">{t('quant.metrics')}</div>
                  {active.metrics ? (
                    <FieldGrid
                      items={[
                        { label: t('quant.ic'), value: <span className="qa-mono">{active.metrics.ic.toFixed(4)}</span> },
                        { label: t('quant.rankIc'), value: <span className="qa-mono">{active.metrics.rankIc.toFixed(4)}</span> },
                        { label: t('quant.rmse'), value: <span className="qa-mono">{active.metrics.rmse.toFixed(4)}</span> },
                        { label: t('backtest.sharpe'), value: <span className="qa-mono">{fmtNum(active.metrics.sharpe, 2)}</span> },
                      ]}
                    />
                  ) : (
                    <div className="qa-muted qa-small">{active.status === 'failed' ? t('common.failed') : t('common.loading')}</div>
                  )}
                </div>
                <div className="qa-dim qa-small qa-mt8">
                  训练/验证/测试按时间隔离，隔离窗 {active.purgeDays} 天，禁止跨段泄漏；样本外指标不作为收益承诺。
                </div>
              </Panel>
            ) : null}
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('quant.train')}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.submit')}
        cancelText={t('common.cancel')}
        width={680}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{
            datasetId: db.datasets[0]?.id,
            model: 'LightGBM',
            label: 'forward_return_20d',
            trainStart: '2022-01-04',
            trainEnd: '2024-12-31',
            validStart: '2025-01-02',
            validEnd: '2025-12-31',
            testStart: '2026-01-05',
            testEnd: '2026-12-10',
            purgeDays: 5,
            seed: 42,
          }}
        >
          <Form.Item name="name" label={t('common.name')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-experiment-name" />
          </Form.Item>
          <div className="qa-grid-2" style={{ gap: 10 }}>
            <Form.Item name="datasetId" label={t('common.dataset')}>
              <Select options={db.datasets.map((d) => ({ value: d.id, label: d.name }))} />
            </Form.Item>
            <Form.Item name="model" label={t('quant.modelType')}>
              <Select options={['LightGBM', 'Alpha158+GBDT', 'XGBoost', 'LSTM'].map((m) => ({ value: m, label: m }))} />
            </Form.Item>
            <Form.Item name="label" label={t('quant.label')}>
              <Select options={['forward_return_5d', 'forward_return_10d', 'forward_return_20d'].map((m) => ({ value: m, label: m }))} />
            </Form.Item>
            <Form.Item name="purgeDays" label={t('quant.purgeDays')}>
              <InputNumber min={0} max={30} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="trainStart" label={t('quant.trainStart')}>
              <Input />
            </Form.Item>
            <Form.Item name="trainEnd" label={t('quant.trainEnd')}>
              <Input data-testid="input-train-end" />
            </Form.Item>
            <Form.Item name="validStart" label={t('quant.validStart')}>
              <Input />
            </Form.Item>
            <Form.Item name="validEnd" label={t('quant.validEnd')}>
              <Input />
            </Form.Item>
            <Form.Item name="testStart" label={t('quant.testStart')}>
              <Input data-testid="input-test-start" />
            </Form.Item>
            <Form.Item name="testEnd" label={t('quant.testEnd')}>
              <Input />
            </Form.Item>
            <Form.Item name="seed" label={t('quant.seed')}>
              <InputNumber style={{ width: '100%' }} />
            </Form.Item>
          </div>
          {error ? <div className="qa-small" style={{ color: 'var(--qa-danger)' }} data-testid="error-split">{error}</div> : null}
        </Form>
      </Modal>
    </>
  )
}

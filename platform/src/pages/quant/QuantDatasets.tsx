import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Form, Input, Modal, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createDataset } from '@/mock/api'
import type { QuantDataset } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtInt, fmtNum } from '@/utils/format'

export default function QuantDatasets() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const submit = async () => {
    const values = await form.validateFields()
    setBusy(true)
    try {
      await createDataset({
        name: values.name,
        snapshotId: values.snapshotId,
        universe: values.universe,
        start: values.start,
        end: values.end,
      })
      message.success(t('common.success'))
      setOpen(false)
      form.resetFields()
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<QuantDataset> = [
    { title: t('common.name'), render: (_v, row) => (
      <div>
        <div style={{ fontWeight: 600 }}>{row.name}</div>
        <div className="qa-dim" style={{ fontSize: 10.5 }}>{row.id} · {row.snapshotId}</div>
      </div>
    ) },
    { title: t('quant.universe'), width: 190, dataIndex: 'universe' },
    { title: t('quant.range'), width: 190, render: (_v, row) => <span className="qa-mono qa-small">{row.start} → {row.end}</span> },
    { title: t('quant.fields'), width: 220, render: (_v, row) => <span className="qa-small qa-dim">{row.fields.join(', ')}</span> },
    { title: t('quant.quality'), align: 'right', width: 90, render: (_v, row) => <span className={`qa-num ${row.quality >= 90 ? '' : 'down'}`}>{fmtNum(row.quality, 1)}</span> },
    { title: t('quant.rows'), align: 'right', width: 110, render: (_v, row) => <span className="qa-num">{fmtInt(row.rows)}</span> },
    { title: t('common.asOf'), width: 110, render: (_v, row) => <span className="qa-mono qa-small">{row.asOf}</span> },
    {
      title: t('common.actions'),
      width: 150,
      render: () => (
        <div className="qa-flex" style={{ gap: 4 }}>
          <Button size="small" type="link" onClick={() => navigate('/quant/factors')}>
            {t('nav.quantFactors')}
          </Button>
          <Button size="small" type="link" onClick={() => navigate('/data/snapshots')}>
            {t('nav.dataSnapshots')}
          </Button>
        </div>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('quant.title')} · ${t('quant.datasets')}`}
        desc={t('quant.desc')}
        actions={
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-dataset">
            {t('quant.newDataset')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('quant.datasets')} extra={<span className="qa-dim qa-small">{t('quant.datasetImmutable')}</span>} flush>
              <DataTable rowKey="id" columns={columns} dataSource={db.datasets} testId="table-datasets" />
            </Panel>
            <div className="qa-grid-2">
              <Panel title={t('common.hint')}>
                <ul className="qa-small qa-muted" style={{ margin: 0, paddingLeft: 16, lineHeight: 1.9 }}>
                  <li>{t('quant.datasetImmutable')}</li>
                  <li>strict 回测要求 quality ≥ 90 且历史成分股完整</li>
                  <li>缺失值按缺失展示，禁止填 0</li>
                  <li>{t('quant.missingNote')}</li>
                </ul>
              </Panel>
              <Panel title={t('data.snapshots')} flush>
                <DataTable
                  rowKey="id"
                  pagination={false}
                  testId="table-dataset-snapshots"
                  columns={[
                    { title: t('data.snapshotName'), render: (_v, row) => <span className="qa-mono qa-small">{row.name}</span> },
                    { title: t('common.asOf'), width: 100, render: (_v, row) => <span className="qa-mono qa-small">{row.asOf}</span> },
                    { title: t('quant.quality'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{fmtNum(row.quality, 1)}</span> },
                  ]}
                  dataSource={db.snapshots}
                />
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('quant.newDataset')}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical" initialValues={{ universe: '沪深 300', start: '2022-01-04', end: '2026-12-10', snapshotId: db.snapshots[0]?.id }}>
          <Form.Item name="name" label={t('quant.datasetName')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-dataset-name" />
          </Form.Item>
          <Form.Item name="snapshotId" label={t('quant.snapshot')} rules={[{ required: true }]}>
            <Select options={db.snapshots.map((s) => ({ value: s.id, label: `${s.name} · q${s.quality}` }))} />
          </Form.Item>
          <Form.Item name="universe" label={t('quant.universe')} rules={[{ required: true }]}>
            <Select options={['沪深 300', '中证 500', 'A 股全市场', '港股通子集'].map((u) => ({ value: u, label: u }))} />
          </Form.Item>
          <Form.Item name="start" label={t('quant.trainStart')} rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="end" label={t('quant.testEnd')} rules={[{ required: true }]}>
            <Input />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

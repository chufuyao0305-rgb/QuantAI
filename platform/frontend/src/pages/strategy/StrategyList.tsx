import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Form, Input, InputNumber, Modal, Select, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { CopyOutlined, PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { archiveStrategy, createStrategy, duplicateStrategy } from '@/mock/api'
import type { Strategy } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

const TEMPLATES = [
  { value: 'factor-long', label: 'factor-long' },
  { value: 'ai-screen', label: 'ai-screen' },
  { value: 'momentum', label: 'momentum' },
  { value: 'rebalance', label: 'rebalance' },
  { value: 'custom', label: 'custom' },
]

export default function StrategyList() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const submit = async () => {
    const values = await form.validateFields()
    setBusy(true)
    try {
      const id = await createStrategy({
        name: values.name,
        template: values.template,
        universe: values.universe,
        signalSource: values.signalSource,
        maxPositionPct: values.maxPositionPct,
        maxIndustryPct: values.maxIndustryPct,
        maxDrawdownPct: values.maxDrawdownPct,
        params: { topN: values.topN, rebalance: values.rebalance, weight: values.weight },
        note: values.note ?? '',
      })
      message.success(t('common.success'))
      setOpen(false)
      form.resetFields()
      navigate(`/strategies/${id}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<Strategy> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => navigate(`/strategies/${row.id}`)} data-testid={`link-strategy-${row.id}`}>
            {row.name}
          </a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.id} · {row.signalSource}
          </div>
        </div>
      ),
    },
    { title: t('strategy.template'), width: 120, render: (_v, row) => <Tag bordered={false}>{row.template}</Tag> },
    { title: t('quant.universe'), width: 150, dataIndex: 'universe' },
    {
      title: t('strategy.versions'),
      width: 110,
      render: (_v, row) => (
        <span className="qa-small">
          v{Math.max(...row.versions.map((x) => x.version))} · {row.versions.filter((v) => v.published).length} pub
        </span>
      ),
    },
    {
      title: t('common.status'),
      width: 100,
      render: (_v, row) => (
        <StatusTag
          status={row.status === 'active' ? 'active' : row.status}
          text={row.status === 'active' ? t('strategy.activeStatus') : row.status === 'draft' ? t('strategy.draftStatus') : t('strategy.archivedStatus')}
        />
      ),
    },
    {
      title: t('strategy.lastBacktest'),
      width: 120,
      render: (_v, row) =>
        row.lastBacktestId ? (
          <a className="qa-link qa-small" onClick={(e) => { e.stopPropagation(); navigate(`/backtests/${row.lastBacktestId}`) }}>
            {row.lastBacktestId}
          </a>
        ) : (
          <span className="qa-dim qa-small">—</span>
        ),
    },
    { title: t('common.updatedAt'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.updatedAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 200,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 2 }} onClick={(e) => e.stopPropagation()}>
          <Button size="small" type="link" onClick={() => navigate(`/strategies/${row.id}`)}>
            {t('common.detail')}
          </Button>
          <Button
            size="small"
            type="link"
            icon={<CopyOutlined />}
            disabled={!canRun}
            onClick={async () => {
              try {
                const id = await duplicateStrategy(row.id)
                message.success(t('common.success'))
                navigate(`/strategies/${id}`)
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
            data-testid={`button-duplicate-${row.id}`}
          >
            {t('strategy.duplicate')}
          </Button>
          <Button
            size="small"
            type="link"
            danger
            disabled={!canRun || row.status === 'archived'}
            onClick={async () => {
              try {
                await archiveStrategy(row.id)
                message.success(t('strategy.archivedStatus'))
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
          >
            {t('strategy.archive')}
          </Button>
        </div>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={t('strategy.title')}
        desc={t('strategy.desc')}
        actions={
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-strategy">
            {t('strategy.newStrategy')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <Panel title={t('strategy.list')} flush>
            <DataTable rowKey="id" columns={columns} dataSource={db.strategies} testId="table-strategies" onRowClick={(row) => navigate(`/strategies/${row.id}`)} />
          </Panel>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('strategy.newStrategy')}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        width={640}
        destroyOnClose
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={{ template: 'factor-long', universe: '沪深 300', signalSource: 'fac-1', maxPositionPct: 6, maxIndustryPct: 22, maxDrawdownPct: 18, topN: 20, rebalance: 'weekly', weight: 'equal' }}
        >
          <Form.Item name="name" label={t('common.name')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-strategy-name" />
          </Form.Item>
          <div className="qa-grid-2" style={{ gap: 10 }}>
            <Form.Item name="template" label={t('strategy.template')}>
              <Select options={TEMPLATES} />
            </Form.Item>
            <Form.Item name="universe" label={t('quant.universe')}>
              <Select options={['沪深 300', '中证 500', 'A 股全市场', '自定义候选池'].map((u) => ({ value: u, label: u }))} />
            </Form.Item>
            <Form.Item name="signalSource" label={t('strategy.signalSource')}>
              <Select options={[...db.factors.map((f) => ({ value: f.id, label: `factor ${f.name}` })), ...db.predictions.map((p) => ({ value: p.id, label: `prediction ${p.id}` }))]} />
            </Form.Item>
            <Form.Item name="rebalance" label={t('strategy.params')}>
              <Select options={[{ value: 'daily', label: t('common.day') }, { value: 'weekly', label: t('common.week') }, { value: 'monthly', label: t('common.month') }]} />
            </Form.Item>
            <Form.Item name="maxPositionPct" label={t('strategy.maxPosition')}>
              <InputNumber min={1} max={20} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="maxIndustryPct" label={t('strategy.maxIndustry')}>
              <InputNumber min={1} max={100} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="maxDrawdownPct" label={t('strategy.maxDrawdown')}>
              <InputNumber min={1} max={60} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="topN" label="topN">
              <InputNumber min={1} max={100} style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <Form.Item name="note" label={t('strategy.versionNote')}>
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

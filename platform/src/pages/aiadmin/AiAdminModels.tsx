import { useState } from 'react'
import { Alert, Button, Form, Input, InputNumber, Modal, Switch, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ExperimentOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { testModelConfig, updateModelConfig } from '@/mock/api'
import type { ModelConfig } from '@/mock/types'
import {
  AsyncBoundary,
  CostBar,
  FieldGrid,
  KpiCard,
  Mono,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtNum, fmtUsd } from '@/utils/format'

export default function AiAdminModels() {
  const { t } = useTranslation()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const [editTarget, setEditTarget] = useState<ModelConfig | null>(null)
  const [testTarget, setTestTarget] = useState<ModelConfig | null>(null)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const budgets = db.budgets.filter((b) => b.scope === 'model')
  const globalBudget = db.budgets.find((b) => b.scope === 'global')
  const usage = db.usage
  const totalCost = usage.reduce((sum, u) => sum + u.costUsd, 0)
  const totalTokens = usage.reduce((sum, u) => sum + u.tokens, 0)

  const openEdit = (row: ModelConfig) => {
    setEditTarget(row)
    form.setFieldsValue({
      displayName: row.displayName,
      model: row.model,
      baseUrl: row.baseUrl,
      timeoutSec: row.timeoutSec,
      temperature: row.temperature,
      maxTokens: row.maxTokens,
      contextWindow: row.contextWindow,
      budgetUsd: row.budgetUsd,
      allowlisted: row.allowlisted,
    })
  }

  const submitEdit = async () => {
    if (!editTarget) return
    const values = await form.validateFields()
    setBusy(true)
    try {
      await updateModelConfig(editTarget.id, values)
      message.success(t('common.success'))
      setEditTarget(null)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const confirmTest = async () => {
    if (!testTarget) return
    setBusy(true)
    try {
      const result = await testModelConfig(testTarget.id)
      message.success(result)
      setTestTarget(null)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<ModelConfig> = [
    {
      title: t('aiAdmin.modelName'),
      width: 220,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.displayName}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.model}</Mono> · {row.id}
          </div>
        </div>
      ),
    },
    { title: t('aiAdmin.provider'), width: 100, dataIndex: 'provider' },
    {
      title: t('aiAdmin.baseUrl'),
      width: 210,
      render: (_v, row) => (
        <div className="qa-small">
          <Mono>{row.baseUrl}</Mono>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.allowlisted ? t('aiAdmin.allowlisted') : `⚠ ${t('aiAdmin.allowlisted')}`}
          </div>
        </div>
      ),
    },
    { title: t('aiAdmin.timeout'), width: 80, align: 'right', render: (_v, row) => fmtNum(row.timeoutSec, 0) },
    { title: t('aiAdmin.temperature'), width: 80, align: 'right', render: (_v, row) => fmtNum(row.temperature, 2) },
    { title: t('aiAdmin.maxTokens'), width: 90, align: 'right', render: (_v, row) => fmtNum(row.maxTokens, 0) },
    { title: t('aiAdmin.contextWindow'), width: 100, align: 'right', render: (_v, row) => fmtNum(row.contextWindow, 0) },
    { title: t('aiAdmin.budget'), width: 100, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtUsd(row.budgetUsd)}</span> },
    { title: t('aiAdmin.credential'), width: 200, render: (_v, row) => <span className="qa-small qa-dim"><Mono>{row.credentialRef}</Mono></span> },
    {
      title: t('aiAdmin.status'),
      width: 90,
      render: (_v, row) => (
        <StatusTag status={row.status} text={row.status === 'active' ? t('aiAdmin.active') : t('aiAdmin.disabled')} />
      ),
    },
    {
      title: t('aiAdmin.lastTest'),
      width: 200,
      render: (_v, row) =>
        row.lastTestResult ? (
          <div className="qa-small qa-dim">
            <div>{row.lastTestResult}</div>
            <div style={{ fontSize: 10.5 }}>{fmtDateTime(row.lastTestAt, locale)}</div>
          </div>
        ) : (
          <span className="qa-dim">—</span>
        ),
    },
    {
      title: t('common.actions'),
      width: 190,
      fixed: 'right',
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 2 }}>
          <Button size="small" type="link" disabled={!canRun} onClick={() => openEdit(row)} data-testid={`button-edit-model-${row.id}`}>
            {t('common.edit')}
          </Button>
          <Button
            size="small"
            type="link"
            icon={<ExperimentOutlined />}
            disabled={!canRun}
            onClick={() => setTestTarget(row)}
            data-testid={`button-test-model-${row.id}`}
          >
            {t('aiAdmin.testConfig')}
          </Button>
          <Switch
            size="small"
            checked={row.status === 'active'}
            disabled={!canRun}
            onChange={async (checked) => {
              try {
                await updateModelConfig(row.id, { status: checked ? 'active' : 'disabled' })
                message.success(checked ? t('aiAdmin.active') : t('aiAdmin.disabled'))
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
          />
        </div>
      ),
    },
  ]

  return (
    <>
      <PageHeader title={`${t('aiAdmin.title')} · ${t('aiAdmin.models')}`} desc={t('aiAdmin.desc')} />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('aiAdmin.models')} value={db.modelConfigs.length} foot={`${t('aiAdmin.active')} ${db.modelConfigs.filter((m) => m.status === 'active').length}`} />
              <KpiCard label={t('aiAdmin.used')} value={fmtUsd(totalCost)} foot={`${fmtNum(totalTokens / 1000, 1)}K tokens`} />
              <KpiCard
                label={t('aiAdmin.budget')}
                value={fmtUsd(globalBudget?.monthlyLimitUsd ?? 0)}
                foot={globalBudget ? `${t('aiAdmin.concurrency')} ${globalBudget.concurrencyLimit}` : '—'}
              />
              <KpiCard
                label={t('aiAdmin.reserved')}
                value={fmtUsd(db.budgets.reduce((s, b) => s + b.reservedUsd, 0))}
                foot={globalBudget?.blockOnExceed ? t('aiAdmin.blockOnExceed') : '—'}
              />
            </div>

            <Panel
              title={t('aiAdmin.models')}
              flush
              extra={<span className="qa-dim qa-small">{t('aiAdmin.testCost')}</span>}
            >
              <DataTable rowKey="id" columns={columns} dataSource={db.modelConfigs} testId="table-model-configs" />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={t('aiAdmin.byModel')} flush>
                <DataTable
                  rowKey="id"
                  pagination={false}
                  testId="table-model-budget"
                  columns={[
                    {
                      title: t('aiAdmin.modelName'),
                      render: (_v, row) => {
                        const cfg = db.modelConfigs.find((m) => m.id === row.target)
                        return <span className="qa-small">{cfg?.displayName ?? row.target}</span>
                      },
                    },
                    {
                      title: t('aiAdmin.used'),
                      width: 160,
                      render: (_v, row) => <CostBar used={row.usedUsd} reserved={row.reservedUsd} limit={row.monthlyLimitUsd} />,
                    },
                  ]}
                  dataSource={budgets}
                />
              </Panel>
              <Panel title={t('common.note')}>
                <Alert
                  type="info"
                  showIcon
                  message={t('aiAdmin.tokenNote')}
                  description={
                    <ul className="qa-small qa-muted" style={{ margin: '6px 0 0', paddingLeft: 16, lineHeight: 1.9 }}>
                      <li>{t('aiAdmin.testCost')}</li>
                      <li>{t('common.estimateOnly')}</li>
                      <li>{t('precheck.budgetExceeded')}</li>
                    </ul>
                  }
                />
                <FieldGrid
                  items={[
                    { label: t('aiAdmin.concurrency'), value: globalBudget?.concurrencyLimit ?? '—' },
                    { label: t('aiAdmin.blockOnExceed'), value: globalBudget?.blockOnExceed ? t('common.yes') : t('common.no') },
                    { label: t('aiAdmin.billed'), value: `${db.usage.filter((u) => u.billed).length} / ${db.usage.length}` },
                  ]}
                />
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={Boolean(editTarget)}
        title={`${t('common.edit')} · ${editTarget?.displayName ?? ''}`}
        onCancel={() => setEditTarget(null)}
        onOk={submitEdit}
        confirmLoading={busy}
        okText={t('common.save')}
        cancelText={t('common.cancel')}
        destroyOnClose
        width={560}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="displayName" label={t('aiAdmin.modelName')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input />
          </Form.Item>
          <Form.Item name="model" label={t('aiAdmin.modelName')}>
            <Input />
          </Form.Item>
          <Form.Item name="baseUrl" label={t('aiAdmin.baseUrl')}>
            <Input />
          </Form.Item>
          <div className="qa-grid-2">
            <Form.Item name="timeoutSec" label={t('aiAdmin.timeout')}>
              <InputNumber min={1} max={600} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="temperature" label={t('aiAdmin.temperature')}>
              <InputNumber min={0} max={2} step={0.1} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="maxTokens" label={t('aiAdmin.maxTokens')}>
              <InputNumber min={256} max={128000} step={256} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="contextWindow" label={t('aiAdmin.contextWindow')}>
              <InputNumber min={1024} max={2000000} step={1024} style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <Form.Item name="budgetUsd" label={t('aiAdmin.budget')}>
            <InputNumber min={0} step={10} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="allowlisted" label={t('aiAdmin.allowlisted')} valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        open={Boolean(testTarget)}
        title={`${t('aiAdmin.testConfig')} · ${testTarget?.displayName ?? ''}`}
        onCancel={() => setTestTarget(null)}
        onOk={confirmTest}
        confirmLoading={busy}
        okText={t('common.test')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Alert type="warning" showIcon message={t('aiAdmin.testCost')} data-testid="alert-test-cost" />
        <div className="qa-small qa-muted" style={{ marginTop: 10 }}>
          {t('common.budgetEstimate')}: <Mono>{fmtUsd(testTarget?.budgetUsd ?? 0)}</Mono> · {t('common.unsupported')}
        </div>
        <div className="qa-small qa-dim" style={{ marginTop: 6 }}>
          <Mono>{testTarget?.baseUrl}</Mono>
        </div>
      </Modal>
    </>
  )
}

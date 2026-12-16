import { useMemo, useState } from 'react'
import { Alert, Button, Form, InputNumber, Modal, Switch, Tabs, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { updateBudget } from '@/mock/api'
import type { Budget, UsageRecord } from '@/mock/types'
import {
  AsyncBoundary,
  CostBar,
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
import { fmtDateTime, fmtInt, fmtNum, fmtUsd } from '@/utils/format'

interface AggregateRow {
  key: string
  label: string
  calls: number
  tokens: number
  cost: number
}

export default function AiAdminUsage() {
  const { t } = useTranslation()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const [editTarget, setEditTarget] = useState<Budget | null>(null)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const usage = db.usage
  const totalCost = usage.reduce((s, u) => s + u.costUsd, 0)
  const totalTokens = usage.reduce((s, u) => s + u.tokens, 0)
  const billedCost = usage.filter((u) => u.billed).reduce((s, u) => s + u.costUsd, 0)

  const aggregate = (field: 'model' | 'userId' | 'taskId'): AggregateRow[] => {
    const map = new Map<string, AggregateRow>()
    usage.forEach((u) => {
      const key = field === 'model' ? u.model : field === 'userId' ? u.userId : u.taskId
      const label =
        field === 'userId'
          ? (db.members.find((m) => m.id === u.userId)?.name ?? u.userId)
          : field === 'taskId'
            ? locale === 'zh-CN'
              ? (db.tasks.find((k) => k.id === u.taskId)?.titleZh ?? u.taskId)
              : (db.tasks.find((k) => k.id === u.taskId)?.titleEn ?? u.taskId)
            : u.model
      const prev = map.get(key) ?? { key, label, calls: 0, tokens: 0, cost: 0 }
      map.set(key, { ...prev, calls: prev.calls + 1, tokens: prev.tokens + u.tokens, cost: prev.cost + u.costUsd })
    })
    return [...map.values()].sort((a, b) => b.cost - a.cost)
  }

  const modelAgg = useMemo(() => aggregate('model'), [usage, locale])
  const userAgg = useMemo(() => aggregate('userId'), [usage, locale])
  const taskAgg = useMemo(() => aggregate('taskId'), [usage, locale])

  const openEdit = (budget: Budget) => {
    setEditTarget(budget)
    form.setFieldsValue({
      monthlyLimitUsd: budget.monthlyLimitUsd,
      concurrencyLimit: budget.concurrencyLimit,
      blockOnExceed: budget.blockOnExceed,
    })
  }

  const submitEdit = async () => {
    if (!editTarget) return
    const values = await form.validateFields()
    setBusy(true)
    try {
      await updateBudget(editTarget.id, values)
      message.success(t('common.success'))
      setEditTarget(null)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const usageColumns: ColumnsType<UsageRecord> = [
    { title: t('common.time'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.at, locale)}</span> },
    { title: t('aiAdmin.modelName'), width: 180, render: (_v, row) => <span className="qa-small"><Mono>{row.model}</Mono></span> },
    {
      title: t('common.task'),
      width: 240,
      render: (_v, row) => (
        <span className="qa-small qa-clamp2">
          {locale === 'zh-CN'
            ? (db.tasks.find((k) => k.id === row.taskId)?.titleZh ?? row.taskId)
            : (db.tasks.find((k) => k.id === row.taskId)?.titleEn ?? row.taskId)}
        </span>
      ),
    },
    {
      title: t('common.owner'),
      width: 110,
      render: (_v, row) => <span className="qa-small">{db.members.find((m) => m.id === row.userId)?.name ?? row.userId}</span>,
    },
    { title: 'Tokens', width: 100, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtInt(row.tokens)}</span> },
    { title: t('common.cost'), width: 100, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtUsd(row.costUsd, 3)}</span> },
    {
      title: t('aiAdmin.billed'),
      width: 90,
      render: (_v, row) => (
        <StatusTag status={row.billed ? 'succeeded' : 'queued'} text={row.billed ? t('aiAdmin.billed') : t('aiAdmin.notBilled')} />
      ),
    },
  ]

  const aggColumns: ColumnsType<AggregateRow> = [
    { title: t('common.name'), render: (_v, row) => <span className="qa-small">{row.label}</span> },
    { title: t('common.count'), width: 80, align: 'right', render: (_v, row) => fmtInt(row.calls) },
    { title: 'Tokens', width: 110, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtInt(row.tokens)}</span> },
    { title: t('common.cost'), width: 110, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtUsd(row.cost, 3)}</span> },
    {
      title: t('common.weight'),
      width: 140,
      render: (_v, row) => <CostBar used={row.cost} reserved={0} limit={Math.max(totalCost, 1)} />,
    },
  ]

  return (
    <>
      <PageHeader title={`${t('aiAdmin.title')} · ${t('aiAdmin.usage')}`} desc={t('aiAdmin.desc')} />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('aiAdmin.used')} value={fmtUsd(totalCost)} foot={`${usage.length} ${t('common.count')}`} />
              <KpiCard label={t('aiAdmin.billed')} value={fmtUsd(billedCost)} foot={t('aiAdmin.notBilled')} />
              <KpiCard label="Tokens" value={fmtNum(totalTokens / 1000, 1) + 'K'} foot={t('aiAdmin.tokenNote')} />
              <KpiCard label={t('aiAdmin.reserved')} value={fmtUsd(db.budgets.reduce((s, b) => s + b.reservedUsd, 0))} foot={t('common.estimateOnly')} />
            </div>

            <Panel title={t('aiAdmin.usage')} flush extra={<span className="qa-dim qa-small">{t('aiAdmin.tokenNote')}</span>}>
              <Tabs
                size="small"
                style={{ padding: '0 10px' }}
                items={[
                  {
                    key: 'by-model',
                    label: t('aiAdmin.byModel'),
                    children: <DataTable rowKey="key" columns={aggColumns} dataSource={modelAgg} pagination={false} testId="table-usage-model" />,
                  },
                  {
                    key: 'by-user',
                    label: t('aiAdmin.byUser'),
                    children: <DataTable rowKey="key" columns={aggColumns} dataSource={userAgg} pagination={false} testId="table-usage-user" />,
                  },
                  {
                    key: 'by-task',
                    label: t('aiAdmin.byTask'),
                    children: <DataTable rowKey="key" columns={aggColumns} dataSource={taskAgg} pagination={false} testId="table-usage-task" />,
                  },
                ]}
              />
            </Panel>

            <Panel title={t('aiAdmin.budget')} flush>
              <DataTable
                rowKey="id"
                testId="table-budgets"
                columns={[
                  { title: t('common.scope'), width: 120, render: (_v, row) => <Mono>{row.scope}</Mono> },
                  {
                    title: t('common.name'),
                    width: 180,
                    render: (_v, row) => {
                      if (row.scope === 'model') return db.modelConfigs.find((m) => m.id === row.target)?.displayName ?? row.target
                      if (row.scope === 'user') return db.members.find((m) => m.id === row.target)?.name ?? row.target
                      return t('common.all')
                    },
                  },
                  {
                    title: t('aiAdmin.used'),
                    width: 220,
                    render: (_v, row) => <CostBar used={row.usedUsd} reserved={row.reservedUsd} limit={row.monthlyLimitUsd} />,
                  },
                  { title: t('aiAdmin.concurrency'), width: 100, align: 'right', render: (_v, row) => fmtInt(row.concurrencyLimit) },
                  {
                    title: t('aiAdmin.blockOnExceed'),
                    width: 130,
                    render: (_v, row) => <StatusTag status={row.blockOnExceed ? 'success' : 'neutral'} text={row.blockOnExceed ? t('common.on') : t('common.off')} />,
                  },
                  {
                    title: t('common.actions'),
                    width: 110,
                    render: (_v, row) => (
                      <Button size="small" type="link" disabled={!canRun} onClick={() => openEdit(row)} data-testid={`button-edit-budget-${row.id}`}>
                        {t('aiAdmin.editBudget')}
                      </Button>
                    ),
                  },
                ]}
                dataSource={db.budgets}
              />
            </Panel>

            <Alert
              type="info"
              showIcon
              message={t('aiAdmin.tokenNote')}
              description={<span className="qa-small">{t('common.estimateOnly')} · {t('common.unsupported')}</span>}
            />

            <Panel title={t('aiAdmin.byTask')} flush>
              <DataTable rowKey="id" columns={usageColumns} dataSource={usage} testId="table-usage-detail" />
            </Panel>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={Boolean(editTarget)}
        title={t('aiAdmin.editBudget')}
        onCancel={() => setEditTarget(null)}
        onOk={submitEdit}
        confirmLoading={busy}
        okText={t('common.save')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item name="monthlyLimitUsd" label={t('aiAdmin.budget')}>
            <InputNumber min={0} step={10} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="concurrencyLimit" label={t('aiAdmin.concurrency')}>
            <InputNumber min={1} max={32} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="blockOnExceed" label={t('aiAdmin.blockOnExceed')} valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

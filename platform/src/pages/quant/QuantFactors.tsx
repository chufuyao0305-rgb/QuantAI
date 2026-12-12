import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Form, Input, Modal, Select, Switch, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createFactor, evaluateFactor } from '@/mock/api'
import type { Factor } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { EChart, useChartColors } from '@/components/charts'
import { fmtNum, fmtPct } from '@/utils/format'

const OPERATORS = ['ts_mean', 'ts_std', 'ts_delta', 'ts_zscore', 'rank', 'corr', 'delay']

export default function QuantFactors() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const colors = useChartColors()
  const [activeId, setActiveId] = useState(db.factors[0]?.id ?? '')
  const [createOpen, setCreateOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const active = db.factors.find((f) => f.id === activeId) ?? db.factors[0]
  const evaluations = db.factorEvaluations.filter((e) => e.factorId === active?.id)
  const latest = evaluations[0]

  const quantileOption = useMemo(() => {
    const data = latest?.quantileReturns ?? []
    return {
      grid: { left: 8, right: 12, top: 20, bottom: 8, containLabel: true },
      tooltip: { trigger: 'axis' as const },
      xAxis: {
        type: 'category' as const,
        data: data.map((_, i) => `Q${i + 1}`),
        axisLine: { lineStyle: { color: colors.grid } },
        axisLabel: { color: colors.textDim, fontSize: 10 },
      },
      yAxis: { type: 'value' as const, splitLine: { lineStyle: { color: colors.grid } }, axisLabel: { color: colors.textDim, fontSize: 10, formatter: '{value}%' } },
      series: [
        {
          type: 'bar' as const,
          barWidth: 18,
          data: data.map((v) => ({ value: v, itemStyle: { color: v >= 0 ? colors.up : colors.down } })),
          label: { show: true, position: 'top' as const, fontSize: 9, color: colors.textDim, formatter: '{c}' },
        },
      ],
    }
  }, [latest, colors])

  const columns: ColumnsType<Factor> = [
    { title: t('common.name'), render: (_v, row) => (
      <div>
        <a className="qa-link" onClick={() => setActiveId(row.id)}>{row.name}</a>
        <div className="qa-dim" style={{ fontSize: 10.5 }}>{row.id} · v{row.version}</div>
      </div>
    ) },
    { title: t('quant.expression'), width: 240, render: (_v, row) => <span className="qa-code">{row.expression}</span> },
    { title: t('quant.frequency'), width: 80, render: (_v, row) => <Tag bordered={false}>{t(`common.${row.frequency}` as never)}</Tag> },
    { title: t('quant.ic'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.ic.toFixed(4)}</span> },
    { title: t('quant.icir'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{fmtNum(row.icir, 2)}</span> },
    { title: t('quant.missingRate'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{fmtPct(row.missingRate, 1, false)}</span> },
    { title: t('quant.industryNeutral'), width: 100, render: (_v, row) => <StatusTag status={row.industryNeutral ? 'enabled' : 'disabled'} text={row.industryNeutral ? t('common.on') : t('common.off')} /> },
    {
      title: t('common.actions'),
      width: 130,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 4 }}>
          <Button size="small" type="link" onClick={() => setActiveId(row.id)}>
            {t('common.detail')}
          </Button>
          <Button
            size="small"
            type="link"
            disabled={!canRun}
            onClick={async () => {
              try {
                await evaluateFactor(row.id)
                message.success(t('common.success'))
                navigate('/tasks')
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
            data-testid={`button-evaluate-${row.id}`}
          >
            {t('quant.evaluate')}
          </Button>
        </div>
      ),
    },
  ]

  const submit = async () => {
    const values = await form.validateFields()
    if (!OPERATORS.some((op) => values.expression.includes(op))) {
      message.error(t('quant.expressionHint'))
      return
    }
    setBusy(true)
    try {
      await createFactor({
        name: values.name,
        expression: values.expression,
        datasetId: values.datasetId,
        frequency: values.frequency,
        industryNeutral: Boolean(values.industryNeutral),
      })
      message.success(t('common.success'))
      setCreateOpen(false)
      form.resetFields()
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title={`${t('quant.title')} · ${t('quant.factors')}`}
        desc={t('quant.desc')}
        actions={
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setCreateOpen(true)} data-testid="button-new-factor">
            {t('quant.newFactor')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('quant.factors')} flush extra={<span className="qa-dim qa-small">{t('quant.missingNote')}</span>}>
              <DataTable rowKey="id" columns={columns} dataSource={db.factors} testId="table-factors" onRowClick={(row) => setActiveId(row.id)} />
            </Panel>

            {active ? (
              <div className="qa-grid-2">
                <Panel
                  title={`${active.name} · ${t('quant.factorDetail')}`}
                  extra={
                    <Button
                      size="small"
                      icon={<ThunderboltOutlined />}
                      disabled={!canRun}
                      onClick={async () => {
                        try {
                          await evaluateFactor(active.id)
                          message.success(t('common.success'))
                          navigate('/tasks')
                        } catch (error) {
                          message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                        }
                      }}
                      data-testid="button-evaluate-active"
                    >
                      {t('quant.evaluate')}
                    </Button>
                  }
                >
                  <FieldGrid
                    items={[
                      { label: t('quant.expression'), value: <span className="qa-code">{active.expression}</span> },
                      { label: t('common.dataset'), value: <span className="qa-mono">{active.datasetId}</span> },
                      { label: t('quant.coverage'), value: <span className="qa-mono">{fmtPct(active.coverage * 100, 1, false)}</span> },
                      { label: t('quant.turnoverLabel'), value: <span className="qa-mono">{fmtNum(active.turnover, 2)}</span> },
                      { label: t('quant.ic'), value: <span className="qa-mono">{active.ic.toFixed(4)}</span> },
                      { label: t('quant.icir'), value: <span className="qa-mono">{fmtNum(active.icir, 2)}</span> },
                    ]}
                  />
                  <div className="qa-mt12">
                    <div className="qa-small qa-muted qa-mb8">{t('quant.evaluationHistory')}</div>
                    <DataTable
                      rowKey="id"
                      pagination={false}
                      testId="table-factor-evaluations"
                      columns={[
                        { title: t('common.code'), width: 70, render: (_v, row) => row.id },
                        { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} /> },
                        { title: t('quant.ic'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.ic ? row.ic.toFixed(4) : '—'}</span> },
                        { title: t('quant.icir'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{row.icir ? fmtNum(row.icir, 2) : '—'}</span> },
                        { title: t('quant.topDecile'), align: 'right', width: 110, render: (_v, row) => <span className="qa-num">{row.topDecileExcess ? fmtPct(row.topDecileExcess, 2) : '—'}</span> },
                      ]}
                      dataSource={evaluations}
                    />
                  </div>
                </Panel>

                <Panel title={t('quant.quantile')} extra={<span className="qa-dim qa-small">{latest?.sampleStart} → {latest?.sampleEnd}</span>}>
                  {latest?.quantileReturns.length ? (
                    <>
                      <EChart option={quantileOption} height={220} testId="chart-quantile" />
                      <div className="qa-chart-foot">
                        <span>Q1 → Q10 {locale === 'zh-CN' ? '分层年化超额' : 'quantile annualized excess'}</span>
                        <span>{t('common.demo')}</span>
                      </div>
                    </>
                  ) : (
                    <div className="qa-muted qa-small">{t('common.empty')}</div>
                  )}
                </Panel>
              </div>
            ) : null}
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={createOpen}
        title={t('quant.newFactor')}
        onCancel={() => setCreateOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical" initialValues={{ frequency: 'daily', datasetId: db.datasets[0]?.id, industryNeutral: true }}>
          <Form.Item name="name" label={t('common.name')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-factor-name" />
          </Form.Item>
          <Form.Item name="expression" label={t('quant.expression')} extra={t('quant.expressionHint')} rules={[{ required: true }]}>
            <Input placeholder="ts_mean(close / delay(close, 20) - 1, 5)" data-testid="input-factor-expression" />
          </Form.Item>
          <Form.Item name="datasetId" label={t('common.dataset')} rules={[{ required: true }]}>
            <Select options={db.datasets.map((d) => ({ value: d.id, label: `${d.name} (${d.id})` }))} />
          </Form.Item>
          <Form.Item name="frequency" label={t('quant.frequency')}>
            <Select options={[{ value: 'daily', label: t('common.day') }, { value: 'weekly', label: t('common.week') }]} />
          </Form.Item>
          <Form.Item name="industryNeutral" label={t('quant.industryNeutral')} valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button, Checkbox, Form, Input, InputNumber, Modal, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { addStrategyVersion, publishStrategyVersion } from '@/mock/api'
import type { StrategyVersion } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

export default function StrategyDetail() {
  const { t } = useTranslation()
  const { strategyId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([strategyId])
  const { canRun } = usePermission()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null)

  const strategy = db.strategies.find((s) => s.id === strategyId)
  const versions = useMemo(() => (strategy ? [...strategy.versions].sort((a, b) => b.version - a.version) : []), [strategy])
  const latestPublished = versions.find((v) => v.published)

  if (!strategy) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.strategyMissing')} · {strategyId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/strategies')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  const submit = async () => {
    const values = await form.validateFields()
    setBusy(true)
    try {
      const version = await addStrategyVersion(strategy.id, {
        note: values.note,
        params: { topN: values.topN, rebalance: values.rebalance, weight: values.weight, maxDrawdown: values.maxDrawdown },
        publish: Boolean(values.publish),
      })
      message.success(`v${version}`)
      setOpen(false)
      form.resetFields()
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<StrategyVersion> = [
    { title: t('common.version'), width: 80, render: (_v, row) => <span className="qa-mono">v{row.version}</span> },
    {
      title: t('strategy.published'),
      width: 110,
      render: (_v, row) => <StatusTag status={row.published ? 'published' : 'draft'} text={row.published ? t('strategy.published') : t('strategy.unpublished')} />,
    },
    { title: t('strategy.versionNote'), render: (_v, row) => <span className="qa-small">{locale === 'zh-CN' ? row.noteZh : row.noteEn}</span> },
    {
      title: t('strategy.params'),
      width: 320,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 3, flexWrap: 'wrap' }}>
          {Object.entries(row.params).map(([k, v]) => (
            <span key={k} className="qa-code">
              {k}={String(v)}
            </span>
          ))}
        </div>
      ),
    },
    { title: t('strategy.changedBy'), width: 110, dataIndex: 'changedBy' },
    { title: t('common.createdAt'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 230,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 2 }} onClick={(e) => e.stopPropagation()}>
          <Button
            size="small"
            type="link"
            icon={<PlayCircleOutlined />}
            disabled={!canRun || !row.published}
            onClick={() => navigate(`/backtests/new?strategyId=${strategy.id}&version=${row.version}`)}
            data-testid={`button-backtest-v${row.version}`}
          >
            {t('strategy.runBacktest')}
          </Button>
          {!row.published ? (
            <Button
              size="small"
              type="link"
              disabled={!canRun}
              onClick={async () => {
                try {
                  await publishStrategyVersion(strategy.id, row.version)
                  message.success(t('strategy.published'))
                } catch (error) {
                  message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                }
              }}
              data-testid={`button-publish-v${row.version}`}
            >
              {t('strategy.publish')}
            </Button>
          ) : (
            <span className="qa-small qa-dim">{t('strategy.readOnlyPublished')}</span>
          )}
        </div>
      ),
    },
  ]

  const lastBacktest = db.backtests.find((b) => b.id === strategy.lastBacktestId)
  const active = versions.find((v) => v.version === selectedVersion) ?? latestPublished ?? versions[0]

  return (
    <>
      <PageHeader
        title={`${t('strategy.title')} · ${strategy.name}`}
        desc={t('strategy.desc')}
        actions={
          <>
            <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-version">
              {t('strategy.newVersion')}
            </Button>
            <Button size="small" onClick={() => navigate('/strategies')}>
              {t('common.back')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('strategy.template'), value: <span className="qa-mono">{strategy.template}</span> },
                  { label: t('strategy.signalSource'), value: <span className="qa-mono">{strategy.signalSource}</span> },
                  { label: t('quant.universe'), value: strategy.universe },
                  {
                    label: t('common.status'),
                    value: (
                      <StatusTag
                        status={strategy.status === 'active' ? 'active' : strategy.status}
                        text={strategy.status === 'active' ? t('strategy.activeStatus') : strategy.status === 'draft' ? t('strategy.draftStatus') : t('strategy.archivedStatus')}
                      />
                    ),
                  },
                  { label: t('strategy.maxPosition'), value: <span className="qa-mono">{strategy.riskConstraints.maxPositionPct}%</span> },
                  { label: t('strategy.maxIndustry'), value: <span className="qa-mono">{strategy.riskConstraints.maxIndustryPct}%</span> },
                  { label: t('strategy.maxDrawdown'), value: <span className="qa-mono">{strategy.riskConstraints.maxDrawdownPct}%</span> },
                  {
                    label: t('strategy.lastBacktest'),
                    value: lastBacktest ? (
                      <a className="qa-link" onClick={() => navigate(`/backtests/${lastBacktest.id}`)}>
                        {lastBacktest.id}
                      </a>
                    ) : (
                      '—'
                    ),
                  },
                ]}
              />
            </Panel>

            <Panel title={t('strategy.versionHistory')} flush extra={<span className="qa-dim qa-small">{t('strategy.readOnlyPublished')}</span>}>
              <DataTable
                rowKey="version"
                columns={columns}
                dataSource={versions}
                pagination={false}
                testId="table-strategy-versions"
                onRowClick={(row) => setSelectedVersion(row.version)}
                rowClassName={(row) => (row.version === active?.version ? 'qa-row-selected' : '')}
              />
            </Panel>

            {active ? (
              <Panel title={`v${active.version} · ${t('strategy.params')}`} extra={<StatusTag status={active.published ? 'published' : 'draft'} text={active.published ? t('strategy.published') : t('strategy.unpublished')} />}>
                <FieldGrid items={Object.entries(active.params).map(([k, v]) => ({ label: k, value: <span className="qa-mono">{String(v)}</span> }))} />
                <div className="qa-dim qa-small qa-mt8">{locale === 'zh-CN' ? active.noteZh : active.noteEn}</div>
              </Panel>
            ) : null}
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('strategy.newVersion')}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical" initialValues={{ topN: 20, rebalance: 'weekly', weight: 'equal', maxDrawdown: strategy.riskConstraints.maxDrawdownPct, publish: false }}>
          <Form.Item name="note" label={t('strategy.versionNote')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input.TextArea rows={2} data-testid="input-version-note" />
          </Form.Item>
          <div className="qa-grid-2" style={{ gap: 10 }}>
            <Form.Item name="topN" label="topN">
              <InputNumber min={1} max={100} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item name="rebalance" label="rebalance">
              <Select options={[{ value: 'daily', label: t('common.day') }, { value: 'weekly', label: t('common.week') }, { value: 'monthly', label: t('common.month') }]} />
            </Form.Item>
            <Form.Item name="weight" label="weight">
              <Select options={[{ value: 'equal', label: 'equal' }, { value: 'score', label: 'score' }]} />
            </Form.Item>
            <Form.Item name="maxDrawdown" label={t('strategy.maxDrawdown')}>
              <InputNumber min={1} max={60} style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <Form.Item name="publish" valuePropName="checked">
            <Checkbox>{t('strategy.publish')}</Checkbox>
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

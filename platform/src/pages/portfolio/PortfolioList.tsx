import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Form, Input, Modal, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createPortfolio } from '@/mock/api'
import type { Portfolio } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtCompact, fmtDateTime, fmtNum, fmtPct } from '@/utils/format'

export default function PortfolioList() {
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
    const picks: string[] = values.instruments ?? []
    if (picks.length === 0) {
      message.warning(t('common.pleaseSelect'))
      return
    }
    const weight = Number((100 / picks.length).toFixed(2))
    setBusy(true)
    try {
      const id = await createPortfolio({
        name: values.name,
        benchmark: values.benchmark,
        riskLevel: values.riskLevel,
        targets: picks.map((instrumentId) => ({ instrumentId, weight })),
      })
      message.success(t('common.success'))
      setOpen(false)
      form.resetFields()
      navigate(`/portfolios/${id}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<Portfolio> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => navigate(`/portfolios/${row.id}`)} data-testid={`link-portfolio-${row.id}`}>
            {row.name}
          </a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.id} · {row.positions.length} positions
          </div>
        </div>
      ),
    },
    { title: t('common.benchmark'), width: 110, dataIndex: 'benchmark' },
    { title: t('common.nav'), align: 'right', width: 120, render: (_v, row) => <span className="qa-num">{fmtCompact(row.nav)}</span> },
    { title: t('common.cash'), align: 'right', width: 110, render: (_v, row) => <span className="qa-num">{fmtCompact(row.cash)}</span> },
    {
      title: t('portfolio.risk'),
      width: 100,
      render: (_v, row) => (
        <StatusTag
          status={row.riskLevel}
          text={row.riskLevel === 'low' ? t('portfolio.riskLevelLow') : row.riskLevel === 'mid' ? t('portfolio.riskLevelMid') : t('portfolio.riskLevelHigh')}
        />
      ),
    },
    { title: t('common.updatedAt'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.updatedAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 190,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 2 }} onClick={(e) => e.stopPropagation()}>
          <Button size="small" type="link" onClick={() => navigate(`/portfolios/${row.id}`)}>
            {t('common.detail')}
          </Button>
          <Button size="small" type="link" onClick={() => navigate(`/portfolios/${row.id}/rebalance`)} data-testid={`button-rebalance-${row.id}`}>
            {t('portfolio.rebalance')}
          </Button>
        </div>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={t('portfolio.title')}
        desc={t('portfolio.desc')}
        actions={
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-portfolio">
            {t('portfolio.newPortfolio')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('portfolio.list')} flush>
              <DataTable rowKey="id" columns={columns} dataSource={db.portfolios} testId="table-portfolios" onRowClick={(row) => navigate(`/portfolios/${row.id}`)} />
            </Panel>
            <div className="qa-grid-2">
              {db.portfolios.map((p) => (
                <Panel key={p.id} title={`${p.name} · ${t('portfolio.exposure')}`}>
                  <DataTable
                    rowKey="instrumentId"
                    pagination={false}
                    testId={`table-exposure-${p.id}`}
                    columns={[
                      {
                        title: t('common.name'),
                        render: (_v, row) => {
                          const ins = db.instruments.find((i) => i.id === row.instrumentId)
                          return <span className="qa-small">{ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : row.instrumentId}</span>
                        },
                      },
                      { title: t('common.weight'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{fmtPct(row.weight, 2, false)}</span> },
                      { title: t('common.market'), width: 80, render: (_v, row) => <span className="qa-small qa-dim">{row.market}</span> },
                    ]}
                    dataSource={
                      p.positions.length
                        ? p.positions
                        : [{ instrumentId: 'none', qty: 0, avgCost: 0, marketValue: 0, weight: 0, market: 'CN' as const }]
                    }
                  />
                  <div className="qa-dim qa-small qa-mt8">
                    NAV {fmtNum(p.nav, 0)} · cash {fmtNum(p.cash, 0)} · {t('common.benchmark')} {p.benchmark}
                  </div>
                </Panel>
              ))}
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('portfolio.newPortfolio')}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical" initialValues={{ benchmark: '000300.SH', riskLevel: 'mid', instruments: ['CN:600036', 'CN:300750'] }}>
          <Form.Item name="name" label={t('portfolio.name')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-portfolio-name" />
          </Form.Item>
          <Form.Item name="benchmark" label={t('common.benchmark')}>
            <Select options={['000300.SH', '000905.SH', '000852.SH'].map((b) => ({ value: b, label: b }))} />
          </Form.Item>
          <Form.Item name="riskLevel" label={t('portfolio.risk')}>
            <Select
              options={[
                { value: 'low', label: t('portfolio.riskLevelLow') },
                { value: 'mid', label: t('portfolio.riskLevelMid') },
                { value: 'high', label: t('portfolio.riskLevelHigh') },
              ]}
            />
          </Form.Item>
          <Form.Item name="instruments" label={t('common.targets')} extra={t('portfolio.weightSumError')}>
            <Select
              mode="multiple"
              options={db.instruments.map((i) => ({ value: i.id, label: `${locale === 'zh-CN' ? i.nameZh : i.nameEn} (${i.symbol})` }))}
              data-testid="select-portfolio-instruments"
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button, Form, Input, InputNumber, Modal, Select, message, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createPaperAccount, placePaperOrder } from '@/mock/api'
import type { PaperAccount } from '@/mock/types'
import { AsyncBoundary, KpiCard, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtCompact, fmtNum, signedClass } from '@/utils/format'

export default function PaperAccounts() {
  const { t } = useTranslation()
  const { accountId } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([accountId])
  const { canRun } = usePermission()
  const [createOpen, setCreateOpen] = useState(false)
  const [orderOpen, setOrderOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [createForm] = Form.useForm()
  const [orderForm] = Form.useForm()

  const account = accountId ? db.paperAccounts.find((a) => a.id === accountId) : db.paperAccounts[0]
  const orders = db.paperOrders.filter((o) => o.accountId === account?.id)
  const ledger = db.ledger.filter((l) => l.accountId === account?.id)

  const marketValue = (account?.positions ?? []).reduce((sum, pos) => {
    const quote = db.quotes.find((q) => q.instrumentId === pos.instrumentId)
    return sum + (quote?.price ?? 0) * pos.qty
  }, 0)
  const equity = (account?.cash ?? 0) + marketValue

  const createAccount = async () => {
    const values = await createForm.validateFields()
    setBusy(true)
    try {
      const id = await createPaperAccount(values.name, Number(values.initialCash))
      message.success(t('common.success'))
      setCreateOpen(false)
      createForm.resetFields()
      navigate(`/paper/accounts/${id}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const submitOrder = async () => {
    if (!account) return
    const values = await orderForm.validateFields()
    setBusy(true)
    try {
      const result = await placePaperOrder({
        accountId: account.id,
        instrumentId: values.instrumentId,
        side: values.side,
        qty: Number(values.qty),
        orderType: values.orderType,
        limitPrice: values.limitPrice ? Number(values.limitPrice) : undefined,
      })
      if (result.status === 'rejected') {
        message.error(`${t('paper.orderRejected')}: ${result.rejectCode}`)
      } else {
        message.success(t('paper.orderPlaced'))
      }
      setOrderOpen(false)
      orderForm.resetFields()
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const accountColumns: ColumnsType<PaperAccount> = [
    {
      title: t('paper.accounts'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => navigate(`/paper/accounts/${row.id}`)} data-testid={`link-account-${row.id}`}>
            {row.name}
          </a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>{row.id} · {row.currency}</div>
        </div>
      ),
    },
    { title: t('paper.available'), align: 'right', width: 120, render: (_v, row) => <span className="qa-num">{fmtCompact(row.cash)}</span> },
    { title: t('paper.frozen'), align: 'right', width: 110, render: (_v, row) => <span className="qa-num">{fmtCompact(row.frozenCash)}</span> },
    { title: t('common.positions'), align: 'right', width: 100, render: (_v, row) => row.positions.length },
    { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status === 'active' ? 'active' : 'archived'} text={row.status} /> },
  ]

  const positionColumns = [
    {
      title: t('common.name'),
      render: (_v: unknown, row: PaperAccount['positions'][number]) => {
        const ins = db.instruments.find((i) => i.id === row.instrumentId)
        return <a className="qa-link" onClick={() => navigate(`/stocks/${row.instrumentId}`)}>{ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : row.instrumentId}</a>
      },
    },
    { title: t('paper.qty'), align: 'right' as const, width: 90, render: (_v: unknown, row: PaperAccount['positions'][number]) => <span className="qa-num">{fmtNum(row.qty, 0)}</span> },
    { title: t('paper.availableQty'), align: 'right' as const, width: 100, render: (_v: unknown, row: PaperAccount['positions'][number]) => <span className="qa-num">{fmtNum(row.availableQty, 0)}</span> },
    { title: t('stock.avgCost'), align: 'right' as const, width: 100, render: (_v: unknown, row: PaperAccount['positions'][number]) => <span className="qa-num">{fmtNum(row.avgCost, 2)}</span> },
    {
      title: t('common.price'),
      align: 'right' as const,
      width: 110,
      render: (_v: unknown, row: PaperAccount['positions'][number]) => {
        const quote = db.quotes.find((q) => q.instrumentId === row.instrumentId)
        const pnl = quote ? (quote.price - row.avgCost) * row.qty : 0
        return <span className={`qa-num ${signedClass(pnl)}`}>{quote ? fmtNum(quote.price, 2) : '—'}</span>
      },
    },
    {
      title: t('stock.settlement'),
      width: 120,
      render: (_v: unknown, row: PaperAccount['positions'][number]) => <span className="qa-mono qa-small">{row.settlementDate}</span>,
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('paper.title')} · ${t('paper.accounts')}`}
        desc={t('paper.desc')}
        actions={
          <>
            <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setCreateOpen(true)} data-testid="button-new-account">
              {t('paper.newAccount')}
            </Button>
            <Button size="small" disabled={!canRun || !account} onClick={() => setOrderOpen(true)} data-testid="button-place-order">
              {t('paper.placeOrder')}
            </Button>
            <Button size="small" onClick={() => navigate('/paper/orders')}>
              {t('paper.orders')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('paper.accounts')} flush>
              <DataTable rowKey="id" columns={accountColumns} dataSource={db.paperAccounts} pagination={false} testId="table-accounts" />
            </Panel>

            {account ? (
              <>
                <div className="qa-kpi-row">
                  <KpiCard label={t('paper.equity')} value={fmtCompact(equity)} foot={`${t('common.demo')} · ${account.currency}`} testId="kpi-equity" />
                  <KpiCard label={t('paper.available')} value={fmtCompact(account.cash)} foot={`${t('paper.frozen')} ${fmtCompact(account.frozenCash)}`} />
                  <KpiCard label={t('common.positions')} value={account.positions.length} foot={`${t('common.amount')} ${fmtCompact(marketValue)}`} />
                  <KpiCard label={t('paper.initialCash')} value={fmtCompact(account.initialCash)} foot={`${t('common.updatedAt')} ${account.createdAt.slice(0, 10)}`} />
                </div>

                <Panel title={`${account.name} · ${t('common.positions')}`} flush extra={<span className="qa-dim qa-small">{t('paper.t1Hint')}</span>}>
                  {account.positions.length ? (
                    <DataTable rowKey="instrumentId" columns={positionColumns} dataSource={account.positions} pagination={false} testId="table-account-positions" />
                  ) : (
                    <div className="qa-dim qa-small" style={{ padding: 16 }} data-testid="state-empty">{t('portfolio.noPositions')}</div>
                  )}
                </Panel>

                <div className="qa-grid-2">
                  <Panel title={t('paper.orders')} flush>
                    <DataTable
                      rowKey="id"
                      pagination={false}
                      testId="table-account-orders"
                      columns={[
                        { title: t('common.time'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{row.createdAt.slice(0, 16).replace('T', ' ')}</span> },
                        {
                          title: t('common.name'),
                          render: (_v, row) => {
                            const ins = db.instruments.find((i) => i.id === row.instrumentId)
                            return <span className="qa-small">{ins?.symbol ?? row.instrumentId}</span>
                          },
                        },
                        { title: t('paper.side'), width: 70, render: (_v, row) => <Tag color={row.side === 'buy' ? 'red' : 'green'} bordered={false}>{row.side}</Tag> },
                        { title: t('paper.qty'), align: 'right', width: 80, render: (_v, row) => <span className="qa-num">{fmtNum(row.qty, 0)}</span> },
                        {
                          title: t('common.status'),
                          width: 100,
                          render: (_v, row) => <StatusTag status={row.status === 'partially_filled' ? 'partial' : row.status} text={t(`paper.${row.status === 'partially_filled' ? 'partiallyFilled' : row.status}` as never)} />,
                        },
                      ]}
                      dataSource={orders.slice(0, 6)}
                    />
                  </Panel>
                  <Panel title={t('paper.ledger')} flush extra={<Button size="small" type="link" onClick={() => navigate('/paper/ledger')}>{t('common.detail')}</Button>}>
                    <DataTable
                      rowKey="id"
                      pagination={false}
                      testId="table-account-ledger"
                      columns={[
                        { title: t('common.time'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{row.at.slice(0, 16).replace('T', ' ')}</span> },
                        { title: t('paper.ledgerKind'), width: 90, render: (_v, row) => <Tag bordered={false}>{row.kind}</Tag> },
                        { title: t('common.amount'), align: 'right', width: 120, render: (_v, row) => <span className={`qa-num ${signedClass(row.amount)}`}>{fmtNum(row.amount, 2)}</span> },
                        { title: t('paper.balanceAfter'), align: 'right', width: 130, render: (_v, row) => <span className="qa-num">{fmtNum(row.balanceAfter, 2)}</span> },
                      ]}
                      dataSource={ledger.slice(0, 6)}
                    />
                  </Panel>
                </div>
              </>
            ) : (
              <Panel>
                <div className="qa-muted qa-small">{t('error.accountMissing')}</div>
              </Panel>
            )}
          </div>
        )}
      </AsyncBoundary>

      <Modal open={createOpen} title={t('paper.newAccount')} onCancel={() => setCreateOpen(false)} onOk={createAccount} confirmLoading={busy} okText={t('common.create')} cancelText={t('common.cancel')} destroyOnClose>
        <Form form={createForm} layout="vertical" initialValues={{ initialCash: 1_000_000 }}>
          <Form.Item name="name" label={t('paper.accountName')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-account-name" />
          </Form.Item>
          <Form.Item name="initialCash" label={t('paper.initialCash')} rules={[{ required: true }]}>
            <InputNumber min={10_000} step={10_000} style={{ width: '100%' }} data-testid="input-initial-cash" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal open={orderOpen} title={t('paper.placeOrder')} onCancel={() => setOrderOpen(false)} onOk={submitOrder} confirmLoading={busy} okText={t('common.submit')} cancelText={t('common.cancel')} destroyOnClose>
        <Form form={orderForm} layout="vertical" initialValues={{ side: 'buy', orderType: 'limit', qty: 100 }}>
          <Form.Item name="instrumentId" label={t('common.name')} rules={[{ required: true, message: t('common.pleaseSelect') }]}>
            <Select
              showSearch
              optionFilterProp="label"
              data-testid="select-order-instrument"
              options={db.instruments.map((i) => ({ value: i.id, label: `${locale === 'zh-CN' ? i.nameZh : i.nameEn} (${i.symbol}) · ${i.lotSize}` }))}
            />
          </Form.Item>
          <div className="qa-grid-2" style={{ gap: 10 }}>
            <Form.Item name="side" label={t('paper.side')}>
              <Select options={[{ value: 'buy', label: t('paper.buy') }, { value: 'sell', label: t('paper.sell') }]} />
            </Form.Item>
            <Form.Item name="orderType" label={t('paper.orderType')}>
              <Select options={[{ value: 'limit', label: t('paper.limit') }, { value: 'market', label: t('paper.market') }]} />
            </Form.Item>
            <Form.Item name="qty" label={t('paper.qty')} rules={[{ required: true }]}>
              <InputNumber min={1} step={100} style={{ width: '100%' }} data-testid="input-order-qty" />
            </Form.Item>
            <Form.Item name="limitPrice" label={t('paper.limitPrice')}>
              <InputNumber style={{ width: '100%' }} data-testid="input-order-price" />
            </Form.Item>
          </div>
          <div className="qa-dim qa-small">
            {t('paper.lotSizeHint')} · {t('paper.t1Hint')} · {t('paper.priceLimitHint')}
          </div>
        </Form>
      </Modal>
    </>
  )
}

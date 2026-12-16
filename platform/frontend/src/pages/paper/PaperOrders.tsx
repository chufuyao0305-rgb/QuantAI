import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Select, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { cancelPaperOrder } from '@/mock/api'
import type { PaperFill, PaperOrder } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtNum } from '@/utils/format'

export default function PaperOrders() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [statusFilter, setStatusFilter] = useState('ALL')

  const orders = useMemo(
    () => db.paperOrders.filter((o) => (statusFilter === 'ALL' ? true : o.status === statusFilter)),
    [db.paperOrders, statusFilter],
  )

  const cancel = async (order: PaperOrder) => {
    try {
      await cancelPaperOrder(order.id)
      message.success(t('paper.cancelled'))
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    }
  }

  const orderColumns: ColumnsType<PaperOrder> = [
    { title: t('common.code'), width: 80, render: (_v, row) => <span className="qa-mono qa-small">{row.id}</span> },
    { title: t('common.time'), width: 140, render: (_v, row) => <span className="qa-small qa-dim">{row.createdAt.slice(0, 16).replace('T', ' ')}</span> },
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
    { title: t('paper.side'), width: 70, render: (_v, row) => <Tag color={row.side === 'buy' ? 'red' : 'green'} bordered={false}>{row.side === 'buy' ? t('paper.buy') : t('paper.sell')}</Tag> },
    { title: t('paper.orderType'), width: 80, render: (_v, row) => <span className="qa-small">{row.orderType === 'limit' ? t('paper.limit') : t('paper.market')}</span> },
    { title: t('paper.qty'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.qty, 0)}</span> },
    { title: t('paper.limitPrice'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{row.limitPrice ? fmtNum(row.limitPrice, 2) : '—'}</span> },
    {
      title: t('paper.orderStatus'),
      width: 110,
      render: (_v, row) => <StatusTag status={row.status === 'partially_filled' ? 'partial' : row.status} text={t(`paper.${row.status === 'partially_filled' ? 'partiallyFilled' : row.status}` as never)} />,
    },
    { title: t('paper.avgFillPrice'), align: 'right', width: 110, render: (_v, row) => <span className="qa-num">{row.avgFillPrice ? fmtNum(row.avgFillPrice, 2) : '—'}</span> },
    {
      title: t('paper.rejectReason'),
      width: 200,
      render: (_v, row) => (
        <span className="qa-small qa-dim">{row.rejectCode ? `${locale === 'zh-CN' ? row.rejectZh : row.rejectEn} (${row.rejectCode})` : '—'}</span>
      ),
    },
    {
      title: t('common.actions'),
      width: 100,
      render: (_v, row) =>
        row.status === 'submitted' ? (
          <Button size="small" type="link" danger disabled={!canRun} onClick={() => cancel(row)} data-testid={`button-cancel-order-${row.id}`}>
            {t('paper.cancelOrder')}
          </Button>
        ) : null,
    },
  ]

  const fillColumns: ColumnsType<PaperFill> = [
    { title: t('common.code'), width: 90, render: (_v, row) => <span className="qa-mono qa-small">{row.id}</span> },
    { title: t('common.time'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{row.filledAt.slice(0, 16).replace('T', ' ')}</span> },
    { title: t('common.order'), width: 90, render: (_v, row) => <span className="qa-mono qa-small">{row.orderId}</span> },
    {
      title: t('common.name'),
      render: (_v, row) => {
        const ins = db.instruments.find((i) => i.id === row.instrumentId)
        return <span className="qa-small">{ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : row.instrumentId}</span>
      },
    },
    { title: t('paper.side'), width: 70, render: (_v, row) => <Tag bordered={false}>{row.side}</Tag> },
    { title: t('paper.qty'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.qty, 0)}</span> },
    { title: t('common.price'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{fmtNum(row.price, 2)}</span> },
    { title: t('paper.fee'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.fee, 2)}</span> },
  ]

  return (
    <>
      <PageHeader
        title={`${t('paper.title')} · ${t('paper.orders')}`}
        desc={t('paper.desc')}
        actions={
          <>
            <Button size="small" onClick={() => navigate('/paper/accounts')}>
              {t('paper.accounts')}
            </Button>
            <Button size="small" onClick={() => navigate('/paper/ledger')}>
              {t('paper.ledger')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel
              title={t('paper.orders')}
              flush
              extra={
                <Select
                  size="small"
                  style={{ width: 140 }}
                  value={statusFilter}
                  onChange={setStatusFilter}
                  data-testid="select-order-status"
                  options={[
                    { value: 'ALL', label: t('common.all') },
                    { value: 'submitted', label: t('paper.submitted') },
                    { value: 'filled', label: t('paper.filled') },
                    { value: 'cancelled', label: t('paper.cancelled') },
                    { value: 'rejected', label: t('paper.rejected') },
                  ]}
                />
              }
            >
              <DataTable rowKey="id" columns={orderColumns} dataSource={orders} testId="table-paper-orders" />
            </Panel>
            <Panel title={t('paper.fills')} flush>
              <DataTable rowKey="id" columns={fillColumns} dataSource={db.paperFills} pagination={false} testId="table-paper-fills" />
            </Panel>
            <div className="qa-dim qa-small">{t('paper.t1Hint')} · {t('paper.priceLimitHint')}</div>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

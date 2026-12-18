import { Button, Popconfirm, Table, Tag } from 'antd'
import { Panel } from '../../kit'
import { PaperOrder, short, term } from '../shared'
import { PaperAccount, PaperEntry, statusColor, useLabels } from './accounts-types'

type PaperAccountDetailTablesProps = {
  account: PaperAccount
  entries: PaperEntry[]
  cursor: number | null
  busy: boolean
  fmt: (v: string | number) => string
  onLoadMoreOrders: () => Promise<void>
  onCancelOrder: (orderId: string) => Promise<void>
  onLoadMoreLedger: () => Promise<void>
}

export function PaperAccountDetailTables({
  account,
  entries,
  cursor,
  busy,
  fmt,
  onLoadMoreOrders,
  onCancelOrder,
  onLoadMoreLedger,
}: PaperAccountDetailTablesProps) {
  const { tf, t } = useLabels()

  return (
    <>
      <Panel
        title={`${t('paperOrders')} (${account.total_orders})`}
        flush
        testId="paper-orders-panel"
        extra={
          account.orders.length < account.total_orders ? (
            <Button size="small" disabled={busy} onClick={() => void onLoadMoreOrders()}>
              {t('reload')}
            </Button>
          ) : null
        }
      >
        <Table<PaperOrder>
          className="qa-table"
          rowKey="id"
          size="small"
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          dataSource={account.orders}
          locale={{ emptyText: t('paperEmptyOrders') }}
          columns={[
            {
              title: t('paperOrderId'),
              dataIndex: 'id',
              render: (v: string) => <span className="qa-mono qa-small">{short(v, 14)}</span>,
            },
            { title: t('paperSymbol'), dataIndex: 'instrument' },
            {
              title: t('paperSide'),
              dataIndex: 'side',
              render: (v: string) => t(v === 'buy' ? 'paperBuy' : 'paperSell'),
            },
            { title: t('paperQty'), dataIndex: 'quantity', width: 100 },
            { title: t('paperFilled'), dataIndex: 'filled', width: 100 },
            {
              title: t('paperPrice'),
              dataIndex: 'limit_price',
              width: 120,
              render: (v: string) => fmt(v),
            },
            {
              title: t('paperStatus'),
              dataIndex: 'status',
              width: 130,
              render: (v: string) => <Tag color={statusColor(v)}>{term(t, 'paper_' + v)}</Tag>,
            },
            {
              title: tf('ui.actions'),
              width: 150,
              render: (_v, o) =>
                ['open', 'partial'].includes(o.status) ? (
                  <Popconfirm
                    title={t('confirmText')}
                    okText={t('confirm')}
                    cancelText={t('keep')}
                    onConfirm={() => onCancelOrder(o.id)}
                  >
                    <a className="qa-link">{t('paperCancel')}</a>
                  </Popconfirm>
                ) : (
                  '—'
                ),
            },
          ]}
        />
      </Panel>
      <Panel
        title={t('paperLedger')}
        flush
        testId="paper-ledger-panel"
        extra={
          cursor ? (
            <Button size="small" disabled={busy} onClick={() => void onLoadMoreLedger()}>
              {t('paperMore')}
            </Button>
          ) : null
        }
      >
        <Table<PaperEntry>
          className="qa-table"
          rowKey={(e) => e.payload.seq}
          size="small"
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          dataSource={entries}
          locale={{ emptyText: tf('ui.empty') }}
          columns={[
            { title: t('paperSeq'), dataIndex: ['payload', 'seq'], width: 90 },
            { title: t('paperSession'), dataIndex: ['payload', 'session'], width: 90 },
            {
              title: t('paperKind'),
              dataIndex: ['payload', 'kind'],
              render: (v: string) => term(t, 'paper_' + v),
            },
            {
              title: t('paperCashDelta'),
              dataIndex: ['payload', 'cash_delta'],
              width: 120,
              render: (v: string) => fmt(v),
            },
            {
              title: t('paperReserveDelta'),
              dataIndex: ['payload', 'reserve_delta'],
              width: 120,
              render: (v: string) => fmt(v),
            },
            { title: t('paperQtyDelta'), dataIndex: ['payload', 'quantity_delta'], width: 110 },
            { title: t('paperSellDelta'), dataIndex: ['payload', 'sell_reserve_delta'], width: 120 },
          ]}
        />
      </Panel>
      <Panel title={t('paperBars')} flush testId="paper-bars-panel">
        <Table
          className="qa-table"
          rowKey="instrument_id"
          size="small"
          pagination={false}
          dataSource={account.bars}
          locale={{ emptyText: tf('ui.empty') }}
          columns={[
            { title: t('paperSymbol'), dataIndex: 'instrument_id' },
            {
              title: t('paperOpenPrice'),
              dataIndex: 'open',
              width: 120,
              render: (v: number) => fmt(v),
            },
            {
              title: t('paperClosePrice'),
              dataIndex: 'close',
              width: 120,
              render: (v: number) => fmt(v),
            },
            {
              title: t('paperFlags'),
              render: (_v: unknown, b: PaperAccount['bars'][number]) =>
                [
                  b.suspended ? t('paperHalt') : '',
                  b.buy_blocked ? t('paperNoBuy') : '',
                  b.sell_blocked ? t('paperNoSell') : '',
                ]
                  .filter(Boolean)
                  .join(' · ') || t('paperNormal'),
            },
          ]}
        />
      </Panel>
    </>
  )
}

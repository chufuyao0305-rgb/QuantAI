import { useTranslation } from 'react-i18next'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState, useEffect } from 'react'
import { Select, Button, Alert, Table, Tag } from 'antd'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { PaperOrder, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 模拟交易 · 委托 / 账本                                              */
/* ------------------------------------------------------------------ */
type PaperAccount = { id: string; name: string; integrity_valid: boolean }

function useAccountSelection() {
  const accounts = useLoad<{ items: PaperAccount[] }>('paper-accounts?limit=50')
  const [accountId, setAccountId] = useState('')
  useEffect(() => {
    if (!accountId && accounts.data?.items.length) setAccountId(accounts.data.items[0].id)
  }, [accountId, accounts.data])
  return { accounts, accountId, setAccountId }
}

function AccountPicker({
  accounts,
  value,
  onChange,
}: {
  accounts: { id: string; name: string }[]
  value: string
  onChange: (v: string) => void
}) {
  const { tf } = useLabels()
  return (
    <Select
      value={value || undefined}
      onChange={onChange}
      placeholder={tf('ui.selectPlaceholder')}
      style={{ minWidth: 220 }}
      aria-label={tf('ui.selectAccount')}
      options={accounts.map((a) => ({ value: a.id, label: a.name }))}
    />
  )
}

export function PaperOrdersPage() {
  const { tn, tf, t } = useLabels()
  const { accounts, accountId, setAccountId } = useAccountSelection()
  const orders = useLoad<{ items: PaperOrder[] }>(
    accountId ? 'paper-accounts/' + accountId + '/orders?limit=50' : null,
  )
  return (
    <FormalPage
      title={`${tn('nav.paper')} · ${tn('nav.paperOrders')}`}
      desc={tf('desc.paperOrders')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={() => {
            accounts.reload()
            orders.reload()
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="paper.manage">
        <Alert type="info" showIcon message={tf('ui.paperOrdersHint')} />
        <Panel
          title={tf('ui.selectAccount')}
          extra={<AccountPicker accounts={accounts.data?.items ?? []} value={accountId} onChange={setAccountId} />}
          testId="paper-orders-panel"
        >
          <Loadable loading={accounts.loading || orders.loading} error={accounts.error || orders.error} reload={() => {
            accounts.reload()
            orders.reload()
          }}>
            {!accounts.loading && (accounts.data?.items.length ?? 0) === 0 ? (
              <Alert type="info" showIcon message={t('paperEmpty')} />
            ) : (
              <Table<PaperOrder>
                className="qa-table"
                rowKey="id"
                size="small"
                dataSource={orders.data?.items ?? []}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                locale={{ emptyText: t('paperEmptyOrders') }}
                columns={[
                  { title: tf('ui.orderSequence'), dataIndex: 'sequence', width: 70 },
                  {
                    title: t('paperOrderId'),
                    dataIndex: 'id',
                    render: (v: string) => (
                      <span className="qa-mono qa-small" title={v}>
                        {short(v, 8)}
                      </span>
                    ),
                  },
                  { title: tf('ui.orderInstrument'), dataIndex: 'instrument' },
                  {
                    title: tf('ui.orderSide'),
                    dataIndex: 'side',
                    render: (v: string) => term(t, v === 'buy' ? 'ui.orderSideBuy' : 'ui.orderSideSell'),
                  },
                  { title: tf('ui.orderQty'), dataIndex: 'quantity', align: 'right' },
                  { title: tf('ui.orderFilled'), dataIndex: 'filled', align: 'right' },
                  { title: tf('ui.orderPrice'), dataIndex: 'limit_price', align: 'right' },
                  { title: tf('ui.orderTif'), dataIndex: 'tif' },
                  {
                    title: tf('ui.status'),
                    dataIndex: 'status',
                    render: (v: string) => <Tag>{term(t, 'paper_' + v)}</Tag>,
                  },
                ]}
              />
            )}
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

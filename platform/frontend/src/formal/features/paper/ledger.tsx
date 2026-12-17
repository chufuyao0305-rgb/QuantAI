import { useTranslation } from 'react-i18next'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState, useEffect } from 'react'
import { Select, Button, Alert, Table } from 'antd'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { short, term } from '../shared'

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

type LedgerEntry = {
  sha256: string
  payload: {
    seq: number
    kind: string
    session: number
    cash_delta: string
    reserve_delta: string
    quantity_delta: number
    sell_reserve_delta: number
    order_id: string | null
  }
}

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

export function PaperLedgerPage() {
  const { tn, tf, t } = useLabels()
  const { accounts, accountId, setAccountId } = useAccountSelection()
  const ledger = useLoad<{ items: LedgerEntry[] }>(
    accountId ? 'paper-accounts/' + accountId + '/ledger?limit=50' : null,
  )
  return (
    <FormalPage
      title={`${tn('nav.paper')} · ${tn('nav.paperLedger')}`}
      desc={tf('desc.paperLedger')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={() => {
            accounts.reload()
            ledger.reload()
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="paper.manage">
        <Alert type="info" showIcon message={tf('ui.paperLedgerHint')} />
        <Panel
          title={tf('ui.selectAccount')}
          extra={<AccountPicker accounts={accounts.data?.items ?? []} value={accountId} onChange={setAccountId} />}
          testId="paper-ledger-panel"
        >
          <Loadable loading={accounts.loading || ledger.loading} error={accounts.error || ledger.error} reload={() => {
            accounts.reload()
            ledger.reload()
          }}>
            {!accounts.loading && (accounts.data?.items.length ?? 0) === 0 ? (
              <Alert type="info" showIcon message={t('paperEmpty')} />
            ) : (
              <Table<LedgerEntry>
                className="qa-table"
                rowKey={(r) => String(r.payload.seq)}
                size="small"
                dataSource={ledger.data?.items ?? []}
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                locale={{ emptyText: tf('ui.empty') }}
                columns={[
                  { title: tf('ui.ledgerSeq'), dataIndex: ['payload', 'seq'], width: 80 },
                  {
                    title: tf('ui.ledgerKind'),
                    dataIndex: ['payload', 'kind'],
                    render: (v: string) => term(t, v),
                  },
                  { title: t('paperSession'), dataIndex: ['payload', 'session'], width: 80 },
                  { title: tf('ui.ledgerCash'), dataIndex: ['payload', 'cash_delta'], align: 'right' },
                  { title: tf('ui.ledgerReserve'), dataIndex: ['payload', 'reserve_delta'], align: 'right' },
                  { title: tf('ui.ledgerQty'), dataIndex: ['payload', 'quantity_delta'], align: 'right' },
                  { title: tf('ui.ledgerSell'), dataIndex: ['payload', 'sell_reserve_delta'], align: 'right' },
                  {
                    title: tf('ui.ledgerOrder'),
                    dataIndex: ['payload', 'order_id'],
                    render: (v: string | null) => (v ? short(v, 8) : '—'),
                  },
                  {
                    title: tf('ui.ledgerHash'),
                    dataIndex: 'sha256',
                    render: (v: string) => (
                      <span className="qa-mono qa-small" title={v}>
                        {short(v)}
                      </span>
                    ),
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

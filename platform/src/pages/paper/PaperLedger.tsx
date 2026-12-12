import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Select, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { LedgerEntry } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, usePageLoad } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtNum, signedClass } from '@/utils/format'

export default function PaperLedger() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const load = usePageLoad()
  const [accountId, setAccountId] = useState(db.paperAccounts[0]?.id ?? '')

  const account = db.paperAccounts.find((a) => a.id === accountId)
  const entries = useMemo(() => db.ledger.filter((l) => l.accountId === accountId), [db.ledger, accountId])

  const totals = useMemo(
    () =>
      entries.reduce(
        (acc, entry) => {
          if (entry.kind === 'trade') acc.trade += entry.amount
          if (entry.kind === 'fee') acc.fee += entry.amount
          return acc
        },
        { trade: 0, fee: 0 },
      ),
    [entries],
  )

  const columns: ColumnsType<LedgerEntry> = [
    { title: t('common.time'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{row.at.slice(0, 16).replace('T', ' ')}</span> },
    {
      title: t('paper.ledgerKind'),
      width: 100,
      render: (_v, row) => (
        <Tag bordered={false}>
          {row.kind === 'trade' ? t('paper.trade') : row.kind === 'fee' ? t('paper.feeKind') : row.kind === 'dividend' ? t('paper.dividend') : t('paper.cashKind')}
        </Tag>
      ),
    },
    { title: t('common.code'), width: 90, render: (_v, row) => <span className="qa-mono qa-small">{row.ref}</span> },
    { title: t('common.description'), render: (_v, row) => <span className="qa-small">{row.noteZh}</span> },
    { title: t('common.amount'), align: 'right', width: 130, render: (_v, row) => <span className={`qa-num ${signedClass(row.amount)}`}>{fmtNum(row.amount, 2)}</span> },
    { title: t('paper.balanceAfter'), align: 'right', width: 140, render: (_v, row) => <span className="qa-num">{fmtNum(row.balanceAfter, 2)}</span> },
  ]

  return (
    <>
      <PageHeader
        title={`${t('paper.title')} · ${t('paper.ledger')}`}
        desc={t('paper.desc')}
        actions={
          <>
            <Select
              size="small"
              style={{ width: 180 }}
              value={accountId}
              onChange={setAccountId}
              data-testid="select-ledger-account"
              options={db.paperAccounts.map((a) => ({ value: a.id, label: a.name }))}
            />
            <Button size="small" onClick={() => navigate('/paper/orders')}>
              {t('paper.orders')}
            </Button>
          </>
        }
      />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('paper.accounts'), value: account?.name ?? '—' },
                  { label: t('paper.available'), value: <span className="qa-mono">{fmtNum(account?.cash, 2)}</span> },
                  { label: t('paper.initialCash'), value: <span className="qa-mono">{fmtNum(account?.initialCash, 2)}</span> },
                  { label: t('paper.trade') + ' ' + t('common.total'), value: <span className={`qa-mono ${signedClass(totals.trade)}`}>{fmtNum(totals.trade, 2)}</span> },
                  { label: t('paper.fee') + ' ' + t('common.total'), value: <span className="qa-mono">{fmtNum(totals.fee, 2)}</span> },
                  { label: t('common.rows'), value: <span className="qa-mono">{entries.length}</span> },
                ]}
              />
            </Panel>
            <Panel title={t('paper.ledger')} flush>
              <DataTable rowKey="id" columns={columns} dataSource={entries} pagination={{ pageSize: 12 }} testId="table-ledger" />
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

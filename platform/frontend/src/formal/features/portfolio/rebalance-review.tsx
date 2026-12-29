import { Alert, Button, Popconfirm, Table, Tag } from 'antd'
import type { TFunction } from 'i18next'
import { KpiCard, KpiRow } from '../../kit'
import { term } from '../shared'
import { RebalanceDetail } from './types'

export function RebalanceReviewContent({
  view,
  error,
  busy,
  t,
  fmt,
  reason,
  statusColor,
  onConfirm,
  onDownload,
  onOpenPaper,
  onOpenJoint,
}: {
  view: RebalanceDetail
  error: string
  busy: boolean
  t: TFunction
  fmt: (v: string | number) => string
  reason: (code: string) => string
  statusColor: (status: string) => string | undefined
  onConfirm: () => void
  onDownload: () => void
  onOpenPaper: (accountId: string) => void
  onOpenJoint: (parentTaskId: string) => void
}) {
  return (
    <>
      <Alert type="warning" showIcon message={t('portfolioHint')} />
      {error && <Alert type="error" showIcon message={term(t, error)} style={{ marginTop: 8 }} />}
      <p className="qa-dim formal-note" style={{ marginTop: 10 }}>
        <span className="qa-mono qa-small">{view.id}</span> · {t('portfolioStatus')}:{' '}
        <Tag color={statusColor(view.status)}>{term(t, 'portfolio_' + view.status)}</Tag> · {view.report.as_of}
      </p>
      <KpiRow>
        <KpiCard label={t('portfolioEquity')} value={`${fmt(view.report.equity)} CNY`} />
        <KpiCard label={t('portfolioAvailable')} value={fmt(view.report.available_cash)} />
        <KpiCard label={t('portfolioCash')} value={view.report.cash_weight} />
        <KpiCard label={t('portfolioTurnover')} value={view.report.turnover_ratio} />
        <KpiCard label={t('portfolioOrders')} value={view.report.orders.length} />
        <KpiCard label={t('portfolioReserve')} value={fmt(view.report.buy_reserve)} />
        <KpiCard label={t('portfolioSellPending')} value={fmt(view.report.sell_proceeds_pending ?? 0)} />
      </KpiRow>
      <p className="qa-dim formal-note">
        v{view.target.ordinal} · <span className="qa-mono qa-small">{view.target.id}</span> ·{' '}
        <span className="qa-mono qa-small">{view.sha256}</span>
      </p>
      <p className="qa-dim formal-note">{t('portfolioPlanHint')}</p>
      {view.report.violations.map((v) => (
        <Alert key={v} type="error" showIcon message={reason(v)} style={{ marginBottom: 6 }} />
      ))}
      <h4 className="formal-subhead">{t('portfolioRows')}</h4>
      <Table
        className="qa-table"
        rowKey="instrument"
        size="small"
        pagination={false}
        dataSource={view.report.rows}
        columns={[
          { title: t('paperSymbol'), dataIndex: 'instrument' },
          { title: t('portfolioWeight'), dataIndex: 'weight', width: 110 },
          { title: t('portfolioPrice'), dataIndex: 'price', width: 120, render: (v: string) => fmt(v) },
          { title: t('portfolioHeld'), dataIndex: 'held', width: 100 },
          { title: t('portfolioTargetQty'), dataIndex: 'target_quantity', width: 110 },
          { title: t('portfolioDelta'), dataIndex: 'delta', width: 100 },
          { title: t('portfolioReserve'), dataIndex: 'buy_reserve', width: 130, render: (v: string) => fmt(v) },
          { title: t('portfolioCapacity'), dataIndex: 'known_session_capacity', width: 150 },
        ]}
      />
      <div className="formal-row-actions">
        <Popconfirm
          title={t('portfolioConfirmAsk')}
          okText={t('portfolioConfirm')}
          cancelText={t('keepSession')}
          onConfirm={onConfirm}
          disabled={busy || !view.can_confirm}
        >
          <Button type="primary" disabled={busy || !view.can_confirm}>
            {t('portfolioConfirmReview')}
          </Button>
        </Popconfirm>
        <Button disabled={busy} onClick={onDownload}>
          {t('portfolioExport')}
        </Button>
        <Button disabled={busy} onClick={() => onOpenPaper(view.report.account.account_id)}>
          {t('portfolioPaper')}
        </Button>
      </div>
      {view.confirmation && (
        <>
          <h4 className="formal-subhead">{t('portfolioReceipt')}</h4>
          {view.confirmation.orders.map((o) => (
            <p className="qa-mono qa-small" key={o.order_id}>
              {o.instrument} · {o.order_id}
            </p>
          ))}
        </>
      )}
      {view.report.source && (
        <>
          <h4 className="formal-subhead">{t('portfolioSource')}</h4>
          <p className="qa-mono qa-small">
            {view.report.source.draft_id} · {view.report.source.parent_task_id} · {view.report.source.as_of}
          </p>
          <Button size="small" onClick={() => onOpenJoint(view.report.source!.parent_task_id)}>
            {t('portfolioJoint')}
          </Button>
        </>
      )}
    </>
  )
}

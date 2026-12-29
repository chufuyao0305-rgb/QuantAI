import { Alert, Button, Descriptions, Input, Select, Space, Table } from 'antd'
import { KpiCard, KpiRow, Panel } from '../../kit'
import i18n from '../../i18n'
import { term } from '../shared'
import { PaperAccount, PaperTask, useLabels } from './accounts-types'

type PaperAccountDetailPanelsProps = {
  account: PaperAccount
  busy: boolean
  task: PaperTask | undefined
  fmt: (v: string | number) => string
  symbol: string
  setSymbol: (v: string) => void
  side: string
  setSide: (v: string) => void
  quantity: number
  setQuantity: (v: number) => void
  price: string
  setPrice: (v: string) => void
  tif: string
  setTif: (v: string) => void
  orderDisabled: boolean
  onAdvance: () => Promise<void>
  onDownload: () => Promise<void>
  onCancelPendingTask: () => Promise<void>
  onSubmitOrder: () => Promise<void>
  performance?: { risk?: { drawdown?: string; equity?: string }; fill_count?: number }
}

export function PaperAccountDetailPanels({
  account,
  busy,
  task,
  fmt,
  symbol,
  setSymbol,
  side,
  setSide,
  quantity,
  setQuantity,
  price,
  setPrice,
  tif,
  setTif,
  orderDisabled,
  onAdvance,
  onDownload,
  onCancelPendingTask,
  onSubmitOrder,
  performance,
}: PaperAccountDetailPanelsProps) {
  const { tf, t } = useLabels()

  return (
    <>
      <KpiRow>
        <KpiCard
          label={t('paperSession')}
          value={account.session}
          foot={`${t('paperAsOf')}: ${account.as_of}`}
          testId="paper-account-kpi"
        />
        <KpiCard label={t('paperCash')} value={`${fmt(account.cash)} CNY`} />
        <KpiCard label={t('paperReserved')} value={fmt(account.reserved_cash)} />
        <KpiCard label={t('paperAvailable')} value={fmt(account.available_cash)} />
        <KpiCard label={t('paperEquity')} value={fmt(account.equity)} />
        <KpiCard label={t('paperDrawdown')} value={performance?.risk?.drawdown ? fmt(performance.risk.drawdown) : '—'} foot={`${account.mode || 'replay'} · ${account.price_basis || ''}`} />
        <KpiCard label={t('paperFills')} value={performance?.fill_count ?? '—'} />
      </KpiRow>
      <Panel
        title={t('paperRule')}
        testId="paper-account-rules-panel"
        extra={
          <Space size={8} wrap>
            <Button
              size="small"
              disabled={busy || !!account.pending_task_id || !account.can_advance}
              onClick={() => void onAdvance()}
            >
              {t('paperAdvance')}
            </Button>
            <Button size="small" disabled={busy} onClick={() => void onDownload()}>
              {t('paperExport')}
            </Button>
          </Space>
        }
      >
        <Descriptions column={2} size="small" bordered>
          <Descriptions.Item label={t('paperRule')}>{account.rule.config.name}</Descriptions.Item>
          <Descriptions.Item label={tf('ui.version')}>{account.rule.config.version}</Descriptions.Item>
          <Descriptions.Item label={tf('ui.id')}>
            <span className="qa-mono qa-small">{account.rule.id}</span>
          </Descriptions.Item>
          <Descriptions.Item label={t('paperRate')}>{account.rule.config.fee_rate}</Descriptions.Item>
          <Descriptions.Item label={t('paperMin')}>{account.rule.config.minimum_fee}</Descriptions.Item>
          <Descriptions.Item label={t('paperParticipation')}>{account.rule.config.participation}</Descriptions.Item>
          <Descriptions.Item label={t('paperHash')} span={2}>
            <span className="qa-mono qa-small">
              {account.snapshot_sha256} · {account.ledger_sha256}
            </span>
          </Descriptions.Item>
        </Descriptions>
        <p className="qa-dim formal-note" style={{ marginTop: 8 }}>
          {t('paperRuleHint')}
        </p>
        {account.pending_task_id && (
          <>
            <Alert type="info" showIcon message={t('paperPending')} />
            <div className="formal-row-actions">
              <Button size="small" disabled={busy} onClick={() => void onCancelPendingTask()}>
                {t('paperCancelStep')}
              </Button>
            </div>
          </>
        )}
        {task && (
          <p className="qa-dim formal-note" style={{ marginTop: 8 }}>
            {t('paperTask')}: <span className="qa-mono qa-small">{task.id}</span> · {term(t, task.status)}
            {task.error_code
              ? ' · ' + (i18n.exists(task.error_code, { ns: 'identity' }) ? t(task.error_code) : t('paperError'))
              : ''}
          </p>
        )}
      </Panel>
      <div className="formal-grid-2">
        <Panel title={t('paperPositions')} flush testId="paper-positions-panel">
          <Table
            className="qa-table"
            rowKey="instrument"
            size="small"
            pagination={false}
            dataSource={(account.holdings ?? account.positions.filter((p) => p.quantity > 0))}
            locale={{ emptyText: tf('ui.empty') }}
            columns={[
              { title: t('paperSymbol'), dataIndex: 'instrument' },
              { title: t('paperHeld'), dataIndex: 'quantity', width: 100 },
              { title: t('paperSellable'), dataIndex: 'sellable', width: 100 },
              { title: t('paperSellReserved'), dataIndex: 'reserved', width: 110 },
              {
                title: t('paperMarketValue'),
                dataIndex: 'market_value',
                width: 130,
                render: (v: string) => fmt(v),
              },
            ]}
          />
        </Panel>
        <Panel title={t('paperSubmit')} testId="paper-order-panel">
          <div className="formal-toolbar">
            <Select
              style={{ width: 150 }}
              aria-label={t('paperSymbol')}
              disabled={busy || !!account.pending_task_id || !account.can_advance}
              value={symbol}
              onChange={setSymbol}
              options={account.positions.map((p) => ({ value: p.instrument, label: p.instrument }))}
            />
            <Select
              style={{ width: 140 }}
              aria-label={t('paperSide')}
              disabled={busy || !!account.pending_task_id || !account.can_advance}
              value={side}
              onChange={setSide}
              options={[
                { value: 'buy', label: t('paperBuy') },
                { value: 'sell', label: t('paperSell') },
              ]}
            />
            <Input
              aria-label={t('paperQty')}
              addonBefore={t('paperQty')}
              type="number"
              min={100}
              max={100000}
              step={100}
              disabled={busy || !!account.pending_task_id || !account.can_advance}
              value={quantity}
              onChange={(e) => setQuantity(e.target.valueAsNumber)}
              style={{ width: 180 }}
            />
            <Input
              aria-label={t('paperPrice')}
              addonBefore={t('paperPrice')}
              type="number"
              min="0.0001"
              max="100000"
              step="0.0001"
              disabled={busy || !!account.pending_task_id || !account.can_advance}
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              style={{ width: 170 }}
            />
            <Select
              style={{ width: 210 }}
              aria-label={t('paperTif')}
              disabled={busy || !!account.pending_task_id || !account.can_advance}
              value={tif}
              onChange={setTif}
              options={[
                { value: 'DAY', label: t('paperDay') },
                { value: 'GTC', label: t('paperGtc') },
              ]}
            />
            <Button type="primary" disabled={orderDisabled} onClick={() => void onSubmitOrder()}>
              {t('paperSubmit')}
            </Button>
          </div>
        </Panel>
      </div>
    </>
  )
}

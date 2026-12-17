import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useState, useRef, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Input, Select, Table, Spin, Tag, Space, Descriptions, Popconfirm } from 'antd'
import { ReloadOutlined, ArrowLeftOutlined } from '@ant-design/icons'
import { KpiRow, KpiCard, Panel } from '../../kit'
import i18n from '../../i18n'
import { PaperOrder, errorKey, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'filled' || status === 'enabled') return 'success'
  if (['failed', 'cancelled', 'error', 'blocked'].includes(status)) return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial', 'open'].includes(status)) return 'processing'
  return undefined
}

/* ------------------------------------------------------------------ */
/* 模拟交易账户                                                        */
/* ------------------------------------------------------------------ */
type PaperRule = {
  id: string
  sha256: string
  config: { name: string; fee_rate: string; minimum_fee: string; participation: string; version: string }
}

type PaperAccount = {
  id: string
  name: string
  session: number
  as_of: string
  cash: string
  reserved_cash: string
  available_cash: string
  equity: string
  rule: PaperRule
  snapshot_sha256: string
  ledger_sha256: string
  pending_task_id: string | null
  can_advance: boolean
  orders: PaperOrder[]
  total_orders: number
  positions: { instrument: string; quantity: number; sellable: number; reserved: number; market_value: string }[]
  bars: {
    instrument_id: string
    date: string
    open: number
    close: number
    suspended: boolean
    buy_blocked: boolean
    sell_blocked: boolean
  }[]
}

type PaperEntry = {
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

export function PaperAccountsPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const canRules = can('paper.rules.manage')
  const { accountId } = useParams<{ accountId?: string }>()
  const navigate = useNavigate()
  const [rules, setRules] = useState<PaperRule[]>([])
  const [items, setItems] = useState<{ id: string; name: string; integrity_valid: boolean }[]>()
  const [revision, refresh] = useState(0)
  const [ruleName, setRuleName] = useState('')
  const [rate, setRate] = useState('0.001')
  const [minimum, setMinimum] = useState('1')
  const [participation, setParticipation] = useState('0.1')
  const [name, setName] = useState('')
  const [initial, setInitial] = useState('100000')
  const [rule, setRule] = useState('')
  const [account, setAccount] = useState<PaperAccount>()
  const [symbol, setSymbol] = useState('SYNTH_0')
  const [side, setSide] = useState('buy')
  const [quantity, setQuantity] = useState(100)
  const [price, setPrice] = useState('20')
  const [tif, setTif] = useState('GTC')
  const [entries, setEntries] = useState<PaperEntry[]>([])
  const [cursor, setCursor] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [detailLoading, setDetailLoading] = useState(false)
  const [task, setTask] = useState<{ id: string; status: string; error_code: string | null }>()
  const keys = useRef(new Map<string, string>())
  const key = (signature: string) => {
    let value = keys.current.get(signature)
    if (!value) {
      value = crypto.randomUUID()
      keys.current.set(signature, value)
    }
    return value
  }
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'paperError')
    if (code) setError(code)
  }
  const fmt = (v: string | number) =>
    new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', { maximumFractionDigits: 6 }).format(
      Number(v),
    )

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: PaperRule[] }>('paper-rules'),
      api<{ items: { id: string; name: string; integrity_valid: boolean }[] }>('paper-accounts'),
    ])
      .then(([r, a]) => {
        if (!active) return
        setRules(r.items)
        setItems(a.items)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  async function load(id: string) {
    const [a, l] = await Promise.all([
      api<PaperAccount>('paper-accounts/' + id),
      api<{ items: PaperEntry[]; next_cursor: number | null }>('paper-accounts/' + id + '/ledger'),
    ])
    setAccount(a)
    setEntries(l.items)
    setCursor(l.next_cursor)
    return a
  }

  useEffect(() => {
    if (!accountId) {
      setAccount(undefined)
      setEntries([])
      setCursor(null)
      setTask(undefined)
      return
    }
    let active = true
    setDetailLoading(true)
    setError('')
    Promise.all([
      api<PaperAccount>('paper-accounts/' + accountId),
      api<{ items: PaperEntry[]; next_cursor: number | null }>('paper-accounts/' + accountId + '/ledger'),
    ])
      .then(([a, l]) => {
        if (!active) return
        setAccount(a)
        setEntries(l.items)
        setCursor(l.next_cursor)
        setDetailLoading(false)
      })
      .catch((e) => {
        if (!active) return
        const code = errorKey(e, onExpired, 'paperError')
        if (code) setError(code)
        setAccount(undefined)
        setDetailLoading(false)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, accountId])

  useEffect(() => {
    const open = (event: Event) => {
      const id = (event as CustomEvent<string>).detail
      if (typeof id === 'string') navigate('/paper/accounts/' + id)
    }
    window.addEventListener('quantai-paper-open', open)
    return () => window.removeEventListener('quantai-paper-open', open)
  }, [navigate])

  useEffect(() => {
    if (!account?.pending_task_id) return
    let active = true
    const timer = setTimeout(async () => {
      try {
        const current = await api<{ status: string; error_code: string | null }>(
          'tasks/' + account.pending_task_id,
        )
        if (active) {
          setTask({ id: account.pending_task_id!, ...current })
          await load(account.id)
        }
      } catch (e) {
        if (active) fail(e)
      }
    }, 1000)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [account])

  async function action(fn: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await fn()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function createRule() {
    await action(async () => {
      const result = await api<PaperRule>('paper-rules', {
        name: ruleName,
        fee_rate: rate,
        minimum_fee: minimum,
        participation,
      })
      setRule(result.id)
      setRuleName('')
      refresh((n) => n + 1)
    })
  }

  async function create() {
    const body = { name, initial_cash: initial, rule_id: rule }
    const signature = 'account:' + JSON.stringify(body)
    await action(async () => {
      const a = await api<PaperAccount>('paper-accounts', body, key(signature))
      keys.current.delete(signature)
      refresh((n) => n + 1)
      navigate('/paper/accounts/' + a.id)
    })
  }

  async function submit() {
    if (!account) return
    const body = { instrument: symbol, side, quantity, limit_price: price, tif }
    const signature = account.id + ':order:' + JSON.stringify(body)
    await action(async () => {
      await api('paper-accounts/' + account.id + '/orders', body, key(signature))
      keys.current.delete(signature)
      await load(account.id)
    })
  }

  async function advance() {
    if (!account) return
    const body = { expected_session: account.session }
    const signature = account.id + ':step:' + account.session
    await action(async () => {
      const result = await api<{ task_id: string }>('paper-accounts/' + account.id + '/steps', body, key(signature))
      keys.current.delete(signature)
      setTask({ id: result.task_id, status: 'queued', error_code: null })
      await load(account.id)
    })
  }

  async function download() {
    if (!account) return
    await action(async () => {
      const response = await fetch('/api/v1/paper-accounts/' + account.id + '/export')
      if (!response.ok) throw response.status === 401 ? 'expired' : 'paperError'
      const url = URL.createObjectURL(await response.blob())
      const a = document.createElement('a')
      a.href = url
      a.download = 'paper-account.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    })
  }

  const orderDisabled =
    busy ||
    !!account?.pending_task_id ||
    !account?.can_advance ||
    !Number.isInteger(quantity) ||
    quantity < 100 ||
    quantity % 100 !== 0 ||
    !Number.isFinite(Number(price)) ||
    Number(price) <= 0

  if (!accountId) {
    return (
      <FormalPage
        title={`${tn('nav.paper')} · ${tn('nav.paperAccounts')}`}
        desc={tf('desc.paperAccounts')}
        status="live"
        actions={
          <Button size="small" icon={<ReloadOutlined />} disabled={busy} onClick={() => refresh((n) => n + 1)}>
            {t('reload')}
          </Button>
        }
      >
        <Guard perm="paper.manage">
          <Alert type="warning" showIcon message={t('paperHint')} />
          {error && <Alert type="error" showIcon message={term(t, error)} />}
          <KpiRow>
            <KpiCard label={t('paperTitle')} value={items?.length ?? '—'} testId="paper-accounts-kpi" />
            <KpiCard label={t('paperRule')} value={rules.length} />
            <KpiCard
              label={t('paperInitial')}
              value={items?.filter((a) => a.integrity_valid).length ?? '—'}
              foot={tf('ui.enabled')}
            />
          </KpiRow>
          <div className="formal-grid-2">
            <Panel title={t('paperCreate')} testId="paper-create-panel">
              <div className="formal-toolbar">
                <Input
                  placeholder={t('paperAccountName')}
                  aria-label={t('paperAccountName')}
                  value={name}
                  maxLength={80}
                  onChange={(e) => setName(e.target.value)}
                  style={{ width: 220 }}
                />
                <Input
                  aria-label={t('paperInitial')}
                  addonBefore={t('paperInitial')}
                  type="number"
                  min="1000"
                  max="10000000"
                  value={initial}
                  onChange={(e) => setInitial(e.target.value)}
                  style={{ width: 230 }}
                />
                <Select
                  style={{ minWidth: 200 }}
                  aria-label={t('paperRule')}
                  placeholder={t('paperRule')}
                  value={rule || undefined}
                  onChange={setRule}
                  options={rules.map((r) => ({ value: r.id, label: r.config.name }))}
                />
                <Button type="primary" disabled={busy || !name.trim() || !rule} onClick={() => void create()}>
                  {t('paperCreate')}
                </Button>
              </div>
            </Panel>
            {canRules ? (
              <Panel title={t('paperRuleSave')} testId="paper-rule-panel">
                <div className="formal-toolbar">
                  <Input
                    placeholder={t('paperRuleName')}
                    aria-label={t('paperRuleName')}
                    value={ruleName}
                    maxLength={80}
                    onChange={(e) => setRuleName(e.target.value)}
                    style={{ width: 190 }}
                  />
                  <Input
                    aria-label={t('paperRate')}
                    addonBefore={t('paperRate')}
                    type="number"
                    min="0"
                    max="0.01"
                    step="0.000001"
                    value={rate}
                    onChange={(e) => setRate(e.target.value)}
                    style={{ width: 190 }}
                  />
                  <Input
                    aria-label={t('paperMin')}
                    addonBefore={t('paperMin')}
                    type="number"
                    min="0"
                    max="100"
                    step="0.000001"
                    value={minimum}
                    onChange={(e) => setMinimum(e.target.value)}
                    style={{ width: 180 }}
                  />
                  <Input
                    aria-label={t('paperParticipation')}
                    addonBefore={t('paperParticipation')}
                    type="number"
                    min="0.01"
                    max="0.5"
                    step="0.001"
                    value={participation}
                    onChange={(e) => setParticipation(e.target.value)}
                    style={{ width: 220 }}
                  />
                  <Button type="primary" disabled={busy || !ruleName.trim()} onClick={() => void createRule()}>
                    {t('paperRuleSave')}
                  </Button>
                </div>
                <p className="qa-dim formal-note">{t('paperRuleHint')}</p>
              </Panel>
            ) : (
              <Panel title={t('paperRule')}>
                <p className="qa-dim formal-note">{t('paperRuleHint')}</p>
                <Table<PaperRule>
                  className="qa-table"
                  rowKey="id"
                  size="small"
                  pagination={false}
                  dataSource={rules}
                  locale={{ emptyText: tf('ui.empty') }}
                  columns={[
                    { title: t('paperRuleName'), dataIndex: ['config', 'name'] },
                    { title: t('paperRate'), dataIndex: ['config', 'fee_rate'], width: 100 },
                    { title: t('paperMin'), dataIndex: ['config', 'minimum_fee'], width: 100 },
                    { title: t('paperParticipation'), dataIndex: ['config', 'participation'], width: 130 },
                  ]}
                />
              </Panel>
            )}
          </div>
          <Panel title={t('paperTitle')} flush testId="paper-accounts-panel">
            {!items && !error && (
              <div className="formal-loading">
                <Spin />
              </div>
            )}
            {items && (
              <Table
                className="qa-table"
                rowKey="id"
                size="small"
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                dataSource={items}
                locale={{ emptyText: t('paperEmpty') }}
                columns={[
                  { title: t('paperAccountName'), dataIndex: 'name' },
                  {
                    title: tf('ui.id'),
                    dataIndex: 'id',
                    render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
                  },
                  {
                    title: tf('ui.status'),
                    dataIndex: 'integrity_valid',
                    width: 180,
                    render: (v: boolean) =>
                      v ? (
                        <Tag color="success">{tf('ui.enabled')}</Tag>
                      ) : (
                        <Tag color="error">{t('paperIntegrity')}</Tag>
                      ),
                  },
                  {
                    title: tf('ui.actions'),
                    width: 150,
                    render: (_v, row) => (
                      <Link to={'/paper/accounts/' + row.id} className="qa-link">
                        {t('paperOpen')}
                      </Link>
                    ),
                  },
                ]}
              />
            )}
          </Panel>
        </Guard>
      </FormalPage>
    )
  }

  return (
    <FormalPage
      title={`${tn('nav.paper')} · ${tn('nav.paperAccounts')} · ${account?.name ?? short(accountId, 10)}`}
      desc={tf('desc.paperAccounts')}
      status="live"
      actions={
        <Space size={8}>
          <Link to="/paper/accounts" className="qa-link">
            <ArrowLeftOutlined /> {tf('ui.back')}
          </Link>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            disabled={busy}
            onClick={() =>
              void action(async () => {
                setTask(undefined)
                await load(accountId)
              })
            }
          >
            {t('paperRefresh')}
          </Button>
        </Space>
      }
    >
      <Guard perm="paper.manage">
        <Alert type="warning" showIcon message={t('paperHint')} />
        {detailLoading && (
          <Panel>
            <div className="formal-loading">
              <Spin />
            </div>
          </Panel>
        )}
        {error && !account && <Alert type="error" showIcon message={term(t, error)} />}
        {account && (
          <>
            {error && <Alert type="error" showIcon message={term(t, error)} />}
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
            </KpiRow>
            <Panel
              title={t('paperRule')}
              testId="paper-account-rules-panel"
              extra={
                <Space size={8} wrap>
                  <Button
                    size="small"
                    disabled={busy || !!account.pending_task_id || !account.can_advance}
                    onClick={() => void advance()}
                  >
                    {t('paperAdvance')}
                  </Button>
                  <Button size="small" disabled={busy} onClick={() => void download()}>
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
                    <Button
                      size="small"
                      disabled={busy}
                      onClick={() =>
                        void action(async () => {
                          await api('tasks/' + account.pending_task_id + '/cancel', { reason: 'user_request' })
                          await load(account.id)
                        })
                      }
                    >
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
                  dataSource={account.positions}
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
                    max="10000"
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
                  <Button type="primary" disabled={orderDisabled} onClick={() => void submit()}>
                    {t('paperSubmit')}
                  </Button>
                </div>
              </Panel>
            </div>
            <Panel
              title={`${t('paperOrders')} (${account.total_orders})`}
              flush
              testId="paper-orders-panel"
              extra={
                account.orders.length < account.total_orders ? (
                  <Button
                    size="small"
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        const page = await api<{ items: PaperOrder[] }>(
                          'paper-accounts/' +
                            account.id +
                            '/orders?before=' +
                            account.orders[account.orders.length - 1].sequence,
                        )
                        setAccount((old) => (old ? { ...old, orders: [...old.orders, ...page.items] } : old))
                      })
                    }
                  >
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
                    render: (v: string) => (
                      <Tag color={statusColor(v)}>{term(t, 'paper_' + v)}</Tag>
                    ),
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
                          onConfirm={() =>
                            action(async () => {
                              await api('paper-accounts/' + account.id + '/orders/' + o.id + '/cancel', {})
                              await load(account.id)
                            })
                          }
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
                  <Button
                    size="small"
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        const page = await api<{ items: PaperEntry[]; next_cursor: number | null }>(
                          'paper-accounts/' + account.id + '/ledger?before=' + cursor,
                        )
                        setEntries((old) => [...old, ...page.items])
                        setCursor(page.next_cursor)
                      })
                    }
                  >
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
        )}
      </Guard>
    </FormalPage>
  )
}

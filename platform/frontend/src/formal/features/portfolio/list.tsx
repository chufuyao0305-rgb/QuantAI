import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useNavigate } from 'react-router-dom'
import { useState, useRef, useEffect } from 'react'
import i18n from '../../i18n'
import { Button, Alert, Tag, Table, Popconfirm, Input, Select, Checkbox, Modal } from 'antd'
import { KpiRow, KpiCard, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { errorKey, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'confirmed' || status === 'ready') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'blocked' || status === 'stale' || status === 'invalid')
    return 'error'
  if (['queued', 'running', 'cancel_requested', 'evaluating', 'partial', 'retry_wait'].includes(status)) return 'processing'
  return undefined
}

/* ------------------------------------------------------------------ */
/* 组合与再平衡                                                        */
/* ------------------------------------------------------------------ */
const SYNTH_SYMBOLS = ['SYNTH_0', 'SYNTH_1', 'SYNTH_2', 'SYNTH_3']

type PortfolioVersion = {
  id: string
  ordinal: number
  sha256: string
  config: {
    weights: Record<string, string>
    max_weight: string
    max_turnover: string
    cash_weight: string
    source_draft_id: string | null
    excluded_instruments: string[]
    acknowledge_cross_dataset: boolean
    source: { draft_id: string; parent_task_id: string; as_of: string } | null
  }
}

type RebalanceDetail = {
  id: string
  portfolio_id: string
  sha256: string
  status: string
  can_confirm: boolean
  target: PortfolioVersion
  report: {
    account: { account_id: string; session: number; ledger_sha256: string }
    as_of: string
    equity: string
    available_cash: string
    cash_weight: string
    buy_reserve: string
    turnover_ratio: string
    violations: string[]
    orders: unknown[]
    rows: {
      instrument: string
      weight: string
      price: string
      held: number
      target_quantity: number
      delta: number
      buy_reserve: string
      known_session_capacity: number
    }[]
    source: PortfolioVersion['config']['source']
  }
  confirmation: { orders: { order_id: string; instrument: string }[] } | null
}

type PortfolioDraft = { id: string; as_of: string; instruments: string[] }

export function PortfoliosPage({ initialPortfolio = '' }: { initialPortfolio?: string }) {
  const { api, onExpired } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const navigate = useNavigate()
  const [accounts, setAccounts] = useState<{ id: string; name: string; integrity_valid: boolean }[]>([])
  const [items, setItems] = useState<
    { id: string; name: string; account_id: string; integrity_valid: boolean }[] | undefined
  >()
  const [sources, setSources] = useState<{ id: string; integrity_valid: boolean }[]>([])
  const [name, setName] = useState('')
  const [account, setAccount] = useState('')
  const [portfolio, setPortfolio] = useState(initialPortfolio)
  const [versions, setVersions] = useState<
    { id: string; ordinal: number; integrity_valid: boolean; version: PortfolioVersion | null }[]
  >([])
  const [selected, setSelected] = useState('')
  const [weights, setWeights] = useState<Record<string, string>>({ SYNTH_0: '.25', SYNTH_1: '.25' })
  const [maxWeight, setMaxWeight] = useState('.6')
  const [turnover, setTurnover] = useState('1')
  const [draft, setDraft] = useState<PortfolioDraft>()
  const [excluded, setExcluded] = useState<string[]>([])
  const [ack, setAck] = useState(false)
  const [plans, setPlans] = useState<{ id: string; status: string; integrity_valid: boolean }[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [view, setView] = useState<RebalanceDetail>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, refresh] = useState(0)
  const keys = useRef(new Map<string, string>())
  const key = (s: string) => {
    let k = keys.current.get(s)
    if (!k) {
      k = crypto.randomUUID()
      keys.current.set(s, k)
    }
    return k
  }
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'portfolioError')
    if (code) setError(code)
  }
  const fmt = (v: string | number) =>
    new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', { maximumFractionDigits: 6 }).format(
      Number(v),
    )
  const reason = (code: string) => t(i18n.exists(code, { ns: 'identity' }) ? code : 'portfolioError')
  async function action(f: () => Promise<void>) {
    setBusy(true)
    setError('')
    try {
      await f()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: { id: string; name: string; integrity_valid: boolean }[] }>('paper-accounts'),
      api<{ items: { id: string; name: string; account_id: string; integrity_valid: boolean }[] }>('portfolios'),
      api<{ items: { id: string; integrity_valid: boolean }[] }>('joint-drafts'),
    ])
      .then(([a, p, s]) => {
        if (!active) return
        setAccounts(a.items)
        setItems(p.items)
        setSources(s.items)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  useEffect(() => {
    if (!initialPortfolio) return
    let active = true
    Promise.all([
      api<{ items: typeof versions }>('portfolios/' + initialPortfolio + '/targets'),
      api<{ items: typeof plans; next_cursor: string | null }>('portfolios/' + initialPortfolio + '/plans'),
    ]).then(([targets, proposals]) => {
      if (!active) return
      setVersions(targets.items)
      setSelected(targets.items.find((version) => version.integrity_valid)?.id ?? '')
      setPlans(proposals.items)
      setCursor(proposals.next_cursor)
    }).catch((reason) => {
      if (active) fail(reason)
    })
    return () => { active = false }
  }, [api, onExpired, initialPortfolio])

  async function reload(id: string) {
    const [v, p] = await Promise.all([
      api<{ items: typeof versions }>('portfolios/' + id + '/targets'),
      api<{ items: typeof plans; next_cursor: string | null }>('portfolios/' + id + '/plans'),
    ])
    setVersions(v.items)
    setPlans(p.items)
    setCursor(p.next_cursor)
    return v.items
  }

  async function choose(id: string) {
    setPortfolio(id)
    setSelected('')
    setDraft(undefined)
    setExcluded([])
    setAck(false)
    setView(undefined)
    if (id) {
      const list = await reload(id)
      setSelected(list.find((v) => v.integrity_valid)?.id ?? '')
    } else {
      setVersions([])
      setPlans([])
    }
  }

  async function create() {
    const body = { name, account_id: account }
    const s = 'create:' + JSON.stringify(body)
    await action(async () => {
      const p = await api<{ id: string }>('portfolios', body, key(s))
      keys.current.delete(s)
      refresh((n) => n + 1)
      await choose(p.id)
    })
  }

  async function loadDraft(id: string) {
    setAck(false)
    setExcluded([])
    if (!id) {
      setDraft(undefined)
      setWeights({ SYNTH_0: '.25', SYNTH_1: '.25' })
      return
    }
    const d = await api<PortfolioDraft>('joint-drafts/' + id)
    setDraft(d)
    const known = d.instruments.filter((s) => SYNTH_SYMBOLS.includes(s))
    setWeights(Object.fromEntries(known.map((s) => [s, (0.8 / known.length).toFixed(6)])))
  }

  async function save() {
    const body = {
      parent_version_id: versions[0]?.id ?? null,
      weights: Object.fromEntries(
        SYNTH_SYMBOLS.filter((s) => Number(weights[s] ?? 0) > 0).map((s) => [s, weights[s]]),
      ),
      max_weight: maxWeight,
      max_turnover: turnover,
      source_draft_id: draft?.id ?? null,
      excluded_instruments: excluded,
      acknowledge_cross_dataset: ack,
    }
    const s = portfolio + ':target:' + JSON.stringify(body)
    await action(async () => {
      const v = await api<PortfolioVersion>('portfolios/' + portfolio + '/targets', body, key(s))
      keys.current.delete(s)
      await reload(portfolio)
      setSelected(v.id)
    })
  }

  async function generate() {
    await action(async () => {
      const p = items?.find((p) => p.id === portfolio)
      if (!p) return
      const a = await api<{ session: number; ledger_sha256: string }>('paper-accounts/' + p.account_id)
      const body = {
        target_version_id: selected,
        expected_session: a.session,
        expected_ledger_sha256: a.ledger_sha256,
      }
      const s = portfolio + ':plan:' + JSON.stringify(body)
      const v = await api<RebalanceDetail>('portfolios/' + portfolio + '/plans', body, key(s))
      keys.current.delete(s)
      setView(v)
      await reload(portfolio)
    })
  }

  async function openPlan(id: string) {
    await action(async () => setView(await api<RebalanceDetail>('rebalance-plans/' + id)))
  }

  async function confirm() {
    if (!view) return
    const s = view.id + ':confirm'
    await action(async () => {
      await api('rebalance-plans/' + view.id + '/confirm', { plan_sha256: view.sha256 }, key(s))
      keys.current.delete(s)
      setView(await api<RebalanceDetail>('rebalance-plans/' + view.id))
      await reload(portfolio)
    })
  }

  async function download() {
    if (!view) return
    await action(async () => {
      const response = await fetch('/api/v1/rebalance-plans/' + view.id + '/export')
      if (!response.ok) throw response.status === 401 ? 'expired' : 'portfolioError'
      const url = URL.createObjectURL(await response.blob())
      const a = document.createElement('a')
      a.href = url
      a.download = 'rebalance-plan.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    })
  }

  const current = versions.find((v) => v.id === selected)?.version
  const selectedPortfolio = items?.find((p) => p.id === portfolio)
  const weightsInvalid =
    Object.values(weights).some((v) => !Number.isFinite(Number(v)) || Number(v) < 0) ||
    Object.values(weights).reduce((n, v) => n + Number(v), 0) > 1.0000000001 ||
    (!!draft && !ack)

  const closeReview = <Button onClick={() => setView(undefined)}>{t('portfolioClose')}</Button>
  const review = view && (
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
          {
            title: t('portfolioPrice'),
            dataIndex: 'price',
            width: 120,
            render: (v: string) => fmt(v),
          },
          { title: t('portfolioHeld'), dataIndex: 'held', width: 100 },
          { title: t('portfolioTargetQty'), dataIndex: 'target_quantity', width: 110 },
          { title: t('portfolioDelta'), dataIndex: 'delta', width: 100 },
          {
            title: t('portfolioReserve'),
            dataIndex: 'buy_reserve',
            width: 130,
            render: (v: string) => fmt(v),
          },
          { title: t('portfolioCapacity'), dataIndex: 'known_session_capacity', width: 150 },
        ]}
      />
      <div className="formal-row-actions">
        <Popconfirm
          title={t('portfolioConfirmAsk')}
          okText={t('portfolioConfirm')}
          cancelText={t('keepSession')}
          onConfirm={() => void confirm()}
          disabled={busy || !view.can_confirm}
        >
          <Button type="primary" disabled={busy || !view.can_confirm}>
            {t('portfolioConfirmReview')}
          </Button>
        </Popconfirm>
        <Button disabled={busy} onClick={() => void download()}>
          {t('portfolioExport')}
        </Button>
        <Button
          disabled={busy}
          onClick={() => {
            const id = view.report.account.account_id
            setView(undefined)
            navigate('/paper/accounts/' + id)
          }}
        >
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
          <Button
            size="small"
            onClick={() => {
              const id = view.report.source!.parent_task_id
              setView(undefined)
              window.dispatchEvent(new CustomEvent('quantai-joint-open', { detail: id }))
              navigate('/screening/joint')
            }}
          >
            {t('portfolioJoint')}
          </Button>
        </>
      )}
    </>
  )

  return (
    <FormalPage
      title={initialPortfolio ? tf('title.portfolioRebalance') : tn('nav.portfolios')}
      desc={tf(initialPortfolio ? 'desc.portfolioRebalance' : 'desc.portfolios')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={busy}
          onClick={() =>
            void action(async () => {
              refresh((n) => n + 1)
              if (portfolio) await reload(portfolio)
            })
          }
        >
          {t('portfolioRefresh')}
        </Button>
      }
    >
      <Guard perm="portfolios.manage">
        <Alert type="warning" showIcon message={t('portfolioHint')} />
        {error && !view && <Alert type="error" showIcon message={term(t, error)} />}
        <KpiRow>
          <KpiCard label={t('portfolioTitle')} value={items?.length ?? '—'} testId="portfolios-count-kpi" />
          <KpiCard label={t('portfolioVersion')} value={versions.length} />
          <KpiCard label={t('portfolioEmptyPlans')} value={plans.length} testId="portfolios-plans-kpi" />
          <KpiCard
            label={t('portfolioAccount')}
            value={selectedPortfolio ? short(selectedPortfolio.account_id, 10) : '—'}
            foot={selectedPortfolio?.name}
          />
        </KpiRow>
        <div className="formal-grid-2">
          {!initialPortfolio && <Panel title={t('portfolioCreate')} testId="portfolio-create-panel">
            <div className="formal-toolbar">
              <Input
                placeholder={t('portfolioName')}
                aria-label={t('portfolioName')}
                value={name}
                maxLength={80}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 220 }}
              />
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioAccount')}
                placeholder={t('portfolioAccount')}
                value={account || undefined}
                onChange={setAccount}
                options={accounts.map((a) => ({ value: a.id, label: a.name, disabled: !a.integrity_valid }))}
              />
              <Button type="primary" disabled={busy || !name.trim() || !account} onClick={() => void create()}>
                {t('portfolioCreate')}
              </Button>
            </div>
            {items?.length === 0 && <p className="qa-dim formal-note">{t('portfolioEmpty')}</p>}
          </Panel>}
          <Panel title={t('portfolioSelect')} testId="portfolio-select-panel">
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioSelect')}
                disabled={busy || !!initialPortfolio}
                value={portfolio || undefined}
                placeholder={t('portfolioSelect')}
                onChange={(v) => void action(() => choose(v))}
                options={(items ?? []).map((p) => ({
                  value: p.id,
                  label: p.name,
                  disabled: !p.integrity_valid,
                }))}
              />
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioVersion')}
                disabled={busy || !portfolio}
                value={selected || undefined}
                placeholder={t('portfolioVersion')}
                onChange={setSelected}
                options={versions.map((v) => ({
                  value: v.id,
                  label: `v${v.ordinal} · ${short(v.id, 12)}`,
                  disabled: !v.integrity_valid,
                }))}
              />
              <Button type="primary" disabled={busy || !selected} onClick={() => void generate()}>
                {t('portfolioGenerate')}
              </Button>
            </div>
            {current && (
              <p className="qa-dim formal-note">
                v{current.ordinal} · <span className="qa-mono qa-small">{current.sha256}</span> · {t('portfolioCash')}:{' '}
                {current.config.cash_weight}
              </p>
            )}
            {portfolio && !initialPortfolio && (
              <>
                <h4 className="formal-subhead">{t('portfolioSave')}</h4>
                <p className="qa-dim formal-note">{t('portfolioWeightsHint')}</p>
                <div className="formal-toolbar">
                  {SYNTH_SYMBOLS.map((s) => (
                    <Input
                      key={s}
                      type="number"
                      min="0"
                      max="1"
                      step="0.000001"
                      addonBefore={`${t('portfolioWeight')} ${s}`}
                      aria-label={t('portfolioWeight') + ' ' + s}
                      disabled={busy}
                      value={weights[s] ?? '0'}
                      onChange={(e) => setWeights((old) => ({ ...old, [s]: e.target.value }))}
                      style={{ width: 210 }}
                    />
                  ))}
                </div>
                <div className="formal-toolbar">
                  <Input
                    aria-label={t('portfolioMaxWeight')}
                    addonBefore={t('portfolioMaxWeight')}
                    type="number"
                    min="0.000001"
                    max="1"
                    step="0.000001"
                    disabled={busy}
                    value={maxWeight}
                    onChange={(e) => setMaxWeight(e.target.value)}
                    style={{ width: 230 }}
                  />
                  <Input
                    aria-label={t('portfolioTurnoverCap')}
                    addonBefore={t('portfolioTurnoverCap')}
                    type="number"
                    min="0.000001"
                    max="2"
                    step="0.000001"
                    disabled={busy}
                    value={turnover}
                    onChange={(e) => setTurnover(e.target.value)}
                    style={{ width: 230 }}
                  />
                  <Select
                    style={{ minWidth: 260 }}
                    aria-label={t('portfolioDraft')}
                    disabled={busy}
                    value={draft?.id ?? ''}
                    onChange={(v) => void action(() => loadDraft(v))}
                    options={[
                      { value: '', label: t('portfolioManual') },
                      ...sources.map((d) => ({ value: d.id, label: d.id, disabled: !d.integrity_valid })),
                    ]}
                  />
                  <Button
                    type="primary"
                    disabled={busy || weightsInvalid}
                    onClick={() => void save()}
                  >
                    {t('portfolioSave')}
                  </Button>
                </div>
                {draft && (
                  <>
                    <p className="qa-dim formal-note">
                      {t('portfolioCutoff')}: {draft.as_of}
                    </p>
                    <p className="qa-dim formal-note">{t('portfolioSourceHint')}</p>
                    <div className="formal-toolbar">
                      {draft.instruments.map((s) => (
                        <Checkbox
                          key={s}
                          checked={excluded.includes(s)}
                          onChange={(e) => {
                            setExcluded((old) =>
                              e.target.checked ? [...old, s] : old.filter((x) => x !== s),
                            )
                            if (e.target.checked && SYNTH_SYMBOLS.includes(s))
                              setWeights((old) => ({ ...old, [s]: '0' }))
                          }}
                        >
                          {t('portfolioExclude')} {s}
                        </Checkbox>
                      ))}
                    </div>
                    <Checkbox checked={ack} onChange={(e) => setAck(e.target.checked)}>
                      {t('portfolioSourceAck')}
                    </Checkbox>
                  </>
                )}
                <p className="qa-dim formal-note formal-inner-note">{t('portfolioNoIndustry')}</p>
                {versions.some((v) => !v.integrity_valid) && (
                  <Alert type="error" showIcon message={t('portfolioIntegrity')} />
                )}
              </>
            )}
          </Panel>
        </div>
        {review && initialPortfolio && (
          <Panel title={t('portfolioView')} extra={closeReview} testId="rebalance-review">
            {review}
          </Panel>
        )}
        <Panel
          title={t('portfolioEmptyPlans')}
          flush
          testId="portfolio-plans-panel"
          extra={
            cursor ? (
              <Button
                size="small"
                disabled={busy}
                onClick={() =>
                  void action(async () => {
                    const next = await api<{ items: typeof plans; next_cursor: string | null }>(
                      'portfolios/' + portfolio + '/plans?before=' + cursor,
                    )
                    setPlans((old) => [...old, ...next.items])
                    setCursor(next.next_cursor)
                  })
                }
              >
                {t('portfolioMore')}
              </Button>
            ) : null
          }
        >
          <Table
            className="qa-table"
            rowKey="id"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={plans}
            locale={{ emptyText: t('portfolioEmptyPlans') }}
            columns={[
              {
                title: tf('ui.id'),
                dataIndex: 'id',
                render: (v: string) => <span className="qa-mono qa-small">{short(v, 18)}</span>,
              },
              {
                title: t('portfolioStatus'),
                dataIndex: 'status',
                width: 180,
                render: (v: string) => <Tag color={statusColor(v)}>{term(t, 'portfolio_' + v)}</Tag>,
              },
              {
                title: tf('ui.status'),
                dataIndex: 'integrity_valid',
                width: 170,
                render: (v: boolean) =>
                  v ? <Tag color="success">{tf('ui.enabled')}</Tag> : <Tag color="error">{t('portfolioIntegrity')}</Tag>,
              },
              {
                title: tf('ui.actions'),
                width: 190,
                render: (_v, row) => (
                  <a className="qa-link" onClick={() => void openPlan(row.id)}>
                    {t('portfolioView')}
                  </a>
                ),
              },
            ]}
          />
        </Panel>
        {review && !initialPortfolio && (
          <Modal
            width={1180}
            open
            title={t('portfolioView')}
            onCancel={() => setView(undefined)}
            footer={closeReview}
          >
            {review}
          </Modal>
        )}
      </Guard>
    </FormalPage>
  )
}

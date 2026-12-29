import { useEffect, useRef, useState } from 'react'
import { useFormal } from '../../context'
import { errorKey } from '../shared'
import { PortfolioDraft, PortfolioVersion, RebalanceDetail, SYNTH_SYMBOLS } from './types'

export type PortfolioVersionItem = {
  id: string
  ordinal: number
  integrity_valid: boolean
  version: PortfolioVersion | null
}
export type PlanSummary = { id: string; status: string; integrity_valid: boolean }

export function usePortfolioController(initialPortfolio: string) {
  const { api, onExpired } = useFormal()
  const [accounts, setAccounts] = useState<{ id: string; name: string; integrity_valid: boolean }[]>([])
  const [items, setItems] = useState<
    {
      id: string
      name: string
      account_id: string
      integrity_valid: boolean
      account_name?: string
      as_of?: string
      equity?: string
      cash?: string
      holdings_count?: number
      latest_target_id?: string | null
    }[]
  >()
  const [sources, setSources] = useState<{ id: string; integrity_valid: boolean }[]>([])
  const [name, setName] = useState('')
  const [account, setAccount] = useState('')
  const [portfolio, setPortfolio] = useState(initialPortfolio)
  const [versions, setVersions] = useState<PortfolioVersionItem[]>([])
  const [selected, setSelected] = useState('')
  const [weights, setWeights] = useState<Record<string, string>>({})
  const [maxWeight, setMaxWeight] = useState('.6')
  const [turnover, setTurnover] = useState('1')
  const [draft, setDraft] = useState<PortfolioDraft>()
  const [excluded, setExcluded] = useState<string[]>([])
  const [ack, setAck] = useState(false)
  const [plans, setPlans] = useState<PlanSummary[]>([])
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
      api<{
        items: {
          id: string
          name: string
          account_id: string
          integrity_valid: boolean
          account_name?: string
          as_of?: string
          equity?: string
          cash?: string
          holdings_count?: number
          latest_target_id?: string | null
        }[]
      }>('portfolios'),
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
      api<{ items: PortfolioVersionItem[] }>('portfolios/' + initialPortfolio + '/targets'),
      api<{ items: PlanSummary[]; next_cursor: string | null }>('portfolios/' + initialPortfolio + '/plans'),
    ])
      .then(([targets, proposals]) => {
        if (!active) return
        setVersions(targets.items)
        setSelected(targets.items.find((version) => version.integrity_valid)?.id ?? '')
        setPlans(proposals.items)
        setCursor(proposals.next_cursor)
        const latest = targets.items.find((item) => item.integrity_valid && item.version)?.version
        setWeights(latest?.config.weights ? { ...latest.config.weights } : {})
      })
      .catch((reason) => {
        if (active) fail(reason)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, initialPortfolio])

  async function reload(id: string) {
    const [v, p] = await Promise.all([
      api<{ items: PortfolioVersionItem[] }>('portfolios/' + id + '/targets'),
      api<{ items: PlanSummary[]; next_cursor: string | null }>('portfolios/' + id + '/plans'),
    ])
    setVersions(v.items)
    setPlans(p.items)
    setCursor(p.next_cursor)
    const latest = v.items.find((item) => item.integrity_valid && item.version)?.version
    setWeights(latest?.config.weights ? { ...latest.config.weights } : {})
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
      const latest = versions.find((item) => item.integrity_valid && item.version)?.version
      setWeights(latest?.config.weights ? { ...latest.config.weights } : {})
      return
    }
    const d = await api<PortfolioDraft>('joint-drafts/' + id)
    setDraft(d)
    const known = d.instruments.filter((s) => SYNTH_SYMBOLS.includes(s) || /^CN:(SH|SZ|BJ):\d{6}$/.test(s))
    if (known.length) {
      setWeights(Object.fromEntries(known.map((s) => [s, (0.8 / known.length).toFixed(6)])))
    }
  }

  async function optimize(method: 'risk_parity' | 'min_variance') {
    if (!portfolio) return
    await action(async () => {
      const cap = Math.min(1, Math.max(0.05, Number(maxWeight) || 0.5))
      const res = await api<{
        suggested_weights?: Record<string, number>
        weights?: Record<string, number>
        proposed?: { weights?: Record<string, number> }
      }>(`portfolios/${portfolio}/optimize?method=${method}&max_weight=${cap}`)
      const suggested = res.suggested_weights ?? res.proposed?.weights ?? res.weights ?? {}
      const entries = Object.entries(suggested).filter(([, v]) => Number.isFinite(Number(v)) && Number(v) > 0)
      if (entries.length) {
        setWeights(Object.fromEntries(entries.map(([k, v]) => [k, Number(v).toFixed(6)])))
      }
    })
  }

  async function save() {
    const body = {
      parent_version_id: versions[0]?.id ?? null,
      weights: Object.fromEntries(
        Object.entries(weights)
          .filter(([s, v]) => (SYNTH_SYMBOLS.includes(s) || /^CN:(SH|SZ|BJ):\d{6}$/.test(s)) && Number(v ?? 0) > 0)
          .map(([s, v]) => [s, v]),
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
      const p = items?.find((entry) => entry.id === portfolio)
      if (!p) return
      const a = await api<{ session: number; ledger_sha256: string }>('paper-accounts/' + p.account_id)
      const body = { target_version_id: selected, expected_session: a.session, expected_ledger_sha256: a.ledger_sha256 }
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

  async function loadMorePlans() {
    if (!cursor) return
    await action(async () => {
      const next = await api<{ items: PlanSummary[]; next_cursor: string | null }>('portfolios/' + portfolio + '/plans?before=' + cursor)
      setPlans((old) => [...old, ...next.items])
      setCursor(next.next_cursor)
    })
  }

  return {
    accounts,
    items,
    sources,
    name,
    setName,
    account,
    setAccount,
    portfolio,
    versions,
    selected,
    setSelected,
    weights,
    setWeights,
    maxWeight,
    setMaxWeight,
    turnover,
    setTurnover,
    draft,
    excluded,
    setExcluded,
    ack,
    setAck,
    plans,
    cursor,
    view,
    setView,
    busy,
    error,
    action,
    refresh,
    reload,
    choose,
    create,
    loadDraft,
    optimize,
    save,
    generate,
    openPlan,
    confirm,
    download,
    loadMorePlans,
  }
}

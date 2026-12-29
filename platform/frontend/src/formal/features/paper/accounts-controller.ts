import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useFormal } from '../../context'
import { PaperOrder, errorKey } from '../shared'
import {
  PaperAccount,
  PaperAccountListItem,
  PaperEntry,
  PaperRule,
  PaperTask,
  useLabels,
} from './accounts-types'

export function usePaperAccountsController() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const canRules = can('paper.rules.manage')
  const { accountId } = useParams<{ accountId?: string }>()
  const navigate = useNavigate()
  const [rules, setRules] = useState<PaperRule[]>([])
  const [items, setItems] = useState<PaperAccountListItem[]>()
  const [pitDatasets, setPitDatasets] = useState<{ id: string; start_date: string; end_date: string; instrument_count: number }[]>([])
  const [pitDatasetId, setPitDatasetId] = useState('')
  const [mode, setMode] = useState<'replay' | 'forward'>('forward')
  const [useSynthetic, setUseSynthetic] = useState(false)
  const [performance, setPerformance] = useState<{ risk?: { drawdown?: string; equity?: string }; fill_count?: number }>()
  const [revision, refresh] = useState(0)
  const [ruleName, setRuleName] = useState('')
  const [rate, setRate] = useState('0.0003')
  const [minimum, setMinimum] = useState('5')
  const [participation, setParticipation] = useState('0.1')
  const [name, setName] = useState('')
  const [initial, setInitial] = useState('100000')
  const [rule, setRule] = useState('')
  const [account, setAccount] = useState<PaperAccount>()
  const [symbol, setSymbol] = useState('')
  const [side, setSide] = useState('buy')
  const [quantity, setQuantity] = useState(100)
  const [price, setPrice] = useState('20')
  const [tif, setTif] = useState('GTC')
  const [entries, setEntries] = useState<PaperEntry[]>([])
  const [cursor, setCursor] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [detailLoading, setDetailLoading] = useState(false)
  const [task, setTask] = useState<PaperTask>()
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
      api<{ items: PaperAccountListItem[] }>('paper-accounts'),
      api<{ items: { id: string; start_date: string; end_date: string; instrument_count: number }[] }>('pit-datasets').catch(() => ({ items: [] })),
    ])
      .then(([r, a, p]) => {
        if (!active) return
        setRules(r.items)
        setItems(a.items)
        setPitDatasets(p.items)
        setPitDatasetId((prev) => prev || p.items[0]?.id || '')
        if (!p.items.length) setUseSynthetic(true)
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
    setSymbol((prev) => (prev && a.bars.some((b) => b.instrument_id === prev) ? prev : a.bars[0]?.instrument_id ?? ''))
    setEntries(l.items)
    setCursor(l.next_cursor)
    api<{ risk?: { drawdown?: string; equity?: string }; fill_count?: number }>('paper-accounts/' + id + '/performance')
      .then(setPerformance)
      .catch(() => setPerformance(undefined))
    return a
  }

  useEffect(() => {
    if (!accountId) {
      setAccount(undefined)
      setEntries([])
      setCursor(null)
      setTask(undefined)
      setPerformance(undefined)
      return
    }
    let active = true
    setDetailLoading(true)
    setError('')
    setPerformance(undefined)
    Promise.all([
      api<PaperAccount>('paper-accounts/' + accountId),
      api<{ items: PaperEntry[]; next_cursor: number | null }>('paper-accounts/' + accountId + '/ledger'),
    ])
      .then(([a, l]) => {
        if (!active) return
        setAccount(a)
        setSymbol((prev) => (prev && a.bars.some((b) => b.instrument_id === prev) ? prev : a.bars[0]?.instrument_id ?? ''))
        setEntries(l.items)
        setCursor(l.next_cursor)
        setDetailLoading(false)
        api<{ risk?: { drawdown?: string; equity?: string }; fill_count?: number }>('paper-accounts/' + accountId + '/performance')
          .then((p) => {
            if (active) setPerformance(p)
          })
          .catch(() => {
            if (active) setPerformance(undefined)
          })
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
    const body: Record<string, unknown> = { name, initial_cash: initial, rule_id: rule }
    if (!useSynthetic) {
      if (!pitDatasetId) throw 'paperError'
      body.pit_dataset_id = pitDatasetId
      body.mode = mode
    }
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

  async function cancelPendingTask() {
    if (!account?.pending_task_id) return
    await action(async () => {
      await api('tasks/' + account.pending_task_id + '/cancel', { reason: 'user_request' })
      await load(account.id)
    })
  }

  async function loadMoreOrders() {
    if (!account) return
    await action(async () => {
      const page = await api<{ items: PaperOrder[] }>(
        'paper-accounts/' + account.id + '/orders?before=' + account.orders[account.orders.length - 1].sequence,
      )
      setAccount((old) => (old ? { ...old, orders: [...old.orders, ...page.items] } : old))
    })
  }

  async function cancelOrder(orderId: string) {
    if (!account) return
    await action(async () => {
      await api('paper-accounts/' + account.id + '/orders/' + orderId + '/cancel', {})
      await load(account.id)
    })
  }

  async function loadMoreLedger() {
    if (!account || !cursor) return
    await action(async () => {
      const page = await api<{ items: PaperEntry[]; next_cursor: number | null }>(
        'paper-accounts/' + account.id + '/ledger?before=' + cursor,
      )
      setEntries((old) => [...old, ...page.items])
      setCursor(page.next_cursor)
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

  return {
    tn,
    tf,
    t,
    canRules,
    accountId,
    rules,
    items,
    refresh,
    ruleName,
    setRuleName,
    rate,
    setRate,
    minimum,
    setMinimum,
    participation,
    setParticipation,
    name,
    setName,
    initial,
    setInitial,
    rule,
    setRule,
    pitDatasets,
    pitDatasetId,
    setPitDatasetId,
    mode,
    setMode,
    useSynthetic,
    setUseSynthetic,
    performance,
    account,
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
    entries,
    cursor,
    busy,
    error,
    detailLoading,
    task,
    setTask,
    fmt,
    load,
    action,
    createRule,
    create,
    submit,
    advance,
    download,
    cancelPendingTask,
    loadMoreOrders,
    cancelOrder,
    loadMoreLedger,
    orderDisabled,
  }
}

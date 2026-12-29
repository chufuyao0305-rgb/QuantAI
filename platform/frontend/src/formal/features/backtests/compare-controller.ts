import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useSearchParams } from 'react-router-dom'
import { errorKey } from '../shared'
import {
  compareRunRoute,
  type CompareRef,
  type CompareReport,
  type CompareRun,
  type Family,
  type Metric,
  type ReportIndex,
  type StrategyVersion,
} from './compare-types'

export function useCompareLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

export function useBacktestCompareController() {
  const { api, onExpired, can } = useFormal()
  const { t, instance } = useCompareLabels()
  const canManage = can('strategies.manage')
  const [revision, refresh] = useState(0)
  const [families, setFamilies] = useState<Family[]>([])
  const [family, setFamily] = useState('')
  const [versions, setVersions] = useState<StrategyVersion[]>([])
  const [version, setVersion] = useState('')
  const [predictions, setPredictions] = useState<{ id: string }[]>([])
  const [search] = useSearchParams()
  const incoming = useRef(search.get('prediction'))
  const [prediction, setPrediction] = useState('')
  const [kind, setKind] = useState('close_momentum')
  const [name, setName] = useState('')
  const [windowSize, setWindow] = useState(1)
  const [topk, setTopk] = useState(2)
  const [drop, setDrop] = useState(1)
  const [engine, setEngine] = useState('qlib')
  const [runs, setRuns] = useState<CompareRun[]>()
  const [selected, setSelected] = useState<string[]>([])
  const initialSelection = useRef(search.get('ids'))
  const [reports, setReports] = useState<ReportIndex[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [report, setReport] = useState<CompareReport>()
  const [detail, setDetail] = useState<unknown>()
  const [versionDetail, setVersionDetail] = useState<StrategyVersion>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const keys = useRef(new Map<string, string>())
  const chosen = families.find((f) => f.id === family)
  const rank = chosen?.kind === 'prediction_topk_dropout'
  const selectedVersion = versions.find((v) => v.id === version)

  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'm3bError')
    if (code) setError(code)
  }

  useEffect(() => {
    setVersions([])
  }, [family])

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: Family[] }>('strategies'),
      api<{ items: { id: string }[] }>('predictions'),
      api<{ items: CompareRun[] }>('backtests'),
      api<{ items: CompareRun[] }>('prediction-backtests'),
      api<{ items: ReportIndex[]; next_cursor: string | null }>('backtest-comparisons'),
    ])
      .then(([f, p, b, r, c]) => {
        if (!active) return
        setFamilies(f.items)
        setPredictions(p.items)
        const id = incoming.current
        if (id && p.items.some(item => item.id === id)) {
          setKind('prediction_topk_dropout')
          setPrediction(id)
          incoming.current = null
        }
        setRuns([
          ...b.items.map((x) => ({ ...x, kind: 'backtest' as const })),
          ...r.items.map((x) => ({ ...x, kind: 'prediction_backtest' as const })),
        ])
        if (initialSelection.current != null) {
          const ids = new Set(initialSelection.current.split(','))
          setSelected(b.items.filter(r => ids.has(r.task_id) && r.status === 'succeeded').slice(0, 8).map(r => r.task_id))
          initialSelection.current = null
        }
        setReports(c.items)
        setCursor(c.next_cursor)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  useEffect(() => {
    let active = true
    if (family)
      api<{ items: StrategyVersion[] }>('strategies/' + family + '/versions')
        .then((r) => {
          if (active) {
            setVersions(r.items)
            setVersion((v) => (r.items.some((x) => x.id === v) ? v : r.items[0]?.id ?? ''))
          }
        })
        .catch((e) => {
          if (active) fail(e)
        })
    else setVersion('')
    return () => {
      active = false
    }
  }, [api, onExpired, family, revision])

  useEffect(() => {
    const v = selectedVersion
    if (v) {
      setWindow(v.config.params.window ?? 1)
      setTopk(v.config.params.topk ?? 2)
      setDrop(v.config.params.n_drop ?? 1)
      setPrediction(String(v.config.provenance.prediction_id ?? ''))
    }
  }, [version, selectedVersion?.sha256])

  useEffect(() => {
    if (!runs?.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))) return
    const timer = setTimeout(() => refresh((n) => n + 1), 3000)
    return () => clearTimeout(timer)
  }, [runs])

  useEffect(() => {
    const reload = () => refresh((n) => n + 1)
    window.addEventListener('quantai-ml-refresh', reload)
    return () => window.removeEventListener('quantai-ml-refresh', reload)
  }, [])

  async function action(signature: string, fn: (key: string) => Promise<void>) {
    setBusy(true)
    setError('')
    const key = keys.current.get(signature) ?? crypto.randomUUID()
    keys.current.set(signature, key)
    try {
      await fn(key)
      keys.current.delete(signature)
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  function reload() {
    setError('')
    refresh((n) => n + 1)
  }

  async function createFamily() {
    const body = {
      name,
      kind,
      params: kind === 'close_momentum' ? { window: windowSize } : { topk, n_drop: drop },
      ...(kind === 'prediction_topk_dropout' ? { prediction_id: prediction } : {}),
    }
    await action('family:' + JSON.stringify(body), async () => {
      const f = await api<Family>('strategies', body)
      setFamily(f.id)
      setName('')
    })
  }

  async function derive() {
    const body = {
      parent_version_id: version,
      params: rank ? { topk, n_drop: drop } : { window: windowSize },
      ...(rank && prediction ? { prediction_id: prediction } : {}),
    }
    await action('derive:' + family + JSON.stringify(body), async (key) => {
      const v = await api<StrategyVersion>('strategies/' + family + '/versions', body, key)
      setVersion(v.id)
    })
  }

  async function runBacktest() {
    await action('run:' + version + engine, async (key) => {
      await api(
        rank ? 'prediction-backtests' : 'backtests',
        {
          strategy_version_id: version,
          ...(!rank ? { engine } : {}),
        },
        key,
      )
    })
  }

  const runItems = runs ?? []
  const succeeded = runItems.filter((r) => r.status === 'succeeded').length
  const activeRuns = runItems.filter((r) => ['queued', 'running', 'cancel_requested'].includes(r.status)).length

  async function compareSelected() {
    await action('compare:' + selected.join(','), async (key) => {
      const refs = selected.map((id) => ({
        kind: runItems.find((r) => r.task_id === id)!.kind,
        run_id: id,
      }))
      setReport(await api<CompareReport>('backtest-comparisons', { runs: refs }, key))
    })
  }

  async function reproduceRun(row: CompareRun) {
    const ref: CompareRef = { kind: row.kind, run_id: row.task_id }
    await action('reproduce:' + row.task_id, async (key) => {
      await api(compareRunRoute(ref) + '/' + row.task_id + '/reproductions', {}, key)
    })
  }

  function cancelRun(row: CompareRun) {
    const ref: CompareRef = { kind: row.kind, run_id: row.task_id }
    return action('cancel:' + row.task_id, async () => {
      await api(compareRunRoute(ref) + '/' + row.task_id + '/cancel', { reason: 'user_request' })
    })
  }

  async function loadMoreReports() {
    if (!cursor) return
    try {
      const page = await api<{ items: ReportIndex[]; next_cursor: string | null }>(
        'backtest-comparisons?before=' + cursor,
      )
      setReports((old) => [...old, ...page.items.filter((x) => !old.some((o) => o.id === x.id))])
      setCursor(page.next_cursor)
    } catch (e) {
      fail(e)
    }
  }

  function formatMetric(m?: Metric) {
    if (!m || m.value === null) return '— (' + t(m?.reason ?? 'MISSING_EQUITY') + ')'
    return new Intl.NumberFormat(
      instance.language === 'zh' ? 'zh-CN' : 'en-US',
      m.unit === 'ratio'
        ? { style: 'percent', maximumFractionDigits: 4 }
        : m.unit === 'CNY'
          ? { style: 'currency', currency: 'CNY', maximumFractionDigits: 2 }
          : { maximumFractionDigits: 6 },
    ).format(m.value)
  }

  async function downloadReport(id: string) {
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/v1/backtest-comparisons/' + id + '/export')
      if (response.status === 401) throw 'expired'
      if (!response.ok) throw 'unavailable'
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'backtest-comparison.json'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function openRun(ref: CompareRef) {
    try {
      setDetail(await api(compareRunRoute(ref) + '/' + ref.run_id))
    } catch (e) {
      fail(e)
    }
  }

  async function openVersion(id: string) {
    try {
      setVersionDetail(await api<StrategyVersion>('strategy-versions/' + id))
    } catch (e) {
      fail(e)
    }
  }

  async function openReport(id: string) {
    try {
      setReport(await api<CompareReport>('backtest-comparisons/' + id))
    } catch (e) {
      fail(e)
    }
  }

  return {
    canManage,
    families,
    family,
    setFamily,
    versions,
    version,
    setVersion,
    predictions,
    prediction,
    setPrediction,
    kind,
    setKind,
    name,
    setName,
    windowSize,
    setWindow,
    topk,
    setTopk,
    drop,
    setDrop,
    engine,
    setEngine,
    runs,
    runItems,
    succeeded,
    activeRuns,
    selected,
    setSelected,
    reports,
    cursor,
    report,
    setReport,
    detail,
    setDetail,
    versionDetail,
    setVersionDetail,
    busy,
    error,
    rank,
    selectedVersion,
    reload,
    createFamily,
    derive,
    runBacktest,
    compareSelected,
    reproduceRun,
    cancelRun,
    loadMoreReports,
    formatMetric,
    downloadReport,
    openRun,
    openVersion,
    openReport,
  }
}

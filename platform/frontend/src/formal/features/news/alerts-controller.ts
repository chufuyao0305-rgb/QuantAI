import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useNavigate } from 'react-router-dom'
import { useFormal } from '../../context'
import { errorKey } from '../shared'
import { createAlertsActions } from './alerts-actions'
import {
  AccountEntry,
  AlertDetail,
  AlertEntry,
  AlertEvaluation,
  AlertObservation,
  AlertRuleEntry,
  EvaluationEntry,
  ImportTask,
  InboxEntry,
  isPendingStatus,
  NewsArticle,
  PER_STOCK_SOURCES,
  shanghaiNow,
} from './alerts-types'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

export function useAlertsController() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const navigate = useNavigate()
  const location = useLocation()
  const path = location.pathname
  const pageTitle = path.startsWith('/alerts/rules')
    ? `${tn('nav.alerts')} · ${tn('nav.alertsRules')}`
    : path.startsWith('/alerts/history')
      ? `${tn('nav.alerts')} · ${tn('nav.alertsHistory')}`
      : tn('nav.news')
  const lang = instance.language.startsWith('zh') ? 'zh' : 'en'
  const [revision, refresh] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [fixture, setFixture] = useState('synthetic-news-v1')
  const [newsSource, setNewsSource] = useState('cls')
  const [newsCode, setNewsCode] = useState('')
  const [importTask, setImportTask] = useState<ImportTask>()
  const [asOf, setAsOf] = useState(() => shanghaiNow().slice(0, 16))
  const [cutoff, setCutoff] = useState(() => shanghaiNow() + '+08:00')
  const [symbolFilter, setSymbolFilter] = useState('')
  const [labelFilter, setLabelFilter] = useState('')
  const [articles, setArticles] = useState<NewsArticle[]>([])
  const [newsCursor, setNewsCursor] = useState<string | null>(null)
  const [accounts, setAccounts] = useState<AccountEntry[]>([])
  const [account, setAccount] = useState('')
  const [name, setName] = useState('')
  const [kind, setKind] = useState('price_close')
  const [symbol, setSymbol] = useState('CN:SZ:000001')
  const [threshold, setThreshold] = useState('1')
  const [compare, setCompare] = useState('gte')
  const [label, setLabel] = useState('positive')
  const [days, setDays] = useState(3)
  const [rules, setRules] = useState<AlertRuleEntry[]>([])
  const [selectedRule, setSelectedRule] = useState('')
  const [checked, setChecked] = useState<Record<string, string>>({})
  const [choices, setChoices] = useState<Record<string, string>>({})
  const [evaluations, setEvaluations] = useState<EvaluationEntry[]>([])
  const [evalCursor, setEvalCursor] = useState<string | null>(null)
  const [alerts, setAlerts] = useState<AlertEntry[]>([])
  const [alertCursor, setAlertCursor] = useState<string | null>(null)
  const [inbox, setInbox] = useState<InboxEntry[]>([])
  const [inboxCursor, setInboxCursor] = useState<string | null>(null)
  const [unread, setUnread] = useState(false)
  const [article, setArticle] = useState<NewsArticle>()
  const [alert, setAlert] = useState<AlertDetail>()
  const [evaluation, setEvaluation] = useState<AlertEvaluation>()
  const keys = useRef(new Map<string, string>())
  const key = (s: string) => {
    let value = keys.current.get(s)
    if (!value) {
      value = crypto.randomUUID()
      keys.current.set(s, value)
    }
    return value
  }
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'm4cError')
    if (code) setError(code)
  }
  const fmt = (v: string) =>
    new Intl.NumberFormat(lang === 'zh' ? 'zh-CN' : 'en-US', { maximumFractionDigits: 6 }).format(Number(v))
  const date = (v: string) =>
    new Date(v).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-US', { timeZone: 'Asia/Shanghai', hour12: false })
  const metric = (v: string) => t('m4c_' + v)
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
  const query =
    'as_of=' +
    encodeURIComponent(cutoff) +
    (symbolFilter ? '&instrument=' + symbolFilter : '') +
    (labelFilter ? '&label=' + labelFilter : '')

  useEffect(() => {
    let active = true
    async function loadAlertState() {
      const evaluationPage = await api<{ items: typeof evaluations; next_cursor: string | null }>('alert-evaluations')
      const alertPage = await api<{ items: typeof alerts; next_cursor: string | null }>('alerts')
      const inboxPage = await api<{ items: typeof inbox; next_cursor: string | null }>('notifications?unread=' + unread)
      return { evaluationPage, alertPage, inboxPage }
    }
    Promise.all([
      api<{ items: NewsArticle[]; next_cursor: string | null }>('news?' + query),
      api<{ items: typeof accounts }>('paper-accounts'),
      api<{ items: typeof rules }>('alert-rules'),
      loadAlertState(),
    ])
      .then(([n, a, r, { evaluationPage: e, alertPage: x, inboxPage: i }]) => {
        if (!active) return
        setArticles(n.items)
        setNewsCursor(n.next_cursor)
        setAccounts(a.items)
        setRules(r.items)
        setEvaluations(e.items)
        setEvalCursor(e.next_cursor)
        setAlerts(x.items)
        setAlertCursor(x.next_cursor)
        setInbox(i.items)
        setInboxCursor(i.next_cursor)
        setLoaded(true)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision, query, unread])

  useEffect(() => {
    if (
      !(importTask && isPendingStatus(importTask.status)) &&
      !evaluations.some((e) => isPendingStatus(e.status)) &&
      !alerts.some((a) => a.alert?.delivery && isPendingStatus(a.alert.delivery.status))
    )
      return
    const timer = setTimeout(async () => {
      try {
        if (importTask && isPendingStatus(importTask.status)) {
          const task = await api<{ status: string }>('tasks/' + importTask.id)
          setImportTask({ ...importTask, status: task.status })
          if (importTask.public && task.status === 'succeeded') {
            const now = shanghaiNow()
            setAsOf(now)
            setCutoff(now + '+08:00')
          }
        }
        refresh((n) => n + 1)
      } catch (e) {
        fail(e)
      }
    }, 1500)
    return () => clearTimeout(timer)
  }, [importTask, evaluations, alerts])

  const perStock = PER_STOCK_SOURCES.includes(newsSource)
  const codeValid = /^\d{6}\.(SH|SZ)$/.test(newsCode)

  const observationText = (o: AlertObservation) =>
    `${metric(o.kind)} · ${o.instrument ?? 'CNY'} · ${t('m4cObserved')}: ${fmt(o.value)} · ${t('m4cThreshold')}: ${
      o.comparator === 'gte' ? '≥' : '≤'
    } ${fmt(o.threshold)}`

  const actions = createAlertsActions({
    api,
    navigate,
    keys,
    key,
    action,
    refresh,
    newsSource,
    fixture,
    newsCode,
    perStock,
    asOf,
    cutoff,
    query,
    newsCursor,
    unread,
    inboxCursor,
    evalCursor,
    alertCursor,
    account,
    name,
    kind,
    symbol,
    threshold,
    compare,
    label,
    days,
    rules,
    selectedRule,
    checked,
    setImportTask,
    setCutoff,
    setArticles,
    setNewsCursor,
    setAccount,
    setName,
    setKind,
    setSymbol,
    setThreshold,
    setCompare,
    setLabel,
    setDays,
    setSelectedRule,
    setChecked,
    setEvaluations,
    setEvalCursor,
    setAlerts,
    setAlertCursor,
    setInbox,
    setInboxCursor,
    setArticle,
    setAlert,
    setEvaluation,
  })

  return {
    t, tf, lang, pageTitle, busy, error, loaded,
    fixture, setFixture, newsSource, setNewsSource, newsCode, setNewsCode, importTask,
    asOf, setAsOf, symbolFilter, setSymbolFilter, labelFilter, setLabelFilter,
    articles, newsCursor, accounts, account, setAccount,
    name, setName, kind, setKind, symbol, setSymbol, threshold, setThreshold,
    compare, setCompare, label, setLabel, days, setDays,
    rules, selectedRule, checked, setChecked, choices, setChoices,
    evaluations, evalCursor, alerts, alertCursor, inbox, inboxCursor, unread, setUnread,
    article, setArticle, alert, setAlert, evaluation, setEvaluation,
    perStock, codeValid, fmt, date, metric, observationText,
    ...actions,
  }
}

export type AlertsController = ReturnType<typeof useAlertsController>

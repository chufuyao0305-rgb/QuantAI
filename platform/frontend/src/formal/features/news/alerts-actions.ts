import { Dispatch, MutableRefObject, SetStateAction } from 'react'
import { NavigateFunction } from 'react-router-dom'
import {
  AlertDetail,
  AlertEntry,
  AlertEvaluation,
  AlertRule,
  AlertRuleEntry,
  EvaluationEntry,
  ACCOUNT_LEVEL_KINDS,
  ImportTask,
  InboxEntry,
  NewsArticle,
  percentToRatio,
  RATIO_KINDS,
  ratioToPercent,
} from './alerts-types'

type ApiFn = <T = unknown>(
  path: string,
  body?: object,
  idempotencyKey?: string,
  method?: 'POST' | 'PUT' | 'DELETE',
) => Promise<T>

export type AlertsActionContext = {
  api: ApiFn
  navigate: NavigateFunction
  keys: MutableRefObject<Map<string, string>>
  key: (s: string) => string
  action: (f: () => Promise<void>) => Promise<void>
  refresh: Dispatch<SetStateAction<number>>
  newsSource: string
  fixture: string
  newsCode: string
  perStock: boolean
  asOf: string
  cutoff: string
  query: string
  newsCursor: string | null
  unread: boolean
  inboxCursor: string | null
  evalCursor: string | null
  alertCursor: string | null
  account: string
  name: string
  kind: string
  symbol: string
  threshold: string
  compare: string
  label: string
  days: number
  rules: AlertRuleEntry[]
  selectedRule: string
  checked: Record<string, string>
  setImportTask: Dispatch<SetStateAction<ImportTask | undefined>>
  setCutoff: Dispatch<SetStateAction<string>>
  setArticles: Dispatch<SetStateAction<NewsArticle[]>>
  setNewsCursor: Dispatch<SetStateAction<string | null>>
  setAccount: Dispatch<SetStateAction<string>>
  setName: Dispatch<SetStateAction<string>>
  setKind: Dispatch<SetStateAction<string>>
  setSymbol: Dispatch<SetStateAction<string>>
  setThreshold: Dispatch<SetStateAction<string>>
  setCompare: Dispatch<SetStateAction<string>>
  setLabel: Dispatch<SetStateAction<string>>
  setDays: Dispatch<SetStateAction<number>>
  setSelectedRule: Dispatch<SetStateAction<string>>
  setChecked: Dispatch<SetStateAction<Record<string, string>>>
  setEvaluations: Dispatch<SetStateAction<EvaluationEntry[]>>
  setEvalCursor: Dispatch<SetStateAction<string | null>>
  setAlerts: Dispatch<SetStateAction<AlertEntry[]>>
  setAlertCursor: Dispatch<SetStateAction<string | null>>
  setInbox: Dispatch<SetStateAction<InboxEntry[]>>
  setInboxCursor: Dispatch<SetStateAction<string | null>>
  setArticle: Dispatch<SetStateAction<NewsArticle | undefined>>
  setAlert: Dispatch<SetStateAction<AlertDetail | undefined>>
  setEvaluation: Dispatch<SetStateAction<AlertEvaluation | undefined>>
}

export function createAlertsActions(ctx: AlertsActionContext) {
  const { api, keys, key, action, refresh } = ctx

  async function importNews() {
    const publicSource = ctx.newsSource !== 'fixture'
    const body = !publicSource
      ? { fixture_version: ctx.fixture }
      : ctx.perStock
        ? { source: ctx.newsSource, code: ctx.newsCode, limit: 20 }
        : { source: ctx.newsSource, limit: 20 }
    const s = 'import:' + (publicSource ? ctx.newsSource + ':' + (ctx.perStock ? ctx.newsCode : '') : ctx.fixture)
    await action(async () => {
      const r = await api<{ task_id: string }>('news-imports', body, key(s))
      keys.current.delete(s)
      ctx.setImportTask({ id: r.task_id, status: 'queued', public: publicSource })
      refresh((n) => n + 1)
    })
  }

  function cfg() {
    const accountLevel = ACCOUNT_LEVEL_KINDS.includes(ctx.kind)
    return {
      kind: ctx.kind,
      instrument: accountLevel ? null : ctx.symbol,
      threshold: RATIO_KINDS.includes(ctx.kind) ? percentToRatio(ctx.threshold) : ctx.threshold,
      comparator: ctx.kind === 'news_label' ? 'gte' : ctx.compare,
      label: ctx.kind === 'news_label' ? ctx.label : null,
      lookback_days: ctx.kind === 'news_label' ? ctx.days : null,
    }
  }

  async function saveRule(derive = false) {
    const parent = ctx.rules.find((r) => r.id === ctx.selectedRule)?.rule
    const body = derive
      ? { ...cfg(), parent_version_id: parent?.versions[0].id }
      : { ...cfg(), name: ctx.name, account_id: ctx.account }
    const s = (derive ? ctx.selectedRule : 'new') + JSON.stringify(body)
    await action(async () => {
      await api(derive ? 'alert-rules/' + ctx.selectedRule + '/versions' : 'alert-rules', body, key(s))
      keys.current.delete(s)
      refresh((n) => n + 1)
    })
  }

  async function chooseRule(id: string) {
    ctx.setSelectedRule(id)
    const r = ctx.rules.find((r) => r.id === id)?.rule
    if (r) {
      const c = r.versions[0].config
      ctx.setAccount(r.account_id)
      ctx.setName(r.name)
      ctx.setKind(c.kind)
      ctx.setSymbol(c.instrument ?? '')
      ctx.setThreshold(RATIO_KINDS.includes(c.kind) ? ratioToPercent(c.threshold) : c.threshold)
      ctx.setCompare(c.comparator)
      ctx.setLabel(c.label ?? 'positive')
      ctx.setDays(c.lookback_days ?? 3)
      ctx.setChecked({})
    }
  }

  async function setControl(r: AlertRule, enabled: boolean, mute: number) {
    await action(async () => {
      await api(
        'alert-rules/' + r.id + '/control',
        { enabled, mute_minutes: mute, expected_revision: r.control_revision },
        undefined,
        'PUT',
      )
      refresh((n) => n + 1)
    })
  }

  async function evaluate() {
    await action(async () => {
      const a = await api<{ session: number; ledger_sha256: string }>('paper-accounts/' + ctx.account)
      const body = {
        account_id: ctx.account,
        rule_version_ids: Object.values(ctx.checked),
        expected_session: a.session,
        expected_ledger_sha256: a.ledger_sha256,
      }
      const s = JSON.stringify(body)
      await api('alert-evaluations', body, key(s))
      keys.current.delete(s)
      refresh((n) => n + 1)
    })
  }

  async function openNews(id: string, at = ctx.cutoff) {
    await action(async () => ctx.setArticle(await api<NewsArticle>('news/' + id + '?as_of=' + encodeURIComponent(at))))
  }

  async function openAlert(id: string) {
    await action(async () => {
      ctx.setEvaluation(undefined)
      ctx.setAlert(await api<AlertDetail>('alerts/' + id))
    })
  }

  const openEvaluation = (taskId: string) =>
    void action(async () => ctx.setEvaluation(await api<AlertEvaluation>('alert-evaluations/' + taskId)))

  async function retry(a: AlertDetail) {
    if (!a.delivery) return
    const s = 'retry:' + a.delivery.id + ':' + a.delivery.generation
    await action(async () => {
      await api(
        'notification-deliveries/' + a.delivery!.id + '/retry',
        { expected_generation: a.delivery!.generation },
        key(s),
      )
      keys.current.delete(s)
      const result = await api<AlertDetail>('alerts/' + a.id)
      ctx.setAlert((old) => (old?.id === a.id ? result : old))
      refresh((n) => n + 1)
    })
  }

  async function download(path: string) {
    await action(async () => {
      const r = await fetch('/api/v1/' + path)
      if (!r.ok) throw r.status === 401 ? 'expired' : 'm4cError'
      const url = URL.createObjectURL(await r.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'news-alert-evidence.json'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    })
  }

  const cancel = (id: string) =>
    void action(async () => {
      await api('tasks/' + id + '/cancel', { reason: 'user_request' })
      refresh((n) => n + 1)
    })

  const refreshNow = () => refresh((n) => n + 1)

  const applyAsOfFilter = () => {
    ctx.setCutoff(ctx.asOf.length === 16 ? ctx.asOf + ':00+08:00' : ctx.asOf + '+08:00')
    refresh((n) => n + 1)
  }

  const loadMoreNews = () =>
    void action(async () => {
      const page = await api<{ items: NewsArticle[]; next_cursor: string | null }>(
        'news?' + ctx.query + '&before=' + ctx.newsCursor,
      )
      ctx.setArticles((old) => [...old, ...page.items])
      ctx.setNewsCursor(page.next_cursor)
    })

  const markInboxRead = (id: string) =>
    void action(async () => {
      await api('notifications/' + id + '/read', {})
      refresh((n) => n + 1)
    })

  const loadMoreInbox = () =>
    void action(async () => {
      const page = await api<{ items: InboxEntry[]; next_cursor: string | null }>(
        'notifications?unread=' + ctx.unread + '&before=' + ctx.inboxCursor,
      )
      ctx.setInbox((old) => [...old, ...page.items])
      ctx.setInboxCursor(page.next_cursor)
    })

  const loadMoreEvaluations = () =>
    void action(async () => {
      const page = await api<{ items: EvaluationEntry[]; next_cursor: string | null }>(
        'alert-evaluations?before=' + ctx.evalCursor,
      )
      ctx.setEvaluations((old) => [...old, ...page.items])
      ctx.setEvalCursor(page.next_cursor)
    })

  const loadMoreAlerts = () =>
    void action(async () => {
      const page = await api<{ items: AlertEntry[]; next_cursor: string | null }>('alerts?before=' + ctx.alertCursor)
      ctx.setAlerts((old) => [...old, ...page.items])
      ctx.setAlertCursor(page.next_cursor)
    })

  const acknowledgeAlert = (id: string) =>
    void action(async () => {
      ctx.setAlert(await api<AlertDetail>('alerts/' + id + '/acknowledge', {}))
      refresh((n) => n + 1)
    })

  const acknowledgeInList = (id: string) =>
    void action(async () => {
      await api<AlertDetail>('alerts/' + id + '/acknowledge', {})
      refresh((n) => n + 1)
    })

  const navigateToAccount = (id: string) => {
    ctx.setAlert(undefined)
    ctx.navigate('/paper/accounts/' + id)
  }

  return {
    refreshNow,
    importNews,
    saveRule,
    chooseRule,
    setControl,
    evaluate,
    openNews,
    openAlert,
    openEvaluation,
    retry,
    download,
    cancel,
    applyAsOfFilter,
    loadMoreNews,
    markInboxRead,
    loadMoreInbox,
    loadMoreEvaluations,
    loadMoreAlerts,
    acknowledgeAlert,
    acknowledgeInList,
    navigateToAccount,
  }
}

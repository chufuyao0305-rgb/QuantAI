import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useNavigate, useLocation } from 'react-router-dom'
import { useState, useRef, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Select, Input, Spin, Table, Tag, Checkbox, Space, Modal, Descriptions } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { KpiRow, KpiCard, Panel } from '../../kit'
import { errorKey, short, term } from '../shared'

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
/* 合成资讯、预警与站内通知                                             */
/* ------------------------------------------------------------------ */
type NewsArticle = {
  id: string
  sha256: string
  content: {
    title: Record<string, string>
    summary: Record<string, string>
    body: Record<string, string> | null
    instruments: string[]
    origin?: string
  }
  annotation: {
    algorithm: string
    label: string
    matched_terms: string[]
    coverage: { matched_occurrences: number; token_count: number }
  }
  sources: {
    id: string
    source_id: string
    canonical_uri: string
    published_at: string
    available_at: string
    retrieved_at: string
  }[]
  as_of: string
}

type AlertVersion = {
  id: string
  ordinal: number
  config: {
    kind: string
    instrument: string | null
    comparator: string
    threshold: string
    label: string | null
    lookback_days: number | null
  }
}

type AlertRule = {
  id: string
  name: string
  account_id: string
  enabled: boolean
  muted_until: string | null
  control_revision: number
  versions: AlertVersion[]
}

type AlertObservation = {
  kind: string
  instrument: string | null
  value: string
  threshold: string
  comparator: string
  source: { account_id: string; as_of: string; items?: { id: string; sha256: string }[] }
}

type AlertDetail = {
  id: string
  sha256: string
  payload: {
    rule_version: { id: string; name: string }
    observation: AlertObservation
    observed_at: string
    evaluated_at: string
  }
  acknowledged_at: string | null
  delivery: {
    id: string
    task_id: string
    status: string
    error_code: string | null
    generation: number
    can_retry: boolean
  } | null
}

type AlertEvaluation = {
  task_id: string
  status: string
  error_code: string | null
  as_of: string
  result: {
    outcomes: { rule_version_id: string; decision: string; observation: AlertObservation; alert_id: string | null }[]
  } | null
}

type InboxNotice = {
  id: string
  read_at: string | null
  created_at: string
  payload: {
    alert_id: string
    rule_name: string
    metric: string
    value: string
    threshold: string
    comparator: string
    observed_at: string
  }
}

type AlertEntry = { id: string; integrity_valid: boolean; alert: AlertDetail | null }

type EvaluationEntry = { task_id: string; status: string; integrity_valid: boolean }

type InboxEntry = { id: string; integrity_valid: boolean; notification: InboxNotice | null }

const NEWS_INSTRUMENTS = ['SYNTH_0', 'SYNTH_1', 'SYNTH_2', 'SYNTH_3']

const NEWS_LABELS = ['positive', 'negative', 'mixed', 'unassessed']

const NEWS_SOURCES = ['fixture', 'cninfo', 'eastmoney', 'cls', 'wallstreetcn']

const PER_STOCK_SOURCES = ['cninfo', 'eastmoney']

const isPublicNews = (n: NewsArticle) => n.content.origin === 'public_scraped'

const newsLabelKey = (n: NewsArticle) => (isPublicNews(n) ? 'm4c_cnlabel_' : 'm4c_label_') + n.annotation.label

const shanghaiNow = () => new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 19)

export function NewsAlertsPage() {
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
  const [newsSource, setNewsSource] = useState('fixture')
  const [newsCode, setNewsCode] = useState('')
  const [importTask, setImportTask] = useState<{ id: string; status: string; public: boolean }>()
  const [asOf, setAsOf] = useState('2024-01-02T15:00')
  const [cutoff, setCutoff] = useState('2024-01-02T15:00:00+08:00')
  const [symbolFilter, setSymbolFilter] = useState('')
  const [labelFilter, setLabelFilter] = useState('')
  const [articles, setArticles] = useState<NewsArticle[]>([])
  const [newsCursor, setNewsCursor] = useState<string | null>(null)
  const [accounts, setAccounts] = useState<{ id: string; name: string; integrity_valid: boolean }[]>([])
  const [account, setAccount] = useState('')
  const [name, setName] = useState('')
  const [kind, setKind] = useState('price_close')
  const [symbol, setSymbol] = useState('SYNTH_0')
  const [threshold, setThreshold] = useState('1')
  const [compare, setCompare] = useState('gte')
  const [label, setLabel] = useState('positive')
  const [days, setDays] = useState(3)
  const [rules, setRules] = useState<{ id: string; name: string; integrity_valid: boolean; rule: AlertRule | null }[]>(
    [],
  )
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

  const pending = (s: string) => ['queued', 'running', 'cancel_requested'].includes(s)

  useEffect(() => {
    if (
      !(importTask && pending(importTask.status)) &&
      !evaluations.some((e) => pending(e.status)) &&
      !alerts.some((a) => a.alert?.delivery && pending(a.alert.delivery.status))
    )
      return
    const timer = setTimeout(async () => {
      try {
        if (importTask && pending(importTask.status)) {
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

  async function importNews() {
    const publicSource = newsSource !== 'fixture'
    const body = !publicSource
      ? { fixture_version: fixture }
      : perStock
        ? { source: newsSource, code: newsCode, limit: 20 }
        : { source: newsSource, limit: 20 }
    const s = 'import:' + (publicSource ? newsSource + ':' + (perStock ? newsCode : '') : fixture)
    await action(async () => {
      const r = await api<{ task_id: string }>('news-imports', body, key(s))
      keys.current.delete(s)
      setImportTask({ id: r.task_id, status: 'queued', public: publicSource })
      refresh((n) => n + 1)
    })
  }

  function cfg() {
    return {
      kind,
      instrument: kind === 'cash_available' ? null : symbol,
      threshold,
      comparator: kind === 'news_label' ? 'gte' : compare,
      label: kind === 'news_label' ? label : null,
      lookback_days: kind === 'news_label' ? days : null,
    }
  }

  async function saveRule(derive = false) {
    const parent = rules.find((r) => r.id === selectedRule)?.rule
    const body = derive ? { ...cfg(), parent_version_id: parent?.versions[0].id } : { ...cfg(), name, account_id: account }
    const s = (derive ? selectedRule : 'new') + JSON.stringify(body)
    await action(async () => {
      await api(derive ? 'alert-rules/' + selectedRule + '/versions' : 'alert-rules', body, key(s))
      keys.current.delete(s)
      refresh((n) => n + 1)
    })
  }

  async function chooseRule(id: string) {
    setSelectedRule(id)
    const r = rules.find((r) => r.id === id)?.rule
    if (r) {
      const c = r.versions[0].config
      setAccount(r.account_id)
      setName(r.name)
      setKind(c.kind)
      setSymbol(c.instrument ?? 'SYNTH_0')
      setThreshold(c.threshold)
      setCompare(c.comparator)
      setLabel(c.label ?? 'positive')
      setDays(c.lookback_days ?? 3)
      setChecked({})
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
      const a = await api<{ session: number; ledger_sha256: string }>('paper-accounts/' + account)
      const body = {
        account_id: account,
        rule_version_ids: Object.values(checked),
        expected_session: a.session,
        expected_ledger_sha256: a.ledger_sha256,
      }
      const s = JSON.stringify(body)
      await api('alert-evaluations', body, key(s))
      keys.current.delete(s)
      refresh((n) => n + 1)
    })
  }

  async function openNews(id: string, at = cutoff) {
    await action(async () => setArticle(await api<NewsArticle>('news/' + id + '?as_of=' + encodeURIComponent(at))))
  }

  async function openAlert(id: string) {
    await action(async () => {
      setEvaluation(undefined)
      setAlert(await api<AlertDetail>('alerts/' + id))
    })
  }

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
      setAlert((old) => (old?.id === a.id ? result : old))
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

  const observationText = (o: AlertObservation) =>
    `${metric(o.kind)} · ${o.instrument ?? 'CNY'} · ${t('m4cObserved')}: ${fmt(o.value)} · ${t('m4cThreshold')}: ${
      o.comparator === 'gte' ? '≥' : '≤'
    } ${fmt(o.threshold)}`

  const cancel = (id: string) =>
    void action(async () => {
      await api('tasks/' + id + '/cancel', { reason: 'user_request' })
      refresh((n) => n + 1)
    })

  return (
    <FormalPage
      title={pageTitle}
      desc={tf('desc.news')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} disabled={busy} onClick={() => refresh((n) => n + 1)}>
          {t('m4cRefresh')}
        </Button>
      }
    >
      <Guard perm="news.manage">
        <Guard perm="alerts.manage">
          <Alert type="warning" showIcon message={t('m4cHint')} />
          {error && !article && !alert && !evaluation && <Alert type="error" showIcon message={term(t, error)} />}
          <KpiRow>
            <KpiCard label={t('m4cNews')} value={articles.length} testId="news-count-kpi" />
            <KpiCard label={t('m4cRules')} value={rules.length} />
            <KpiCard label={t('m4cAlerts')} value={alerts.length} />
            <KpiCard
              label={t('m4cInbox')}
              value={inbox.length}
              foot={tf('ui.unreadCount') + ' ' + inbox.filter((x) => x.notification && !x.notification.read_at).length}
            />
          </KpiRow>
          <Panel
            title={t('m4cNews')}
            flush
            testId="news-panel"
            extra={
              newsCursor ? (
                <Button
                  size="small"
                  disabled={busy}
                  onClick={() =>
                    void action(async () => {
                      const page = await api<{ items: NewsArticle[]; next_cursor: string | null }>(
                        'news?' + query + '&before=' + newsCursor,
                      )
                      setArticles((old) => [...old, ...page.items])
                      setNewsCursor(page.next_cursor)
                    })
                  }
                >
                  {t('m4cMore')}
                </Button>
              ) : null
            }
          >
            <div className="formal-inner-toolbar">
              <div className="formal-toolbar">
                <Select
                  style={{ width: 170 }}
                  aria-label={t('m4cSourceKind')}
                  disabled={busy}
                  value={newsSource}
                  onChange={setNewsSource}
                  options={NEWS_SOURCES.map((s) => ({ value: s, label: t('m4c_src_' + s) }))}
                />
                {newsSource === 'fixture' && (
                  <Select
                    style={{ width: 210 }}
                    aria-label={t('m4cFixture')}
                    disabled={busy}
                    value={fixture}
                    onChange={setFixture}
                    options={[
                      { value: 'synthetic-news-v1', label: 'synthetic-news-v1' },
                      { value: 'synthetic-news-v2', label: 'synthetic-news-v2' },
                    ]}
                  />
                )}
                {perStock && (
                  <Input
                    style={{ width: 150 }}
                    aria-label={t('m4cCode')}
                    placeholder="600519.SH"
                    disabled={busy}
                    value={newsCode}
                    status={newsCode && !codeValid ? 'error' : undefined}
                    onChange={(e) => setNewsCode(e.target.value.trim().toUpperCase())}
                  />
                )}
                <Button disabled={busy || (perStock && !codeValid)} onClick={() => void importNews()}>
                  {t(newsSource === 'fixture' ? 'm4cImport' : 'm4cImportPublic')}
                </Button>
                <span className="qa-dim formal-note">{t('m4cImportStatus')}</span>
                {importTask && (
                  <>
                    <span className="qa-mono qa-small">
                      {importTask.id} · {term(t, importTask.status)}
                    </span>
                    {pending(importTask.status) && (
                      <Button size="small" disabled={busy} onClick={() => cancel(importTask.id)}>
                        {t('m4cCancel')}
                      </Button>
                    )}
                  </>
                )}
                {newsSource !== 'fixture' && <span className="qa-dim formal-note">{t('m4cPublicNote')}</span>}
              </div>
              <div className="formal-toolbar">
                <span className="qa-dim formal-note">{t('m4cAsOf')}</span>
                <Input
                  aria-label={t('m4cAsOf')}
                  type="datetime-local"
                  value={asOf}
                  onChange={(e) => setAsOf(e.target.value)}
                  style={{ width: 210 }}
                />
                <Button
                  disabled={busy || !asOf}
                  onClick={() => {
                    setCutoff(asOf.length === 16 ? asOf + ':00+08:00' : asOf + '+08:00')
                    refresh((n) => n + 1)
                  }}
                >
                  {t('m4cFilter')}
                </Button>
                <Select
                  style={{ width: 150 }}
                  aria-label={t('m4cSymbol')}
                  value={symbolFilter}
                  onChange={setSymbolFilter}
                  options={[
                    { value: '', label: t('m4cAny') },
                    ...[...new Set([...NEWS_INSTRUMENTS, ...articles.flatMap((a) => a.content.instruments)])].map((s) => ({
                      value: s,
                      label: s,
                    })),
                  ]}
                />
                <Select
                  style={{ width: 190 }}
                  aria-label={t('m4cLabel')}
                  value={labelFilter}
                  onChange={setLabelFilter}
                  options={[
                    { value: '', label: t('m4cAny') },
                    ...NEWS_LABELS.map((l) => ({ value: l, label: t('m4c_label_' + l) })),
                  ]}
                />
              </div>
            </div>
            {!loaded && !error && (
              <div className="formal-loading">
                <Spin />
              </div>
            )}
            {loaded && (
              <Table<NewsArticle>
                className="qa-table"
                rowKey="id"
                size="small"
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                dataSource={articles}
                locale={{ emptyText: t('m4cNoNews') }}
                columns={[
                  {
                    title: t('m4cNews'),
                    dataIndex: 'id',
                    render: (_v, n) => (
                      <div>
                        <strong>{n.content.title[lang]}</strong>
                        <div className="qa-dim formal-note" style={{ margin: 0 }}>
                          {n.content.summary[lang]}
                        </div>
                      </div>
                    ),
                  },
                  {
                    title: t('m4cAnnotation'),
                    width: 170,
                    render: (_v, n) => <Tag>{t(newsLabelKey(n))}</Tag>,
                  },
                  {
                    title: t('m4cSymbol'),
                    dataIndex: ['content', 'instruments'],
                    width: 170,
                    render: (v: string[]) => (v.length ? v.join(', ') : '—'),
                  },
                  {
                    title: t('m4cPublished'),
                    width: 180,
                    render: (_v, n) => (n.sources[0] ? date(n.sources[0].published_at) : '—'),
                  },
                  {
                    title: tf('ui.actions'),
                    width: 150,
                    render: (_v, n) => (
                      <a className="qa-link" onClick={() => void openNews(n.id)}>
                        {t('m4cViewNews')}
                      </a>
                    ),
                  },
                ]}
              />
            )}
          </Panel>
          <div className="formal-grid-2">
            <Panel title={t('m4cRules')} testId="alert-rules-panel">
              <p className="qa-dim formal-note">{t('m4cRuleHint')}</p>
              <div className="formal-toolbar">
                <Select
                  style={{ minWidth: 220 }}
                  aria-label={t('m4cAccount')}
                  placeholder={t('m4cAccount')}
                  value={account || undefined}
                  onChange={(v) => {
                    setAccount(v)
                    setChecked({})
                  }}
                  options={accounts.map((a) => ({ value: a.id, label: a.name, disabled: !a.integrity_valid }))}
                />
                <Select
                  style={{ minWidth: 220 }}
                  aria-label={t('m4cSelected')}
                  placeholder={t('m4cSelected')}
                  value={selectedRule || undefined}
                  onChange={(v) => void chooseRule(v)}
                  options={rules.map((r) => ({ value: r.id, label: r.name, disabled: !r.integrity_valid }))}
                />
                <Button disabled={busy || !selectedRule} onClick={() => void saveRule(true)}>
                  {t('m4cSaveVersion')}
                </Button>
              </div>
              <h4 className="formal-subhead">{t('m4cCreate')}</h4>
              <div className="formal-toolbar">
                <Input
                  placeholder={t('m4cName')}
                  aria-label={t('m4cName')}
                  value={name}
                  maxLength={80}
                  onChange={(e) => setName(e.target.value)}
                  style={{ width: 190 }}
                />
                <Select
                  style={{ width: 190 }}
                  aria-label={t('m4cKind')}
                  value={kind}
                  onChange={(v) => {
                    setKind(v)
                    setThreshold('1')
                  }}
                  options={['price_close', 'position_weight', 'cash_available', 'news_label'].map((k) => ({
                    value: k,
                    label: metric(k),
                  }))}
                />
                {kind !== 'cash_available' && (
                  <Select
                    style={{ width: 130 }}
                    aria-label={t('paperSymbol')}
                    value={symbol}
                    onChange={setSymbol}
                    options={NEWS_INSTRUMENTS.map((s) => ({ value: s, label: s }))}
                  />
                )}
                <Input
                  aria-label={t('m4cThreshold')}
                  addonBefore={t('m4cThreshold')}
                  type="number"
                  min="0"
                  max={kind === 'position_weight' ? 1 : kind === 'news_label' ? 20 : 10000000}
                  step={kind === 'news_label' ? 1 : 0.000001}
                  value={threshold}
                  onChange={(e) => setThreshold(e.target.value)}
                  style={{ width: 210 }}
                />
                {kind === 'news_label' ? (
                  <>
                    <Select
                      style={{ width: 210 }}
                      aria-label={t('m4cAnnotation')}
                      value={label}
                      onChange={setLabel}
                      options={NEWS_LABELS.map((l) => ({ value: l, label: t('m4c_label_' + l) }))}
                    />
                    <Input
                      aria-label={t('m4cDays')}
                      addonBefore={t('m4cDays')}
                      type="number"
                      min={1}
                      max={30}
                      value={days}
                      onChange={(e) => setDays(e.target.valueAsNumber)}
                      style={{ width: 170 }}
                    />
                  </>
                ) : (
                  <Select
                    style={{ width: 150 }}
                    aria-label={t('m4cCompare')}
                    value={compare}
                    onChange={setCompare}
                    options={[
                      { value: 'gte', label: t('m4cGte') },
                      { value: 'lte', label: t('m4cLte') },
                    ]}
                  />
                )}
                <Button
                  type="primary"
                  disabled={busy || !name.trim() || !account}
                  onClick={() => void saveRule()}
                >
                  {t('m4cCreate')}
                </Button>
              </div>
              {loaded && rules.length === 0 && <p className="qa-dim formal-note">{t('m4cNoRules')}</p>}
              {rules.map((entry) => {
                const r = entry.rule
                if (!r) return <Alert key={entry.id} type="error" showIcon message={t('m4cIntegrity')} />
                const chosen = choices[r.id] ?? r.versions[0].id
                return (
                  <div key={r.id} className="formal-rule-row">
                    <div className="formal-toolbar">
                      <strong>{r.name}</strong>
                      <Tag color={r.enabled ? 'success' : undefined}>
                        {r.enabled ? t('m4cEnabled') : t('m4cDisabled')}
                      </Tag>
                      <span className="qa-dim formal-note">
                        {t('m4cMuteUntil')}: {r.muted_until ? date(r.muted_until) : '—'}
                      </span>
                    </div>
                    <div className="formal-toolbar">
                      <Select
                        style={{ minWidth: 280 }}
                        aria-label={r.name + ' ' + t('portfolioVersion')}
                        disabled={busy}
                        value={chosen}
                        onChange={(v) => {
                          setChoices((old) => ({ ...old, [r.id]: v }))
                          if (checked[r.id]) setChecked((old) => ({ ...old, [r.id]: v }))
                        }}
                        options={r.versions.map((v) => ({
                          value: v.id,
                          label: `v${v.ordinal} · ${metric(v.config.kind)} · ${v.config.comparator === 'gte' ? '≥' : '≤'} ${
                            v.config.threshold
                          }`,
                        }))}
                      />
                      <Checkbox
                        aria-label={t('m4cSelectEval') + ' ' + r.name}
                        disabled={busy || r.account_id !== account || (!checked[r.id] && Object.keys(checked).length >= 10)}
                        checked={!!checked[r.id]}
                        onChange={(e) =>
                          setChecked((old) => {
                            const next = { ...old }
                            if (e.target.checked) next[r.id] = chosen
                            else delete next[r.id]
                            return next
                          })
                        }
                      >
                        {t('m4cSelectEval')}
                      </Checkbox>
                      <Button size="small" disabled={busy} onClick={() => void setControl(r, !r.enabled, 0)}>
                        {r.enabled ? t('m4cDisable') : t('m4cEnable')}
                      </Button>
                      <Button size="small" disabled={busy} onClick={() => void setControl(r, r.enabled, 60)}>
                        {t('m4cMute')}
                      </Button>
                      <Button size="small" disabled={busy || !r.muted_until} onClick={() => void setControl(r, r.enabled, 0)}>
                        {t('m4cUnmute')}
                      </Button>
                    </div>
                  </div>
                )
              })}
              <div className="formal-row-actions">
                <Button
                  type="primary"
                  disabled={busy || !account || !Object.keys(checked).length}
                  onClick={() => void evaluate()}
                >
                  {t('m4cEvaluate')}
                </Button>
              </div>
            </Panel>
            <Panel title={t('m4cInbox')} flush testId="news-inbox-panel">
              <div className="formal-inner-toolbar">
                <div className="formal-toolbar">
                  <Checkbox checked={unread} onChange={(e) => setUnread(e.target.checked)}>
                    {t('m4cUnreadOnly')}
                  </Checkbox>
                  <span className="qa-dim formal-note">{t('m4cNoExternal')}</span>
                </div>
              </div>
              {loaded && inbox.length === 0 && <p className="qa-dim formal-note formal-inner-note">{t('m4cNoInbox')}</p>}
              {inbox.map((x) => {
                const i = x.notification
                return (
                  <div key={x.id} className="formal-rule-row">
                    {i ? (
                      <>
                        <strong>{i.payload.rule_name}</strong>
                        <p className="qa-dim formal-note" style={{ margin: '4px 0' }}>
                          {metric(i.payload.metric)} · {fmt(i.payload.value)}{' '}
                          {i.payload.comparator === 'gte' ? '≥' : '≤'} {fmt(i.payload.threshold)}
                        </p>
                        <p className="qa-dim formal-note" style={{ margin: '4px 0' }}>
                          {t('m4cObservedAt')}: {date(i.payload.observed_at)} · {date(i.created_at)}
                        </p>
                        <Space size={8}>
                          <Button
                            size="small"
                            disabled={busy || !!i.read_at}
                            onClick={() =>
                              void action(async () => {
                                await api('notifications/' + i.id + '/read', {})
                                refresh((n) => n + 1)
                              })
                            }
                          >
                            {i.read_at ? t('m4cReadAlready') : t('m4cRead')}
                          </Button>
                          <Button size="small" disabled={busy} onClick={() => void openAlert(i.payload.alert_id)}>
                            {t('m4cViewAlert')}
                          </Button>
                        </Space>
                      </>
                    ) : (
                      <Alert type="error" showIcon message={t('m4cIntegrity')} />
                    )}
                  </div>
                )
              })}
              {inboxCursor && (
                <div className="formal-pager">
                  <Button
                    size="small"
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        const page = await api<{ items: typeof inbox; next_cursor: string | null }>(
                          'notifications?unread=' + unread + '&before=' + inboxCursor,
                        )
                        setInbox((old) => [...old, ...page.items])
                        setInboxCursor(page.next_cursor)
                      })
                    }
                  >
                    {t('m4cMore')}
                  </Button>
                </div>
              )}
            </Panel>
          </div>
          <div className="formal-grid-2">
            <Panel
              title={t('m4cEvaluation')}
              flush
              testId="alert-evaluations-panel"
              extra={
                evalCursor ? (
                  <Button
                    size="small"
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        const page = await api<{ items: typeof evaluations; next_cursor: string | null }>(
                          'alert-evaluations?before=' + evalCursor,
                        )
                        setEvaluations((old) => [...old, ...page.items])
                        setEvalCursor(page.next_cursor)
                      })
                    }
                  >
                    {t('m4cMore')}
                  </Button>
                ) : null
              }
            >
              <Table<EvaluationEntry>
                className="qa-table"
                rowKey="task_id"
                size="small"
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                dataSource={evaluations}
                locale={{ emptyText: t('m4cNoEval') }}
                columns={[
                  {
                    title: tf('ui.taskId'),
                    dataIndex: 'task_id',
                    render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
                  },
                  {
                    title: tf('ui.status'),
                    dataIndex: 'status',
                    width: 120,
                    render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                  },
                  {
                    title: tf('ui.actions'),
                    render: (_v, e) => (
                      <Space size={8}>
                        <a
                          className="qa-link"
                          onClick={() => void action(async () => setEvaluation(await api<AlertEvaluation>('alert-evaluations/' + e.task_id)))}
                        >
                          {t('m4cViewEval')}
                        </a>
                        {pending(e.status) && (
                          <a className="qa-link" onClick={() => cancel(e.task_id)}>
                            {t('m4cCancel')}
                          </a>
                        )}
                      </Space>
                    ),
                  },
                ]}
              />
            </Panel>
            <Panel
              title={t('m4cAlerts')}
              flush
              testId="alert-alerts-panel"
              extra={
                alertCursor ? (
                  <Button
                    size="small"
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        const page = await api<{ items: typeof alerts; next_cursor: string | null }>(
                          'alerts?before=' + alertCursor,
                        )
                        setAlerts((old) => [...old, ...page.items])
                        setAlertCursor(page.next_cursor)
                      })
                    }
                  >
                    {t('m4cMore')}
                  </Button>
                ) : null
              }
            >
              <Table<AlertEntry>
                className="qa-table"
                rowKey="id"
                size="small"
                pagination={{ pageSize: 20, hideOnSinglePage: true }}
                dataSource={alerts}
                locale={{ emptyText: t('m4cNoAlerts') }}
                columns={[
                  {
                    title: t('m4cAlerts'),
                    render: (_v, x) =>
                      x.alert ? (
                        <div>
                          <strong>{x.alert.payload.rule_version.name}</strong>
                          <div className="qa-dim formal-note" style={{ margin: 0 }}>
                            {observationText(x.alert.payload.observation)}
                          </div>
                        </div>
                      ) : (
                        <Alert type="error" showIcon message={t('m4cIntegrity')} />
                      ),
                  },
                  {
                    title: t('m4cDelivery'),
                    width: 150,
                    render: (_v, x) =>
                      x.alert?.delivery ? term(t, x.alert.delivery.status) : '—',
                  },
                  {
                    title: tf('ui.actions'),
                    width: 190,
                    render: (_v, x) => (
                      <Space size={8}>
                        <a className="qa-link" onClick={() => void openAlert(x.id)}>
                          {t('m4cViewAlert')}
                        </a>
                        {x.alert?.delivery?.can_retry && (
                          <a className="qa-link" onClick={() => x.alert && void retry(x.alert)}>
                            {t('m4cRetry')}
                          </a>
                        )}
                      </Space>
                    ),
                  },
                ]}
              />
            </Panel>
          </div>
          {article && (
            <Modal
              width={1000}
              open
              title={t('m4cViewNews')}
              onCancel={() => setArticle(undefined)}
              footer={<Button onClick={() => setArticle(undefined)}>{t('m4cClose')}</Button>}
            >
              {error && <Alert type="error" showIcon message={term(t, error)} />}
              <Alert type="warning" showIcon message={t('m4cHint')} />
              <h3 style={{ marginTop: 12 }}>{article.content.title[lang]}</h3>
              <p>{article.content.summary[lang]}</p>
              <p className="qa-dim formal-note">
                {article.content.body?.[lang] ?? t(isPublicNews(article) ? 'm4cPublicNote' : 'm4cSummaryOnly')}
              </p>
              <Descriptions column={1} size="small" bordered>
                <Descriptions.Item label={t('m4cAnnotation')}>
                  {article.annotation.algorithm} · {t(newsLabelKey(article))}
                </Descriptions.Item>
                <Descriptions.Item label={t('m4cMatched')}>
                  {article.annotation.matched_terms.join(', ') || '—'} / {article.annotation.coverage.matched_occurrences}{' '}
                  / {article.annotation.coverage.token_count}
                </Descriptions.Item>
                <Descriptions.Item label="SHA-256">
                  <span className="qa-mono qa-small">{article.sha256}</span>
                </Descriptions.Item>
              </Descriptions>
              <h4 className="formal-subhead">{t('m4cSources')}</h4>
              <Table
                className="qa-table"
                rowKey="id"
                size="small"
                pagination={false}
                dataSource={article.sources}
                columns={[
                  {
                    title: tf('ui.source'),
                    dataIndex: 'source_id',
                    render: (_v: string, s) => (
                      <div>
                        <strong>{s.source_id}</strong>
                        <div className="qa-mono qa-small qa-dim">
                          {s.canonical_uri.startsWith('https://') ? (
                            <a href={s.canonical_uri} target="_blank" rel="noopener noreferrer nofollow">
                              {s.canonical_uri}
                            </a>
                          ) : (
                            s.canonical_uri
                          )}
                        </div>
                      </div>
                    ),
                  },
                  {
                    title: t('m4cPublished'),
                    width: 180,
                    render: (_v: unknown, s) => date(s.published_at),
                  },
                  {
                    title: t('m4cAvailable'),
                    width: 180,
                    render: (_v: unknown, s) => date(s.available_at),
                  },
                  {
                    title: t('m4cRetrieved'),
                    width: 180,
                    render: (_v: unknown, s) => date(s.retrieved_at),
                  },
                ]}
              />
              <div className="formal-row-actions">
                <Button
                  size="small"
                  disabled={busy}
                  onClick={() => void download('news/' + article.id + '/export?as_of=' + encodeURIComponent(article.as_of))}
                >
                  {t('m4cExport')}
                </Button>
              </div>
            </Modal>
          )}
          {evaluation && (
            <Modal
              width={1000}
              open
              title={t('m4cViewEval')}
              onCancel={() => setEvaluation(undefined)}
              footer={<Button onClick={() => setEvaluation(undefined)}>{t('m4cClose')}</Button>}
            >
              {error && <Alert type="error" showIcon message={term(t, error)} />}
              <p className="qa-dim formal-note">
                <span className="qa-mono qa-small">{evaluation.task_id}</span> · {term(t, evaluation.status)} ·{' '}
                {date(evaluation.as_of)}
              </p>
              {evaluation.result?.outcomes.map((o) => (
                <div key={o.rule_version_id} className="formal-rule-row">
                  <span className="qa-mono qa-small">{o.rule_version_id}</span>
                  <p className="qa-dim formal-note" style={{ margin: '4px 0' }}>
                    {observationText(o.observation)}
                  </p>
                  <p style={{ margin: '4px 0' }}>
                    {t('m4cDecision')}: <Tag>{term(t, 'm4c_' + o.decision)}</Tag>
                  </p>
                  {o.alert_id && (
                    <Button size="small" onClick={() => void openAlert(o.alert_id!)}>
                      {t('m4cViewAlert')}
                    </Button>
                  )}
                </div>
              ))}
              <div className="formal-row-actions">
                <Button
                  size="small"
                  disabled={busy}
                  onClick={() => void download('alert-evaluations/' + evaluation.task_id + '/export')}
                >
                  {t('m4cExport')}
                </Button>
              </div>
            </Modal>
          )}
          {alert && (
            <Modal
              width={1050}
              open
              title={t('m4cViewAlert')}
              onCancel={() => setAlert(undefined)}
              footer={<Button onClick={() => setAlert(undefined)}>{t('m4cClose')}</Button>}
            >
              {error && <Alert type="error" showIcon message={term(t, error)} />}
              <Alert type="warning" showIcon message={t('m4cHint')} />
              <h3 style={{ marginTop: 12 }}>{alert.payload.rule_version.name}</h3>
              <p>{observationText(alert.payload.observation)}</p>
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={t('m4cObservedAt')}>{date(alert.payload.observed_at)}</Descriptions.Item>
                <Descriptions.Item label={t('m4cEvaluatedAt')}>{date(alert.payload.evaluated_at)}</Descriptions.Item>
                <Descriptions.Item label={t('m4cDelivery')}>
                  {alert.delivery ? term(t, alert.delivery.status) : '—'} · {alert.delivery?.generation ?? '—'}
                </Descriptions.Item>
                <Descriptions.Item label="SHA-256">
                  <span className="qa-mono qa-small">{alert.sha256}</span>
                </Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')} span={2}>
                  <span className="qa-mono qa-small">
                    {alert.id} · {alert.payload.rule_version.id}
                  </span>
                </Descriptions.Item>
              </Descriptions>
              <div className="formal-row-actions">
                <Button
                  type="primary"
                  disabled={busy || !!alert.acknowledged_at}
                  onClick={() =>
                    void action(async () => {
                      setAlert(await api<AlertDetail>('alerts/' + alert.id + '/acknowledge', {}))
                      refresh((n) => n + 1)
                    })
                  }
                >
                  {alert.acknowledged_at ? t('m4cAcked') : t('m4cAck')}
                </Button>
                {alert.delivery?.can_retry && (
                  <Button disabled={busy} onClick={() => void retry(alert)}>
                    {t('m4cRetry')}
                  </Button>
                )}
                <Button
                  onClick={() => {
                    const id = alert.payload.observation.source.account_id
                    setAlert(undefined)
                    navigate('/paper/accounts/' + id)
                  }}
                >
                  {t('m4cSourceAccount')}
                </Button>
                {alert.payload.observation.source.items?.map((n) => (
                  <Button
                    key={n.id}
                    onClick={() => {
                      const at = alert.payload.observation.source.as_of
                      setAlert(undefined)
                      void openNews(n.id, at)
                    }}
                  >
                    {t('m4cSourceNews')} · {n.id.slice(0, 8)}
                  </Button>
                ))}
              </div>
            </Modal>
          )}
        </Guard>
      </Guard>
    </FormalPage>
  )
}

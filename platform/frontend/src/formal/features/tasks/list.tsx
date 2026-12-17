import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useState, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Select, Space, Spin, Table, Tag, Popconfirm } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { KpiRow, KpiCard, Panel } from '../../kit'
import { Link } from 'react-router-dom'
import { term } from '../shared'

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
/* 任务中心                                                            */
/* ------------------------------------------------------------------ */
type TaskRow = {
  source_id: string | null
  last_event_id: number
  can_cancel: boolean
  can_retry: boolean
  batch_id: string | null
  batch_counts: { total: number; succeeded: number; failed: number; cancelled: number } | null
  task_id: string
  days: number
  status: string
  created_at: string
  attempt: number
  result: { logins: number; accounts: number } | null
  error_code: string | null
}

export function TasksPage() {
  const { api, space, user, onExpired } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const [items, setItems] = useState<TaskRow[]>()
  const [days, setDays] = useState(7)
  const [taskStatus, setTaskStatus] = useState('')
  const [taskType, setTaskType] = useState('')
  const [cursor, setCursor] = useState<string | null>(null)
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [pageHistory, setPageHistory] = useState<(string | null)[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, refresh] = useState(0)
  const [reconnecting, setReconnecting] = useState(false)
  const slot = ['qa.summary', user, space, days].join('.')
  const pendingSubmit = typeof sessionStorage === 'undefined' ? null : sessionStorage.getItem(slot)

  useEffect(() => {
    if (busy) return
    let disposed = false
    let timer: number
    const streams: EventSource[] = []
    function rebuild() {
      if (!disposed) refresh((n) => n + 1)
    }
    function subscribe(task: TaskRow) {
      let taskCursor = task.last_event_id
      const stream = new EventSource('/api/v1/tasks/' + task.task_id + '/events?after=' + taskCursor)
      streams.push(stream)
      stream.onopen = () => {
        if (!disposed) setReconnecting(false)
      }
      stream.addEventListener('reset', rebuild)
      stream.onerror = () => {
        if (disposed) return
        setReconnecting(true)
        clearTimeout(timer)
        timer = window.setTimeout(rebuild, stream.readyState === EventSource.CLOSED ? 500 : 8000)
      }
      stream.onmessage = (message) => {
        if (disposed) return
        const event = JSON.parse(message.data)
        if (event.seq <= taskCursor) return
        if (event.task_id !== task.task_id || event.seq !== taskCursor + 1) return rebuild()
        if (taskStatus && event.type !== taskStatus) return rebuild()
        const seq = event.seq
        taskCursor = seq
        if (['succeeded', 'failed', 'cancelled'].includes(event.type)) {
          stream.close()
          return rebuild()
        }
        setItems((old) =>
          old?.map((row) =>
            row.task_id !== task.task_id
              ? row
              : {
                  ...row,
                  status: event.type,
                  attempt: event.attempt,
                  last_event_id: seq,
                  can_cancel: ['queued', 'running'].includes(event.type),
                },
          ),
        )
      }
    }
    async function load() {
      try {
        const query = new URLSearchParams({
          ...(cursor ? { cursor } : {}),
          ...(taskStatus ? { status: taskStatus } : {}),
          ...(taskType ? { operation: taskType } : {}),
        })
        const data = await api<{ workspace_id: string; items: TaskRow[]; next_cursor: string | null }>(
          'tasks?' + query,
        )
        if (disposed) return
        if (data.workspace_id !== space) throw 'missing'
        setItems(data.items)
        setNextCursor(data.next_cursor)
        setReconnecting(false)
        const active = data.items.filter((item) => ['queued', 'running', 'cancel_requested'].includes(item.status))
        active.slice(0, 3).forEach(subscribe)
        if (active.length > 3) timer = window.setTimeout(rebuild, 5000)
      } catch (e) {
        if (disposed) return
        if (e === 'expired') onExpired()
        else {
          setItems(undefined)
          setError(e === 'missing' || e === 'forbidden' ? e : 'taskError')
        }
      }
    }
    void load()
    return () => {
      disposed = true
      clearTimeout(timer)
      streams.forEach((stream) => stream.close())
    }
  }, [space, busy, revision, api, taskStatus, taskType, cursor])

  async function submitSummary() {
    setBusy(true)
    setError('')
    const key = sessionStorage.getItem(slot) || crypto.randomUUID()
    sessionStorage.setItem(slot, key)
    try {
      if (days === 0) await api('tasks/login-summary-batch', { workspace_id: space }, key)
      else await api('tasks/login-summary', { workspace_id: space, days }, key)
      sessionStorage.removeItem(slot)
    } catch (e) {
      if (e === 'expired') onExpired()
      else if (e === 'IDEMPOTENCY_CONFLICT') {
        sessionStorage.removeItem(slot)
        setError(e)
      } else setError(e === 'forbidden' || e === 'missing' ? e : 'taskError')
    } finally {
      setBusy(false)
    }
  }

  async function retry(task: TaskRow) {
    setBusy(true)
    setError('')
    try {
      await api('tasks/' + task.task_id + '/retries', { expected_attempt: task.attempt })
    } catch (e) {
      if (e === 'expired') onExpired()
      else setError(e === 'TASK_RETRY_UNAVAILABLE' || e === 'forbidden' || e === 'missing' ? e : 'taskError')
    } finally {
      setBusy(false)
    }
  }

  async function cancel(task: TaskRow) {
    setBusy(true)
    setError('')
    try {
      await api('tasks/' + task.task_id + '/cancel', { reason: 'user_request' })
    } catch (e) {
      if (e === 'expired') onExpired()
      else setError(e === 'TASK_TERMINAL' || e === 'forbidden' || e === 'missing' ? e : 'taskError')
    } finally {
      setBusy(false)
    }
  }

  const rows = items ?? []
  const succeeded = rows.filter((r) => r.status === 'succeeded').length
  const failed = rows.filter((r) => r.status === 'failed').length
  const active = rows.filter((r) => ['queued', 'running', 'cancel_requested'].includes(r.status)).length

  function resetPage() {
    setItems(undefined)
    setNextCursor(null)
    setCursor(null)
    setPageHistory([])
    setError('')
  }

  return (
    <FormalPage
      title={tn('nav.tasks')}
      desc={tf('desc.tasks')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={busy}
          onClick={() => {
            setError('')
            refresh((n) => n + 1)
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="audit.summary">
        {reconnecting && <Alert type="warning" showIcon message={t('reconnect')} />}
        {error && <Alert type="error" showIcon message={term(t, error)} />}
        <KpiRow>
          <KpiCard label={t('recent')} value={rows.length} testId="tasks-page-kpi" />
          <KpiCard label={t('succeeded')} value={succeeded} />
          <KpiCard label={t('failed')} value={failed} />
          <KpiCard label={tf('ui.runActive')} value={active} />
        </KpiRow>
        <Panel title={t('summary')} testId="tasks-summary-panel">
          <div className="formal-toolbar">
            <span className="qa-dim formal-note">{t('period')}</span>
            <Select
              style={{ width: 230 }}
              aria-label={t('period')}
              disabled={busy}
              value={days}
              onChange={(v) => setDays(v)}
              options={[
                ...[1, 7, 30].map((n) => ({ value: n, label: t('days', { days: n }) })),
                { value: 0, label: t('allPeriods') },
              ]}
            />
            <Button type="primary" loading={busy} onClick={() => void submitSummary()}>
              {t(pendingSubmit ? 'resubmit' : 'submit')}
            </Button>
          </div>
        </Panel>
        <Panel
          title={t('syncTasks')}
          flush
          testId="tasks-list-panel"
          extra={
            <Space size={8} wrap>
              <Select
                style={{ width: 150 }}
                aria-label={t('taskFilterStatus')}
                disabled={busy}
                value={taskStatus || ''}
                onChange={(v) => {
                  resetPage()
                  setTaskStatus(v)
                }}
                options={[
                  { value: '', label: t('taskFilterStatus') + ' · ' + t('taskFilterAll') },
                  ...['queued', 'running', 'cancel_requested', 'succeeded', 'failed', 'cancelled'].map((status) => ({
                    value: status,
                    label: t(status),
                  })),
                ]}
              />
              <Select
                style={{ width: 210 }}
                aria-label={t('taskFilterType')}
                disabled={busy}
                value={taskType || ''}
                onChange={(v) => {
                  resetPage()
                  setTaskType(v)
                }}
                options={[
                  { value: '', label: t('taskFilterType') + ' · ' + t('taskFilterAll') },
                  ...[
                    'login_summary',
                    'data_sync',
                    'analysis',
                    'joint_screen',
                    'joint_evaluate',
                    'paper_step',
                    'news_import',
                    'alert_evaluate',
                    'notification_deliver',
                  ].map((type) => ({ value: type, label: term(t, type) })),
                ]}
              />
            </Space>
          }
        >
          <div className="formal-inner-toolbar">
            <p className="qa-dim formal-note" style={{ margin: 0 }}>
              {items && t(items.length ? 'recent' : 'noTasks')}
            </p>
          </div>
          {!items && !error && (
            <div className="formal-loading">
              <Spin size="small" />
            </div>
          )}
          {items && (
            <Table<TaskRow>
              className="qa-table"
              rowKey="task_id"
              size="small"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={rows}
              locale={{ emptyText: t('noTasks') }}
              columns={[
                {
                  title: t('taskFilterType'),
                  width: 210,
                  render: (_v, item) => (
                    <div>
                      <strong>{item.source_id ? term(t, item.source_id) : t('days', { days: item.days })}</strong>
                      {item.batch_counts && (
                        <div className="qa-dim formal-note" style={{ margin: 0 }}>
                          {t('totals', { ...item.batch_counts })}
                        </div>
                      )}
                    </div>
                  ),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: tf('ui.createdAt'),
                  dataIndex: 'created_at',
                  width: 190,
                  render: (v: string) => new Date(v).toLocaleString(instance.language),
                },
                {
                  title: tf('ui.attemptLabel'),
                  dataIndex: 'attempt',
                  width: 110,
                  render: (v: number) => t('attempt', { n: v }),
                },
                {
                  title: t('summary'),
                  width: 180,
                  render: (_v, item) =>
                    !item.source_id && item.result ? t('numbers', { ...item.result }) : '—',
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'error_code',
                  width: 170,
                  render: (v: string | null) =>
                    v ? <Tag color="error">{term(t, v)}</Tag> : <span className="qa-dim">—</span>,
                },
                {
                  title: tf('ui.actions'),
                  width: 230,
                  render: (_v, item) => (
                    <Space size={8} wrap>
                      <Link to={'/tasks/' + item.task_id} className="qa-link">
                        {t('taskDetails')}
                      </Link>
                      {item.can_retry && (
                        <Popconfirm title={t('retryAsk')} onConfirm={() => retry(item)}>
                          <a className="qa-link">{t('retryTask')}</a>
                        </Popconfirm>
                      )}
                      {item.can_cancel && (
                        <Popconfirm
                          title={t('confirmText')}
                          okText={t('confirm')}
                          cancelText={t('keep')}
                          onConfirm={() => cancel(item)}
                        >
                          <a className="qa-link">{t('cancelTask')}</a>
                        </Popconfirm>
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          )}
          <div className="formal-pager">
            <Button
              size="small"
              disabled={!items || busy || !pageHistory.length}
              onClick={() => {
                setItems(undefined)
                setNextCursor(null)
                setError('')
                setCursor(pageHistory[pageHistory.length - 1])
                setPageHistory((old) => old.slice(0, -1))
              }}
            >
              {t('qualityPrevious')}
            </Button>
            <Button
              size="small"
              disabled={!items || busy || !nextCursor}
              onClick={() => {
                setItems(undefined)
                setError('')
                setPageHistory((old) => [...old, cursor])
                setCursor(nextCursor)
                setNextCursor(null)
              }}
            >
              {t('qualityNext')}
            </Button>
          </div>
        </Panel>
        <Panel title={tf('ui.related')} testId="tasks-related-panel">
          <div className="formal-related">
            <Link to="/data/syncs" className="qa-link">
              {tn('nav.dataSyncs')}
            </Link>
            <Link to="/data/snapshots" className="qa-link">
              {tn('nav.dataSnapshots')}
            </Link>
          </div>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

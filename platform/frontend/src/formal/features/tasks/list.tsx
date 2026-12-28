import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useState, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Select, Space, Spin } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { KpiRow, KpiCard, Panel } from '../../kit'
import { Link } from 'react-router-dom'
import { term } from '../shared'
import { TaskRow, TasksTable } from './task-table'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

export function TasksPage() {
  const { api, space, onExpired } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const [items, setItems] = useState<TaskRow[]>()
  const [taskStatus, setTaskStatus] = useState('')
  const [taskType, setTaskType] = useState('')
  const [cursor, setCursor] = useState<string | null>(null)
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [pageHistory, setPageHistory] = useState<(string | null)[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, refresh] = useState(0)
  const [reconnecting, setReconnecting] = useState(false)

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
          <KpiCard label={tf('ui.pageTasks')} value={rows.length} testId="tasks-page-kpi" />
          <KpiCard label={tf('ui.pageSucceeded')} value={succeeded} />
          <KpiCard label={tf('ui.pageFailed')} value={failed} />
          <KpiCard label={tf('ui.pageActive')} value={active} />
        </KpiRow>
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
                    'pit_prepare',
                    'analysis',
                    'screen',
                    'backtest',
                    'train',
                    'predict_backtest',
                    'lake_research',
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
            <TasksTable
              items={rows}
              language={instance.language}
              t={t}
              tf={tf}
              onRetry={retry}
              onCancel={cancel}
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
            <Link to="/tasks/schedules" className="qa-link">
              {tn('nav.tasksSchedules')}
            </Link>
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

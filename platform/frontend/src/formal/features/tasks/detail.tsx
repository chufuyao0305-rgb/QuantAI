import { useTranslation } from 'react-i18next'
import { useNavigate, Link, useParams } from 'react-router-dom'
import { Alert, Descriptions, Button, Popconfirm, Space, Table, Tag } from 'antd'
import { useFormal } from '../../context'
import { useLoad, Loadable, KpiRow, KpiCard, Panel } from '../../kit'
import { useMemo, useEffect, useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { BackLink, TaskDetailData, fmtCnTime, reportBanner, term } from '../shared'
import { statusColor } from './task-table'

function fmtDuration(data: TaskDetailData): string {
  const times = (data.events ?? [])
    .map((e) => (e.created_at ? Date.parse(e.created_at) : NaN))
    .filter((v) => Number.isFinite(v))
  const start = data.created_at ? Date.parse(data.created_at) : times[0]
  if (!Number.isFinite(start)) return '—'
  const isTerminal = ['succeeded', 'failed', 'cancelled'].includes(data.status)
  const end = isTerminal ? (times[times.length - 1] ?? start) : Date.now()
  const ms = Math.max(0, end - start)
  if (ms < 1000) return `${ms} ms`
  const secs = Math.floor(ms / 1000)
  if (secs < 60) return `${secs}s`
  const mins = Math.floor(secs / 60)
  const rem = secs % 60
  return mins < 60 ? `${mins}m ${rem}s` : `${Math.floor(mins / 60)}h ${mins % 60}m`
}

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

function TaskResult({ data }: { data: TaskDetailData }) {
  const { tf, t } = useLabels()
  const navigate = useNavigate()
  const result = data.result
  if (!result) return <Alert type="info" showIcon message={t('taskNoResult')} />
  if (data.operation === 'analysis' && (result.kind === 'offline_research_report' || result.kind === 'live_research_report')) {
    return (
      <>
        <Alert showIcon {...reportBanner(t, result)} />
        <p className="qa-dim formal-note">{t('reportUncertainty')}</p>
        <Descriptions column={1} size="small" bordered>
          <Descriptions.Item label={t('reportFacts')}>
            <pre className="formal-pre">{JSON.stringify(result.facts ?? null, null, 2)}</pre>
          </Descriptions.Item>
        </Descriptions>
        <div className="formal-row-actions">
          <Button size="small" type="primary" onClick={() => navigate('/reports/' + data.task_id)}>
            {t('reportOpen')}
          </Button>
        </div>
      </>
    )
  }
  if (data.operation === 'data_sync' && typeof result.snapshot_id === 'string') {
    return (
      <Descriptions column={1} size="small" bordered>
        <Descriptions.Item label={t('taskSnapshot')}>
          <Link to="/data/snapshots" className="qa-link">
            {result.snapshot_id}
          </Link>
        </Descriptions.Item>
        <Descriptions.Item label={t('taskVersion')}>{String(result.version ?? '—')}</Descriptions.Item>
        {typeof result.rows === 'number' && (
          <Descriptions.Item label={t('snapshots')}>{t('rows', { n: result.rows })}</Descriptions.Item>
        )}
      </Descriptions>
    )
  }
  if (data.operation === 'login_summary' && typeof result.logins === 'number' && typeof result.accounts === 'number') {
    return <p>{t('numbers', { logins: result.logins, accounts: result.accounts })}</p>
  }
  const shortcut =
    data.operation === 'backtest' || data.operation === 'predict_backtest'
      ? { to: `/backtests/${data.task_id}`, label: tf('ui.view') }
      : data.operation === 'screen'
        ? { to: `/screening/runs/${data.task_id}`, label: tf('ui.view') }
        : data.operation === 'paper_step'
          ? { to: '/paper/accounts', label: tf('ui.view') }
          : null
  return (
    <>
      {shortcut && (
        <div className="formal-row-actions" style={{ marginBottom: 8 }}>
          <Button size="small" type="primary" onClick={() => navigate(shortcut.to)}>
            {shortcut.label}
          </Button>
        </div>
      )}
      <p className="qa-dim formal-note">{tf('ui.rawResult')}</p>
      <pre className="formal-pre">{JSON.stringify(result, null, 2)}</pre>
    </>
  )
}

function TaskDetailView({ id }: { id: string }) {
  const { tf, t } = useLabels()
  const { api, space, onExpired } = useFormal()
  const { data, loading, error, reload } = useLoad<TaskDetailData>(id ? 'tasks/' + id : null)
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const mismatch = data && (data.task_id !== id || data.workspace_id !== space)

  async function handleRetry() {
    if (!data) return
    setActionBusy(true)
    setActionError('')
    try {
      await api('tasks/' + data.task_id + '/retries', { expected_attempt: data.attempt })
      reload()
    } catch (e) {
      if (e === 'expired') onExpired()
      else setActionError(e === 'TASK_RETRY_UNAVAILABLE' || e === 'forbidden' || e === 'missing' ? String(e) : 'taskError')
    } finally {
      setActionBusy(false)
    }
  }

  async function handleCancel() {
    if (!data) return
    setActionBusy(true)
    setActionError('')
    try {
      await api('tasks/' + data.task_id + '/cancel', { reason: 'user_request' })
      reload()
    } catch (e) {
      if (e === 'expired') onExpired()
      else setActionError(e === 'TASK_TERMINAL' || e === 'forbidden' || e === 'missing' ? String(e) : 'taskError')
    } finally {
      setActionBusy(false)
    }
  }
  const steps = useMemo(() => {
    const rows = new Map<string, { key: string; node: string; status: string; started?: string; ended?: string }>()
    for (const event of data?.events ?? []) {
      if (event.attempt !== data?.attempt || !event.payload?.node_id || !['step.started', 'step.completed'].includes(event.type)) continue
      const key = event.payload.node_id
      const row = rows.get(key) ?? { key, node: key, status: 'running' }
      if (event.type === 'step.started') row.started = event.created_at
      else { row.status = 'succeeded'; row.ended = event.created_at }
      rows.set(key, row)
    }
    for (const row of rows.values()) {
      if (row.status === 'running' && ['failed', 'cancelled'].includes(data?.status ?? '')) row.status = data!.status
    }
    return [...rows.values()]
  }, [data])
  // Keep details current even after reconnecting or opening a running task directly.
  // Poll only nonterminal tasks; useLoad owns request and workspace isolation.
  useEffect(() => {
    if (!data || mismatch || loading || error || !['queued', 'running', 'cancel_requested'].includes(data.status)) return
    const timer = window.setTimeout(reload, 3000)
    return () => window.clearTimeout(timer)
  }, [data, mismatch, loading, error, reload])
  return (
    <Loadable loading={loading} error={mismatch ? 'missing' : error} reload={reload}>
      {data && !mismatch && (
        <>
          <KpiRow>
            <KpiCard label={tf('ui.status')} value={<Tag color={statusColor(data.status)}>{term(t, data.status)}</Tag>} />
            <KpiCard label={tf('ui.taskOperation')} value={term(t, data.operation)} />
            <KpiCard label={tf('ui.attemptLabel')} value={t('attempt', { n: data.attempt })} />
            <KpiCard label={tf('ui.taskDuration')} value={<span className="qa-mono">{fmtDuration(data)}</span>} />
          </KpiRow>
          {actionError && <Alert type="error" showIcon message={term(t, actionError)} style={{ marginBottom: 12 }} />}
          <Panel
            title={t('taskDetails')}
            extra={
              (data.can_retry || data.can_cancel) && (
                <Space size={8}>
                  {data.can_retry && (
                    <Popconfirm title={t('retryAsk')} onConfirm={() => void handleRetry()}>
                      <Button size="small" type="primary" loading={actionBusy}>
                        {t('retryTask')}
                      </Button>
                    </Popconfirm>
                  )}
                  {data.can_cancel && (
                    <Popconfirm
                      title={t('confirmText')}
                      okText={t('confirm')}
                      cancelText={t('keep')}
                      onConfirm={() => void handleCancel()}
                    >
                      <Button size="small" danger loading={actionBusy}>
                        {t('cancelTask')}
                      </Button>
                    </Popconfirm>
                  )}
                </Space>
              )
            }
          >
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={t('taskIdentifier')}>
                <span className="qa-mono">{data.task_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('taskRun')}>
                <span className="qa-mono">{data.run_id}</span>
              </Descriptions.Item>
              <Descriptions.Item label={tf('ui.createdAt')}>
                {fmtCnTime(data.created_at)}
              </Descriptions.Item>
              <Descriptions.Item label={t('taskInputHash')}>
                <span className="qa-mono qa-small">{data.input_hash}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('taskResultHash')}>
                <span className="qa-mono qa-small">{data.sha256 ?? '—'}</span>
              </Descriptions.Item>
            </Descriptions>
            {data.error_code && <Alert type="error" showIcon message={term(t, data.error_code)} className="formal-inner-alert" />}
          </Panel>
          {data.operation === 'analysis' && <Panel title={tf('progress.title')} testId="analysis-progress">
            <Table rowKey="key" size="small" pagination={false} dataSource={steps}
              locale={{ emptyText: tf('progress.empty') }} columns={[
                { title: tf('progress.title'), dataIndex: 'node' },
                { title: tf('ui.status'), dataIndex: 'status', render: (value: string) => term(t, value) },
                { title: tf('progress.started'), dataIndex: 'started', render: (value?: string) => fmtCnTime(value) },
                { title: tf('progress.ended'), dataIndex: 'ended', render: (value?: string) => fmtCnTime(value) },
              ]} />
          </Panel>}
          <div className="formal-grid-2">
            <Panel title={t('taskResult')} testId="task-result">
              <TaskResult data={data} />
            </Panel>
            <Panel title={t('taskEvents')} testId="task-events">
              {data.events.length === 0 ? (
                <p className="qa-dim formal-note">{t('taskNoEvents')}</p>
              ) : (
                <ol className="formal-event-list">
                  {data.events.map((event) => (
                    <li key={event.seq}>
                      <span className="qa-mono">#{event.seq}</span> · {t('attempt', { n: event.attempt })} ·{' '}
                      {event.type.startsWith('step.') ? tf('progress.' + event.type) : term(t, event.type)}
                      {event.payload?.node_id && <> · <span className="qa-mono">{event.payload.node_id}</span> · {event.payload.kind}</>}
                      {event.created_at && <> · {fmtCnTime(event.created_at)}</>}
                    </li>
                  ))}
                </ol>
              )}
            </Panel>
          </div>
        </>
      )}
    </Loadable>
  )
}

export function TaskDetailPage() {
  const { taskId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const [revision, setRevision] = useState(0)
  return (
    <FormalPage
      title={`${tn('nav.tasks')} · ${tf('title.taskDetail')}`}
      desc={tf('desc.taskDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/tasks" label={tn('nav.tasks')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="audit.summary">
        <TaskDetailView key={revision + taskId} id={taskId} />
      </Guard>
    </FormalPage>
  )
}

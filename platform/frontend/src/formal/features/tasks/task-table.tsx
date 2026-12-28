import { Space, Table, Tag, Popconfirm } from 'antd'
import { Link } from 'react-router-dom'
import { fmtCnTime, term } from '../shared'

export type TaskRow = {
  operation?: string | null
  source_id: string | null
  last_event_id: number
  can_cancel: boolean
  can_retry: boolean
  batch_id: string | null
  batch_counts: { total: number; succeeded: number; failed: number; cancelled: number } | null
  task_id: string
  days: number | null
  status: string
  created_at: string
  attempt: number
  result: Record<string, unknown> | null
  error_code: string | null
}

function renderTaskType(item: TaskRow, t: (key: string, opts?: Record<string, unknown>) => string): string {
  if (item.operation === 'login_summary' || (!item.operation && !item.source_id && item.days != null)) {
    return item.days != null ? `${term(t, 'login_summary')} · ${t('days', { days: item.days })}` : term(t, 'login_summary')
  }
  if (item.source_id) {
    return item.operation ? `${term(t, item.operation)} · ${term(t, item.source_id)}` : term(t, item.source_id)
  }
  if (item.operation) {
    return term(t, item.operation)
  }
  return '—'
}

function renderTaskSummary(item: TaskRow, t: (key: string, opts?: Record<string, unknown>) => string): string {
  const res = item.result
  if (!res || typeof res !== 'object') return '—'
  if (typeof res.logins === 'number' && typeof res.accounts === 'number') {
    return t('numbers', { logins: res.logins, accounts: res.accounts })
  }
  if (res.kind === 'lake_research_run') {
    const oos = res.oos as { rank_ic_mean?: number | null } | undefined
    const recon = res.reconciliation as { passed?: boolean } | undefined
    const ic = typeof oos?.rank_ic_mean === 'number' ? oos.rank_ic_mean.toFixed(4) : '—'
    const tag = recon?.passed ? 'PASS' : 'FAIL'
    return `Rank IC ${ic} · ${tag}`
  }
  if (typeof res.matched_count === 'number') {
    const scanned = typeof res.total_scanned === 'number' ? ` / ${res.total_scanned}` : ''
    return `${res.matched_count}${scanned}`
  }
  if (typeof res.total_return === 'number') {
    return `${(res.total_return * 100).toFixed(2)}%`
  }
  if (typeof res.kind === 'string') {
    return res.kind
  }
  return '—'
}

export function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'filled' || status === 'enabled') return 'success'
  if (['failed', 'cancelled', 'error', 'blocked'].includes(status)) return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial', 'open'].includes(status)) return 'processing'
  return undefined
}

export function TasksTable({
  items,
  t,
  tf,
  onRetry,
  onCancel,
}: {
  items: TaskRow[]
  language: string
  t: (key: string, opts?: Record<string, unknown>) => string
  tf: (key: string) => string
  onRetry: (item: TaskRow) => void
  onCancel: (item: TaskRow) => void
}) {
  return (
    <Table<TaskRow>
      className="qa-table"
      rowKey="task_id"
      size="small"
      dataSource={items}
      pagination={false}
      locale={{ emptyText: t('empty') }}
      columns={[
        {
          title: t('taskFilterType'),
          width: 210,
          render: (_v, item) => (
            <div>
              <strong>{renderTaskType(item, t)}</strong>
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
          width: 170,
          render: (v: string) => fmtCnTime(v),
        },
        {
          title: tf('ui.attemptLabel'),
          dataIndex: 'attempt',
          width: 110,
          render: (v: number) => t('attempt', { n: v }),
        },
        {
          title: t('taskSummary'),
          width: 190,
          render: (_v, item) => <span className="qa-mono qa-small">{renderTaskSummary(item, t)}</span>,
        },
        {
          title: tf('ui.errorCode'),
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
                <Popconfirm title={t('retryAsk')} onConfirm={() => onRetry(item)}>
                  <a className="qa-link">{t('retryTask')}</a>
                </Popconfirm>
              )}
              {item.can_cancel && (
                <Popconfirm
                  title={t('confirmText')}
                  okText={t('confirm')}
                  cancelText={t('keep')}
                  onConfirm={() => onCancel(item)}
                >
                  <a className="qa-link">{t('cancelTask')}</a>
                </Popconfirm>
              )}
            </Space>
          ),
        },
      ]}
    />
  )
}

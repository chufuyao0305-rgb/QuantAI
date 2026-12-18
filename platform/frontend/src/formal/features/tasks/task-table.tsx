import { Space, Table, Tag, Popconfirm } from 'antd'
import { Link } from 'react-router-dom'
import { term } from '../shared'

export type TaskRow = {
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

export function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'filled' || status === 'enabled') return 'success'
  if (['failed', 'cancelled', 'error', 'blocked'].includes(status)) return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial', 'open'].includes(status)) return 'processing'
  return undefined
}

export function TasksTable({
  items,
  language,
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
          render: (v: string) => new Date(v).toLocaleString(language),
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

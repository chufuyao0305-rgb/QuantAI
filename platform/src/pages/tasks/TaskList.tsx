import { useMemo, useState } from 'react'
import { Button, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ArrowRightOutlined, CloseCircleOutlined, ReloadOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAppStore } from '@/store/app'
import { cancelTask, retryTask } from '@/mock/api'
import type { Task, TaskKind } from '@/mock/types'
import {
  AsyncBoundary,
  KpiCard,
  Mono,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  StatusLegend,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtUsd } from '@/utils/format'
import { taskRelatedPath } from './taskLink'

const TASK_KINDS: TaskKind[] = [
  'ai-analysis',
  'screen-run',
  'factor-evaluation',
  'quant-training',
  'prediction',
  'backtest',
  'data-sync',
  'export',
  'paper-order',
  'backup',
  'alert-test',
]

export default function TaskList() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const [status, setStatus] = useState('all')
  const [kind, setKind] = useState('all')
  const [owner, setOwner] = useState('all')

  const rows = useMemo(
    () =>
      db.tasks.filter(
        (task) => (status === 'all' || task.status === status) && (kind === 'all' || task.kind === kind) && (owner === 'all' || task.owner === owner),
      ),
    [db.tasks, status, kind, owner],
  )

  const kindOptions = useMemo(
    () => [
      { value: 'all', label: t('common.all') },
      ...TASK_KINDS.map((k) => ({ value: k, label: t(`taskKind.${k}` as never) })),
    ],
    [t],
  )

  const columns: ColumnsType<Task> = [
    {
      title: t('tasks.titleLabel'),
      width: 300,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }} className="qa-clamp2">
            {locale === 'zh-CN' ? row.titleZh : row.titleEn}
          </div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono>
            {row.parentId ? ` · retry of ${row.parentId}` : ''}
          </div>
        </div>
      ),
    },
    {
      title: t('tasks.kind'),
      width: 110,
      render: (_v, row) => <span className="qa-small qa-muted">{t(`taskKind.${row.kind}` as never)}</span>,
    },
    {
      title: t('common.status'),
      width: 170,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 6 }}>
          <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} />
          {row.status === 'running' || row.status === 'queued' ? (
            <div className="qa-bar" style={{ width: 56 }}>
              <div className="qa-bar-used" style={{ width: `${Math.min(100, row.progress)}%` }} />
            </div>
          ) : null}
        </div>
      ),
    },
    {
      title: t('common.owner'),
      width: 100,
      render: (_v, row) => <span className="qa-small">{db.members.find((m) => m.id === row.owner)?.name ?? row.owner}</span>,
    },
    {
      title: t('tasks.priority'),
      width: 80,
      render: (_v, row) => <StatusTag status={row.priority === 'high' ? 'high' : row.priority === 'low' ? 'low' : 'mid'} text={row.priority} />,
    },
    {
      title: t('tasks.runTime'),
      width: 150,
      render: (_v, row) => (
        <div className="qa-small qa-dim">
          <div>{fmtDateTime(row.createdAt, locale)}</div>
          <div style={{ fontSize: 10.5 }}>{row.finishedAt ? fmtDateTime(row.finishedAt, locale) : `→ ${fmtDateTime(row.startedAt, locale)}`}</div>
        </div>
      ),
    },
    {
      title: t('common.budget'),
      width: 130,
      align: 'right',
      render: (_v, row) => (
        <div className="qa-small">
          <div className="qa-mono">{fmtUsd(row.costUsd, 3)}</div>
          <div className="qa-dim qa-mono" style={{ fontSize: 10.5 }}>
            /{fmtUsd(row.budgetUsd)}
          </div>
        </div>
      ),
    },
    {
      title: t('common.actions'),
      width: 250,
      fixed: 'right',
      render: (_v, row) => {
        const related = taskRelatedPath(row)
        return (
          <div className="qa-flex" style={{ gap: 2 }}>
            <Button size="small" type="link" onClick={() => navigate(`/tasks/${row.id}`)} data-testid={`link-task-${row.id}`}>
              {t('common.detail')}
            </Button>
            {related ? (
              <Button size="small" type="link" icon={<ArrowRightOutlined />} onClick={() => navigate(related)}>
                {locale === 'zh-CN' ? '关联对象' : 'Related'}
              </Button>
            ) : null}
            <Button
              size="small"
              type="link"
              icon={<CloseCircleOutlined />}
              disabled={!canRun || !row.cancellable || !(row.status === 'running' || row.status === 'queued')}
              onClick={async () => {
                try {
                  await cancelTask(row.id)
                  message.warning(t('tasks.cancelRequested'))
                } catch (error) {
                  message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                }
              }}
              data-testid={`button-cancel-task-${row.id}`}
            >
              {t('tasks.cancel')}
            </Button>
            <Button
              size="small"
              type="link"
              icon={<ReloadOutlined />}
              disabled={!canRun || !(row.status === 'failed' || row.status === 'cancelled')}
              onClick={async () => {
                try {
                  const id = await retryTask(row.id)
                  message.success(`${t('tasks.retryDone')} · ${id}`)
                } catch (error) {
                  message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                }
              }}
              data-testid={`button-retry-task-${row.id}`}
            >
              {t('tasks.retry')}
            </Button>
          </div>
        )
      },
    },
  ]

  const running = db.tasks.filter((task) => task.status === 'running' || task.status === 'queued' || task.status === 'cancelling').length
  const failed = db.tasks.filter((task) => task.status === 'failed').length
  const cost = db.tasks.reduce((s, task) => s + task.costUsd, 0)

  return (
    <>
      <PageHeader
        title={t('tasks.title')}
        desc={t('tasks.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/tasks/schedules')} data-testid="button-schedules">
            {t('tasks.schedules')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('tasks.list')} value={db.tasks.length} foot={`${db.members.length} ${t('common.owner')}`} />
              <KpiCard label={t('taskStatus.running')} value={running} foot={t('tasks.progressLabel')} />
              <KpiCard label={t('taskStatus.failed')} value={failed} tone={failed > 0 ? 'down' : 'flat'} foot={t('tasks.retry')} />
              <KpiCard label={t('common.cost')} value={fmtUsd(cost)} foot={t('common.estimateOnly')} />
            </div>

            <Panel
              title={t('tasks.list')}
              flush
              extra={
                <div className="qa-flex" style={{ gap: 6 }}>
                  <Select
                    size="small"
                    style={{ width: 130 }}
                    value={status}
                    onChange={setStatus}
                    options={[
                      { value: 'all', label: t('common.all') },
                      { value: 'queued', label: t('taskStatus.queued') },
                      { value: 'running', label: t('taskStatus.running') },
                      { value: 'cancelling', label: t('taskStatus.cancelling') },
                      { value: 'succeeded', label: t('taskStatus.succeeded') },
                      { value: 'failed', label: t('taskStatus.failed') },
                      { value: 'cancelled', label: t('taskStatus.cancelled') },
                    ]}
                    data-testid="select-task-status"
                  />
                  <Select size="small" style={{ width: 150 }} value={kind} onChange={setKind} options={kindOptions} data-testid="select-task-kind" />
                  <Select
                    size="small"
                    style={{ width: 130 }}
                    value={owner}
                    onChange={setOwner}
                    options={[{ value: 'all', label: t('common.all') }, ...db.members.map((m) => ({ value: m.id, label: m.name }))]}
                  />
                  <StatusLegend />
                </div>
              }
            >
              <DataTable rowKey="id" columns={columns} dataSource={rows} testId="table-tasks" emptyText={t('common.noData')} />
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

import { useMemo } from 'react'
import { Alert, Button, Result, message } from 'antd'
import { ArrowLeftOutlined, CloseCircleOutlined, ReloadOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { useAppStore } from '@/store/app'
import { cancelTask, retryTask } from '@/mock/api'
import {
  AsyncBoundary,
  FieldGrid,
  KpiCard,
  Mono,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtNum, fmtUsd } from '@/utils/format'
import { taskRelatedPath } from './taskLink'

interface Artifact {
  label: string
  value: string
  path?: string
}

export default function TaskDetail() {
  const { t } = useTranslation()
  const { taskId } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([taskId])
  const { canRun } = usePermission()

  const task = db.tasks.find((x) => x.id === taskId)

  const artifacts: Artifact[] = useMemo(() => {
    if (!task) return []
    const related = taskRelatedPath(task)
    switch (task.kind) {
      case 'ai-analysis': {
        const report = db.reports.find((r) => r.runId === task.relatedId)
        const analysis = db.analyses.find((a) => a.id === task.relatedId)
        return [
          { label: t('ai.runs'), value: task.relatedId ?? '—', path: related },
          ...(analysis
            ? [
                {
                  label: t('reports.title'),
                  value: report ? (locale === 'zh-CN' ? report.titleZh : report.titleEn) : analysis.instrumentIds.join(' / '),
                  path: report ? `/reports/${report.id}` : undefined,
                },
              ]
            : []),
        ]
      }
      case 'screen-run': {
        const run = db.screenRuns.find((r) => r.id === task.relatedId)
        return [
          { label: t('screening.title'), value: task.relatedId ?? '—', path: related },
          ...(run ? [{ label: t('screening.candidates'), value: `${run.candidates.length}` }] : []),
        ]
      }
      case 'backtest': {
        const bt = db.backtests.find((b) => b.id === task.relatedId)
        return [{ label: t('backtest.title'), value: bt ? bt.name : (task.relatedId ?? '—'), path: related }]
      }
      case 'data-sync': {
        const sync = db.dataSyncs.find((s) => s.id === task.relatedId)
        return [
          { label: t('data.syncs'), value: task.relatedId ?? '—', path: related },
          ...(sync ? [{ label: t('data.rowsCount'), value: fmtNum(sync.rows, 0) }] : []),
        ]
      }
      case 'export':
        return [{ label: t('common.report'), value: t('common.export'), path: related }]
      default:
        return related ? [{ label: t('common.detail'), value: task.relatedId ?? '—', path: related }] : []
    }
  }, [task, db, t])

  if (!task) {
    return (
      <Result
        status="404"
        title={t('error.taskMissing')}
        extra={
          <Button type="primary" onClick={() => navigate('/tasks')} data-testid="button-back-tasks">
            {t('common.back')}
          </Button>
        }
      />
    )
  }

  const commandDisabled = !canRun

  return (
    <>
      <PageHeader
        title={`${t('tasks.title')} · ${locale === 'zh-CN' ? task.titleZh : task.titleEn}`}
        desc={
          <span>
            <Mono>{task.id}</Mono> · {t(`taskKind.${task.kind}` as never)} ·{' '}
            {db.members.find((m) => m.id === task.owner)?.name ?? task.owner}
          </span>
        }
        actions={
          <>
            <Button size="small" icon={<ArrowLeftOutlined />} onClick={() => navigate('/tasks')}>
              {t('common.back')}
            </Button>
            <Button
              size="small"
              danger
              icon={<CloseCircleOutlined />}
              disabled={commandDisabled || !task.cancellable || !(task.status === 'running' || task.status === 'queued')}
              onClick={async () => {
                try {
                  await cancelTask(task.id)
                  message.warning(t('tasks.cancelRequested'))
                } catch (error) {
                  message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                }
              }}
              data-testid="button-cancel-task"
            >
              {t('tasks.cancel')}
            </Button>
            <Button
              size="small"
              icon={<ReloadOutlined />}
              disabled={commandDisabled || !(task.status === 'failed' || task.status === 'cancelled')}
              onClick={async () => {
                try {
                  const id = await retryTask(task.id)
                  message.success(`${t('tasks.retryDone')} · ${id}`)
                  navigate(`/tasks/${id}`)
                } catch (error) {
                  message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                }
              }}
              data-testid="button-retry-task"
            >
              {t('tasks.retry')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard
                label={t('common.status')}
                value={<StatusTag status={task.status} text={t(`taskStatus.${task.status}` as never)} />}
                foot={task.failureCode ? `${t('tasks.failureCode')}: ${task.failureCode}` : t('tasks.sseHint')}
              />
              <KpiCard label={t('tasks.progressLabel')} value={`${fmtNum(task.progress, 0)}%`} foot={t('tasks.runTime')} />
              <KpiCard label={t('common.budget')} value={fmtUsd(task.budgetUsd)} foot={t('common.estimateOnly')} />
              <KpiCard label={t('common.cost')} value={fmtUsd(task.costUsd, 3)} foot={t('aiAdmin.tokenNote')} />
            </div>

            <div className="qa-grid-2">
              <Panel title={t('common.detail')}>
                <FieldGrid
                  items={[
                    { label: t('tasks.kind'), value: t(`taskKind.${task.kind}` as never) },
                    { label: t('tasks.priority'), value: task.priority },
                    { label: t('common.owner'), value: db.members.find((m) => m.id === task.owner)?.name ?? task.owner },
                    { label: t('common.createdAt'), value: fmtDateTime(task.createdAt, locale) },
                    { label: t('tasks.runTime'), value: fmtDateTime(task.startedAt, locale) },
                    { label: t('common.time'), value: fmtDateTime(task.finishedAt, locale) },
                    { label: t('tasks.failureCode'), value: task.failureCode ?? '—' },
                    { label: t('tasks.inputVersion'), value: <Mono>{task.relatedId ?? '—'}</Mono> },
                  ]}
                />
              </Panel>

              <Panel title={t('tasks.artifacts')} flush>
                <DataTable
                  rowKey="label"
                  pagination={false}
                  testId="table-task-artifacts"
                  emptyText={t('tasks.noEvents')}
                  columns={[
                    { title: t('common.name'), render: (_v, row: Artifact) => <span className="qa-small">{row.label}</span> },
                    { title: t('common.detail'), render: (_v, row: Artifact) => <span className="qa-small qa-muted">{row.value}</span> },
                    {
                      title: t('common.actions'),
                      width: 110,
                      render: (_v, row: Artifact) =>
                        row.path ? (
                          <Button size="small" type="link" onClick={() => navigate(row.path as string)}>
                            {t('common.detailLink')}
                          </Button>
                        ) : (
                          <span className="qa-dim">—</span>
                        ),
                    },
                  ]}
                  dataSource={artifacts}
                />
              </Panel>
            </div>

            {task.failureCode ? (
              <Alert
                type="error"
                showIcon
                message={`${t('tasks.failureCode')}: ${task.failureCode}`}
                description={t('tasks.sseHint')}
                data-testid="alert-task-failure"
              />
            ) : null}

            <Panel title={t('tasks.events')} flush extra={<span className="qa-dim qa-small">{t('tasks.sseHint')}</span>}>
              <DataTable
                rowKey="seq"
                pagination={false}
                testId="table-task-events"
                emptyText={t('tasks.noEvents')}
                columns={[
                  { title: '#', width: 50, render: (_v, row) => <span className="qa-mono qa-dim">{row.seq}</span> },
                  {
                    title: t('common.time'),
                    width: 165,
                    render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.at, locale)}</span>,
                  },
                  {
                    title: t('common.level'),
                    width: 90,
                    render: (_v, row) => (
                      <StatusTag
                        status={row.level === 'error' ? 'failed' : row.level === 'warn' ? 'cancelling' : 'running'}
                        text={row.level}
                      />
                    ),
                  },
                  {
                    title: t('common.description'),
                    render: (_v, row) => (
                      <span className="qa-small">{locale === 'zh-CN' ? row.messageZh : row.messageEn}</span>
                    ),
                  },
                ]}
                dataSource={task.events}
              />
            </Panel>

            <Panel title={t('tasks.logs')} flush>
              <div className="qa-log" data-testid="task-log">
                {task.logs.length
                  ? task.logs.map((line, i) => (
                      <div key={i} className={line.includes('ERROR') ? 'err' : line.includes('OK') ? 'ok' : ''}>
                        {line}
                      </div>
                    ))
                  : t('tasks.noEvents')}
              </div>
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

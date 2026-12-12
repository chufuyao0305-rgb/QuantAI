import { Alert, Button, Switch, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAppStore } from '@/store/app'
import { toggleSchedule } from '@/mock/api'
import type { Schedule } from '@/mock/types'
import {
  AsyncBoundary,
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
import { fmtDateTime } from '@/utils/format'

const MISSED_LABEL: Record<Schedule['missedPolicy'], string> = {
  skip: 'skip',
  'run-once': 'runOnce',
  'catch-up': 'catchUp',
}

export default function TaskSchedules() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const columns: ColumnsType<Schedule> = [
    {
      title: t('tasks.scheduleName'),
      width: 280,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{locale === 'zh-CN' ? row.nameZh : row.nameEn}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono> · {row.type}
          </div>
        </div>
      ),
    },
    { title: t('tasks.cron'), width: 150, render: (_v, row) => <Mono>{row.cron}</Mono> },
    { title: t('tasks.timezone'), width: 140, render: (_v, row) => <span className="qa-small qa-muted">{row.timezone}</span> },
    { title: t('tasks.calendar'), width: 150, render: (_v, row) => <span className="qa-small qa-muted">{row.calendar}</span> },
    {
      title: t('tasks.missedPolicy'),
      width: 120,
      render: (_v, row) => <span className="qa-small">{t(`tasks.${MISSED_LABEL[row.missedPolicy]}` as never)}</span>,
    },
    {
      title: t('tasks.lastRun'),
      width: 160,
      render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.lastRunAt, locale)}</span>,
    },
    {
      title: t('tasks.nextRun'),
      width: 160,
      render: (_v, row) => <span className="qa-small">{row.enabled ? fmtDateTime(row.nextRunAt, locale) : '—'}</span>,
    },
    {
      title: t('tasks.enabled'),
      width: 120,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 8 }}>
          <Switch
            size="small"
            checked={row.enabled}
            disabled={!canRun}
            onChange={async (checked) => {
              try {
                await toggleSchedule(row.id, checked)
                message.success(checked ? t('common.enabled') : t('common.disabled'))
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
            data-testid={`switch-schedule-${row.id}`}
          />
          <StatusTag status={row.enabled ? 'enabled' : 'disabled'} text={row.enabled ? t('common.on') : t('common.off')} />
        </div>
      ),
    },
  ]

  const enabled = db.schedules.filter((s) => s.enabled).length

  return (
    <>
      <PageHeader
        title={`${t('tasks.title')} · ${t('tasks.schedules')}`}
        desc={t('tasks.scheduleHint')}
        actions={
          <Button size="small" onClick={() => navigate('/tasks')} data-testid="button-task-list">
            {t('tasks.list')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('tasks.schedules')} value={db.schedules.length} foot={`${enabled} ${t('common.on')}`} />
              <KpiCard
                label={t('tasks.missedPolicy')}
                value={db.schedules.filter((s) => s.missedPolicy === 'catch-up').length}
                foot={t('tasks.catchUp')}
              />
              <KpiCard label={t('tasks.nextRun')} value={fmtDateTime(db.schedules.find((s) => s.enabled)?.nextRunAt, locale)} foot={t('tasks.timezone')} />
              <KpiCard label={t('common.status')} value={`${enabled}/${db.schedules.length}`} foot={t('common.enabled')} />
            </div>

            <Panel title={t('tasks.schedules')} flush extra={<span className="qa-dim qa-small">{t('tasks.scheduleHint')}</span>}>
              <DataTable rowKey="id" columns={columns} dataSource={db.schedules} pagination={false} testId="table-schedules" />
            </Panel>

            <Alert
              type="info"
              showIcon
              message={t('tasks.scheduleHint')}
              description={
                <ul className="qa-small qa-muted" style={{ margin: '6px 0 0', paddingLeft: 16, lineHeight: 1.9 }}>
                  <li>{t('tasks.missedPolicy')}: {t('tasks.skip')} / {t('tasks.runOnce')} / {t('tasks.catchUp')}</li>
                  <li>{t('tasks.cancelRequested')}</li>
                  <li>{t('tasks.sseHint')}</li>
                </ul>
              }
            />
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

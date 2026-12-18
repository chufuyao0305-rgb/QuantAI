import { useState } from 'react'
import { Alert, Button, Input, Select, Switch, Table } from 'antd'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'

type ScheduleKind = 'login_summary' | 'fixture_import' | 'news_import' | 'online_sync' | 'pit_prepare' | 'alert_evaluate'
type Schedule = {
  kind: ScheduleKind
  days: number
  enabled: boolean
  utc_minute: number
  iso_weekday: number
  params: Record<string, unknown>
  last_run_at: string | null
  next_run_at: string | null
  last_outcome: string | null
}

function scheduleTime(minutes: number) {
  return [Math.floor(minutes / 60), minutes % 60].map((value) => String(value).padStart(2, '0')).join(':')
}

function scheduleKey(row: Schedule) {
  return row.kind + ':' + row.days
}

function timestamp(value: string | null, timeZone = 'Asia/Shanghai', locale: 'zh' | 'en' = 'zh') {
  return value
    ? new Date(value).toLocaleString(locale === 'en' ? 'en-US' : 'zh-CN', { timeZone, hour12: false })
    : '—'
}

export function TaskSchedulesPage() {
  const { t: tn } = useTranslation('translation')
  const { t, i18n } = useTranslation('formal')
  const { api, onExpired, prefs } = useFormal()
  const schedules = useLoad<{ items: Schedule[] }>('task-schedules', 'audit.summary')
  const accounts = useLoad<{ items: { id: string; name: string; valid: boolean }[] }>('paper-accounts', 'paper.manage')
  const [saving, setSaving] = useState<string>()
  const [drafts, setDrafts] = useState<Record<string, Record<string, unknown>>>({})
  const [error, setError] = useState(false)
  const title = `${tn('nav.tasks')} · ${tn('nav.tasksSchedules')}`

  const scheduleLabel = (row: Schedule) => {
    if (row.kind === 'login_summary') return t('completion.summary', { days: row.days })
    return t('completion.schedule.' + row.kind)
  }

  const outcomeLabel = (outcome: string | null) => {
    if (!outcome) return t('completion.outcome.none')
    if (outcome === 'not_submitted') return t('completion.outcome.not_submitted')
    const [state, ...rest] = outcome.split(':')
    if (state === 'submitted') {
      if (rest.length === 0) return t('completion.outcome.plain')
      const count = Number(rest[0])
      return rest[1] === 'RULE_LIMIT'
        ? t('completion.outcome.submittedLimit', { count })
        : t('completion.outcome.submitted', { count })
    }
    if (state === 'skipped') return t('completion.outcome.skipped_' + rest.join(':'), { defaultValue: outcome })
    if (state === 'failed') return t('completion.outcome.failed', { code: rest.join(':') })
    return outcome
  }

  const paramsOf = (row: Schedule) => drafts[scheduleKey(row)] ?? row.params

  async function save(
    row: Schedule,
    patch: { enabled?: boolean; utc_minute?: number; iso_weekday?: number; params?: Record<string, unknown> },
  ) {
    const key = scheduleKey(row)
    setSaving(key)
    setError(false)
    const params = patch.params ?? paramsOf(row)
    try {
      const body = {
        enabled: patch.enabled ?? row.enabled,
        utc_minute: patch.utc_minute ?? row.utc_minute,
        iso_weekday: patch.iso_weekday ?? row.iso_weekday,
        params,
        ...(row.kind === 'login_summary' ? { days: row.days } : {}),
      }
      schedules.setData(await api('task-schedules/by-kind/' + row.kind, body, undefined, 'PUT'))
      setDrafts((current) => {
        const next = { ...current }
        delete next[key]
        return next
      })
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setSaving(undefined)
    }
  }

  function setParam(row: Schedule, field: string, value: unknown) {
    const key = scheduleKey(row)
    setDrafts((current) => ({ ...current, [key]: { ...paramsOf(row), [field]: value } }))
  }

  return (
    <FormalPage title={title} desc={t('desc.taskSchedules')} status="live">
      <Guard perm="audit.summary">
        <KpiRow>
          <KpiCard label={tn('tasks.enabled')} value={schedules.data?.items.filter((row) => row.enabled).length ?? '—'} />
        </KpiRow>
        <Alert type="info" showIcon message={t('ui.prefTimezoneNote')} />
        {error && <Alert type="error" showIcon message={t('completion.scheduleError')} />}
        <Panel title={title} testId="task-schedule-list" extra={<Link to="/tasks">{tn('nav.tasks')}</Link>}>
          <Loadable {...schedules}>
            <Table<Schedule>
              size="small"
              rowKey={scheduleKey}
              pagination={false}
              dataSource={schedules.data?.items}
              columns={[
                { title: tn('tasks.scheduleName'), width: 200, render: (_, row) => scheduleLabel(row) },
                {
                  title: t('completion.scheduleParams'),
                  width: 320,
                  render: (_, row) => {
                    const params = paramsOf(row)
                    if (row.kind === 'news_import') {
                      const source = String(params.source ?? 'cls')
                      const perStock = source === 'cninfo' || source === 'eastmoney'
                      return (
                        <div className="formal-toolbar">
                          <Select
                            style={{ width: 130 }}
                            value={source}
                            disabled={saving !== undefined}
                            aria-label={t('completion.schedule.newsSource')}
                            onChange={(value) => {
                              const key = scheduleKey(row)
                              const next: Record<string, unknown> = { ...paramsOf(row), source: value }
                              if (value !== 'cninfo' && value !== 'eastmoney') delete next.code
                              setDrafts((current) => ({ ...current, [key]: next }))
                            }}
                            options={['cls', 'wallstreetcn', 'cninfo', 'eastmoney'].map((value) => ({ value, label: value }))}
                          />
                          {perStock && (
                            <Input
                              style={{ width: 110 }}
                              placeholder="600519.SH"
                              disabled={saving !== undefined}
                              aria-label={t('completion.schedule.newsCode')}
                              value={String(params.code ?? '')}
                              onChange={(e) => setParam(row, 'code', e.target.value.trim().toUpperCase() || undefined)}
                            />
                          )}
                          <Input
                            style={{ width: 70 }}
                            type="number"
                            min={1}
                            max={50}
                            disabled={saving !== undefined}
                            aria-label={t('completion.schedule.newsLimit')}
                            value={Number(params.limit ?? 20)}
                            onChange={(e) => setParam(row, 'limit', Number(e.target.value) || 20)}
                          />
                          <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>
                            {t('completion.scheduleSaveParams')}
                          </Button>
                        </div>
                      )
                    }
                    if (row.kind === 'online_sync') {
                      return (
                        <div className="formal-toolbar">
                          <Input
                            style={{ width: 140 }}
                            placeholder="000001.SZ"
                            disabled={saving !== undefined}
                            aria-label={t('completion.schedule.onlineCode')}
                            value={String(params.provider_code ?? '')}
                            onChange={(e) =>
                              setParam(row, 'provider_code', e.target.value.trim().toUpperCase() || undefined)
                            }
                          />
                          <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>
                            {t('completion.scheduleSaveParams')}
                          </Button>
                        </div>
                      )
                    }
                    if (row.kind === 'pit_prepare') {
                      return (
                        <div className="formal-toolbar">
                          <Input
                            style={{ width: 180 }}
                            placeholder="000001.SZ,600519.SH"
                            disabled={saving !== undefined}
                            aria-label={t('completion.schedule.pitCodes')}
                            value={Array.isArray(params.codes) ? (params.codes as string[]).join(',') : ''}
                            onChange={(e) =>
                              setParam(
                                row,
                                'codes',
                                e.target.value
                                  .split(/[\s,，]+/)
                                  .map((s) => s.trim().toUpperCase())
                                  .filter(Boolean),
                              )
                            }
                          />
                          <Input
                            style={{ width: 90 }}
                            type="number"
                            min={7}
                            max={365}
                            disabled={saving !== undefined}
                            aria-label={t('completion.schedule.pitLookback')}
                            value={Number(params.lookback_days ?? 45)}
                            onChange={(e) => setParam(row, 'lookback_days', Number(e.target.value) || 45)}
                          />
                          <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>
                            {t('completion.scheduleSaveParams')}
                          </Button>
                        </div>
                      )
                    }
                    if (row.kind === 'alert_evaluate') {
                      const accountId = typeof params.account_id === 'string' ? params.account_id : undefined
                      return (
                        <div>
                          <div className="formal-toolbar">
                            <Select
                              style={{ width: 200 }}
                              value={accountId}
                              placeholder={t('completion.alertAccountPick')}
                              disabled={saving !== undefined}
                              aria-label={t('completion.alertAccount')}
                              onChange={(value) => setParam(row, 'account_id', value)}
                              options={(accounts.data?.items ?? [])
                                .filter((item) => item.valid)
                                .map((item) => ({ value: item.id, label: item.name }))}
                            />
                            <Button
                              size="small"
                              disabled={saving !== undefined || !accountId}
                              onClick={() => void save(row, { params })}
                            >
                              {t('completion.scheduleSaveParams')}
                            </Button>
                          </div>
                          <div className="qa-dim qa-small">{t('completion.alertScheduleNote')}</div>
                        </div>
                      )
                    }
                    return <span className="qa-dim">—</span>
                  },
                },
                {
                  title: t('completion.lastOutcome'),
                  width: 240,
                  render: (_, row) => <span className="qa-small">{outcomeLabel(row.last_outcome)}</span>,
                },
                {
                  title: tn('tasks.cron'),
                  render: (_, row) => (
                    <Input
                      key={row.utc_minute}
                      type="time"
                      defaultValue={scheduleTime(row.utc_minute)}
                      aria-label={scheduleLabel(row) + ' UTC'}
                      disabled={saving !== undefined}
                      onBlur={(event) => {
                        const [hour, minute] = event.currentTarget.value.split(':').map(Number)
                        const time = hour * 60 + minute
                        if (Number.isInteger(time) && time !== row.utc_minute) void save(row, { utc_minute: time })
                        else event.currentTarget.value = scheduleTime(row.utc_minute)
                      }}
                    />
                  ),
                },
                {
                  title: t('completion.frequency'),
                  render: (_, row) => (
                    <Select
                      aria-label={t('completion.frequency') + ' · ' + scheduleLabel(row)}
                      value={row.iso_weekday}
                      disabled={saving !== undefined}
                      onChange={(weekday) => void save(row, { iso_weekday: weekday })}
                      options={[
                        { value: 0, label: t('completion.daily') },
                        ...Array.from({ length: 7 }, (_, index) => ({
                          value: index + 1,
                          label: new Intl.DateTimeFormat(i18n.language, { weekday: 'long', timeZone: 'UTC' }).format(
                            new Date(Date.UTC(2024, 0, index + 1)),
                          ),
                        })),
                      ]}
                    />
                  ),
                },
                { title: tn('tasks.timezone'), width: 70, render: () => 'UTC' },
                { title: tn('tasks.missedPolicy'), width: 100, render: () => tn('tasks.runOnce') },
                {
                  title: tn('tasks.lastRun'),
                  dataIndex: 'last_run_at',
                  width: 150,
                  render: (value: string | null) => timestamp(value, prefs.timezone, prefs.locale),
                },
                {
                  title: tn('tasks.nextRun'),
                  dataIndex: 'next_run_at',
                  width: 150,
                  render: (value: string | null) => timestamp(value, prefs.timezone, prefs.locale),
                },
                {
                  title: tn('tasks.enabled'),
                  width: 80,
                  render: (_, row) => (
                    <Switch
                      aria-label={scheduleLabel(row)}
                      checked={row.enabled}
                      loading={saving === scheduleKey(row)}
                      disabled={saving !== undefined}
                      onChange={(enabled) => void save(row, { enabled })}
                    />
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

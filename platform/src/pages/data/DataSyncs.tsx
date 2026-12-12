import { useMemo, useState } from 'react'
import { Alert, Button, Select, Tabs, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { SyncOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAppStore } from '@/store/app'
import { triggerSync } from '@/mock/api'
import type { DataQualityCheck, DataSync } from '@/mock/types'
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
import { fmtDateTime, fmtInt, fmtNum } from '@/utils/format'

export default function DataSyncs() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const [status, setStatus] = useState<string>('all')
  const [sourceId, setSourceId] = useState<string>('all')
  const [syncSource, setSyncSource] = useState<string>(db.dataSources[0]?.id ?? '')

  const rows = useMemo(
    () =>
      db.dataSyncs.filter(
        (s) => (status === 'all' || s.status === status) && (sourceId === 'all' || s.sourceId === sourceId),
      ),
    [db.dataSyncs, status, sourceId],
  )

  const checks = useMemo(
    () => db.dataQuality.filter((c) => sourceId === 'all' || c.sourceId === sourceId),
    [db.dataQuality, sourceId],
  )

  const sourceColumns: ColumnsType<DataSync> = [
    {
      title: t('data.sourceName'),
      width: 170,
      render: (_v, row) => <span className="qa-small">{db.dataSources.find((s) => s.id === row.sourceId)?.name ?? row.sourceId}</span>,
    },
    { title: t('data.syncTable'), render: (_v, row) => <span className="qa-small"><Mono>{row.table}</Mono></span> },
    { title: t('data.syncRange'), width: 140, render: (_v, row) => <span className="qa-small qa-muted">{row.range}</span> },
    { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} /> },
    { title: t('data.rowsCount'), width: 100, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtInt(row.rows)}</span> },
    {
      title: t('data.gaps'),
      width: 80,
      align: 'right',
      render: (_v, row) => <span className={`qa-mono ${row.gaps > 0 ? 'down' : 'flat'}`}>{row.gaps}</span>,
    },
    { title: t('common.time'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.startedAt, locale)}</span> },
    {
      title: t('common.note'),
      width: 240,
      render: (_v, row) => <span className="qa-small qa-muted qa-clamp2">{row.noteZh ?? '—'}</span>,
    },
    {
      title: t('common.task'),
      width: 100,
      render: (_v, row) => (
        <Button size="small" type="link" onClick={() => navigate(`/tasks/${row.taskId}`)} data-testid={`link-sync-task-${row.id}`}>
          {t('common.taskLink')}
        </Button>
      ),
    },
  ]

  const checkColumns: ColumnsType<DataQualityCheck> = [
    {
      title: t('data.sourceName'),
      width: 160,
      render: (_v, row) => <span className="qa-small">{db.dataSources.find((s) => s.id === row.sourceId)?.name ?? row.sourceId}</span>,
    },
    { title: t('data.metric'), render: (_v, row) => <span className="qa-small">{row.metric}</span> },
    { title: t('data.value'), width: 120, align: 'right', render: (_v, row) => <span className="qa-mono">{row.value}</span> },
    { title: t('data.threshold'), width: 120, align: 'right', render: (_v, row) => <span className="qa-mono qa-dim">{row.threshold}</span> },
    {
      title: t('data.status'),
      width: 100,
      render: (_v, row) => (
        <StatusTag status={row.status} text={row.status === 'pass' ? t('data.pass') : row.status === 'warn' ? t('data.warn') : t('data.fail')} />
      ),
    },
    { title: t('common.time'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.checkedAt, locale)}</span> },
  ]

  const failed = db.dataSyncs.filter((s) => s.status === 'failed').length
  const partial = db.dataSyncs.filter((s) => s.status === 'partial' || s.gaps > 0).length
  const warnChecks = db.dataQuality.filter((c) => c.status !== 'pass').length

  return (
    <>
      <PageHeader
        title={`${t('data.title')} · ${t('data.syncs')}`}
        desc={t('data.desc')}
        actions={
          <>
            <Select
              size="small"
              style={{ width: 200 }}
              value={syncSource}
              onChange={setSyncSource}
              options={db.dataSources.map((s) => ({ value: s.id, label: s.name }))}
              data-testid="select-sync-source"
            />
            <Button
              size="small"
              icon={<SyncOutlined />}
              disabled={!canRun}
              onClick={async () => {
                try {
                  const source = db.dataSources.find((s) => s.id === syncSource)
                  const result = await triggerSync(syncSource, source?.coverageZh ?? 'all')
                  message.success(`${t('data.syncStarted')} · ${result.taskId}`)
                  navigate(`/tasks/${result.taskId}`)
                } catch (error) {
                  message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                }
              }}
              data-testid="button-trigger-sync"
            >
              {t('data.triggerSync')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('data.syncs')} value={db.dataSyncs.length} foot={`${db.dataSources.length} ${t('data.sources')}`} />
              <KpiCard label={t('data.fail')} value={failed} tone={failed > 0 ? 'down' : 'flat'} foot={t('common.failed')} />
              <KpiCard label={t('taskStatus.partial')} value={partial} tone={partial > 0 ? 'down' : 'flat'} foot={t('data.gaps')} />
              <KpiCard label={t('data.qualityChecks')} value={fmtNum(100 - (warnChecks / Math.max(db.dataQuality.length, 1)) * 100, 1)} foot={`${warnChecks} ${t('data.warn')}`} />
            </div>

            {partial > 0 ? (
              <Alert type="warning" showIcon message={t('data.partialHint')} data-testid="alert-partial" />
            ) : null}

            <Panel
              title={t('data.syncs')}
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
                      { value: 'succeeded', label: t('taskStatus.succeeded') },
                      { value: 'running', label: t('taskStatus.running') },
                      { value: 'queued', label: t('taskStatus.queued') },
                      { value: 'failed', label: t('taskStatus.failed') },
                      { value: 'partial', label: t('taskStatus.partial') },
                    ]}
                    data-testid="select-sync-status"
                  />
                  <Select
                    size="small"
                    style={{ width: 190 }}
                    value={sourceId}
                    onChange={setSourceId}
                    options={[{ value: 'all', label: t('common.all') }, ...db.dataSources.map((s) => ({ value: s.id, label: s.name }))]}
                    data-testid="select-sync-filter-source"
                  />
                </div>
              }
            >
              <Tabs
                size="small"
                style={{ padding: '0 10px' }}
                items={[
                  {
                    key: 'syncs',
                    label: t('data.syncs'),
                    children: (
                      <DataTable
                        rowKey="id"
                        columns={sourceColumns}
                        dataSource={rows}
                        testId="table-data-syncs"
                        emptyText={t('common.noData')}
                      />
                    ),
                  },
                  {
                    key: 'quality',
                    label: t('data.qualityChecks'),
                    children: (
                      <DataTable rowKey="id" columns={checkColumns} dataSource={checks} testId="table-data-quality" />
                    ),
                  },
                ]}
              />
            </Panel>

            <Panel title={t('common.hint')}>
              <ul className="qa-small qa-muted" style={{ margin: 0, paddingLeft: 16, lineHeight: 1.9 }}>
                <li>{t('data.partialHint')}</li>
                <li>{t('data.syncStarted')} → 任务中心可查看进度与日志；取消为请求，终态才生效。</li>
                <li>{t('data.sourceTestOk')}</li>
              </ul>
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

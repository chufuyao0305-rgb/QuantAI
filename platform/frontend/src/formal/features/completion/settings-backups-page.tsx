import { useState } from 'react'
import { Alert, Button, Popconfirm, Select, Table } from 'antd'
import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'

type Backup = {
  release_id: string
  source_revision: string
  target_revision: string
  backup_manifest_sha256: string
  applied_at: string
}
type ApplicationBackupList = {
  enabled: boolean
  configured: boolean
  operator_ok: boolean
  items: { id: string }[]
}
type RehearsalBackupList = { enabled: boolean; configured: boolean; items: { id: string }[] }

function timestamp(value: string | null, timeZone = 'Asia/Shanghai', locale: 'zh' | 'en' = 'zh') {
  return value
    ? new Date(value).toLocaleString(locale === 'en' ? 'en-US' : 'zh-CN', { timeZone, hour12: false })
    : '—'
}

function applicationStatusKey(data: ApplicationBackupList | undefined) {
  if (!data) return '—'
  if (data.enabled) return 'appBackup.statusEnabled'
  if (!data.configured) return 'appBackup.statusUnconfigured'
  if (!data.operator_ok) return 'appBackup.statusOperator'
  return 'appBackup.statusUnconfigured'
}

function ApplicationBackups({
  backups,
}: {
  backups: {
    data?: ApplicationBackupList
    loading: boolean
    error: string
    reload: () => void
    setData: (value: ApplicationBackupList) => void
  }
}) {
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const [id, setId] = useState('')
  const [busy, setBusy] = useState(false)
  const [created, setCreated] = useState(false)
  const [restored, setRestored] = useState<{ database: string; workspace_count: number; task_count: number }>()
  const [failed, setFailed] = useState(false)
  const endpoint = 'maintenance/application-backups'
  const enabled = !!backups.data?.enabled

  async function run(operation: 'create' | 'restore') {
    setBusy(true)
    setCreated(false)
    setRestored(undefined)
    setFailed(false)
    try {
      if (operation === 'create') {
        const result = await api<{ id: string }>(endpoint, {})
        setId(result.id)
        setCreated(true)
        backups.reload()
      } else {
        setRestored(await api(endpoint + '/' + id + '/restore', {}))
      }
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title={t('appBackup.title')} testId="application-backup">
      <Loadable {...backups}>
        {enabled ? (
          <div className="formal-toolbar">
            <Popconfirm title={t('appBackup.createConfirm')} onConfirm={() => void run('create')}>
              <Button disabled={busy}>{t('appBackup.create')}</Button>
            </Popconfirm>
            <Select
              value={id || undefined}
              onChange={setId}
              disabled={busy}
              style={{ minWidth: 300 }}
              aria-label={t('appBackup.select')}
              placeholder={t('appBackup.select')}
              options={(backups.data?.items ?? []).map((item) => ({ label: item.id, value: item.id }))}
            />
            <Popconfirm title={t('appBackup.restoreConfirm')} onConfirm={() => void run('restore')}>
              <Button disabled={!id || busy || backups.loading}>{t('appBackup.restore')}</Button>
            </Popconfirm>
          </div>
        ) : (
          <Alert type="info" showIcon message={t(applicationStatusKey(backups.data))} description={t('appBackup.setupHint')} />
        )}
      </Loadable>
      {created && <Alert type="success" showIcon message={t('appBackup.created')} />}
      {restored && <Alert type="success" showIcon message={t('appBackup.restored', restored)} />}
      {failed && <Alert type="error" showIcon message={t('appBackup.failed')} />}
    </Panel>
  )
}

export function SettingsBackupsPage() {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const application = useLoad<ApplicationBackupList>('maintenance/application-backups', 'members.manage')
  const rehearsals = useLoad<RehearsalBackupList>('maintenance/backup-rehearsals', 'members.manage')
  const [busy, setBusy] = useState(false)
  const [selected, setSelected] = useState('')
  const [outcome, setOutcome] = useState<{ files_verified: number; rows_verified: number }>()
  const [created, setCreated] = useState('')
  const [rehearsalError, setRehearsalError] = useState('')
  async function runRehearsal(operation: 'create' | 'restore') {
    setBusy(true)
    setOutcome(undefined)
    setCreated('')
    setRehearsalError('')
    try {
      if (operation === 'create') {
        const result = await api<{ id: string }>('maintenance/backup-rehearsals', {})
        setCreated(result.id)
        setSelected(result.id)
        rehearsals.reload()
      } else {
        setOutcome(await api('maintenance/backup-rehearsals/' + selected + '/restore', {}))
      }
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setRehearsalError(reason === 'BACKUP_REHEARSAL_DISABLED' ? 'disabled' : 'failed')
    } finally {
      setBusy(false)
    }
  }
  const backups = useLoad<{ items: Backup[] }>('maintenance/backups', 'members.manage')
  const title = `${tn('nav.settings')} · ${tn('nav.settingsBackups')}`
  const appStatus = applicationStatusKey(application.data)
  const rehearsalStatus = !rehearsals.data
    ? '—'
    : rehearsals.data.enabled
      ? t('backup.statusEnabled')
      : t('backup.statusUnconfigured')
  return (
    <FormalPage title={title} desc={t('desc.settingsBackups')} status="live">
      <Guard perm="members.manage">
        <Alert type="info" showIcon message={t('completion.backupScope')} />
        <KpiRow>
          <KpiCard label={t('appBackup.title')} value={appStatus === '—' ? '—' : t(appStatus)} />
          <KpiCard label={t('backup.rehearsal')} value={rehearsalStatus} />
        </KpiRow>
        <ApplicationBackups backups={application} />
        <Panel title={t('backup.rehearsal')} testId="backup-rehearsal">
          <Loadable {...rehearsals}>
            {rehearsals.data?.enabled ? (
              <div className="formal-toolbar">
                <Button loading={busy} onClick={() => void runRehearsal('create')}>
                  {t('backup.create')}
                </Button>
                <Select
                  aria-label={t('backup.choose')}
                  placeholder={t('backup.choose')}
                  value={selected || undefined}
                  onChange={setSelected}
                  options={rehearsals.data.items.map(({ id }) => ({ value: id, label: id }))}
                  disabled={busy}
                  style={{ minWidth: 300 }}
                />
                <Popconfirm title={t('backup.confirm')} onConfirm={() => void runRehearsal('restore')}>
                  <Button disabled={!selected || busy || rehearsals.loading}>{t('backup.restore')}</Button>
                </Popconfirm>
              </div>
            ) : (
              <Alert type="info" showIcon message={t('backup.disabled')} description={t('backup.setupHint')} />
            )}
          </Loadable>
          {created && <Alert type="success" showIcon message={t('backup.created')} />}
          {outcome && <Alert type="success" showIcon message={t('backup.success', outcome)} />}
          {rehearsalError && <Alert type="error" showIcon message={t('backup.' + rehearsalError)} />}
        </Panel>
        <Panel
          title={t('completion.backupHistory')}
          testId="backup-history"
          extra={
            <Button size="small" onClick={backups.reload}>
              {t('completion.reload')}
            </Button>
          }
        >
          <Loadable {...backups}>
            <Table<Backup>
              size="small"
              rowKey={(row) => row.release_id + row.applied_at}
              dataSource={backups.data?.items}
              columns={[
                { title: t('completion.sourceRevision'), dataIndex: 'source_revision' },
                { title: t('completion.targetRevision'), dataIndex: 'target_revision' },
                {
                  title: t('completion.manifest'),
                  dataIndex: 'backup_manifest_sha256',
                  render: (value: string) => <code>{value}</code>,
                },
                {
                  title: t('completion.appliedAt'),
                  dataIndex: 'applied_at',
                  render: (value: string | null) => timestamp(value),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

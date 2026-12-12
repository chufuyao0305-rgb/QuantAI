import { useState } from 'react'
import { Alert, Button, Modal, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { CloudUploadOutlined, RollbackOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAppStore } from '@/store/app'
import { createBackup, createRestorePlan } from '@/mock/api'
import type { Backup } from '@/mock/types'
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

export default function SettingsBackups() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun, role } = usePermission()

  const [plan, setPlan] = useState<{ backupId: string; checks: string[] } | null>(null)
  const [busy, setBusy] = useState(false)

  const backups = db.backups

  const columns: ColumnsType<Backup> = [
    {
      title: t('common.name'),
      width: 230,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.scope}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono>
          </div>
        </div>
      ),
    },
    { title: t('common.createdAt'), width: 165, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
    { title: t('settings.size'), width: 100, align: 'right', render: (_v, row) => <span className="qa-mono">{row.size}</span> },
    { title: t('settings.checksum'), width: 230, render: (_v, row) => <span className="qa-small qa-dim"><Mono>{row.checksum}</Mono></span> },
    {
      title: t('common.status'),
      width: 100,
      render: (_v, row) => (
        <StatusTag
          status={row.status}
          text={row.status === 'ready' ? t('settings.ok') : row.status === 'running' ? t('taskStatus.running') : t('settings.failed')}
        />
      ),
    },
    {
      title: t('common.actions'),
      width: 150,
      render: (_v, row) => (
        <Button
          size="small"
          type="link"
          icon={<RollbackOutlined />}
          disabled={!canRun || row.status !== 'ready'}
          onClick={async () => {
            try {
              const result = await createRestorePlan(row.id)
              setPlan({ backupId: row.id, checks: result.checks })
            } catch (error) {
              message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
            }
          }}
          data-testid={`button-restore-${row.id}`}
        >
          {t('settings.restore')}
        </Button>
      ),
    },
  ]

  const ready = backups.filter((b) => b.status === 'ready').length

  return (
    <>
      <PageHeader
        title={`${t('settings.title')} · ${t('settings.backups')}`}
        desc={t('settings.restoreHint')}
        actions={
          <Button
            size="small"
            icon={<CloudUploadOutlined />}
            disabled={!canRun || role?.id !== 'role-admin'}
            loading={busy}
            onClick={async () => {
              setBusy(true)
              try {
                const result = await createBackup()
                message.success(`${t('settings.backupStarted')} · ${result.taskId}`)
                navigate(`/tasks/${result.taskId}`)
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              } finally {
                setBusy(false)
              }
            }}
            data-testid="button-create-backup"
          >
            {t('settings.createBackup')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('settings.backups')} value={backups.length} foot={`${ready} ready`} />
              <KpiCard label={t('settings.restore')} value={db.tasks.filter((x) => x.kind === 'backup').length} foot={t('common.task')} />
              <KpiCard label={t('settings.adminOnly')} value={role?.id === 'role-admin' ? t('common.yes') : t('common.no')} foot={t('settings.role')} />
              <KpiCard label={t('data.dictionary')} value={db.snapshots.length} foot={t('data.snapshots')} />
            </div>

            <Alert type="warning" showIcon message={t('settings.restoreHint')} data-testid="alert-restore-hint" />

            <Panel title={t('settings.backupList')} flush extra={<span className="qa-dim qa-small">{t('settings.adminOnly')}</span>}>
              <DataTable rowKey="id" columns={columns} dataSource={backups} pagination={false} testId="table-backups" />
            </Panel>

            <Panel title={t('settings.restore')}>
              <ul className="qa-small qa-muted" style={{ margin: 0, paddingLeft: 16, lineHeight: 1.9 }}>
                <li>{t('settings.restoreHint')}</li>
                <li>恢复流程：选择备份 → 生成恢复计划 → 一致性检查 → 进入维护窗口 → 显式确认执行</li>
                <li>{t('settings.adminOnly')}；原型阶段不执行真实恢复，仅生成计划与检查项。</li>
              </ul>
            </Panel>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={Boolean(plan)}
        title={`${t('settings.restorePlan')} · ${plan?.backupId ?? ''}`}
        onCancel={() => setPlan(null)}
        onOk={() => {
          message.info(t('settings.restoreHint'))
          setPlan(null)
        }}
        okText={t('settings.restore')}
        cancelText={t('common.cancel')}
        okButtonProps={{ danger: true, disabled: true }}
        destroyOnClose
      >
        <Alert type="warning" showIcon message={t('settings.restoreHint')} style={{ marginBottom: 10 }} />
        <div className="qa-small qa-muted">{t('settings.restoreChecks')}</div>
        <ul className="qa-small" style={{ margin: '6px 0 0', paddingLeft: 16, lineHeight: 1.9 }}>
          {(plan?.checks ?? []).map((c) => (
            <li key={c}>{c}</li>
          ))}
        </ul>
        <div className="qa-dim qa-small" style={{ marginTop: 8 }}>
          {t('settings.adminOnly')} · {t('common.unsupported')}
        </div>
      </Modal>
    </>
  )
}

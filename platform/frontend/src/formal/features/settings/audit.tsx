import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import { useLoad, Panel, Loadable } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Select, Table, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { HealthPanel } from '../dashboard/overview'
import { fmtCnTime } from '../shared'
import { LoginSummaryPanel } from './login-summary-panel'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 系统管理：审计与服务健康                                             */
/* ------------------------------------------------------------------ */
type AuditEvent = { id: string; actor_id: string | null; action: string; request_id: string; created_at: string }

export function SettingsAuditPage() {
  const { tf, t, tn } = useLabels()
  const [action, setAction] = useState('')
  const [cursor, setCursor] = useState<string | null>(null)
  const [history, setHistory] = useState<(string | null)[]>([])
  const query = new URLSearchParams({
    limit: '20',
    ...(action ? { action } : {}),
    ...(cursor ? { cursor } : {}),
  })
  const { data, loading, error, reload } = useLoad<{ items: AuditEvent[]; next_cursor: string | null }>(
    'audit-events?' + query.toString(),
  )

  function reset() {
    setCursor(null)
    setHistory([])
    reload()
  }

  return (
    <FormalPage
      title={`${tn('nav.settings')} · ${tn('nav.settingsAudit')}`}
      desc={tf('desc.settingsAudit')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reset}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="audit.read">
        <Guard perm="audit.summary">
          <LoginSummaryPanel />
        </Guard>
        <Panel title={t('auditTitle')} flush testId="audit-panel">
          <div className="formal-toolbar formal-inner-toolbar">
            <span className="qa-dim formal-note">{t('auditHint')}</span>
            <Select
              style={{ width: 220 }}
              aria-label={t('auditAction')}
              value={action}
              onChange={(value) => {
                setAction(value)
                setCursor(null)
                setHistory([])
              }}
              options={[
                { value: '', label: t('auditAll') },
                { value: 'login', label: t('auditLogin') },
                { value: 'quality_report_download', label: t('auditDownloads') },
              ]}
            />
          </div>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<AuditEvent>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={false}
              locale={{ emptyText: t('auditEmpty') }}
              columns={[
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                {
                  title: tf('ui.actions'),
                  dataIndex: 'action',
                  render: (v: string) => <Tag>{v}</Tag>,
                },
                {
                  title: t('auditActor'),
                  dataIndex: 'actor_id',
                  render: (v: string | null) => <span className="qa-mono qa-small">{v ?? '—'}</span>,
                },
                {
                  title: t('auditRequest'),
                  dataIndex: 'request_id',
                  render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
                },
              ]}
            />
          </Loadable>
          <div className="formal-pager">
            <Button
              size="small"
              disabled={!history.length}
              onClick={() => {
                setCursor(history[history.length - 1])
                setHistory(history.slice(0, -1))
              }}
            >
              {t('qualityPrevious')}
            </Button>
            <Button
              size="small"
              disabled={!data?.next_cursor}
              onClick={() => {
                setHistory([...history, cursor])
                setCursor(data?.next_cursor ?? null)
              }}
            >
              {t('qualityNext')}
            </Button>
          </div>
        </Panel>
        <HealthPanel />
      </Guard>
    </FormalPage>
  )
}

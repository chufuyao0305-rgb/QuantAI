import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, KpiRow, KpiCard, Panel, Loadable } from '../../kit'
import { useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Space, Button, Alert, Table, Tag, Popconfirm } from 'antd'
import { Link } from 'react-router-dom'
import { ReloadOutlined } from '@ant-design/icons'
import { ACTIVE, errorLabel, term, useAutoReload } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'error') return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial'].includes(status)) return 'processing'
  return undefined
}

/* ------------------------------------------------------------------ */
/* AI 研究：运行记录                                                    */
/* ------------------------------------------------------------------ */
type AnalysisTask = { task_id: string; status: string; can_cancel: boolean; error_code: string | null }

export function AiRunsPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: AnalysisTask[] }>('analyses', 'analyses.submit')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  useAutoReload(reload, true, 3000)

  const items = data?.items ?? []

  async function cancel(id: string) {
    setBusy(true)
    setActionError('')
    try {
      await api('analyses/' + id + '/cancel', { reason: 'user_request' })
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('taskError')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiResearch')} · ${tn('nav.aiRuns')}`}
      desc={tf('desc.aiRuns')}
      status="live"
      actions={
        <Space size={8}>
          <Link to="/ai-research/new" className="qa-link">
            {tn('nav.aiNew')}
          </Link>
          <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
            {t('reload')}
          </Button>
        </Space>
      }
    >
      <Guard perm="analyses.submit">
        <KpiRow>
          <KpiCard label={tf('ui.runTotal')} value={items.length} />
          <KpiCard label={tf('ui.runDone')} value={items.filter((r) => r.status === 'succeeded').length} />
          <KpiCard label={tf('ui.runActive')} value={items.filter((r) => ACTIVE.includes(r.status)).length} />
        </KpiRow>
        <Panel title={t('researchTasks')} flush testId="ai-runs-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('researchTasksHint')}</p>
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-inner-alert" />}
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<AnalysisTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('researchTasksEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'task_id',
                  render: (v: string) => (
                    <Link to={'/ai-research/runs/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: tf('ui.code'),
                  dataIndex: 'error_code',
                  width: 220,
                  render: (v: string | null) => (v ? <span className="qa-mono qa-small">{term(t, v)}</span> : '—'),
                },
                {
                  title: tf('ui.actions'),
                  width: 220,
                  render: (_v, row) => (
                    <Space size={10}>
                      <Link to={'/ai-research/runs/' + row.task_id} className="qa-link">
                        {tf('ui.view')}
                      </Link>
                      {row.status === 'succeeded' && (
                        <Link to={'/reports/' + row.task_id} className="qa-link">
                          {t('reportOpen')}
                        </Link>
                      )}
                      {row.can_cancel && (
                        <Popconfirm
                          title={t('researchCancelAsk')}
                          okText={t('confirm')}
                          cancelText={t('keep')}
                          onConfirm={() => void cancel(row.task_id)}
                        >
                          <Button size="small" type="link" disabled={busy} style={{ padding: 0, height: 'auto' }}>
                            {t('researchCancel')}
                          </Button>
                        </Popconfirm>
                      )}
                    </Space>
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

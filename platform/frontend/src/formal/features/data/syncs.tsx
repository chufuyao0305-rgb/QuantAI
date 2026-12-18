import { useTranslation } from 'react-i18next'
import { useLoad, Loadable, Panel } from '../../kit'
import { Modal, Button, Descriptions, Table, Select, Tag } from 'antd'
import { useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { fmtCnTime, short, term } from '../shared'
import { PitLakePanel } from './pit-lake-panel'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

type SyncTask = {
  task_id: string
  status: string
  attempt: number
  source_id: string | null
  created_at: string
  error_code: string | null
}

type QualityRecord = {
  task_id: string
  attempt: number
  outcome: string
  code: string
  source_id: string
  rule_version: string | null
  diagnostic: { row: number | null; fields: string[] } | null
  snapshot_id: string | null
  created_at: string
}

function QualityDetailModal({ path, onClose }: { path: string; onClose: () => void }) {
  const { tf, t } = useLabels()
  const { data: report, error, reload } = useLoad<QualityRecord>('data-quality/' + path)
  return (
    <Modal open title={t('qualityDetails')} footer={null} onCancel={onClose} width={640}>
      <div className="formal-row-actions" style={{ marginBottom: 12, justifyContent: 'space-between' }}>
        <Button size="small" onClick={onClose}>
          {t('qualityClose')}
        </Button>
        {report && (
          <a className="qa-link" href={'/api/v1/data-quality/' + path + '/download'}>
            {t('qualityExport')}
          </a>
        )}
      </div>
      <Loadable loading={!report && !error} error={error} reload={reload}>
        {report && (
          <>
            <p className="qa-dim formal-note">{t('qualityCoverage')}</p>
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={tf('ui.taskId')}>
                <span className="qa-mono">
                  {report.task_id} · {t('attempt', { n: report.attempt })}
                </span>
              </Descriptions.Item>
              <Descriptions.Item label={tf('ui.source')}>{term(t, report.source_id)}</Descriptions.Item>
              <Descriptions.Item label={tf('ui.outcome')}>{term(t, report.outcome)}</Descriptions.Item>
              <Descriptions.Item label={tf('ui.createdAt')}>{fmtCnTime(report.created_at)}</Descriptions.Item>
              <Descriptions.Item label={t('qualityRuleVersion')}>
                <code>{report.rule_version ?? t('qualityRuleUnknown')}</code>
              </Descriptions.Item>
              {report.snapshot_id && (
                <Descriptions.Item label={t('snapshotKey')}>
                  <span className="qa-mono qa-small">{report.snapshot_id}</span>
                </Descriptions.Item>
              )}
              {report.code && (
                <Descriptions.Item label={tf('ui.code')}>{term(t, report.code)}</Descriptions.Item>
              )}
              {report.diagnostic && (
                <Descriptions.Item label={t('qualityFields')}>
                  {report.diagnostic.row ? t('qualityRow', { n: report.diagnostic.row }) + ' · ' : ''}
                  <code>{report.diagnostic.fields.join(', ')}</code>
                </Descriptions.Item>
              )}
            </Descriptions>
          </>
        )}
      </Loadable>
    </Modal>
  )
}

export function DataSyncsPage() {
  const { tn, tf, t } = useLabels()
  const { data: taskData, loading, error, reload } = useLoad<{ items: SyncTask[] }>('tasks?operation=data_sync')
  const [outcome, setOutcome] = useState('')
  const [selected, setSelected] = useState<string | null>(null)
  const qualityQuery = 'data-quality?' + new URLSearchParams({ limit: '20', ...(outcome ? { outcome } : {}) }).toString()
  const quality = useLoad<{ items: QualityRecord[] }>(qualityQuery)
  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSyncs')}`}
      desc={tf('desc.dataSyncs')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={() => {
            reload()
            quality.reload()
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="snapshots.manage">
        <PitLakePanel />
        <div className="formal-grid-2">
          <Panel title={tf('ui.syncTasks')} flush testId="data-sync-tasks">
            <Loadable loading={loading} error={error} reload={reload}>
              <Table<SyncTask>
                className="qa-table"
                rowKey="task_id"
                size="small"
                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                dataSource={taskData?.items ?? []}
                locale={{ emptyText: tf('ui.empty') }}
                columns={[
                  {
                    title: tf('ui.taskId'),
                    dataIndex: 'task_id',
                    render: (v: string) => (
                      <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                        {short(v, 8)}
                      </Link>
                    ),
                  },
                  { title: tf('ui.status'), dataIndex: 'status', render: (v: string) => term(t, v) },
                  {
                    title: tf('ui.source'),
                    dataIndex: 'source_id',
                    render: (v: string | null) => (v ? term(t, v) : '—'),
                  },
                  { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                ]}
              />
            </Loadable>
          </Panel>
          <Panel
            title={tf('ui.qualityRecords')}
            flush
            testId="data-sync-quality"
            extra={
              <Select
                size="small"
                style={{ width: 160 }}
                aria-label={t('qualityOutcome')}
                value={outcome}
                onChange={setOutcome}
                options={[
                  { value: '', label: t('qualityAll') },
                  { value: 'succeeded', label: t('succeeded') },
                  { value: 'failed', label: t('failed') },
                ]}
              />
            }
          >
            <p className="qa-dim formal-note formal-inner-note">{tf('ui.qualityHint')}</p>
            <Loadable loading={quality.loading} error={quality.error} reload={quality.reload}>
              <Table<QualityRecord>
                className="qa-table"
                rowKey={(r) => `${r.task_id}-${r.attempt}`}
                size="small"
                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                dataSource={quality.data?.items ?? []}
                locale={{ emptyText: t('qualityEmpty') }}
                columns={[
                  { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                  {
                    title: tf('ui.taskId'),
                    dataIndex: 'task_id',
                    render: (v: string) => (
                      <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                        {short(v, 8)}
                      </Link>
                    ),
                  },
                  {
                    title: tf('ui.outcome'),
                    dataIndex: 'outcome',
                    render: (v: string) => <Tag color={v === 'succeeded' ? 'success' : 'error'}>{term(t, v)}</Tag>,
                  },
                  { title: tf('ui.code'), dataIndex: 'code', render: (v: string) => term(t, v) },
                  {
                    title: tf('ui.source'),
                    dataIndex: 'source_id',
                    render: (v: string) => term(t, v),
                  },
                  {
                    title: t('qualityRuleVersion'),
                    dataIndex: 'rule_version',
                    render: (v: string | null) => <code>{v ?? t('qualityRuleUnknown')}</code>,
                  },
                  {
                    title: tf('ui.actions'),
                    width: 150,
                    render: (_v, row) => (
                      <Button size="small" onClick={() => setSelected(row.task_id + '/' + row.attempt)}>
                        {t('qualityDetails')}
                      </Button>
                    ),
                  },
                ]}
              />
            </Loadable>
          </Panel>
        </div>
        {selected && <QualityDetailModal path={selected} onClose={() => setSelected(null)} />}
      </Guard>
    </FormalPage>
  )
}

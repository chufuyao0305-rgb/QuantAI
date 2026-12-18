import { Button, Popconfirm, Space, Spin, Table, Tag } from 'antd'
import { Panel } from '../../kit'
import { short, term } from '../shared'
import { useJointLabels } from './joint-controller'
import { statusColor, type DraftIndex, type JointEntry } from './joint-types'

type JointRunsPanelProps = {
  items: JointEntry[] | undefined
  runs: JointEntry[]
  error: string
  cursor: string | null
  busy: boolean
  onLoadMore: () => Promise<void>
  onOpen: (id: string) => Promise<void>
  onCancel: (id: string) => Promise<void>
}

export function JointRunsPanel({
  items,
  runs,
  error,
  cursor,
  busy,
  onLoadMore,
  onOpen,
  onCancel,
}: JointRunsPanelProps) {
  const { tf, t } = useJointLabels()
  return (
    <Panel
      title={t('jointEmpty')}
      flush
      testId="joint-runs-panel"
      extra={
        cursor ? (
          <Button size="small" disabled={busy} onClick={() => void onLoadMore()}>
            {t('jointMore')}
          </Button>
        ) : null
      }
    >
      {!items && !error && (
        <div className="formal-loading">
          <Spin />
        </div>
      )}
      {items && (
        <Table<JointEntry>
          className="qa-table"
          rowKey="task_id"
          size="small"
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          dataSource={runs}
          locale={{ emptyText: t('jointEmpty') }}
          columns={[
            {
              title: tf('ui.taskId'),
              dataIndex: 'task_id',
              render: (v: string) => (
                <a className="qa-link qa-mono qa-small" onClick={() => void onOpen(v)}>
                  {short(v, 16)}
                </a>
              ),
            },
            {
              title: tf('ui.status'),
              dataIndex: 'status',
              width: 150,
              render: (v: string, row) => (
                <Tag color={statusColor(row.phase === 'evaluating' ? 'running' : v)}>
                  {row.phase === 'evaluating' ? t('jointEvaluating') : term(t, v)}
                </Tag>
              ),
            },
            {
              title: t('jointStatus'),
              width: 170,
              render: (_v, row) =>
                row.completion
                  ? t(
                      row.completion === 'complete'
                        ? 'jointComplete'
                        : row.completion === 'partial'
                          ? 'jointPartial'
                          : 'jointUnassessed',
                    )
                  : '—',
            },
            {
              title: tf('ui.status'),
              width: 120,
              render: (_v, row) =>
                row.integrity_valid ? (
                  <Tag color="success">{tf('ui.enabled')}</Tag>
                ) : (
                  <Tag color="error">{t('jointIntegrity')}</Tag>
                ),
            },
            {
              title: tf('ui.actions'),
              width: 190,
              render: (_v, row) => (
                <Space size={8}>
                  <a className="qa-link" onClick={() => void onOpen(row.task_id)}>
                    {t('jointView')}
                  </a>
                  {row.can_cancel && (
                    <Popconfirm
                      title={t('confirmText')}
                      okText={t('confirm')}
                      cancelText={t('keep')}
                      onConfirm={() => onCancel(row.task_id)}
                    >
                      <a className="qa-link">{t('cancelTask')}</a>
                    </Popconfirm>
                  )}
                </Space>
              ),
            },
          ]}
        />
      )}
    </Panel>
  )
}

type JointDraftsPanelProps = {
  drafts: DraftIndex[]
  draftCursor: string | null
  busy: boolean
  onLoadMore: () => Promise<void>
  onOpenDraft: (id: string) => Promise<void>
}

export function JointDraftsPanel({ drafts, draftCursor, busy, onLoadMore, onOpenDraft }: JointDraftsPanelProps) {
  const { tf, t } = useJointLabels()
  return (
    <Panel
      title={t('jointDrafts')}
      flush
      testId="joint-drafts-panel"
      extra={
        draftCursor ? (
          <Button size="small" disabled={busy} onClick={() => void onLoadMore()}>
            {t('jointMoreDrafts')}
          </Button>
        ) : null
      }
    >
      <p className="qa-dim formal-note formal-inner-note">{t('jointDraftHint')}</p>
      <Table<DraftIndex>
        className="qa-table"
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={drafts}
        locale={{ emptyText: t('jointNoDrafts') }}
        columns={[
          {
            title: tf('ui.id'),
            dataIndex: 'id',
            render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
          },
          {
            title: t('jointSource'),
            dataIndex: 'parent_task_id',
            render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
          },
          {
            title: tf('ui.status'),
            dataIndex: 'integrity_valid',
            width: 160,
            render: (v: boolean) =>
              v ? <Tag color="success">{tf('ui.enabled')}</Tag> : <Tag color="error">{t('jointIntegrity')}</Tag>,
          },
          {
            title: tf('ui.actions'),
            width: 150,
            render: (_v, row) => (
              <a className="qa-link" onClick={() => void onOpenDraft(row.id)}>
                {t('jointDraftView')}
              </a>
            ),
          },
        ]}
      />
    </Panel>
  )
}

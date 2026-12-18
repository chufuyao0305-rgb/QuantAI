import { Button, Space, Table, Tag } from 'antd'
import { Panel } from '../../kit'
import { short, term } from '../shared'
import { AlertsController } from './alerts-controller'
import { EvaluationEntry, isPendingStatus, statusColor } from './alerts-types'

type Props = { ctrl: AlertsController }

export function EvaluationsPanel({ ctrl }: Props) {
  const { t, tf, busy, evaluations, evalCursor, openEvaluation, cancel, loadMoreEvaluations } = ctrl

  return (
    <Panel
      title={t('m4cEvaluation')}
      flush
      testId="alert-evaluations-panel"
      extra={
        evalCursor ? (
          <Button size="small" disabled={busy} onClick={loadMoreEvaluations}>
            {t('m4cMore')}
          </Button>
        ) : null
      }
    >
      <Table<EvaluationEntry>
        className="qa-table"
        rowKey="task_id"
        size="small"
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        dataSource={evaluations}
        locale={{ emptyText: t('m4cNoEval') }}
        columns={[
          {
            title: tf('ui.taskId'),
            dataIndex: 'task_id',
            render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
          },
          {
            title: tf('ui.status'),
            dataIndex: 'status',
            width: 120,
            render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
          },
          {
            title: tf('ui.actions'),
            render: (_v, e) => (
              <Space size={8}>
                <a className="qa-link" onClick={() => openEvaluation(e.task_id)}>
                  {t('m4cViewEval')}
                </a>
                {isPendingStatus(e.status) && (
                  <a className="qa-link" onClick={() => cancel(e.task_id)}>
                    {t('m4cCancel')}
                  </a>
                )}
              </Space>
            ),
          },
        ]}
      />
    </Panel>
  )
}

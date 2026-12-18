import { Alert, Button, Space, Table } from 'antd'
import { Panel } from '../../kit'
import { term } from '../shared'
import { AlertsController } from './alerts-controller'
import { AlertEntry } from './alerts-types'

type Props = { ctrl: AlertsController }

export function AlertsPanel({ ctrl }: Props) {
  const { t, tf, busy, alerts, alertCursor, observationText, openAlert, retry, loadMoreAlerts } = ctrl

  return (
    <Panel
      title={t('m4cAlerts')}
      flush
      testId="alert-alerts-panel"
      extra={
        alertCursor ? (
          <Button size="small" disabled={busy} onClick={loadMoreAlerts}>
            {t('m4cMore')}
          </Button>
        ) : null
      }
    >
      <Table<AlertEntry>
        className="qa-table"
        rowKey="id"
        size="small"
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        dataSource={alerts}
        locale={{ emptyText: t('m4cNoAlerts') }}
        columns={[
          {
            title: t('m4cAlerts'),
            render: (_v, x) =>
              x.alert ? (
                <div>
                  <strong>{x.alert.payload.rule_version.name}</strong>
                  <div className="qa-dim formal-note" style={{ margin: 0 }}>
                    {observationText(x.alert.payload.observation)}
                  </div>
                </div>
              ) : (
                <Alert type="error" showIcon message={t('m4cIntegrity')} />
              ),
          },
          {
            title: t('m4cDelivery'),
            width: 150,
            render: (_v, x) => (x.alert?.delivery ? term(t, x.alert.delivery.status) : '—'),
          },
          {
            title: tf('ui.actions'),
            width: 190,
            render: (_v, x) => (
              <Space size={8}>
                <a className="qa-link" onClick={() => void openAlert(x.id)}>
                  {t('m4cViewAlert')}
                </a>
                {x.alert?.delivery?.can_retry && (
                  <a className="qa-link" onClick={() => x.alert && void retry(x.alert)}>
                    {t('m4cRetry')}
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

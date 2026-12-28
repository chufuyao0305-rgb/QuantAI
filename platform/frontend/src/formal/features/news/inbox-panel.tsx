import { Alert, Button, Checkbox, Space } from 'antd'
import { Panel } from '../../kit'
import { AlertsController } from './alerts-controller'

type Props = { ctrl: AlertsController }

export function InboxPanel({ ctrl }: Props) {
  const { t, tf, busy, loaded, inbox, inboxCursor, unread, setUnread, showValue, date, metric, markInboxRead, openAlert, loadMoreInbox } =
    ctrl

  return (
    <Panel title={t('m4cInbox')} flush testId="news-inbox-panel">
      <div className="formal-inner-toolbar">
        <div className="formal-toolbar">
          <Checkbox checked={unread} onChange={(e) => setUnread(e.target.checked)}>
            {t('m4cUnreadOnly')}
          </Checkbox>
          <span className="qa-dim formal-note">{tf('alerts.inboxNote')}</span>
        </div>
      </div>
      {loaded && inbox.length === 0 && <p className="qa-dim formal-note formal-inner-note">{t('m4cNoInbox')}</p>}
      {inbox.map((x) => {
        const i = x.notification
        return (
          <div key={x.id} className="formal-rule-row">
            {i ? (
              <>
                <strong>{i.payload.rule_name}</strong>
                <p className="qa-dim formal-note" style={{ margin: '4px 0' }}>
                  {metric(i.payload.metric)} · {showValue(i.payload.metric, i.payload.value)}{' '}
                  {i.payload.comparator === 'gte' ? '≥' : '≤'} {showValue(i.payload.metric, i.payload.threshold)}
                </p>
                <p className="qa-dim formal-note" style={{ margin: '4px 0' }}>
                  {t('m4cObservedAt')}: {date(i.payload.observed_at)} · {date(i.created_at)}
                </p>
                <Space size={8}>
                  <Button size="small" disabled={busy || !!i.read_at} onClick={() => markInboxRead(i.id)}>
                    {i.read_at ? t('m4cReadAlready') : t('m4cRead')}
                  </Button>
                  <Button size="small" disabled={busy} onClick={() => void openAlert(i.payload.alert_id)}>
                    {t('m4cViewAlert')}
                  </Button>
                </Space>
              </>
            ) : (
              <Alert type="error" showIcon message={t('m4cIntegrity')} />
            )}
          </div>
        )
      })}
      {inboxCursor && (
        <div className="formal-pager">
          <Button size="small" disabled={busy} onClick={loadMoreInbox}>
            {t('m4cMore')}
          </Button>
        </div>
      )}
    </Panel>
  )
}

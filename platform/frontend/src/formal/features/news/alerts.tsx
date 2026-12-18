import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button } from 'antd'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow } from '../../kit'
import { term } from '../shared'
import { AlertRulesPanel } from './alert-rules-panel'
import { useAlertsController } from './alerts-controller'
import { AlertsModals } from './alerts-modals'
import { AlertsPanel } from './alerts-panel'
import { EvaluationsPanel } from './evaluations-panel'
import { InboxPanel } from './inbox-panel'
import { NewsPanel } from './news-panel'

export function NewsAlertsPage() {
  const ctrl = useAlertsController()
  const { t, tf, pageTitle, busy, error, articles, rules, alerts, inbox, article, alert, evaluation, refreshNow } = ctrl

  return (
    <FormalPage
      title={pageTitle}
      desc={tf('desc.news')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} disabled={busy} onClick={refreshNow}>
          {t('m4cRefresh')}
        </Button>
      }
    >
      <Guard perm="news.manage">
        <Guard perm="alerts.manage">
          <Alert type="warning" showIcon message={t('m4cHint')} />
          {error && !article && !alert && !evaluation && <Alert type="error" showIcon message={term(t, error)} />}
          <KpiRow>
            <KpiCard label={t('m4cNews')} value={articles.length} testId="news-count-kpi" />
            <KpiCard label={t('m4cRules')} value={rules.length} />
            <KpiCard label={t('m4cAlerts')} value={alerts.length} />
            <KpiCard
              label={t('m4cInbox')}
              value={inbox.length}
              foot={tf('ui.unreadCount') + ' ' + inbox.filter((x) => x.notification && !x.notification.read_at).length}
            />
          </KpiRow>
          <NewsPanel ctrl={ctrl} />
          <div className="formal-grid-2">
            <AlertRulesPanel ctrl={ctrl} />
            <InboxPanel ctrl={ctrl} />
          </div>
          <div className="formal-grid-2">
            <EvaluationsPanel ctrl={ctrl} />
            <AlertsPanel ctrl={ctrl} />
          </div>
          <AlertsModals ctrl={ctrl} />
        </Guard>
      </Guard>
    </FormalPage>
  )
}

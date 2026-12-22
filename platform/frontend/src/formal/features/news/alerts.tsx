import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button } from 'antd'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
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

function NewsAlertsContent() {
  const ctrl = useAlertsController()
  const { t, tf, busy, error, articles, rules, alerts, inbox, article, alert, evaluation, refreshNow } = ctrl

  return (
    <>
      <div className="formal-toolbar" style={{ justifyContent: 'flex-end', marginBottom: 12 }}>
        <Button size="small" icon={<ReloadOutlined />} disabled={busy} onClick={refreshNow}>
          {t('m4cRefresh')}
        </Button>
      </div>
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
    </>
  )
}

export function NewsAlertsPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { pathname } = useLocation()
  const pageTitle = pathname.startsWith('/alerts/rules')
    ? `${tn('nav.alerts')} · ${tn('nav.alertsRules')}`
    : pathname.startsWith('/alerts/history')
      ? `${tn('nav.alerts')} · ${tn('nav.alertsHistory')}`
      : tn('nav.news')

  return (
    <FormalPage
      title={pageTitle}
      desc={tf('desc.news')}
      status="live"
    >
      <Guard perm="news.manage">
        <Guard perm="alerts.manage">
          <NewsAlertsContent />
        </Guard>
      </Guard>
    </FormalPage>
  )
}

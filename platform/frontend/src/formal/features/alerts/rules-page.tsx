import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button } from 'antd'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow } from '../../kit'
import { term } from '../shared'
import { AlertRulesPanel } from '../news/alert-rules-panel'
import { useAlertsController } from '../news/alerts-controller'
import { AlertsModals } from '../news/alerts-modals'
import { EvaluationsPanel } from '../news/evaluations-panel'

function RulesContent() {
  const ctrl = useAlertsController('alerts')
  const { t, tf, busy, error, alert, evaluation, rules, alerts, refreshNow } = ctrl
  const now = Date.now()
  const valid = rules.flatMap((r) => (r.rule ? [r.rule] : []))
  const enabled = valid.filter((r) => r.enabled).length
  const muted = valid.filter((r) => r.muted_until && new Date(r.muted_until).getTime() > now).length
  const unacked = alerts.filter((a) => a.alert && !a.alert.acknowledged_at).length

  return (
    <>
      <div className="formal-toolbar" style={{ justifyContent: 'flex-end', marginBottom: 12 }}>
        <Button size="small" icon={<ReloadOutlined />} disabled={busy} onClick={refreshNow}>
          {tf('alerts.refresh')}
        </Button>
      </div>
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 12 }}
        data-testid="rules-eval-note"
        message={tf('alerts.rulesEvalNote')}
        description={
          <span>
            {tf('alerts.rulesEvalNoteDetail')} <Link to="/alerts/intraday">{tf('alerts.rulesEvalNoteLink')}</Link>
          </span>
        }
      />
      {error && !alert && !evaluation && <Alert type="error" showIcon message={term(t, error)} />}
      <KpiRow>
        <KpiCard label={tf('alerts.kpiRules')} value={rules.length} testId="alert-rules-kpi" />
        <KpiCard label={tf('alerts.kpiEnabled')} value={enabled} />
        <KpiCard label={tf('alerts.kpiMuted')} value={muted} />
        <KpiCard
          label={tf('alerts.kpiUnacked')}
          value={<Link to="/alerts/history">{unacked}</Link>}
          testId="alert-unacked-kpi"
        />
      </KpiRow>
      <div className="formal-grid-2">
        <AlertRulesPanel ctrl={ctrl} />
        <EvaluationsPanel ctrl={ctrl} />
      </div>
      <AlertsModals ctrl={ctrl} />
    </>
  )
}

export function AlertRulesPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  return (
    <FormalPage title={`${tn('nav.alerts')} · ${tn('nav.alertsRules')}`} desc={tf('alerts.desc.rules')} status="live">
      <Guard perm="alerts.manage">
        <RulesContent />
      </Guard>
    </FormalPage>
  )
}

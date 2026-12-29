import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useState, useEffect } from 'react'
import { Panel, useLoad, Loadable, KpiRow, KpiCard } from '../../kit'
import { Button, Alert, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { useNavigate, Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { MarketRegimeStrip } from './market-regime-strip'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 综合工作台：原型 KPI + 快速入口 + 服务状态                           */
/* ------------------------------------------------------------------ */
type Summary = { reports: number; backtests: number; screens: number; analyses: number }

type Health = { ready: boolean; checks: Record<string, boolean> }

export function HealthPanel() {
  const { onExpired } = useFormal()
  const { t } = useLabels()
  const [data, setData] = useState<Health>()
  const [error, setError] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let active = true
    setData(undefined)
    setError(false)
    fetch('/api/v1/health/ready')
      .then(async (response) => {
        if (response.status === 401) {
          if (active) onExpired()
          return
        }
        const body = await response.json()
        if (!body.data?.checks) throw new Error('invalid')
        if (active) setData(body.data as Health)
      })
      .catch(() => {
        if (active) setError(true)
      })
    return () => {
      active = false
    }
  }, [revision, onExpired])
  return (
    <Panel
      title={t('healthTitle')}
      extra={
        <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
          {t('reload')}
        </Button>
      }
      testId="dashboard-health"
    >
      <p className="qa-dim formal-note">{t('healthHint')}</p>
      {error && <Alert type="error" message={t('unavailable')} />}
      {data && (
        <>
          <Alert type={data.ready ? 'success' : 'warning'} showIcon message={t(data.ready ? 'healthReady' : 'healthDegraded')} />
          <div className="formal-health-grid">
            {Object.entries(data.checks).map(([key, ok]) => (
              <div key={key} className="formal-health-item">
                <span className="qa-dim">{t('health_' + key)}</span>
                <Tag color={ok ? 'success' : 'error'}>{t(ok ? 'healthUp' : 'healthDown')}</Tag>
              </div>
            ))}
          </div>
        </>
      )}
    </Panel>
  )
}

export function DashboardPage() {
  const { can, role } = useFormal()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const canSummary = can('analyses.submit')
  const canHealth = can('audit.read')
  const summary = useLoad<Summary>(canSummary ? 'research-summary' : null)

  const quick = [
    { to: '/market/quotes', label: tn('nav.marketQuotes'), anyOf: ['market.read', 'snapshots.manage'] },
    { to: '/market/watchlists', label: tn('nav.marketWatchlists'), anyOf: ['market.read', 'snapshots.manage'] },
    { to: '/screening/rules', label: tn('nav.screeningRules'), anyOf: ['screens.submit'] },
    { to: '/ai-research/new', label: tn('nav.aiNew'), anyOf: ['analyses.submit'] },
    { to: '/quant/home', label: tn('nav.quantHome'), anyOf: ['datasets.read', 'datasets.manage', 'trainings.submit', 'ml_models.read','ml_predictions.read'] },
    { to: '/backtests', label: tn('nav.backtests'), anyOf: ['backtests.submit'] },
    { to: '/tasks', label: tn('nav.tasks'), anyOf: ['audit.summary'] },
    { to: '/settings/preferences', label: tn('nav.settingsPreferences') },
  ].filter((item) => !item.anyOf || item.anyOf.some((p) => can(p)))

  return (
    <FormalPage
      title={tn('nav.dashboard')}
      desc={tf('desc.dashboard')}
      status="live"
      actions={
        <>
          {can('screens.submit') && (
            <Button size="small" onClick={() => navigate('/screening/rules')}>
              {tn('nav.screeningRules')}
            </Button>
          )}
          {can('analyses.submit') && (
            <Button size="small" type="primary" onClick={() => navigate('/ai-research/new')}>
              {tn('nav.aiNew')}
            </Button>
          )}
        </>
      }
    >
      {can('market.read') && <MarketRegimeStrip />}
      {canSummary && (
        <Guard perm="analyses.submit">
          <Loadable loading={summary.loading} error={summary.error} reload={summary.reload}>
            {summary.data && (
              <KpiRow>
                <KpiCard label={t('summaryReports')} value={summary.data.reports} testId="kpi-reports" />
                <KpiCard label={t('summaryBacktests')} value={summary.data.backtests} testId="kpi-backtests" />
                <KpiCard label={t('summaryScreens')} value={summary.data.screens} testId="kpi-screens" />
                <KpiCard label={t('summaryAnalyses')} value={summary.data.analyses} testId="kpi-analyses" />
              </KpiRow>
            )}
          </Loadable>
        </Guard>
      )}
      <div className="formal-grid-2">
        <Panel title={tf('ui.quickEntry')}>
          <div className="formal-quick-grid">
            {quick.map((item) => (
              <Link key={item.to} to={item.to} className="formal-quick-card">
                {item.label}
              </Link>
            ))}
          </div>
        </Panel>
        {canHealth ? (
          <HealthPanel />
        ) : (
          <Panel title={t('healthTitle')}>
            <Alert type="info" showIcon message={tf('ui.deniedDesc', { perm: 'audit.read', role })} />
          </Panel>
        )}
      </div>
      {!canSummary && !canHealth && (
        <Panel>
          <Alert type="info" showIcon message={tf('ui.noSections')} />
        </Panel>
      )}
    </FormalPage>
  )
}

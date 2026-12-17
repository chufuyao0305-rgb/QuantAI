import { useTranslation } from 'react-i18next'
import { useParams, Link } from 'react-router-dom'
import { useLoad, Loadable, KpiRow, KpiCard, Panel } from '../../kit'
import { useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { BackLink, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 回测详情                                                            */
/* ------------------------------------------------------------------ */
type BacktestResult = {
  kind?: string
  mode?: string
  synthetic?: boolean
  input_evidence?: {
    dataset_version_id?: string
    dataset_sha256?: string
    as_of?: string
    pit_dataset_id?: string
    instrument_count?: number
    valuation_source?: string | null
  }
  risks?: string[]
  uncertainties?: string[]
  execution?: Record<string, unknown>
  metrics?: { orders: number; sessions: number; final_cash: number; return_rate: number; final_equity?: number }
  orders?: { side: string; instrument_id: string; date: string; price: number; shares: number; fee: number }[]
  equity?: { date: string; cash: number; equity?: number }[]
  strategy?: Record<string, unknown>
}

type BacktestDetail = {
  run_id: string
  kind: string
  status: string
  result: BacktestResult | null
  result_sha256: string | null
  reproducible: boolean
  reason: string | null
}

export function BacktestDetailPage() {
  const { backtestId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const detail = useLoad<BacktestDetail>(backtestId ? 'backtests/' + backtestId : null)
  const view = detail.data?.result
  const m = view?.metrics

  useEffect(() => {
    if (!detail.data || !['queued', 'running', 'cancel_requested'].includes(detail.data.status)) return
    const timer = window.setTimeout(() => detail.reload(), 3000)
    return () => window.clearTimeout(timer)
  }, [detail.data])

  function exportJson() {
    if (!view) return
    const url = URL.createObjectURL(new Blob([JSON.stringify(view, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'backtest-result.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tf('title.backtestDetail')}`}
      desc={tf('desc.backtestDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/backtests" label={tn('nav.backtests')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={detail.reload}>
            {t('reload')}
          </Button>
          {view && (
            <Button size="small" onClick={exportJson}>
              {t('backtestExport')}
            </Button>
          )}
        </>
      }
    >
      <Guard perm="backtests.submit">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <>
              <KpiRow>
                <KpiCard
                  label={tf('ui.status')}
                  value={term(t, detail.data.status)}
                  foot={<span className="qa-mono qa-small">{short(detail.data.run_id)}</span>}
                />
                <KpiCard label={t('backtestReturn')} value={m ? m.return_rate : '—'} />
                <KpiCard label={t('backtestFinalEquity')} value={m ? (m.final_equity ?? '—') : '—'} />
                <KpiCard label={t('backtestFinalCash')} value={m ? m.final_cash : '—'} />
                <KpiCard label={t('backtestOrders')} value={m ? m.orders : '—'} />
                <KpiCard label={t('backtestSessions')} value={m ? m.sessions : '—'} />
              </KpiRow>
              {!view && !detail.loading && (
                <Alert type="info" showIcon message={detail.data.status === 'failed' ? t('failed') : tf('ui.empty')} />
              )}
              {view && (
                <>
                  <Alert
                    type="warning"
                    showIcon
                    message={view.mode === 'point_in_time' ? t('backtestPitScope') : t('backtestExploratory')}
                  />
                  {[...(view.risks ?? []), ...(view.uncertainties ?? [])].length > 0 && (
                    <p className="qa-dim formal-note">
                      {[...(view.risks ?? []), ...(view.uncertainties ?? [])].map((r) => term(t, r)).join(' · ')}
                    </p>
                  )}
                  <div className="formal-grid-2">
                    <Panel title={t('backtestEquity')} flush testId="backtest-equity">
                      <Table<NonNullable<BacktestResult['equity']>[number]>
                        className="qa-table"
                        rowKey="date"
                        size="small"
                        pagination={{ pageSize: 10, hideOnSinglePage: true }}
                        dataSource={view.equity ?? []}
                        locale={{ emptyText: tf('ui.empty') }}
                        columns={[
                          { title: tf('ui.tradeDate'), dataIndex: 'date' },
                          { title: t('backtestFinalCash'), dataIndex: 'cash', align: 'right' },
                          { title: t('backtestFinalEquity'), dataIndex: 'equity', align: 'right', render: (v) => v ?? '—' },
                        ]}
                      />
                    </Panel>
                    <Panel title={t('backtestOrders')} flush testId="backtest-orders">
                      <Table<NonNullable<BacktestResult['orders']>[number]>
                        className="qa-table"
                        rowKey={(r, i) => `${r.date}-${r.instrument_id}-${i}`}
                        size="small"
                        pagination={{ pageSize: 10, hideOnSinglePage: true }}
                        dataSource={view.orders ?? []}
                        locale={{ emptyText: tf('ui.empty') }}
                        columns={[
                          { title: t('ui.orderInstrument'), dataIndex: 'instrument_id' },
                          { title: t('ui.orderSide'), dataIndex: 'side', render: (v: string) => term(t, v) },
                          { title: tf('ui.tradeDate'), dataIndex: 'date' },
                          { title: t('backtestMetrics'), dataIndex: 'price', align: 'right' },
                          { title: t('paperFilled'), dataIndex: 'shares', align: 'right' },
                        ]}
                      />
                    </Panel>
                  </div>
                  <Panel title={t('backtestEvidence')}>
                    {view.input_evidence?.pit_dataset_id && (
                      <p className="qa-dim formal-note">
                        {t('backtestPitEvidence')}:{' '}
                        <span className="qa-mono qa-small">
                          {view.input_evidence.pit_dataset_id} · {view.input_evidence.instrument_count ?? '—'} ·{' '}
                          {view.input_evidence.as_of ?? '—'} · {view.input_evidence.valuation_source ?? '—'}
                        </span>
                      </p>
                    )}
                    {view.input_evidence && !view.input_evidence.pit_dataset_id && (
                      <p className="qa-dim formal-note">
                        {t('backtestInputEvidence')}:{' '}
                        <span className="qa-mono qa-small">
                          {view.input_evidence.dataset_version_id} · {view.input_evidence.dataset_sha256} ·{' '}
                          {view.input_evidence.as_of}
                        </span>
                      </p>
                    )}
                    {typeof view.strategy?.id === 'string' && (
                      <p className="formal-note">
                        <Link to={'/strategies/' + view.strategy.id} className="qa-link">
                          {t('backtestOpenStrategy')}
                        </Link>
                      </p>
                    )}
                    <pre className="formal-pre">{JSON.stringify({ result_sha256: detail.data?.result_sha256, reproducible: detail.data?.reproducible, reason: detail.data?.reason, strategy: view.strategy }, null, 2)}</pre>
                  </Panel>
                </>
              )}
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

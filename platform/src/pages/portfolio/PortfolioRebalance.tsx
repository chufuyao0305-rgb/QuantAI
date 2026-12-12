import { useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Alert, Button, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { SwapOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createRebalancePlan, submitRebalancePlan } from '@/mock/api'
import type { RebalanceAction } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtCompact, fmtNum, fmtPct, signedClass } from '@/utils/format'

export default function PortfolioRebalance() {
  const { t } = useTranslation()
  const { portfolioId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([portfolioId])
  const { canRun } = usePermission()
  const [planId, setPlanId] = useState<string | null>(db.rebalancePlans.find((p) => p.portfolioId === portfolioId)?.id ?? null)
  const [busy, setBusy] = useState(false)

  const portfolio = db.portfolios.find((p) => p.id === portfolioId)
  const plan = db.rebalancePlans.find((p) => p.id === planId) ?? db.rebalancePlans.find((p) => p.portfolioId === portfolioId)

  const generate = async () => {
    if (!portfolio) return
    setBusy(true)
    try {
      const id = await createRebalancePlan(portfolio.id)
      setPlanId(id)
      message.success(t('common.success'))
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const submit = async (toPaperOrders: boolean) => {
    if (!portfolio || !plan) return
    setBusy(true)
    try {
      const result = await submitRebalancePlan(portfolio.id, plan.id, toPaperOrders)
      message.success(toPaperOrders ? `${t('portfolio.submitted')} · ${result.orders}` : t('portfolio.savedOnly'))
      navigate(`/portfolios/${portfolio.id}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const blockedCount = useMemo(() => plan?.actions.filter((a) => a.blocked).length ?? 0, [plan])

  const columns: ColumnsType<RebalanceAction> = [
    {
      title: t('common.name'),
      render: (_v, row) => {
        const ins = db.instruments.find((i) => i.id === row.instrumentId)
        return <a className="qa-link" onClick={() => navigate(`/stocks/${row.instrumentId}`)}>{ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : row.instrumentId}</a>
      },
    },
    {
      title: t('portfolio.action'),
      width: 90,
      render: (_v, row) => (
        <StatusTag status={row.side === 'buy' ? 'positive' : row.side === 'sell' ? 'negative' : 'neutral_label'} text={row.side === 'buy' ? t('portfolio.buy') : row.side === 'sell' ? t('portfolio.sell') : t('portfolio.hold')} />
      ),
    },
    { title: t('portfolio.currentWeights'), align: 'right', width: 110, render: (_v, row) => <span className="qa-num">{fmtPct(row.currentWeight, 2, false)}</span> },
    { title: t('portfolio.targets'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{fmtPct(row.targetWeight, 2, false)}</span> },
    { title: t('portfolio.delta'), align: 'right', width: 120, render: (_v, row) => <span className={`qa-num ${signedClass(row.deltaValue)}`}>{fmtCompact(row.deltaValue)}</span> },
    { title: t('paper.qty'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtNum(row.qty, 0)}</span> },
    {
      title: t('common.status'),
      width: 220,
      render: (_v, row) =>
        row.blocked ? (
          <Tag color="orange" bordered={false}>{locale === 'zh-CN' ? row.blockedZh : row.blockedEn}</Tag>
        ) : (
          <span className="qa-dim qa-small">—</span>
        ),
    },
  ]

  if (!portfolio) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.portfolioMissing')} · {portfolioId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/portfolios')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  return (
    <>
      <PageHeader
        title={`${t('portfolio.rebalance')} · ${portfolio.name}`}
        desc={t('portfolio.planHint')}
        actions={
          <>
            <Button size="small" icon={<SwapOutlined />} disabled={!canRun} loading={busy} onClick={generate} data-testid="button-generate-plan">
              {t('portfolio.toRebalance')}
            </Button>
            <Button size="small" onClick={() => navigate(`/portfolios/${portfolio.id}`)}>
              {t('common.back')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            {blockedCount > 0 ? <Alert type="warning" showIcon message={t('portfolio.planHint')} description={`${blockedCount} ${t('portfolio.blocked')}`} data-testid="alert-rebalance-blocked" /> : null}

            <Panel title={t('portfolio.plan')} extra={plan ? <StatusTag status={plan.status} text={plan.status === 'submitted' ? t('portfolio.submitted') : t('strategy.draftStatus')} /> : null}>
              {!plan ? (
                <div className="qa-muted qa-small" data-testid="state-empty">
                  {t('portfolio.toRebalance')}
                </div>
              ) : (
                <>
                  <FieldGrid
                    items={[
                      { label: t('portfolio.plan'), value: <span className="qa-mono">{plan.id}</span> },
                      { label: t('portfolio.turnover'), value: <span className="qa-mono">{fmtPct(plan.turnoverPct, 2, false)}</span> },
                      { label: t('portfolio.cashAfter'), value: <span className="qa-mono">{fmtCompact(plan.cashAfter)}</span> },
                      { label: t('common.createdAt'), value: <span className="qa-mono qa-small">{plan.createdAt.slice(0, 19)}</span> },
                      { label: t('common.status'), value: <StatusTag status={plan.status} text={plan.status === 'submitted' ? t('portfolio.submitted') : t('strategy.draftStatus')} /> },
                      { label: t('portfolio.blocked'), value: blockedCount },
                    ]}
                  />
                  <div className="qa-flex qa-mt12" style={{ gap: 8 }}>
                    <Button type="primary" disabled={!canRun || plan.status === 'submitted'} loading={busy} onClick={() => submit(true)} data-testid="button-submit-plan">
                      {t('portfolio.submitPlan')}
                    </Button>
                    <Button disabled={!canRun || plan.status === 'submitted'} loading={busy} onClick={() => submit(false)} data-testid="button-save-plan">
                      {t('portfolio.saveOnly')}
                    </Button>
                  </div>
                </>
              )}
            </Panel>

            {plan ? (
              <Panel title={t('common.actions')} flush>
                <DataTable rowKey="instrumentId" columns={columns} dataSource={plan.actions} pagination={false} testId="table-rebalance-actions" />
              </Panel>
            ) : null}

            <Panel title={t('common.hint')}>
              <ul className="qa-small qa-muted" style={{ margin: 0, paddingLeft: 16, lineHeight: 1.9 }}>
                <li>{t('portfolio.planHint')}</li>
                <li>{t('paper.t1Hint')}</li>
                <li>{t('paper.lotSizeHint')}</li>
                <li>{t('portfolio.weightSumError')}</li>
              </ul>
            </Panel>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

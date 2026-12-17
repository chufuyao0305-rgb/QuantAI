import { useTranslation } from 'react-i18next'
import { useLoad, Loadable, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Space, Descriptions, Alert, Table, Tag } from 'antd'
import { Link, useParams } from 'react-router-dom'
import { BackLink, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 组合详情 / 再平衡                                                   */
/* ------------------------------------------------------------------ */
type Portfolio = { id: string; name: string; account_id: string; account_name: string; latest_target_id: string | null }

type PortfolioTarget = {
  id: string
  ordinal: number
  integrity_valid: boolean
  version: {
    id: string
    ordinal: number
    sha256: string
    config: { weights: Record<string, string>; max_weight: string; max_turnover: string; cash_weight: string }
  } | null
}

type RebalancePlan = { id: string; status: string; integrity_valid: boolean }

function PortfolioHeader({ portfolioId }: { portfolioId: string }) {
  const { tn, tf, t } = useLabels()
  const detail = useLoad<Portfolio>('portfolios/' + portfolioId)
  const targets = useLoad<{ items: PortfolioTarget[] }>('portfolios/' + portfolioId + '/targets')
  const plans = useLoad<{ items: RebalancePlan[] }>('portfolios/' + portfolioId + '/plans')
  const latest = targets.data?.items.find((t) => t.version?.id === detail.data?.latest_target_id) ?? targets.data?.items[0]

  return (
    <FormalPage
      title={`${tn('nav.portfolios')} · ${tf('title.portfolioDetail')}`}
      desc={tf('desc.portfolioDetail')}
      status="live"
      actions={<Space><BackLink to="/portfolios" label={tn('nav.portfolios')} /><Link to={'/portfolios/' + portfolioId + '/rebalance'}>{tf('title.portfolioRebalance')}</Link></Space>}
    >
      <Guard perm="portfolios.manage">
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {detail.data && (
            <Panel title={tf('ui.overview')} testId="portfolio-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={tf('ui.portfolioName')}>{detail.data.name}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.portfolioAccount')}>{detail.data.account_name}</Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')} span={2}>
                  <span className="qa-mono">{detail.data.id}</span>
                </Descriptions.Item>
              </Descriptions>
            </Panel>
          )}
        </Loadable>
          <Panel title={tf('ui.portfolioTargets')} flush testId="portfolio-targets">
            <Loadable loading={targets.loading} error={targets.error} reload={targets.reload}>
              {!latest ? (
                <Alert type="info" showIcon message={tf('ui.portfolioNoTarget')} className="formal-inner-alert" />
              ) : (
                <Table<{ symbol: string; weight: string }>
                  className="qa-table"
                  rowKey="symbol"
                  size="small"
                  pagination={false}
                  dataSource={Object.entries(latest.version?.config.weights ?? {}).map(([symbol, weight]) => ({ symbol, weight }))}
                  locale={{ emptyText: tf('ui.empty') }}
                  columns={[
                    { title: tf('ui.marketSymbol'), dataIndex: 'symbol' },
                    { title: tf('ui.portfolioWeights'), dataIndex: 'weight', align: 'right' },
                  ]}
                />
              )}
            </Loadable>
          </Panel>
        <Panel title={tf('ui.portfolioPlans')} flush testId="portfolio-plans">
          <Loadable loading={plans.loading} error={plans.error} reload={plans.reload}>
            <Table<RebalancePlan>
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={plans.data?.items ?? []}
              locale={{ emptyText: tf('ui.portfolioNoPlan') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v, 8)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.portfolioPlanStatus'),
                  dataIndex: 'status',
                  render: (v: string) => <Tag color={v === 'ready' ? 'success' : v === 'confirmed' ? 'blue' : undefined}>{term(t, 'portfolio_' + v)}</Tag>,
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

export function PortfolioDetailPage() {
  const { portfolioId = '' } = useParams()
  return <PortfolioHeader key={portfolioId} portfolioId={portfolioId} />
}

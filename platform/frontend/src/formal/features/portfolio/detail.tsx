import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLoad, Loadable, Panel, KpiCard, KpiRow } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Space, Descriptions, Alert, Table, Tag, Select } from 'antd'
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

type BrinsonSector = {
  sector_code: string
  sector_name: string
  portfolio_weight: number
  benchmark_weight: number
  active_weight: number
  portfolio_return: number
  benchmark_return: number
  allocation_effect: number
  selection_effect: number
  interaction_effect: number
  total_effect: number
}

type PortfolioAttribution = {
  benchmark_code: string
  benchmark_name: string
  benchmark_status: string
  benchmark_sector_mode: string
  brinson_status: string
  benchmark_comparison?: {
    sessions: number
    start_date: string
    end_date: string
    portfolio_cumulative_return: number
    benchmark_cumulative_return: number
    excess_return: number
    tracking_error_annual: number | null
    information_ratio: number | null
    beta: number | null
    alpha_annual: number | null
  } | null
  brinson?: {
    portfolio_return: number
    benchmark_return: number
    active_return: number
    allocation_effect: number
    selection_effect: number
    interaction_effect: number
    sectors: BrinsonSector[]
  } | null
  benchmark_sector?: {
    weight_date: string
    closes_synced_through: string | null
    covered_weight_ratio: number
    sector_count: number
    window?: { start: string; end: string }
  } | null
}

const BENCHMARK_OPTIONS = [
  { value: '000300', label: '000300 · 沪深300' },
  { value: '000905', label: '000905 · 中证500' },
  { value: '000016', label: '000016 · 上证50' },
  { value: '000852', label: '000852 · 中证1000' },
]

function pct(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return '—'
  const sign = v > 0 ? '+' : ''
  return `${sign}${(v * 100).toFixed(digits)}%`
}

function PortfolioHeader({ portfolioId }: { portfolioId: string }) {
  const { tn, tf, t } = useLabels()
  const { i18n } = useTranslation()
  const zh = i18n.language !== 'en'
  const [benchmark, setBenchmark] = useState('000300')
  const detail = useLoad<Portfolio>('portfolios/' + portfolioId)
  const targets = useLoad<{ items: PortfolioTarget[] }>('portfolios/' + portfolioId + '/targets')
  const plans = useLoad<{ items: RebalancePlan[] }>('portfolios/' + portfolioId + '/plans')
  const attribution = useLoad<PortfolioAttribution>(
    `portfolios/${portfolioId}/attribution?benchmark=${benchmark}&fetch=false`,
  )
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
        <Panel
          title={zh ? '基准对比与 Brinson 行业归因' : 'Benchmark & Brinson Sector Attribution'}
          extra={
            <Select
              size="small"
              value={benchmark}
              onChange={setBenchmark}
              options={BENCHMARK_OPTIONS}
              style={{ width: 170 }}
              aria-label={zh ? '基准指数' : 'Benchmark'}
            />
          }
          testId="portfolio-attribution"
        >
          <Loadable loading={attribution.loading} error={attribution.error} reload={attribution.reload}>
            {attribution.data && (
              <Space direction="vertical" size="middle" style={{ width: '100%' }}>
                {attribution.data.brinson ? (
                  <>
                    <KpiRow>
                      <KpiCard
                        label={zh ? 'Brinson 主动收益' : 'Brinson Active Return'}
                        value={pct(attribution.data.brinson.active_return)}
                        foot={`${zh ? '组合' : 'Port'} ${pct(attribution.data.brinson.portfolio_return)} · ${attribution.data.benchmark_name} ${pct(attribution.data.brinson.benchmark_return)}`}
                        testId="brinson-active-return"
                      />
                      <KpiCard
                        label={zh ? '行业配置效应 (Allocation)' : 'Allocation Effect'}
                        value={pct(attribution.data.brinson.allocation_effect)}
                      />
                      <KpiCard
                        label={zh ? '个股选择效应 (Selection)' : 'Selection Effect'}
                        value={pct(attribution.data.brinson.selection_effect)}
                      />
                      <KpiCard
                        label={zh ? '交互效应 (Interaction)' : 'Interaction Effect'}
                        value={pct(attribution.data.brinson.interaction_effect)}
                        foot={
                          attribution.data.benchmark_sector
                            ? `${zh ? '权重快照' : 'Weights'} ${attribution.data.benchmark_sector.weight_date} · ${zh ? '覆盖' : 'Cov'} ${(attribution.data.benchmark_sector.covered_weight_ratio * 100).toFixed(1)}% · ${attribution.data.benchmark_sector.sector_count}${zh ? ' 行业' : ' sectors'}`
                            : undefined
                        }
                      />
                    </KpiRow>
                    <Table<BrinsonSector>
                      className="qa-table"
                      rowKey="sector_code"
                      size="small"
                      pagination={{ pageSize: 10, hideOnSinglePage: true }}
                      dataSource={attribution.data.brinson.sectors}
                      columns={[
                        { title: zh ? '申万一级行业' : 'SW L1 Sector', dataIndex: 'sector_name' },
                        { title: zh ? '组合权重' : 'Port Wt', dataIndex: 'portfolio_weight', align: 'right', render: (v: number) => `${(v * 100).toFixed(2)}%` },
                        { title: zh ? '基准权重' : 'Bench Wt', dataIndex: 'benchmark_weight', align: 'right', render: (v: number) => `${(v * 100).toFixed(2)}%` },
                        { title: zh ? '超配权重' : 'Active Wt', dataIndex: 'active_weight', align: 'right', render: (v: number) => pct(v) },
                        { title: zh ? '行业配置' : 'Allocation', dataIndex: 'allocation_effect', align: 'right', render: (v: number) => pct(v, 3) },
                        { title: zh ? '个股选择' : 'Selection', dataIndex: 'selection_effect', align: 'right', render: (v: number) => pct(v, 3) },
                        { title: zh ? '交互效应' : 'Interaction', dataIndex: 'interaction_effect', align: 'right', render: (v: number) => pct(v, 3) },
                        { title: zh ? '总主动贡献' : 'Total Effect', dataIndex: 'total_effect', align: 'right', render: (v: number) => pct(v, 3) },
                      ]}
                    />
                  </>
                ) : (
                  <Alert
                    type="info"
                    showIcon
                    message={
                      zh
                        ? `Brinson 行业归因暂不可用（${attribution.data.brinson_status}）`
                        : `Brinson attribution unavailable (${attribution.data.brinson_status})`
                    }
                    description={
                      attribution.data.brinson_status === 'BENCHMARK_WEIGHTS_NOT_EFFECTIVE'
                        ? (zh
                            ? '严格 PIT 约束：组合窗口早于当前已同步的基准成分权重快照生效日，拒绝使用未来成分权重做历史归因。'
                            : 'Strict PIT guard: portfolio window predates the earliest synced benchmark constituent weight snapshot.')
                        : (zh
                            ? '请先在任务调度或基准同步中完成对应指数成分权重与申万行业收盘同步。'
                            : 'Sync the benchmark constituent weights and SW sector closes first.')
                    }
                  />
                )}
              </Space>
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

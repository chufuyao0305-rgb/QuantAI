import { Button, Space, Table, Tabs, Tag } from 'antd'
import { ReloadOutlined, RiseOutlined, FallOutlined, FireOutlined, AppstoreOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import i18n from '../../i18n'

type Leader = { instrument_id: string; name: string; return_1: number | null; close: number | null }
type SectorRow = {
  industry: string
  count: number
  advancers: number
  decliners: number
  avg_return_1: number | null
  avg_return_20: number | null
  total_turnover: number
  leader: Leader | null
}
type RankRow = {
  instrument_id: string
  name: string
  exchange: string
  industry: string
  trade_date: string
  close: number | null
  return_1: number | null
  return_20: number | null
  volume: number | null
  turnover: number | null
  pe_ttm: number | null
  is_st: boolean
}
type MarketOverview = {
  engine: string
  as_of: string
  breadth: {
    total_scanned: number
    active_count: number
    suspended_count: number
    advancers: number
    decliners: number
    unchanged: number
    gain_over_5pct: number
    loss_over_5pct: number
    avg_return_1: number | null
    total_turnover: number
  }
  sectors: SectorRow[]
  top_gainers: RankRow[]
  top_losers: RankRow[]
  top_turnover: RankRow[]
}

function Pct({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return <span>—</span>
  const pct = value * 100
  const color = pct > 0 ? '#cf1322' : pct < 0 ? '#389e0d' : undefined
  return <span className="qa-mono" style={{ color, fontWeight: 600 }}>{pct > 0 ? '+' : ''}{pct.toFixed(2)}%</span>
}

function fmtTurnover(v: number | null | undefined): string {
  if (v === null || v === undefined) return '—'
  if (v >= 1e8) return `${(v / 1e8).toFixed(2)}亿`
  if (v >= 1e4) return `${(v / 1e4).toFixed(1)}万`
  return v.toFixed(0)
}

export function MarketOverviewPanel() {
  const zh = i18n.language !== 'en'
  const { data, loading, error, reload } = useLoad<MarketOverview>('market/overview?top_n=15')

  const rankColumns = [
    {
      title: zh ? '证券' : 'Security',
      dataIndex: 'instrument_id',
      render: (v: string, r: RankRow) => (
        <Space size={6}>
          <span className="qa-mono">{v}</span>
          {r.name && <span>{r.name}</span>}
          {r.is_st && <Tag color="red">ST</Tag>}
        </Space>
      ),
    },
    { title: zh ? '申万行业' : 'Sector', dataIndex: 'industry' },
    { title: zh ? '收盘价' : 'Close', dataIndex: 'close', align: 'right' as const, render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
    { title: zh ? '日涨跌' : '1D Chg', dataIndex: 'return_1', align: 'right' as const, render: (v: number | null) => <Pct value={v} /> },
    { title: zh ? '20日动量' : '20D Chg', dataIndex: 'return_20', align: 'right' as const, render: (v: number | null) => <Pct value={v} /> },
    { title: zh ? '成交额' : 'Turnover', dataIndex: 'turnover', align: 'right' as const, render: (v: number | null) => <span className="qa-mono">{fmtTurnover(v)}</span> },
    { title: 'PE_TTM', dataIndex: 'pe_ttm', align: 'right' as const, render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
  ]

  const b = data?.breadth

  return (
    <Panel
      title={zh ? '市场全景 · 行业板块与行情榜单' : 'Market Overview · Sectors & Leaderboards'}
      extra={
        <Space>
          {data && <Tag color="blue">{data.engine} · {data.as_of}</Tag>}
          <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
            {zh ? '刷新' : 'Reload'}
          </Button>
        </Space>
      }
      testId="market-overview-panel"
    >
      <Loadable loading={loading} error={error} reload={reload}>
        {b && (
          <>
            <KpiRow>
              <KpiCard
                label={zh ? '涨 / 跌 / 平（家）' : 'Adv / Dec / Flat'}
                value={
                  <Space size={4}>
                    <span style={{ color: '#cf1322' }}>{b.advancers}</span>
                    <span>/</span>
                    <span style={{ color: '#389e0d' }}>{b.decliners}</span>
                    <span>/</span>
                    <span>{b.unchanged}</span>
                  </Space>
                }
              />
              <KpiCard label={zh ? '平均日涨跌' : 'Avg 1D Return'} value={<Pct value={b.avg_return_1} />} />
              <KpiCard label={zh ? '涨超5% / 跌超5%' : '≥+5% / ≤-5%'} value={`${b.gain_over_5pct} / ${b.loss_over_5pct}`} />
              <KpiCard label={zh ? '活跃证券 / 总成交额' : 'Active / Turnover'} value={`${b.active_count} · ${fmtTurnover(b.total_turnover)}`} />
            </KpiRow>

            {b.total_scanned === 0 ? (
              <div className="qa-dim qa-small" style={{ padding: '12px 0' }}>
                {zh
                  ? '本地 PIT 数据湖暂无缓存行情。请前往「数据中心 · 数据同步」执行增量同步后查看全市场板块与榜单。'
                  : 'Local PIT lake has no cached bars yet. Run incremental sync under Data Center -> Syncs.'}{' '}
                <Link to="/data/syncs" className="qa-link">{zh ? '前往同步' : 'Go to Syncs'}</Link>
              </div>
            ) : (
              <Tabs
                style={{ marginTop: 12 }}
                size="small"
                items={[
                  {
                    key: 'sectors',
                    label: <Space size={4}><AppstoreOutlined />{zh ? `行业板块 (${data.sectors.length})` : `Sectors (${data.sectors.length})`}</Space>,
                    children: (
                      <Table<SectorRow>
                        className="qa-table"
                        size="small"
                        rowKey="industry"
                        pagination={{ pageSize: 12, hideOnSinglePage: true }}
                        dataSource={data.sectors}
                        columns={[
                          { title: zh ? '申万行业' : 'SW Sector', dataIndex: 'industry', render: (v: string) => <strong>{v}</strong> },
                          { title: zh ? '成分数' : 'Count', dataIndex: 'count', align: 'right' },
                          { title: zh ? '涨 / 跌' : 'Adv / Dec', render: (_v, r) => <span><span style={{ color: '#cf1322' }}>{r.advancers}</span> / <span style={{ color: '#389e0d' }}>{r.decliners}</span></span> },
                          { title: zh ? '平均日涨跌' : 'Avg 1D', dataIndex: 'avg_return_1', align: 'right', render: (v: number | null) => <Pct value={v} /> },
                          { title: zh ? '平均20日动量' : 'Avg 20D', dataIndex: 'avg_return_20', align: 'right', render: (v: number | null) => <Pct value={v} /> },
                          { title: zh ? '板块成交额' : 'Turnover', dataIndex: 'total_turnover', align: 'right', render: (v: number) => <span className="qa-mono">{fmtTurnover(v)}</span> },
                          {
                            title: zh ? '领涨标的' : 'Leader',
                            dataIndex: 'leader',
                            render: (l: Leader | null) =>
                              l ? (
                                <Space size={4}>
                                  <span className="qa-mono qa-small">{l.instrument_id}</span>
                                  <span>{l.name}</span>
                                  <Pct value={l.return_1} />
                                </Space>
                              ) : '—',
                          },
                        ]}
                      />
                    ),
                  },
                  {
                    key: 'gainers',
                    label: <Space size={4}><RiseOutlined />{zh ? '涨幅榜' : 'Top Gainers'}</Space>,
                    children: <Table<RankRow> className="qa-table" size="small" rowKey="instrument_id" pagination={false} dataSource={data.top_gainers} columns={rankColumns} />,
                  },
                  {
                    key: 'losers',
                    label: <Space size={4}><FallOutlined />{zh ? '跌幅榜' : 'Top Losers'}</Space>,
                    children: <Table<RankRow> className="qa-table" size="small" rowKey="instrument_id" pagination={false} dataSource={data.top_losers} columns={rankColumns} />,
                  },
                  {
                    key: 'turnover',
                    label: <Space size={4}><FireOutlined />{zh ? '成交额榜' : 'Top Turnover'}</Space>,
                    children: <Table<RankRow> className="qa-table" size="small" rowKey="instrument_id" pagination={false} dataSource={data.top_turnover} columns={rankColumns} />,
                  },
                ]}
              />
            )}
          </>
        )}
      </Loadable>
    </Panel>
  )
}

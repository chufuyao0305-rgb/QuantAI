import { useState } from 'react'
import { Alert, Button, InputNumber, Space, Table, Tag } from 'antd'
import { PieChartOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { Panel } from '../../kit'
import type { CompareRun } from './compare-types'

type AllocMetrics = {
  total_return_pct: number
  annual_return_pct: number
  annual_vol_pct: number
  max_drawdown_pct: number
  sharpe: number
}

type AllocationScheme = {
  scheme: string
  label: string
  weights: Record<string, number>
  risk_contributions: Record<string, number>
  diversification_ratio: number
  mdd_reduction_vs_equal_pp: number
  metrics: AllocMetrics
}

type AllocationResult = {
  start_date: string
  end_date: string
  common_sessions: number
  max_weight: number
  recommended_scheme: string
  strategies: ({ id: string; name: string } & AllocMetrics)[]
  correlation_matrix: { ids: string[]; names: string[]; values: number[][] }
  allocations: Record<string, AllocationScheme>
}

function buildDemoSeries() {
  const days = 40
  const start = new Date('2026-10-01T00:00:00Z')
  const makeCurve = (drift: number, amp: number, phase: number) => {
    const out: { date: string; equity: number }[] = []
    let eq = 1000000
    for (let i = 0; i < days; i++) {
      const dt = new Date(start.getTime() + i * 86400000).toISOString().slice(0, 10)
      const r = drift + amp * Math.sin(i * 0.45 + phase)
      eq = eq * (1 + r)
      out.push({ date: dt, equity: Number(eq.toFixed(2)) })
    }
    return out
  }
  return [
    { id: 'quality_value', name: '质量价值 (PIT)', equity_curve: makeCurve(0.0016, 0.011, 0) },
    { id: 'slow_timing', name: '慢变量择时', equity_curve: makeCurve(0.0014, 0.0055, 1.3) },
    { id: 'reversal_hedge', name: '反转对冲', equity_curve: makeCurve(0.0011, 0.009, 3.1) },
  ]
}

export function PortfolioAllocatePanel({
  runItems,
  selected,
}: {
  runItems: CompareRun[]
  selected: string[]
}) {
  const { api, onExpired } = useFormal()
  const [maxWeight, setMaxWeight] = useState(0.6)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<AllocationResult | null>(null)

  const eligibleSelected = selected.filter((id) =>
    runItems.some((r) => r.task_id === id && r.status === 'succeeded' && r.kind === 'backtest'),
  )

  async function runAllocate(useDemo: boolean) {
    setLoading(true)
    setError('')
    try {
      const body = useDemo
        ? { max_weight: maxWeight, series: buildDemoSeries() }
        : { max_weight: maxWeight, backtest_ids: eligibleSelected }
      const res = await api<AllocationResult>('strategies/portfolio-allocate', body, undefined, 'POST')
      setResult(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : '多策略组合配权失败，请确认已勾选至少 2 条共同交易日 ≥10 天的已完成回测')
    } finally {
      setLoading(false)
    }
  }

  const schemeRows: AllocationScheme[] = result
    ? ['equal_weight', 'inverse_vol', 'risk_parity', 'min_variance']
        .map((k) => result.allocations[k])
        .filter(Boolean)
    : []

  const nameMap: Record<string, string> = {}
  if (result) {
    for (const s of result.strategies) nameMap[s.id] = s.name
  }

  return (
    <Panel
      title="多策略组合配权与相关性分析台（等权 / 逆波动 / 风险平价 / 最小方差）"
      testId="strategy-portfolio-allocate-panel"
      extra={
        <Space size={8} wrap>
          <span className="qa-small">单策略权重上限</span>
          <InputNumber
            size="small"
            min={0.2}
            max={1}
            step={0.05}
            style={{ width: 76 }}
            value={maxWeight}
            onChange={(v) => setMaxWeight(typeof v === 'number' ? v : 0.6)}
          />
          <Button
            type="primary"
            size="small"
            icon={<PieChartOutlined />}
            loading={loading}
            disabled={eligibleSelected.length < 2}
            onClick={() => void runAllocate(false)}
          >
            对已选 {eligibleSelected.length} 条回测配权
          </Button>
          <Button size="small" loading={loading} onClick={() => void runAllocate(true)}>
            三策略组合示例演算
          </Button>
        </Space>
      }
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      {!result && !error && (
        <div className="qa-dim qa-small" style={{ padding: '4px 0' }}>
          在上方「回测记录」勾选 ≥2 条已成功回测即可一键计算策略相关性矩阵与 4 套风险预算配权方案，或点击「三策略组合示例演算」立即预览效果。
        </div>
      )}
      {result && (
        <div>
          <Alert
            type="success"
            showIcon
            style={{ marginBottom: 12 }}
            message={
              <Space size={8} wrap>
                <strong>推荐组合方案：{result.allocations[result.recommended_scheme]?.label ?? result.recommended_scheme}</strong>
                <Tag color="blue">共同区间 {result.start_date} ~ {result.end_date} ({result.common_sessions} 日)</Tag>
                <Tag color="green">
                  夏普 {result.allocations[result.recommended_scheme]?.metrics.sharpe.toFixed(3)} · 最大回撤{' '}
                  {result.allocations[result.recommended_scheme]?.metrics.max_drawdown_pct.toFixed(2)}%
                </Tag>
                <Tag color="purple">
                  分散化比率 {result.allocations[result.recommended_scheme]?.diversification_ratio.toFixed(2)}x
                </Tag>
              </Space>
            }
          />
          <Table<AllocationScheme>
            className="qa-table"
            size="small"
            rowKey="scheme"
            pagination={false}
            dataSource={schemeRows}
            columns={[
              {
                title: '配权方案',
                dataIndex: 'label',
                width: 175,
                render: (v: string, r) => (
                  <Space size={4}>
                    <strong>{v}</strong>
                    {r.scheme === result.recommended_scheme && <Tag color="green">推荐</Tag>}
                  </Space>
                ),
              },
              {
                title: '建议权重分配',
                render: (_, r) => (
                  <Space size={[4, 4]} wrap>
                    {Object.entries(r.weights).map(([sid, w]) => (
                      <Tag key={sid} color="blue">
                        {nameMap[sid] ?? sid.slice(0, 8)}: {(w * 100).toFixed(1)}%
                      </Tag>
                    ))}
                  </Space>
                ),
              },
              { title: '年化收益', width: 95, render: (_, r) => `${r.metrics.annual_return_pct >= 0 ? '+' : ''}${r.metrics.annual_return_pct.toFixed(2)}%` },
              { title: '年化波动', width: 95, render: (_, r) => `${r.metrics.annual_vol_pct.toFixed(2)}%` },
              { title: '最大回撤', width: 95, render: (_, r) => `${r.metrics.max_drawdown_pct.toFixed(2)}%` },
              {
                title: '较等权降回撤',
                width: 115,
                render: (_, r) => (
                  <Tag color={r.mdd_reduction_vs_equal_pp > 0 ? 'green' : 'default'}>
                    {r.mdd_reduction_vs_equal_pp >= 0 ? '-' : '+'}
                    {Math.abs(r.mdd_reduction_vs_equal_pp).toFixed(2)}pp
                  </Tag>
                ),
              },
              { title: '夏普', width: 80, render: (_, r) => <strong>{r.metrics.sharpe.toFixed(3)}</strong> },
              { title: '分散比', width: 80, render: (_, r) => `${r.diversification_ratio.toFixed(2)}x` },
            ]}
          />
          <div style={{ marginTop: 12 }}>
            <div className="qa-small" style={{ fontWeight: 600, marginBottom: 6 }}>
              策略收益率相关性矩阵（低相关/负相关组合可显著压降回撤）
            </div>
            <Table
              className="qa-table"
              size="small"
              pagination={false}
              rowKey="id"
              dataSource={result.correlation_matrix.ids.map((id, idx) => ({
                id,
                name: result.correlation_matrix.names[idx],
                row: result.correlation_matrix.values[idx],
              }))}
              columns={[
                { title: '策略', dataIndex: 'name', width: 160, render: (v: string) => <strong>{v}</strong> },
                ...result.correlation_matrix.names.map((colName, cIdx) => ({
                  title: colName,
                  width: 120,
                  render: (_: unknown, rec: { row: number[] }) => {
                    const val = rec.row[cIdx]
                    const color = val >= 0.85 ? 'default' : val <= 0.2 ? 'green' : 'blue'
                    return <Tag color={color}>{val.toFixed(3)}</Tag>
                  },
                })),
              ]}
            />
          </div>
        </div>
      )}
    </Panel>
  )
}

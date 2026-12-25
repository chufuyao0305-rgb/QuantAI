import { useState } from 'react'
import { Alert, Button, Select, Space, Table, Tag } from 'antd'
import { RadarChartOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { Panel } from '../../kit'

type FactorDecayRow = {
  name: string
  formula: string
  status: 'healthy' | 'warning' | 'decayed' | 'insufficient_data' | string
  observations: number
  baseline_observations?: number
  recent_observations?: number
  baseline_rank_ic?: number | null
  recent_rank_ic?: number | null
  baseline_icir?: number | null
  recent_icir?: number | null
  recent_win_rate?: number | null
  retention_ratio?: number | null
  decay_delta?: number | null
  sign_flipped?: boolean
  recent_start?: string
  recent_end?: string
}

type FactorDecayReport = {
  as_of: string | null
  securities: number
  sessions: number
  horizon: number
  recent_window: number
  summary: { healthy: number; warning: number; decayed: number; insufficient_data: number }
  factors: FactorDecayRow[]
}

const STATUS_META: Record<string, { color: string; label: string }> = {
  healthy: { color: 'green', label: '健康' },
  warning: { color: 'gold', label: '预警衰减' },
  decayed: { color: 'red', label: '反转/失效' },
  insufficient_data: { color: 'default', label: '样本不足' },
}

export function FactorDecayPanel() {
  const { api, onExpired } = useFormal()
  const [universeSize, setUniverseSize] = useState(80)
  const [lookbackDays, setLookbackDays] = useState(90)
  const [recentWindow, setRecentWindow] = useState(15)
  const [horizon, setHorizon] = useState(5)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [report, setReport] = useState<FactorDecayReport | null>(null)

  async function runMonitor() {
    setLoading(true)
    setError('')
    try {
      const qs = new URLSearchParams({
        universe_size: String(universeSize),
        lookback_days: String(lookbackDays),
        recent_window: String(recentWindow),
        horizon: String(horizon),
      })
      const res = await api<FactorDecayReport>(`factors/decay-monitor?${qs.toString()}`)
      setReport(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : '因子衰减诊断失败，请确认 PIT 数据湖已同步')
    } finally {
      setLoading(false)
    }
  }

  return (
    <Panel
      title="PIT 数据湖 · 8 因子滚动 Rank IC 衰减健康监控"
      testId="factor-decay-monitor-panel"
      extra={
        <Space size={8} wrap>
          <Select
            size="small"
            style={{ width: 108 }}
            value={universeSize}
            onChange={setUniverseSize}
            options={[
              { value: 60, label: '池 Top 60' },
              { value: 80, label: '池 Top 80' },
              { value: 120, label: '池 Top 120' },
              { value: 200, label: '池 Top 200' },
            ]}
          />
          <Select
            size="small"
            style={{ width: 112 }}
            value={lookbackDays}
            onChange={setLookbackDays}
            options={[
              { value: 60, label: '回看 60 日' },
              { value: 90, label: '回看 90 日' },
              { value: 120, label: '回看 120 日' },
              { value: 180, label: '回看 180 日' },
            ]}
          />
          <Select
            size="small"
            style={{ width: 112 }}
            value={recentWindow}
            onChange={setRecentWindow}
            options={[
              { value: 10, label: '近期 10 日' },
              { value: 15, label: '近期 15 日' },
              { value: 20, label: '近期 20 日' },
              { value: 30, label: '近期 30 日' },
            ]}
          />
          <Select
            size="small"
            style={{ width: 106 }}
            value={horizon}
            onChange={setHorizon}
            options={[
              { value: 1, label: '持有 1 日' },
              { value: 5, label: '持有 5 日' },
              { value: 10, label: '持有 10 日' },
            ]}
          />
          <Button
            type="primary"
            size="small"
            icon={<RadarChartOutlined />}
            loading={loading}
            onClick={() => void runMonitor()}
          >
            立即诊断
          </Button>
        </Space>
      }
    >
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
      {!report && !error && (
        <div className="qa-dim qa-small" style={{ padding: '6px 0' }}>
          直连本地 5 年 A 股 PIT 数据湖（自动对齐最新可用交易日，零前瞻），对比历史基线窗口与近期窗口的横截面 Rank IC / ICIR 与方向反转状态。点击右上角「立即诊断」运行实测。
        </div>
      )}
      {report && (
        <div>
          <Space size={8} wrap style={{ marginBottom: 12 }}>
            <Tag color="blue">基准日 {report.as_of ?? '—'}</Tag>
            <Tag>股票 {report.securities} 只 / {report.sessions} 交易日</Tag>
            <Tag color="green">健康 {report.summary.healthy}</Tag>
            <Tag color="gold">预警 {report.summary.warning}</Tag>
            <Tag color="red">衰减/反转 {report.summary.decayed}</Tag>
          </Space>
          <Table<FactorDecayRow>
            className="qa-table"
            size="small"
            rowKey="name"
            pagination={false}
            dataSource={report.factors}
            columns={[
              { title: '因子名', dataIndex: 'name', width: 130, render: (v: string) => <strong>{v}</strong> },
              {
                title: '健康状态',
                dataIndex: 'status',
                width: 110,
                render: (s: string, r) => {
                  const meta = STATUS_META[s] ?? { color: 'default', label: s }
                  return (
                    <Space size={4}>
                      <Tag color={meta.color}>{meta.label}</Tag>
                      {r.sign_flipped && <Tag color="volcano">方向反转</Tag>}
                    </Space>
                  )
                },
              },
              {
                title: '历史基线 Rank IC',
                dataIndex: 'baseline_rank_ic',
                width: 135,
                render: (v: number | null | undefined) => (v != null ? v.toFixed(4) : '—'),
              },
              {
                title: '近期 Rank IC',
                dataIndex: 'recent_rank_ic',
                width: 125,
                render: (v: number | null | undefined) =>
                  v != null ? <strong style={{ color: v >= 0 ? '#1677ff' : '#cf1322' }}>{v.toFixed(4)}</strong> : '—',
              },
              {
                title: '近期 ICIR',
                dataIndex: 'recent_icir',
                width: 100,
                render: (v: number | null | undefined) => (v != null ? v.toFixed(3) : '—'),
              },
              {
                title: '近期同向胜率',
                dataIndex: 'recent_win_rate',
                width: 115,
                render: (v: number | null | undefined) => (v != null ? `${(v * 100).toFixed(1)}%` : '—'),
              },
              {
                title: '近期观察区间',
                render: (_, r) =>
                  r.recent_start && r.recent_end ? (
                    <span className="qa-small qa-dim">
                      {r.recent_start} ~ {r.recent_end} ({r.observations}日)
                    </span>
                  ) : (
                    '—'
                  ),
              },
            ]}
          />
        </div>
      )}
    </Panel>
  )
}

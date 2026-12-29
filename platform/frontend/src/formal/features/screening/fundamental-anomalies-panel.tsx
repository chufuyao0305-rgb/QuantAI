import { useState } from 'react'
import { Alert, Button, Input, Popconfirm, Space, Switch, Table, Tag } from 'antd'
import { SafetyCertificateOutlined, SwapOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { Panel } from '../../kit'

type AnomalyFlag = { code: string; severity: 'high' | 'medium' | 'positive' | string; label: string }

type AnomalyItem = {
  instrument_id: string
  report_period: string
  disclosed_at: string
  level: 'high' | 'medium' | 'positive' | string
  risk_count: number
  flags: AnomalyFlag[]
  metrics: {
    roe?: number | null
    net_profit_yoy?: number | null
    debt_to_assets?: number | null
    cfo_to_np?: number | null
    np_margin?: number | null
  }
}

type AnomalyScanResult = {
  as_of: string
  scanned_instruments: number
  summary: { high: number; medium: number; positive: number; total_flagged: number }
  items: AnomalyItem[]
}

type CompareEntry = {
  instrument_id: string
  found: boolean
  report_period?: string
  disclosed_at?: string
  level?: string
  risk_count: number
  flags: AnomalyFlag[]
  metrics: {
    roe?: number | null
    np_margin?: number | null
    gp_margin?: number | null
    net_profit_yoy?: number | null
    revenue_yoy?: number | null
    debt_to_assets?: number | null
    cfo_to_np?: number | null
  }
}

type CompareResult = {
  as_of: string
  count: number
  items: CompareEntry[]
  ai_summary?: {
    mode: string
    verdict: string
    leader_code?: string | null
    risk_alerts?: string[]
    cost_cny?: number
  } | null
}

function fmtPct(v: number | null | undefined) {
  return v != null ? `${(v * 100).toFixed(1)}%` : '—'
}

export function FundamentalAnomaliesPanel() {
  const { api, onExpired } = useFormal()
  const [onlyRisks, setOnlyRisks] = useState(false)
  const [filterCodes, setFilterCodes] = useState('')
  const [scanning, setScanning] = useState(false)
  const [scanError, setScanError] = useState('')
  const [scanData, setScanData] = useState<AnomalyScanResult | null>(null)

  const [compareCodes, setCompareCodes] = useState('CN:SH:600519,CN:SZ:000858,CN:SZ:000002')
  const [includeAi, setIncludeAi] = useState(true)
  const [comparing, setComparing] = useState(false)
  const [compareError, setCompareError] = useState('')
  const [compareData, setCompareData] = useState<CompareResult | null>(null)

  async function runScan() {
    setScanning(true)
    setScanError('')
    try {
      const qs = new URLSearchParams({ only_risks: String(onlyRisks), limit: '20' })
      const cleaned = filterCodes.trim()
      if (cleaned) qs.set('instruments', cleaned)
      const res = await api<AnomalyScanResult>(`fundamentals/anomalies?${qs.toString()}`)
      setScanData(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setScanError(typeof reason === 'string' ? reason : 'PIT 财报异动扫描失败')
    } finally {
      setScanning(false)
    }
  }

  function addToCompare(code: string) {
    const list = compareCodes
      .split(/[\s,，]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (!list.includes(code) && list.length < 6) {
      setCompareCodes([...list, code].join(','))
    }
  }

  async function runCompare() {
    const instruments = compareCodes
      .split(/[\s,，]+/)
      .map((s) => s.trim())
      .filter(Boolean)
    if (instruments.length < 2) {
      setCompareError('请至少输入 2 只 A 股标准代码（如 CN:SH:600519,CN:SZ:000858）')
      return
    }
    setComparing(true)
    setCompareError('')
    try {
      const res = await api<CompareResult>(
        'fundamentals/compare',
        { instruments: instruments.slice(0, 6), include_ai_summary: includeAi },
        undefined,
        'POST',
      )
      setCompareData(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setCompareError(typeof reason === 'string' ? reason : '多标的财报对比失败')
    } finally {
      setComparing(false)
    }
  }

  return (
    <Panel
      title="PIT 财报异动排雷扫描 & 多标的横向 AI 对比（严格按公告日零前瞻）"
      testId="fundamental-anomalies-panel"
    >
      <div style={{ marginBottom: 16 }}>
        <div className="formal-toolbar" style={{ marginBottom: 10 }}>
          <strong className="qa-small">1. 全市场 5 年 20 季度 PIT 财报异动扫描</strong>
          <Input
            size="small"
            style={{ width: 260 }}
            placeholder="留空扫全市场 5600+ 股，或填代码逗号分隔"
            value={filterCodes}
            onChange={(e) => setFilterCodes(e.target.value)}
          />
          <Space size={4}>
            <Switch size="small" checked={onlyRisks} onChange={setOnlyRisks} />
            <span className="qa-small">仅看风险红旗</span>
          </Space>
          <Button
            type="primary"
            size="small"
            icon={<SafetyCertificateOutlined />}
            loading={scanning}
            onClick={() => void runScan()}
          >
            扫描财报异动
          </Button>
        </div>
        {scanError && <Alert type="error" showIcon message={scanError} style={{ marginBottom: 10 }} />}
        {scanData && (
          <div>
            <Space size={8} wrap style={{ marginBottom: 10 }}>
              <Tag color="blue">截至 {scanData.as_of}</Tag>
              <Tag>扫描 {scanData.scanned_instruments.toLocaleString()} 只 A 股</Tag>
              <Tag color="red">高危红旗 {scanData.summary.high}</Tag>
              <Tag color="gold">中危预警 {scanData.summary.medium}</Tag>
              <Tag color="green">正向改善 {scanData.summary.positive}</Tag>
            </Space>
            <Table<AnomalyItem>
              className="qa-table"
              size="small"
              rowKey="instrument_id"
              pagination={{ pageSize: 5 }}
              dataSource={scanData.items}
              columns={[
                { title: '标的', dataIndex: 'instrument_id', width: 135, render: (v: string) => <strong>{v}</strong> },
                {
                  title: '级别',
                  dataIndex: 'level',
                  width: 85,
                  render: (lv: string) => (
                    <Tag color={lv === 'high' ? 'red' : lv === 'medium' ? 'gold' : 'green'}>
                      {lv === 'high' ? '高危' : lv === 'medium' ? '中危' : '改善'}
                    </Tag>
                  ),
                },
                { title: '报告期 / 公告日', width: 175, render: (_, r) => <span className="qa-small">{r.report_period} · {r.disclosed_at}</span> },
                { title: 'ROE', width: 75, render: (_, r) => fmtPct(r.metrics.roe) },
                { title: '净利同比', width: 85, render: (_, r) => fmtPct(r.metrics.net_profit_yoy) },
                { title: '负债率', width: 80, render: (_, r) => fmtPct(r.metrics.debt_to_assets) },
                {
                  title: '异动标签',
                  render: (_, r) => (
                    <Space size={[4, 4]} wrap>
                      {r.flags.map((f) => (
                        <Tag key={f.code} color={f.severity === 'high' ? 'red' : f.severity === 'medium' ? 'orange' : 'green'}>
                          {f.label}
                        </Tag>
                      ))}
                    </Space>
                  ),
                },
                {
                  title: '操作',
                  width: 90,
                  render: (_, r) => (
                    <Button size="small" type="link" onClick={() => addToCompare(r.instrument_id)}>
                      加入对比
                    </Button>
                  ),
                },
              ]}
            />
          </div>
        )}
      </div>

      <div style={{ borderTop: '1px solid #f0f0f0', paddingTop: 14 }}>
        <div className="formal-toolbar" style={{ marginBottom: 10 }}>
          <strong className="qa-small">2. 多标的 PIT 财报横向对比（2–6 只）</strong>
          <Input
            size="small"
            style={{ width: 340 }}
            value={compareCodes}
            onChange={(e) => setCompareCodes(e.target.value)}
            placeholder="CN:SH:600519,CN:SZ:000858,CN:SZ:000002"
          />
          <Space size={4}>
            <Switch size="small" checked={includeAi} onChange={setIncludeAi} />
            <span className="qa-small">含 DeepSeek 点评</span>
          </Space>
          {includeAi ? (
            <Popconfirm
              title="将调用 DeepSeek 生成财报对比点评，并计入工作区月度共享预算，确认继续？"
              okText="确认调用"
              cancelText="取消"
              onConfirm={() => void runCompare()}
            >
              <Button
                type="primary"
                size="small"
                icon={<SwapOutlined />}
                loading={comparing}
              >
                横向对比
              </Button>
            </Popconfirm>
          ) : (
            <Button
              type="primary"
              size="small"
              icon={<SwapOutlined />}
              loading={comparing}
              onClick={() => void runCompare()}
            >
              横向对比
            </Button>
          )}
        </div>
        {compareError && <Alert type="error" showIcon message={compareError} style={{ marginBottom: 10 }} />}
        {compareData?.ai_summary && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 10 }}
            message={
              <Space size={6} wrap>
                <strong>AI 财报对比结论</strong>
                <Tag color={compareData.ai_summary.mode === 'deepseek_live' ? 'purple' : 'default'}>
                  {compareData.ai_summary.mode === 'deepseek_live' ? 'DeepSeek 实时' : '规则摘要（未调用 AI）'}
                </Tag>
                {compareData.ai_summary.leader_code && <Tag color="green">财务占优：{compareData.ai_summary.leader_code}</Tag>}
                {compareData.ai_summary.cost_cny != null && (
                  <span className="qa-dim qa-small">费用 ¥{Number(compareData.ai_summary.cost_cny).toFixed(4)}</span>
                )}
                <span>{compareData.ai_summary.verdict}</span>
              </Space>
            }
            description={
              (compareData.ai_summary.risk_alerts ?? []).length > 0 ? (
                <div className="qa-small qa-dim">
                  风险提示：{(compareData.ai_summary.risk_alerts ?? []).join('；')}
                </div>
              ) : undefined
            }
          />
        )}
        {compareData && (
          <Table<CompareEntry>
            className="qa-table"
            size="small"
            rowKey="instrument_id"
            pagination={false}
            dataSource={compareData.items}
            columns={[
              { title: '标的', dataIndex: 'instrument_id', width: 135, render: (v: string) => <strong>{v}</strong> },
              { title: '报告期 / 公告日', width: 175, render: (_, r) => (r.found ? `${r.report_period} · ${r.disclosed_at}` : '暂无记录') },
              { title: 'ROE', width: 80, render: (_, r) => fmtPct(r.metrics.roe) },
              { title: '净利率', width: 80, render: (_, r) => fmtPct(r.metrics.np_margin) },
              { title: '毛利率', width: 80, render: (_, r) => fmtPct(r.metrics.gp_margin) },
              { title: '净利同比', width: 85, render: (_, r) => fmtPct(r.metrics.net_profit_yoy) },
              { title: '负债率', width: 80, render: (_, r) => fmtPct(r.metrics.debt_to_assets) },
              { title: 'CFO/NP', width: 85, render: (_, r) => (r.metrics.cfo_to_np != null ? r.metrics.cfo_to_np.toFixed(2) : '—') },
              {
                title: '排雷标签',
                render: (_, r) =>
                  r.flags?.length ? (
                    <Space size={[4, 4]} wrap>
                      {r.flags.map((f) => (
                        <Tag key={f.code} color={f.severity === 'high' ? 'red' : f.severity === 'medium' ? 'orange' : 'green'}>
                          {f.label}
                        </Tag>
                      ))}
                    </Space>
                  ) : (
                    <Tag color="green">无红旗</Tag>
                  ),
              },
            ]}
          />
        )}
      </div>
    </Panel>
  )
}

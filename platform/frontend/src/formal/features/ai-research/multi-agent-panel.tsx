import { useEffect, useState } from 'react'
import { Alert, Button, Col, Descriptions, Input, InputNumber, Row, Select, Space, Table, Tag, Typography } from 'antd'
import { RobotOutlined, SafetyCertificateOutlined, ToolOutlined, WarningOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { Panel } from '../../kit'
import i18n from '../../i18n'
import { errorLabel, fmtTimeText, Instrument } from '../shared'
import { useTranslation } from 'react-i18next'

type MultiAgentResult = {
  engine: string
  mode: string
  active_agents: string[]
  active_skills_count: number
  transport_calls: number
  external_calls: number
  tool_calls: { capability: string; method: string; instrument?: string; rows?: number }[]
  delegation_trace: { seq: number; type: string; agent?: string; tool?: string }[]
  answer: string
  replay?: { recorded_at: string; source_task_id: string | null }
  hallucination_guard?: {
    passed: boolean
    evidence_date_range?: string[]
    evidence_price_range?: number[]
    checked_dates?: string[]
    unverified_dates?: string[]
    out_of_range_prices?: number[]
    risks?: string[]
  }
}

export function MultiAgentResearchPanel({ defaultInstrument }: { defaultInstrument?: string | null }) {
  const { api, onExpired, can } = useFormal()
  const { t } = useTranslation()
  const zh = i18n.language !== 'en'

  const [searchText, setSearchText] = useState('')
  const [options, setOptions] = useState<Instrument[]>([])
  const [loadingOpts, setLoadingOpts] = useState(false)
  const [instrumentId, setInstrumentId] = useState(defaultInstrument ?? '')
  const [asOf, setAsOf] = useState('')
  const [mode, setMode] = useState<'deepseek_multi' | 'replay'>('deepseek_multi')
  const [maxCalls, setMaxCalls] = useState<number>(6)
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [result, setResult] = useState<MultiAgentResult | null>(null)

  useEffect(() => {
    if (!can('market.read') && !can('snapshots.manage')) return
    let active = true
    setLoadingOpts(true)
    const timer = setTimeout(() => {
      api<{ items: Instrument[] }>('instruments?page_size=30&query=' + encodeURIComponent(searchText.trim()))
        .then((res) => {
          if (active) setOptions(res.items ?? [])
        })
        .catch(() => {
          if (active) setOptions([])
        })
        .finally(() => {
          if (active) setLoadingOpts(false)
        })
    }, 200)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [api, can, searchText])

  async function runMultiAgent() {
    if (!instrumentId) {
      setActionError(zh ? '请先选择研究标的' : 'Please select an instrument first')
      return
    }
    setBusy(true)
    setActionError('')
    try {
      const payload: Record<string, unknown> = {
        instrument_id: instrumentId,
        mode,
        max_calls: maxCalls,
      }
      if (asOf.trim()) payload.as_of = asOf.trim()
      const res = await api<MultiAgentResult>('ai-research/multi-agent', payload)
      setResult(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('admissionError')))
    } finally {
      setBusy(false)
    }
  }

  const guard = result?.hallucination_guard

  return (
    <Panel
      title={zh ? 'TradingAgents 多智能体协作研究（本地只读 PIT 工具）' : 'TradingAgents Multi-Agent Research (Local PIT Tools)'}
      extra={<Tag color="purple">4 Agents · 16 Skills · 31 Tools</Tag>}
      testId="multi-agent-panel"
    >
      <p className="qa-dim formal-note">
        {zh
          ? '激活原版 TradingAgents 的 equity / macro / quant / risk 专家子 Agent 与本地只读 PIT 数据工具（quote / price_history / statements / technicals / news），零外部第三方数据源直连，并自动执行幻觉与引文护栏核验。'
          : 'Activates TradingAgents specialist sub-agents (equity/macro/quant/risk) with local read-only PIT tools and automatic numerical/date hallucination guard verification.'}
      </p>

      <Row gutter={[12, 12]} align="bottom">
        <Col xs={24} md={8}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '研究标的' : 'Instrument'}</div>
          <Select
            showSearch
            filterOption={false}
            onSearch={setSearchText}
            loading={loadingOpts}
            style={{ width: '100%' }}
            placeholder={zh ? '输入代码或名称搜索真实 A 股（如 600519 / 茅台）' : 'Search A-share symbol or name'}
            value={instrumentId || undefined}
            onChange={setInstrumentId}
            disabled={busy}
            options={options.map((item) => ({
              value: item.instrument_id,
              label: [item.local_symbol, item.name, item.market].filter(Boolean).join(' · '),
            }))}
          />
        </Col>
        <Col xs={24} md={6}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '运行模式' : 'Execution Mode'}</div>
          <Select
            style={{ width: '100%' }}
            value={mode}
            onChange={(v) => setMode(v)}
            disabled={busy}
            options={[
              { value: 'deepseek_multi', label: zh ? 'DeepSeek 多智能体实网 (月预算护栏)' : 'DeepSeek Live Multi-Agent (Budgeted)' },
              { value: 'replay', label: zh ? '回放实网录制 (0 费用)' : 'Replay live recording (0 cost)' },
            ]}
          />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '截止时点 (可选)' : 'As-of Date'}</div>
          <Input placeholder="YYYY-MM-DD" value={asOf} onChange={(e) => setAsOf(e.target.value)} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '最大轮数' : 'Max Turns'}</div>
          <InputNumber min={2} max={8} value={maxCalls} onChange={(v) => setMaxCalls(v ?? 6)} style={{ width: '100%' }} disabled={busy} />
        </Col>
        <Col xs={24} md={3}>
          <Button type="primary" block icon={<RobotOutlined />} loading={busy} disabled={!instrumentId} onClick={() => void runMultiAgent()}>
            {zh ? '启动研究' : 'Run'}
          </Button>
        </Col>
      </Row>

      {actionError && <Alert type="error" showIcon message={actionError} style={{ marginTop: 12 }} />}

      {result && (
        <div style={{ marginTop: 16 }}>
          <Space wrap style={{ marginBottom: 12 }}>
            <Tag color="blue">{result.engine} · {result.mode}</Tag>
            {result.replay && (
              <Tag color="purple">
                {zh ? '回放录制于 ' : 'Recorded at '}{fmtTimeText(result.replay.recorded_at)}
              </Tag>
            )}
            {result.active_agents.map((a) => (
              <Tag key={a} color="geekblue">Agent: {a}</Tag>
            ))}
            <Tag color="cyan">Skills: {result.active_skills_count}</Tag>
            <Tag>Turns: {result.transport_calls} (Ext: {result.external_calls})</Tag>
            {guard && (
              <Tag
                icon={guard.passed ? <SafetyCertificateOutlined /> : <WarningOutlined />}
                color={guard.passed ? 'success' : 'warning'}
              >
                {guard.passed
                  ? (zh ? '幻觉与引文护栏：通过' : 'Hallucination Guard: Passed')
                  : (zh ? `幻觉护栏告警 (${(guard.risks ?? []).join(', ')})` : `Guard Warning (${(guard.risks ?? []).join(', ')})`)}
              </Tag>
            )}
          </Space>

          <div
            style={{
              padding: 14,
              borderRadius: 8,
              border: '1px solid var(--qa-border, #e5e7eb)',
              marginBottom: 12,
              whiteSpace: 'pre-wrap',
              lineHeight: 1.65,
            }}
          >
            <Typography.Text>{result.answer}</Typography.Text>
          </div>

          <Row gutter={[12, 12]}>
            <Col xs={24} lg={14}>
              <Table
                className="qa-table"
                size="small"
                pagination={false}
                rowKey={(_, idx) => String(idx)}
                title={() => (
                  <Space size={6}>
                    <ToolOutlined />
                    <strong>{zh ? '本地只读 PIT 工具调用审计' : 'Local Read-Only PIT Tool Audit'}</strong>
                  </Space>
                )}
                dataSource={result.tool_calls}
                columns={[
                  { title: zh ? '能力域' : 'Capability', dataIndex: 'capability', render: (v: string) => <Tag>{v}</Tag> },
                  { title: zh ? '方法' : 'Method', dataIndex: 'method', render: (v: string) => <code>{v}</code> },
                  { title: zh ? '标的 / 条数' : 'Target / Rows', render: (_v, r) => r.instrument ?? (r.rows !== undefined ? `${r.rows} rows` : '—') },
                ]}
              />
            </Col>
            <Col xs={24} lg={10}>
              {guard && (
                <Descriptions size="small" bordered column={1} title={zh ? '幻觉护栏核验明细' : 'Hallucination Guard Details'}>
                  <Descriptions.Item label={zh ? '证据日期区间' : 'Evidence Dates'}>
                    {(guard.evidence_date_range ?? []).join(' ~ ') || '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label={zh ? '证据价格区间' : 'Evidence Prices'}>
                    {(guard.evidence_price_range ?? []).join(' ~ ') || '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label={zh ? '报告引用日期' : 'Cited Dates'}>
                    {(guard.checked_dates ?? []).join(', ') || '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label={zh ? '未核验日期 / 越界价' : 'Unverified / Out-of-Range'}>
                    {(guard.unverified_dates?.length ?? 0)} / {(guard.out_of_range_prices?.length ?? 0)}
                  </Descriptions.Item>
                </Descriptions>
              )}
            </Col>
          </Row>
        </div>
      )}
    </Panel>
  )
}

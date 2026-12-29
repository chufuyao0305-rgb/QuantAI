import { useState } from 'react'
import { Alert, Button, Modal, Select, Space, Switch, Table, Tag } from 'antd'
import { ThunderboltOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { Loadable, Panel, useLoad } from '../../kit'
import { fmtCnTime } from '../shared'

type RiskFlags = {
  level: 'high' | 'medium' | string
  tags: string[]
  headlines?: string[]
}

type SignalItem = {
  instrument_id: string
  name: string
  industry?: string | null
  score: number
  close?: number | null
  pe_ttm?: number | null
  roe?: number | null
  debt_to_assets?: number | null
  fundamental_disclosed_at?: string | null
  risk_flags?: RiskFlags
}

type RebalanceOrder = {
  instrument_id: string
  name: string
  industry?: string
  side: 'BUY' | 'SELL'
  close?: number | null
  current_qty: number
  target_qty: number
  delta_qty: number
  target_weight: number
  notional: number
  est_cost: number
  risk_flags?: RiskFlags
}

type DailyAiBrief = {
  mode: 'deepseek_live' | 'offline_fallback' | string
  summary: string
  action_note?: string
  risk_note?: string
  cost_cny?: number
  fallback_reason?: string
}

type RebalancePlan = {
  as_of?: string
  reference_mode?: string
  account_name?: string | null
  reference_equity?: number
  cash_buffer_pct?: number
  target_count?: number
  target_weight_pct?: number
  buy_orders?: number
  sell_orders?: number
  buy_notional?: number
  sell_notional?: number
  turnover_pct?: number
  est_commission?: number
  est_stamp_duty?: number
  est_transfer_fee?: number
  est_total_cost?: number
  orders?: RebalanceOrder[]
  ai_brief?: DailyAiBrief | null
}

type SignalDigest = {
  id: string
  as_of: string
  strategy_id: string | null
  strategy_name: string
  strategy_kind: string
  universe_size: number
  top_n: number
  strategy_ordinal?: number | null
  top_n_source?: string | null
  hold_days?: number | null
  hold_reuse?: boolean | null
  signals: SignalItem[]
  added: string[]
  dropped: string[]
  rebalance_plan?: RebalancePlan
  ai_brief?: DailyAiBrief | null
  webhook_results: { webhook_id: string; name?: string; channel: string; ok: boolean; detail: string }[]
  created_at: string | null
}

export function DailySignalsPanel() {
  const { api, onExpired } = useFormal()
  const accounts = useLoad<{ items: { id: string; name: string; integrity_valid: boolean }[] }>('paper-accounts', 'paper.manage')
  const digests = useLoad<{ items: SignalDigest[] }>('signals/daily?limit=10', 'strategies.read')
  const [runningSignals, setRunningSignals] = useState(false)
  const [dailyIncludeAi, setDailyIncludeAi] = useState(true)
  const [execDigest, setExecDigest] = useState<SignalDigest | null>(null)
  const [execAccountId, setExecAccountId] = useState<string>('')
  const [execAdvance, setExecAdvance] = useState(true)
  const [executingPaper, setExecutingPaper] = useState(false)
  const [notice, setNotice] = useState<string>()
  const [error, setError] = useState(false)

  function openExecPaperModal(digest: SignalDigest) {
    setExecDigest(digest)
    const firstId = accounts.data?.items?.[0]?.id ?? ''
    setExecAccountId((prev) => prev || firstId)
  }

  async function submitExecPaper() {
    if (!execDigest || !execAccountId) return
    setExecutingPaper(true)
    setNotice(undefined)
    setError(false)
    try {
      const res = await api<{
        account_name: string
        submitted_count: number
        skipped_count: number
        step_task_id?: string | null
        skipped?: { instrument_id: string; reason: string }[]
      }>(
        `signals/daily/${execDigest.id}/execute-paper`,
        { account_id: execAccountId, advance_session: execAdvance, price_slippage_pct: 1.0 },
        undefined,
        'POST',
      )
      const skipNote = res.skipped?.length
        ? `；跳过示例：${res.skipped.slice(0, 2).map((s) => `${s.instrument_id.replace(/^CN:(SH|SZ|BJ):/, '')}(${s.reason})`).join('、')}`
        : ''
      setNotice(
        `模拟盘「${res.account_name}」跟单完成：已提交 ${res.submitted_count} 笔，跳过 ${res.skipped_count} 笔` +
          (res.step_task_id ? '，已触发推进 1 个交易日撮合成交' : '') +
          skipNote,
      )
      setExecDigest(null)
    } catch (e) {
      if (e === 'expired' || (e instanceof Error && e.message === '401')) onExpired()
      else setError(true)
    } finally {
      setExecutingPaper(false)
    }
  }

  async function triggerDailySignals() {
    setRunningSignals(true)
    setNotice(undefined)
    setError(false)
    try {
      const res = await api<{ count: number; digests: SignalDigest[] }>(
        'signals/daily/run',
        {
          universe_size: 200,
          run_deployments: true,
          push_webhook: true,
          include_ai_brief: dailyIncludeAi,
        },
        undefined,
        'POST',
      )
      const liveAi = (res.digests ?? []).filter(
        (d) => (d.ai_brief ?? d.rebalance_plan?.ai_brief)?.mode === 'deepseek_live',
      ).length
      const aiPart = dailyIncludeAi
        ? liveAi > 0
          ? `（含 ${liveAi} 条 DeepSeek 盘后简评）`
          : '（已附带规则简评，未调用 AI）'
        : ''
      setNotice(`已生成 ${res.count} 份盘后 PIT 策略信号摘要${aiPart}，并完成启用的 Webhook 推送`)
      digests.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setRunningSignals(false)
    }
  }

  return (
    <>
      <Panel
        title="盘后自动策略信号日报（PIT 数据湖 · Webhook 推送）"
        testId="daily-signal-digests"
        extra={
          <Space size={8} wrap>
            <Link to="/tasks/schedules">定时调度</Link>
            <Space size={4}>
              <Switch size="small" checked={dailyIncludeAi} onChange={setDailyIncludeAi} />
              <span className="qa-small">含 AI 简评</span>
            </Space>
            <Button
              type="primary"
              size="small"
              icon={<ThunderboltOutlined />}
              loading={runningSignals}
              onClick={() => void triggerDailySignals()}
            >
              立即生成今日信号并推送
            </Button>
          </Space>
        }
      >
        {error && <Alert type="error" showIcon message="信号生成或跟单执行失败，请稍后重试。" style={{ marginBottom: 12 }} />}
        {notice && <Alert type="success" showIcon message={notice} style={{ marginBottom: 12 }} />}
        <Loadable {...digests}>
          <Table<SignalDigest>
            size="small"
            rowKey="id"
            pagination={{ pageSize: 5 }}
            dataSource={digests.data?.items ?? []}
            expandable={{
              rowExpandable: (r) => Boolean(r.rebalance_plan?.orders?.length || r.ai_brief || r.rebalance_plan?.ai_brief),
              expandedRowRender: (r) => {
                const rb = r.rebalance_plan
                const brief = r.ai_brief ?? rb?.ai_brief ?? null
                if (!rb?.orders?.length && !brief) return null
                return (
                  <div style={{ padding: '4px 8px' }}>
                    {brief && (
                      <Alert
                        type="info"
                        showIcon
                        style={{ marginBottom: 10 }}
                        message={
                          <Space size={6} wrap>
                            <strong>AI 盘后简评</strong>
                            <Tag color={brief.mode === 'deepseek_live' ? 'purple' : 'default'}>
                              {brief.mode === 'deepseek_live' ? 'DeepSeek 实时' : '规则摘要（未调用 AI）'}
                            </Tag>
                            {brief.cost_cny != null && (
                              <span className="qa-dim qa-small">¥{Number(brief.cost_cny).toFixed(4)}</span>
                            )}
                            <span>{brief.summary}</span>
                          </Space>
                        }
                        description={
                          <div className="qa-small">
                            {brief.action_note && <div>执行建议：{brief.action_note}</div>}
                            {brief.risk_note && <div className="qa-dim">风控提示：{brief.risk_note}</div>}
                          </div>
                        }
                      />
                    )}
                    {rb?.orders?.length ? (
                      <>
                        <div
                          className="qa-small"
                          style={{ marginBottom: 8, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}
                        >
                          <span>
                            <strong>调仓执行清单</strong> ·{' '}
                            {rb.account_name ? `绑定模拟盘：${rb.account_name}` : '参考组合：¥100万模型'} ·
                            基准权益 ¥{((rb.reference_equity ?? 0) / 10000).toFixed(2)}万 ·
                            单票目标权重 {(rb.target_weight_pct ?? 0).toFixed(1)}%（保留 {(rb.cash_buffer_pct ?? 5).toFixed(0)}% 现金缓冲） ·
                            预估单边换手 {(rb.turnover_pct ?? 0).toFixed(2)}% ·
                            预估交易费 ¥{(rb.est_total_cost ?? 0).toFixed(2)}（佣金 ¥{(rb.est_commission ?? 0).toFixed(2)} + 印花税 ¥{(rb.est_stamp_duty ?? 0).toFixed(2)}）
                          </span>
                          <Button size="small" type="primary" onClick={() => openExecPaperModal(r)}>
                            模拟盘一键跟单
                          </Button>
                        </div>
                        <Table<RebalanceOrder>
                          size="small"
                          rowKey={(o) => `${o.side}-${o.instrument_id}`}
                          pagination={false}
                          dataSource={rb.orders}
                          columns={[
                            {
                              title: '方向',
                              dataIndex: 'side',
                              width: 70,
                              render: (s: 'BUY' | 'SELL') => (
                                <Tag color={s === 'BUY' ? 'green' : 'orange'}>{s === 'BUY' ? '买入' : '卖出'}</Tag>
                              ),
                            },
                            {
                              title: '标的',
                              render: (_, o) => (
                                <span>
                                  <strong>{o.instrument_id.replace(/^CN:(SH|SZ|BJ):/, '')}</strong> {o.name}
                                  {o.industry && o.industry !== 'UNKNOWN' ? <Tag style={{ marginLeft: 6 }}>{o.industry}</Tag> : null}
                                </span>
                              ),
                            },
                            { title: '收盘价', dataIndex: 'close', width: 90, render: (v) => (v != null ? `¥${Number(v).toFixed(2)}` : '—') },
                            { title: '现持仓', dataIndex: 'current_qty', width: 90, render: (v) => `${Number(v).toLocaleString()}股` },
                            { title: '目标持仓', dataIndex: 'target_qty', width: 95, render: (v) => `${Number(v).toLocaleString()}股` },
                            {
                              title: '建议买卖',
                              dataIndex: 'delta_qty',
                              width: 100,
                              render: (v) => `${Number(v) > 0 ? '+' : ''}${Number(v).toLocaleString()}股`,
                            },
                            { title: '目标权重', dataIndex: 'target_weight', width: 90, render: (v) => `${(Number(v) * 100).toFixed(1)}%` },
                            { title: '预估金额', dataIndex: 'notional', width: 110, render: (v) => `¥${(Number(v) / 10000).toFixed(2)}万` },
                            { title: '预估费用', dataIndex: 'est_cost', width: 90, render: (v) => `¥${Number(v).toFixed(2)}` },
                            {
                              title: '排雷提示',
                              width: 170,
                              render: (_, o) =>
                                o.risk_flags?.tags?.length ? (
                                  <Space size={4} wrap>
                                    {o.risk_flags.tags.map((tg) => (
                                      <Tag key={tg} color={o.risk_flags?.level === 'high' ? 'red' : 'gold'}>
                                        ⚠ {tg}
                                      </Tag>
                                    ))}
                                  </Space>
                                ) : (
                                  <Tag color="green">无红旗</Tag>
                                ),
                            },
                          ]}
                        />
                      </>
                    ) : null}
                  </div>
                )
              },
            }}
            columns={[
              { title: '基准收盘日', dataIndex: 'as_of', width: 110 },
              {
                title: '口径',
                width: 150,
                render: (_, r) => (
                  <Space size={4} wrap>
                    <Tag color={r.top_n_source === 'override' ? 'orange' : undefined}>
                      top {r.top_n}{r.top_n_source === 'override' ? ' · 覆盖' : ''}
                    </Tag>
                    {r.strategy_ordinal != null && <Tag>v{r.strategy_ordinal}</Tag>}
                    {r.hold_days != null && <Tag>hold {r.hold_days}</Tag>}
                    {r.hold_reuse ? <Tag color="gold">持有期沿用</Tag> : null}
                  </Space>
                ),
              },
              {
                title: '策略名称',
                render: (_, r) => {
                  const brief = r.ai_brief ?? r.rebalance_plan?.ai_brief
                  return (
                    <Space size={6} wrap>
                      <span>{r.strategy_name}</span>
                      <Tag>{r.strategy_kind}</Tag>
                      {brief && (
                        <Tag color={brief.mode === 'deepseek_live' ? 'purple' : 'geekblue'}>
                          {brief.mode === 'deepseek_live' ? 'DeepSeek 简评' : '规则简评'}
                        </Tag>
                      )}
                    </Space>
                  )
                },
              },
              {
                title: 'Top 入选标的 (PIT 零前瞻)',
                render: (_, r) => (
                  <Space size={[4, 4]} wrap>
                    {(r.signals ?? []).slice(0, 6).map((s) => (
                      <Tag key={s.instrument_id} color="blue">
                        {s.instrument_id.replace(/^CN:(SH|SZ|BJ):/, '')} {s.name}
                        {s.industry && s.industry !== 'UNKNOWN' ? ` [${s.industry}]` : ''}
                        {s.roe != null ? ` · ROE ${(s.roe * 100).toFixed(1)}%` : ''}
                        {s.pe_ttm != null ? ` · PE ${s.pe_ttm.toFixed(1)}` : ''}
                      </Tag>
                    ))}
                    {(r.signals ?? []).length === 0 && <span className="qa-dim">无满足条件标的</span>}
                  </Space>
                ),
              },
              {
                title: '调仓清单与预估成本',
                width: 220,
                render: (_, r) => {
                  const rb = r.rebalance_plan
                  if (rb?.orders?.length) {
                    return (
                      <Space size={4} wrap>
                        {(rb.buy_orders ?? 0) > 0 && <Tag color="green">买 {rb.buy_orders} 笔</Tag>}
                        {(rb.sell_orders ?? 0) > 0 && <Tag color="orange">卖 {rb.sell_orders} 笔</Tag>}
                        <Tag>换手 {(rb.turnover_pct ?? 0).toFixed(1)}%</Tag>
                        <Tag>费 ¥{(rb.est_total_cost ?? 0).toFixed(0)}</Tag>
                      </Space>
                    )
                  }
                  return (
                    <Space size={4} wrap>
                      {r.added?.length > 0 && <Tag color="green">+{r.added.length} 新入选</Tag>}
                      {r.dropped?.length > 0 && <Tag color="orange">-{r.dropped.length} 移出</Tag>}
                      {!r.added?.length && !r.dropped?.length && <span className="qa-dim">首次/无变动</span>}
                    </Space>
                  )
                },
              },
              {
                title: 'Webhook 推送',
                width: 150,
                render: (_, r) => {
                  const wh = r.webhook_results ?? []
                  if (!wh.length) return <span className="qa-dim">未配置启用的通道</span>
                  const okCount = wh.filter((w) => w.ok).length
                  return (
                    <Tag color={okCount === wh.length ? 'green' : 'red'}>
                      {okCount}/{wh.length} 送达
                    </Tag>
                  )
                },
              },
              {
                title: '生成时间',
                dataIndex: 'created_at',
                width: 170,
                render: (v: string | null) => fmtCnTime(v),
              },
            ]}
          />
        </Loadable>
      </Panel>
      <Modal
        title={execDigest ? `模拟盘一键跟单 · ${execDigest.strategy_name} (${execDigest.as_of})` : '模拟盘一键跟单'}
        open={Boolean(execDigest)}
        confirmLoading={executingPaper}
        okText="确认提交挂单"
        okButtonProps={{ disabled: !execAccountId }}
        onOk={() => void submitExecPaper()}
        onCancel={() => setExecDigest(null)}
      >
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          <div className="qa-small">
            将本条调仓清单中的 {execDigest?.rebalance_plan?.orders?.length ?? 0} 笔买卖单按「先卖后买、±1%限价滑点、幂等去重」提交至目标模拟盘；不在该模拟盘快照股票池或资金/可卖不足的订单将自动跳过并返回原因。
          </div>
          <div>
            <div className="qa-small" style={{ marginBottom: 4 }}>目标模拟盘账户</div>
            <Select
              style={{ width: '100%' }}
              placeholder="请选择模拟盘账户"
              value={execAccountId || undefined}
              onChange={(v) => setExecAccountId(v)}
              options={(accounts.data?.items ?? []).map((a) => ({ label: a.name, value: a.id }))}
            />
          </div>
          <Space>
            <Switch checked={execAdvance} onChange={setExecAdvance} />
            <span className="qa-small">下单后自动推进 1 个交易日触发撮合成交（周报即时更新）</span>
          </Space>
        </Space>
      </Modal>
    </>
  )
}

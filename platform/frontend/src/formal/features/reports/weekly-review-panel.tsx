import { useState } from 'react'
import { Alert, Button, Space, Switch, Table, Tag } from 'antd'
import { Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { Loadable, Panel, useLoad } from '../../kit'

type WeeklyReviewAccount = {
  account_id: string
  account_name: string
  period_start: string
  period_end: string
  equity: number
  position_ratio_pct: number
  week_return_pct: number
  cum_return_pct: number
  drawdown_pct: number
  alpha_pct: number | null
  top_contributors: { instrument_id: string; name: string; period_return_pct: number }[]
  bottom_contributors: { instrument_id: string; name: string; period_return_pct: number }[]
  sector_exposure: { industry: string; weight_pct: number }[]
}

type WeeklyAiCommentary = {
  mode: 'deepseek_live' | 'offline_fallback' | string
  headline: string
  highlights?: string[]
  next_week_focus?: string[]
  cost_cny?: number
  fallback_reason?: string
}

type WeeklyReviewReport = {
  generated_at: string
  lookback_sessions: number
  benchmark_code: string
  account_count: number
  accounts: WeeklyReviewAccount[]
  ai_commentary?: WeeklyAiCommentary | null
}

export function WeeklyReviewPanel() {
  const { api, onExpired } = useFormal()
  const weekly = useLoad<WeeklyReviewReport>('reports/weekly-review/preview', 'strategies.read')
  const [runningWeekly, setRunningWeekly] = useState(false)
  const [weeklyIncludeAi, setWeeklyIncludeAi] = useState(true)
  const [previewingWeeklyAi, setPreviewingWeeklyAi] = useState(false)
  const [weeklyAiCommentary, setWeeklyAiCommentary] = useState<WeeklyAiCommentary | null>(null)
  const [notice, setNotice] = useState<string>()
  const [error, setError] = useState(false)

  async function previewWeeklyAi() {
    setPreviewingWeeklyAi(true)
    setNotice(undefined)
    setError(false)
    try {
      const res = await api<WeeklyReviewReport>(
        'reports/weekly-review/preview?lookback_sessions=5&benchmark_code=000300&include_ai_summary=true',
      )
      weekly.setData(res)
      if (res.ai_commentary) setWeeklyAiCommentary(res.ai_commentary)
      const modeLabel = res.ai_commentary?.mode === 'deepseek_live' ? 'DeepSeek 实时点评' : '规则摘要（未调用 AI）'
      const costPart =
        res.ai_commentary?.cost_cny != null ? `（费用 ¥${Number(res.ai_commentary.cost_cny).toFixed(4)}）` : ''
      setNotice(`周度复盘 AI 预览已生成：${modeLabel}${costPart}`)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setPreviewingWeeklyAi(false)
    }
  }

  async function triggerWeeklyReview() {
    setRunningWeekly(true)
    setNotice(undefined)
    setError(false)
    try {
      const res = await api<{
        account_count: number
        webhook_results: { ok: boolean }[]
        ai_commentary?: WeeklyAiCommentary | null
      }>(
        'reports/weekly-review/run',
        { lookback_sessions: 5, benchmark_code: '000300', push_webhook: true, include_ai_summary: weeklyIncludeAi },
        undefined,
        'POST',
      )
      const whOk = (res.webhook_results ?? []).filter((w) => w.ok).length
      if (res.ai_commentary) setWeeklyAiCommentary(res.ai_commentary)
      const aiNote = res.ai_commentary
        ? `，已附带 ${res.ai_commentary.mode === 'deepseek_live' ? 'DeepSeek AI 点评' : '规则摘要'}`
        : ''
      setNotice(`模拟盘周度复盘生成完成（覆盖 ${res.account_count} 个账户，Webhook 推送成功 ${whOk} 次${aiNote}）`)
      weekly.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setRunningWeekly(false)
    }
  }

  const ai = weeklyAiCommentary ?? weekly.data?.ai_commentary ?? null

  return (
    <Panel
      title="模拟盘周度复盘与归因预览（每周五自动推送）"
      testId="weekly-review-panel"
      extra={
        <Space size={8} wrap>
          <Link to="/tasks/schedules">定时调度</Link>
          <Button size="small" loading={previewingWeeklyAi} onClick={() => void previewWeeklyAi()}>
            AI 复盘预览
          </Button>
          <Space size={4}>
            <Switch size="small" checked={weeklyIncludeAi} onChange={setWeeklyIncludeAi} />
            <span className="qa-small">含 AI 点评</span>
          </Space>
          <Button type="primary" size="small" loading={runningWeekly} onClick={() => void triggerWeeklyReview()}>
            立即推送周度复盘
          </Button>
        </Space>
      }
    >
      {error && <Alert type="error" showIcon message="周度复盘生成失败，请稍后重试。" style={{ marginBottom: 12 }} />}
      {notice && <Alert type="success" showIcon message={notice} style={{ marginBottom: 12 }} />}
      {ai && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message={
            <Space size={6} wrap>
              <strong>AI 周度复盘点评</strong>
              <Tag color={ai.mode === 'deepseek_live' ? 'purple' : 'default'}>
                {ai.mode === 'deepseek_live' ? 'DeepSeek 实时' : '规则摘要（未调用 AI）'}
              </Tag>
              {ai.cost_cny != null && (
                <span className="qa-dim qa-small">费用 ¥{Number(ai.cost_cny).toFixed(4)}</span>
              )}
              <span>{ai.headline}</span>
            </Space>
          }
          description={
            <div className="qa-small">
              {(ai.highlights ?? []).length > 0 && (
                <div style={{ marginBottom: 4 }}>
                  <strong>本周要点：</strong>
                  {(ai.highlights ?? []).join('；')}
                </div>
              )}
              {(ai.next_week_focus ?? []).length > 0 && (
                <div className="qa-dim">
                  <strong>下周关注：</strong>
                  {(ai.next_week_focus ?? []).join('；')}
                </div>
              )}
            </div>
          }
        />
      )}
      <Loadable {...weekly}>
        <Table<WeeklyReviewAccount>
          size="small"
          rowKey="account_id"
          pagination={false}
          dataSource={weekly.data?.accounts ?? []}
          columns={[
            { title: '模拟盘账户', dataIndex: 'account_name', width: 200 },
            { title: '周期', render: (_, a) => `${a.period_start} ~ ${a.period_end}`, width: 190 },
            { title: '当前净值', dataIndex: 'equity', width: 110, render: (v: number) => `¥${(v / 10000).toFixed(2)}万` },
            {
              title: '本周收益',
              dataIndex: 'week_return_pct',
              width: 95,
              render: (v: number) => <Tag color={v >= 0 ? 'green' : 'red'}>{v >= 0 ? '+' : ''}{v.toFixed(2)}%</Tag>,
            },
            {
              title: '超额(沪深300)',
              dataIndex: 'alpha_pct',
              width: 110,
              render: (v: number | null) =>
                v != null ? <Tag color={v >= 0 ? 'blue' : 'orange'}>{v >= 0 ? '+' : ''}{v.toFixed(2)}%</Tag> : '—',
            },
            { title: '累计收益', dataIndex: 'cum_return_pct', width: 95, render: (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(2)}%` },
            { title: '回撤 / 仓位', width: 130, render: (_, a) => `${a.drawdown_pct.toFixed(2)}% / ${a.position_ratio_pct.toFixed(0)}%` },
            {
              title: '贡献 Top & 行业暴露',
              render: (_, a) => (
                <Space size={4} wrap>
                  {(a.top_contributors ?? []).slice(0, 2).map((c) => (
                    <Tag key={c.instrument_id} color="green">
                      +{c.instrument_id.replace(/^CN:(SH|SZ|BJ):/, '')} {c.name} ({c.period_return_pct >= 0 ? '+' : ''}{c.period_return_pct.toFixed(1)}%)
                    </Tag>
                  ))}
                  {(a.sector_exposure ?? []).slice(0, 2).map((s) => (
                    <Tag key={s.industry}>{s.industry} {s.weight_pct.toFixed(0)}%</Tag>
                  ))}
                </Space>
              ),
            },
          ]}
        />
      </Loadable>
    </Panel>
  )
}

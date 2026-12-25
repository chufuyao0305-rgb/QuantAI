import { useState } from 'react'
import { Alert, Button, Input, Modal, Select, Space, Switch, Table, Tag } from 'antd'
import { ThunderboltOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { fmtCnTime } from '../shared'

type ScheduleKind =
  | 'market_lake_sync'
  | 'benchmark_sync'
  | 'daily_signal_push'
  | 'news_import'
  | 'alert_evaluate'
  | 'intraday_monitor'
  | 'weekly_review'
type RiskFlags = {
  level: 'high' | 'medium' | string
  tags: string[]
  headlines?: string[]
}
type MarketTiming = {
  model: string
  rebalance_freq: string
  anchor_date: string
  target_position_pct: number
  cash_buffer_ratio: number
  raw_anchored_position_pct: number
  spot_position_pct: number
  min_floor_pct: number
  max_cap_pct: number
  floor_triggered: boolean
  cap_triggered: boolean
  slow_trend_pct: number
  pe_5y_pct: number
  valuation_zone: string
  valuation_label: string
  rationale: string
}
type MarketRegime = {
  as_of: string
  regime: string
  label: string
  score: number
  breadth: {
    active_count: number
    advancers: number
    decliners: number
    adv_ratio_pct: number
    turnover_yi: number
    avg_return_20_pct: number
  }
  top_sectors: { industry: string; avg_return_1_pct: number }[]
  bottom_sectors: { industry: string; avg_return_1_pct: number }[]
  summary: string
  timing?: MarketTiming | null
}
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
type IntradayLog = {
  id: string
  trade_date: string | null
  instrument_id: string
  event_kind: string
  name: string
  industry: string
  price: number | null
  change_pct: number | null
  threshold: number | null
  webhook_ok: boolean
  triggered_at: string | null
}
type PriceRuleRow = { code: string; stopLoss: string; takeProfit: string }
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
  signals: SignalItem[]
  added: string[]
  dropped: string[]
  rebalance_plan?: RebalancePlan
  ai_brief?: DailyAiBrief | null
  webhook_results: { webhook_id: string; name?: string; channel: string; ok: boolean; detail: string }[]
  created_at: string | null
}
type Schedule = {
  kind: ScheduleKind
  days: number
  enabled: boolean
  utc_minute: number
  iso_weekday: number
  params: Record<string, unknown>
  last_run_at: string | null
  next_run_at: string | null
  last_outcome: string | null
}

function scheduleTime(minutes: number) {
  return [Math.floor(minutes / 60), minutes % 60].map((value) => String(value).padStart(2, '0')).join(':')
}

function scheduleKey(row: Schedule) {
  return row.kind + ':' + row.days
}

export function TaskSchedulesPage() {
  const { t: tn } = useTranslation('translation')
  const { t, i18n } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const schedules = useLoad<{ items: Schedule[] }>('task-schedules', 'audit.summary')
  const accounts = useLoad<{ items: { id: string; name: string; integrity_valid: boolean }[] }>('paper-accounts', 'paper.manage')
  const digests = useLoad<{ items: SignalDigest[] }>('signals/daily?limit=10', 'strategies.read')
  const regime = useLoad<MarketRegime>('market/regime', 'market.read')
  const weekly = useLoad<WeeklyReviewReport>('reports/weekly-review/preview', 'strategies.read')
  const intradayLogs = useLoad<{ items: IntradayLog[] }>('signals/intraday/logs?limit=30', 'strategies.read')
  const [saving, setSaving] = useState<string>()
  const [runningSignals, setRunningSignals] = useState(false)
  const [dailyIncludeAi, setDailyIncludeAi] = useState(true)
  const [scanningIntraday, setScanningIntraday] = useState(false)
  const [runningWeekly, setRunningWeekly] = useState(false)
  const [weeklyIncludeAi, setWeeklyIncludeAi] = useState(true)
  const [previewingWeeklyAi, setPreviewingWeeklyAi] = useState(false)
  const [weeklyAiCommentary, setWeeklyAiCommentary] = useState<WeeklyAiCommentary | null>(null)
  const [priceModalRow, setPriceModalRow] = useState<Schedule | null>(null)
  const [priceRules, setPriceRules] = useState<PriceRuleRow[]>([])
  const [execDigest, setExecDigest] = useState<SignalDigest | null>(null)
  const [execAccountId, setExecAccountId] = useState<string>('')
  const [execAdvance, setExecAdvance] = useState(true)
  const [executingPaper, setExecutingPaper] = useState(false)
  const [signalNotice, setSignalNotice] = useState<string>()
  const [drafts, setDrafts] = useState<Record<string, Record<string, unknown>>>({})
  const [error, setError] = useState(false)
  const title = `${tn('nav.tasks')} · ${tn('nav.tasksSchedules')}`

  function openExecPaperModal(digest: SignalDigest) {
    setExecDigest(digest)
    const firstId = accounts.data?.items?.[0]?.id ?? ''
    setExecAccountId((prev) => prev || firstId)
  }

  async function submitExecPaper() {
    if (!execDigest || !execAccountId) return
    setExecutingPaper(true)
    setSignalNotice(undefined)
    try {
      const res = await api<{
        account_name: string
        submitted_count: number
        skipped_count: number
        step_task_id?: string | null
        skipped?: { instrument_id: string; reason: string }[]
      }>(`signals/daily/${execDigest.id}/execute-paper`, {
        method: 'POST',
        body: JSON.stringify({ account_id: execAccountId, advance_session: execAdvance, price_slippage_pct: 1.0 }),
      })
      const skipNote = res.skipped?.length
        ? `；跳过示例：${res.skipped.slice(0, 2).map((s) => `${s.instrument_id.replace(/^CN:(SH|SZ|BJ):/, '')}(${s.reason})`).join('、')}`
        : ''
      setSignalNotice(
        `模拟盘「${res.account_name}」跟单完成：已提交 ${res.submitted_count} 笔，跳过 ${res.skipped_count} 笔` +
          (res.step_task_id ? '，已触发推进 1 个交易日撮合成交' : '') +
          skipNote,
      )
      setExecDigest(null)
      weekly.reload()
    } catch (e) {
      if (e instanceof Error && e.message === '401') onExpired()
      else setError(true)
    } finally {
      setExecutingPaper(false)
    }
  }

  function openPriceRulesModal(row: Schedule) {
    const p = paramsOf(row)
    const sl = (p.stop_loss_prices as Record<string, number> | undefined) ?? {}
    const tp = (p.take_profit_prices as Record<string, number> | undefined) ?? {}
    const codes = Array.from(new Set([...Object.keys(sl), ...Object.keys(tp)])).sort()
    setPriceRules(
      codes.length > 0
        ? codes.map((c) => ({
            code: c,
            stopLoss: sl[c] != null ? String(sl[c]) : '',
            takeProfit: tp[c] != null ? String(tp[c]) : '',
          }))
        : [{ code: '', stopLoss: '', takeProfit: '' }],
    )
    setPriceModalRow(row)
  }

  async function importHoldingsToPriceRules() {
    try {
      const res = await api<{ items: { instrument_id: string; avg_cost: number }[] }>('signals/intraday/holdings')
      const imported = (res.items ?? []).map((h) => ({
        code: h.instrument_id,
        stopLoss: h.avg_cost > 0 ? (h.avg_cost * 0.92).toFixed(2) : '',
        takeProfit: h.avg_cost > 0 ? (h.avg_cost * 1.15).toFixed(2) : '',
      }))
      if (imported.length > 0) setPriceRules(imported)
    } catch (reason) {
      if (reason === 'expired') onExpired()
    }
  }

  async function savePriceRulesModal() {
    if (!priceModalRow) return
    const sl: Record<string, number> = {}
    const tp: Record<string, number> = {}
    for (const r of priceRules) {
      const code = r.code.trim().toUpperCase()
      if (!code) continue
      const sVal = Number(r.stopLoss)
      const tVal = Number(r.takeProfit)
      if (Number.isFinite(sVal) && sVal > 0) sl[code] = sVal
      if (Number.isFinite(tVal) && tVal > 0) tp[code] = tVal
    }
    const base = { ...paramsOf(priceModalRow) }
    if (Object.keys(sl).length > 0) base.stop_loss_prices = sl
    else delete base.stop_loss_prices
    if (Object.keys(tp).length > 0) base.take_profit_prices = tp
    else delete base.take_profit_prices
    setPriceModalRow(null)
    await save(priceModalRow, { params: base })
  }

  async function previewWeeklyAi() {
    setPreviewingWeeklyAi(true)
    setSignalNotice(undefined)
    setError(false)
    try {
      const res = await api<WeeklyReviewReport>(
        'reports/weekly-review/preview?lookback_sessions=5&benchmark_code=000300&include_ai_summary=true',
      )
      weekly.setData(res)
      if (res.ai_commentary) setWeeklyAiCommentary(res.ai_commentary)
      const modeLabel = res.ai_commentary?.mode === 'deepseek_live' ? 'DeepSeek 实时点评' : '离线规则摘要'
      const costPart =
        res.ai_commentary?.cost_cny != null ? `（费用 ¥${Number(res.ai_commentary.cost_cny).toFixed(4)}）` : ''
      setSignalNotice(`周度复盘 AI 预览已生成：${modeLabel}${costPart}`)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setPreviewingWeeklyAi(false)
    }
  }

  async function triggerWeeklyReview() {
    setRunningWeekly(true)
    setSignalNotice(undefined)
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
      setSignalNotice(`模拟盘周度复盘生成完成（覆盖 ${res.account_count} 个账户，Webhook 推送成功 ${whOk} 次${aiNote}）`)
      weekly.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setRunningWeekly(false)
    }
  }

  async function triggerIntradayScan() {
    setScanningIntraday(true)
    setSignalNotice(undefined)
    setError(false)
    try {
      const res = await api<{
        status: string
        monitored_count: number
        quoted_count: number
        new_alerts: { instrument_id: string; name: string; event_kind: string; change_pct: number; price: number }[]
        triggered: { instrument_id: string }[]
        webhook_results: { ok: boolean }[]
      }>('signals/intraday/scan', {
        drop_pct: 4.0,
        surge_pct: 5.0,
        push_webhook: true,
        force: true,
      }, undefined, 'POST')
      const whOk = (res.webhook_results ?? []).filter((w) => w.ok).length
      if (res.new_alerts.length > 0) {
        const brief = res.new_alerts.slice(0, 3).map((a) => `${a.name}(${a.change_pct > 0 ? '+' : ''}${a.change_pct.toFixed(2)}%)`).join('、')
        setSignalNotice(`盘中扫描完成（盯盘 ${res.monitored_count} 只，行情 ${res.quoted_count ?? 0} 只）：新触发 ${res.new_alerts.length} 条异动（${brief}），Webhook 推送成功 ${whOk} 次。`)
      } else {
        setSignalNotice(`盘中扫描完成（盯盘 ${res.monitored_count} 只，实时行情 ${res.quoted_count ?? 0} 只）：当前无新增异动（当日累计异动 ${(res.triggered ?? []).length} 条）。`)
      }
      intradayLogs.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setScanningIntraday(false)
    }
  }

  async function triggerDailySignals() {
    setRunningSignals(true)
    setSignalNotice(undefined)
    try {
      const res = await api<{ count: number; digests: SignalDigest[] }>('signals/daily/run', {
        top_n: 10,
        universe_size: 200,
        run_deployments: true,
        push_webhook: true,
        include_ai_brief: dailyIncludeAi,
      }, undefined, 'POST')
      const liveAi = (res.digests ?? []).filter(
        (d) => (d.ai_brief ?? d.rebalance_plan?.ai_brief)?.mode === 'deepseek_live',
      ).length
      const aiPart = dailyIncludeAi
        ? liveAi > 0
          ? `（含 ${liveAi} 条 DeepSeek 盘后简评）`
          : '（已附带离线规则简评）'
        : ''
      setSignalNotice(`已生成 ${res.count} 份盘后 PIT 策略信号摘要${aiPart}，并完成启用的 Webhook 推送`)
      digests.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setRunningSignals(false)
    }
  }

  const scheduleLabel = (row: Schedule) => t('completion.schedule.' + row.kind)

  const outcomeLabel = (outcome: string | null) => {
    if (!outcome) return t('completion.outcome.none')
    if (outcome === 'not_submitted') return t('completion.outcome.not_submitted')
    const [state, ...rest] = outcome.split(':')
    if (state === 'submitted') {
      if (rest.length === 0) return t('completion.outcome.plain')
      const count = Number(rest[0])
      return rest[1] === 'RULE_LIMIT'
        ? t('completion.outcome.submittedLimit', { count })
        : t('completion.outcome.submitted', { count })
    }
    if (state === 'skipped') return t('completion.outcome.skipped_' + rest.join(':'), { defaultValue: outcome })
    if (state === 'failed') return t('completion.outcome.failed', { code: rest.join(':') })
    return outcome
  }

  const paramsOf = (row: Schedule) => drafts[scheduleKey(row)] ?? row.params

  async function save(
    row: Schedule,
    patch: { enabled?: boolean; utc_minute?: number; iso_weekday?: number; params?: Record<string, unknown> },
  ) {
    const key = scheduleKey(row)
    setSaving(key)
    setError(false)
    const params = patch.params ?? paramsOf(row)
    try {
      const body = {
        enabled: patch.enabled ?? row.enabled,
        utc_minute: patch.utc_minute ?? row.utc_minute,
        iso_weekday: patch.iso_weekday ?? row.iso_weekday,
        params,
      }
      schedules.setData(await api('task-schedules/by-kind/' + row.kind, body, undefined, 'PUT'))
      setDrafts((current) => {
        const next = { ...current }
        delete next[key]
        return next
      })
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setSaving(undefined)
    }
  }

  function setParam(row: Schedule, field: string, value: unknown) {
    const key = scheduleKey(row)
    setDrafts((current) => ({ ...current, [key]: { ...paramsOf(row), [field]: value } }))
  }

  return (
    <FormalPage title={title} desc={t('desc.taskSchedules')} status="live">
      <Guard perm="audit.summary">
        <KpiRow>
          <KpiCard label={tn('tasks.enabled')} value={schedules.data?.items.filter((row) => row.enabled).length ?? '—'} />
          {regime.data && (
            <>
              <KpiCard label="大盘景气度" value={`${regime.data.label} (${regime.data.score.toFixed(0)}/100)`} />
              {regime.data.timing && (
                <KpiCard
                  label="慢变量择时仓位 (周频)"
                  value={`${regime.data.timing.target_position_pct.toFixed(0)}%`}
                />
              )}
              <KpiCard
                label="涨跌家数 / 成交额"
                value={`${regime.data.breadth.advancers}↑ ${regime.data.breadth.decliners}↓ · ¥${regime.data.breadth.turnover_yi.toFixed(0)}亿`}
              />
            </>
          )}
        </KpiRow>
        {regime.data && (
          <Alert
            type={regime.data.regime === 'bull' ? 'success' : regime.data.regime === 'neutral' ? 'info' : 'warning'}
            showIcon
            style={{ marginBottom: 12 }}
            message={`大盘风向标（${regime.data.as_of}）：${regime.data.summary}`}
            description={
              regime.data.timing
                ? `慢变量择时（${regime.data.timing.model}，周频锚定）：${regime.data.timing.rationale}`
                : undefined
            }
          />
        )}
        <Alert type="info" showIcon message={t('ui.prefTimezoneNote')} />
        {error && <Alert type="error" showIcon message={t('completion.scheduleError')} />}
        <Panel
          title={title}
          testId="task-schedule-list"
          extra={
            <Space>
              <Button size="small" loading={scanningIntraday} onClick={() => void triggerIntradayScan()}>
                立即盘中扫描
              </Button>
              <Link to="/tasks">{tn('nav.tasks')}</Link>
            </Space>
          }
        >
          <Loadable {...schedules}>
            <Table<Schedule>
              size="small"
              rowKey={scheduleKey}
              pagination={false}
              dataSource={schedules.data?.items}
              columns={[
                { title: tn('tasks.scheduleName'), width: 200, render: (_, row) => scheduleLabel(row) },
                {
                  title: t('completion.scheduleParams'),
                  width: 320,
                  render: (_, row) => {
                    const params = paramsOf(row)
                    if (row.kind === 'news_import') {
                      const source = String(params.source ?? 'cls')
                      const perStock = source === 'cninfo' || source === 'eastmoney'
                      const isStream = source === 'cls' || source === 'wallstreetcn'
                      const onlyAShare = Boolean(params.only_a_share)
                      return (
                        <div>
                          <div className="formal-toolbar">
                            <Select
                              style={{ width: 155 }}
                              value={source}
                              disabled={saving !== undefined}
                              aria-label={t('completion.schedule.newsSource')}
                              onChange={(value) => {
                                const key = scheduleKey(row)
                                const next: Record<string, unknown> = { ...paramsOf(row), source: value }
                                if (value !== 'cninfo' && value !== 'eastmoney') delete next.code
                                if (value !== 'cls' && value !== 'wallstreetcn') delete next.only_a_share
                                setDrafts((current) => ({ ...current, [key]: next }))
                              }}
                              options={[
                                { value: 'watchlist_cninfo', label: '焦点股巨潮公告' },
                                { value: 'cls', label: '财联社电报' },
                                { value: 'wallstreetcn', label: '华尔街见闻' },
                                { value: 'cninfo', label: '巨潮单股公告' },
                                { value: 'eastmoney', label: '东财单股新闻' },
                              ]}
                            />
                            {perStock && (
                              <Input
                                style={{ width: 110 }}
                                placeholder="600519.SH"
                                disabled={saving !== undefined}
                                aria-label={t('completion.schedule.newsCode')}
                                value={String(params.code ?? '')}
                                onChange={(e) => setParam(row, 'code', e.target.value.trim().toUpperCase() || undefined)}
                              />
                            )}
                            <Input
                              style={{ width: 66 }}
                              type="number"
                              min={1}
                              max={50}
                              disabled={saving !== undefined}
                              aria-label={t('completion.schedule.newsLimit')}
                              value={Number(params.limit ?? 20)}
                              onChange={(e) => setParam(row, 'limit', Number(e.target.value) || 20)}
                            />
                            {isStream && (
                              <Space size={4}>
                                <Switch
                                  size="small"
                                  checked={onlyAShare}
                                  disabled={saving !== undefined}
                                  onChange={(checked) => setParam(row, 'only_a_share', checked)}
                                />
                                <span className="qa-small">仅A股</span>
                              </Space>
                            )}
                            <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>
                              {t('completion.scheduleSaveParams')}
                            </Button>
                          </div>
                          <div className="qa-dim qa-small">
                            {source === 'watchlist_cninfo'
                              ? '自动聚合模拟盘持仓、自选股与策略入选股拉取巨潮公告，发现监管/业绩/重组等高危重大公告自动推送 Webhook。'
                              : '入库时自动识别标题/摘要中的 A 股代码与简称并关联至个股与预警；勾选「仅A股」可过滤无关社会杂讯。'}
                          </div>
                        </div>
                      )
                    }
                    if (row.kind === 'alert_evaluate') {
                      const selected: string[] = Array.isArray(params.account_ids)
                        ? (params.account_ids as string[])
                        : typeof params.account_id === 'string'
                          ? [params.account_id]
                          : []
                      return (
                        <div>
                          <div className="formal-toolbar">
                            <Select
                              mode="multiple"
                              allowClear
                              style={{ minWidth: 260 }}
                              value={selected}
                              placeholder={t('completion.alertAccountPick')}
                              disabled={saving !== undefined}
                              aria-label={t('completion.alertAccount')}
                              onChange={(value: string[]) => setParam(row, 'account_ids', value)}
                              options={(accounts.data?.items ?? [])
                                .filter((item) => item.integrity_valid)
                                .map((item) => ({ value: item.id, label: item.name }))}
                            />
                            <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params: { account_ids: selected } })}>
                              {t('completion.scheduleSaveParams')}
                            </Button>
                          </div>
                          <div className="qa-dim qa-small">{t('completion.alertScheduleNote')}</div>
                        </div>
                      )
                    }
                    if (row.kind === 'daily_signal_push') {
                      const topN = Number(params.top_n ?? 10)
                      const usize = Number(params.universe_size ?? 300)
                      const pushWh = params.push_webhook !== false
                      const aiBrief = Boolean(params.include_ai_brief)
                      return (
                        <div className="formal-toolbar">
                          <span className="qa-small">Top</span>
                          <Input
                            style={{ width: 64 }}
                            type="number"
                            min={1}
                            max={50}
                            disabled={saving !== undefined}
                            aria-label="daily-signal-top-n"
                            value={topN}
                            onChange={(e) => setParam(row, 'top_n', Number(e.target.value) || 10)}
                          />
                          <span className="qa-small">池</span>
                          <Input
                            style={{ width: 78 }}
                            type="number"
                            min={30}
                            max={1500}
                            disabled={saving !== undefined}
                            aria-label="daily-signal-universe"
                            value={usize}
                            onChange={(e) => setParam(row, 'universe_size', Number(e.target.value) || 300)}
                          />
                          <Switch
                            size="small"
                            checked={pushWh}
                            disabled={saving !== undefined}
                            onChange={(v) => setParam(row, 'push_webhook', v)}
                          />
                          <span className="qa-small">Webhook</span>
                          <Switch
                            size="small"
                            checked={aiBrief}
                            disabled={saving !== undefined}
                            onChange={(v) => setParam(row, 'include_ai_brief', v)}
                          />
                          <span className="qa-small">AI简评</span>
                          <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>
                            {t('completion.scheduleSaveParams')}
                          </Button>
                        </div>
                      )
                    }
                    if (row.kind === 'intraday_monitor') {
                      const iv = Number(params.interval_minutes ?? 15)
                      const dropPct = Number(params.drop_pct ?? 4.0)
                      const surgePct = Number(params.surge_pct ?? 5.0)
                      const autoSl = params.auto_cost_stop_loss_pct != null ? Number(params.auto_cost_stop_loss_pct) : ''
                      const pushWh = params.push_webhook !== false
                      const slCount = Object.keys((params.stop_loss_prices as Record<string, number>) ?? {}).length
                      const tpCount = Object.keys((params.take_profit_prices as Record<string, number>) ?? {}).length
                      return (
                        <div>
                          <div className="formal-toolbar">
                            <span className="qa-small">间隔(分)</span>
                            <Input
                              style={{ width: 58 }}
                              type="number"
                              min={5}
                              max={60}
                              disabled={saving !== undefined}
                              aria-label="intraday-interval"
                              value={iv}
                              onChange={(e) => setParam(row, 'interval_minutes', Number(e.target.value) || 15)}
                            />
                            <span className="qa-small">跌%</span>
                            <Input
                              style={{ width: 58 }}
                              type="number"
                              step={0.5}
                              min={0.5}
                              max={20}
                              disabled={saving !== undefined}
                              aria-label="intraday-drop-pct"
                              value={dropPct}
                              onChange={(e) => setParam(row, 'drop_pct', Number(e.target.value) || 4.0)}
                            />
                            <span className="qa-small">涨%</span>
                            <Input
                              style={{ width: 58 }}
                              type="number"
                              step={0.5}
                              min={0.5}
                              max={20}
                              disabled={saving !== undefined}
                              aria-label="intraday-surge-pct"
                              value={surgePct}
                              onChange={(e) => setParam(row, 'surge_pct', Number(e.target.value) || 5.0)}
                            />
                            <span className="qa-small">成本止损%</span>
                            <Input
                              style={{ width: 62 }}
                              type="number"
                              step={1}
                              min={1}
                              max={30}
                              placeholder="如 8"
                              disabled={saving !== undefined}
                              aria-label="intraday-auto-cost-sl"
                              value={autoSl}
                              onChange={(e) => {
                                const v = Number(e.target.value)
                                setParam(row, 'auto_cost_stop_loss_pct', Number.isFinite(v) && v >= 1 ? v : null)
                              }}
                            />
                            <Switch
                              size="small"
                              checked={pushWh}
                              disabled={saving !== undefined}
                              onChange={(v) => setParam(row, 'push_webhook', v)}
                            />
                            <span className="qa-small">Webhook</span>
                            <Button size="small" disabled={saving !== undefined} onClick={() => openPriceRulesModal(row)}>
                              止损/止盈({slCount}/{tpCount})
                            </Button>
                            <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>
                              {t('completion.scheduleSaveParams')}
                            </Button>
                          </div>
                          <div className="qa-dim qa-small">
                            工作日 09:30-11:30 / 13:00-15:00 自动监控持仓+自选+策略入选股；填写「成本止损%」可自动按持仓均价套用动态止损线。
                          </div>
                        </div>
                      )
                    }
                    if (row.kind === 'weekly_review') {
                      const lb = Number(params.lookback_sessions ?? 5)
                      const bench = String(params.benchmark_code ?? '000300')
                      const pushWh = params.push_webhook !== false
                      const aiSummary = Boolean(params.include_ai_summary)
                      return (
                        <div className="formal-toolbar">
                          <span className="qa-small">回看交易日</span>
                          <Input
                            style={{ width: 62 }}
                            type="number"
                            min={1}
                            max={30}
                            disabled={saving !== undefined}
                            value={lb}
                            onChange={(e) => setParam(row, 'lookback_sessions', Number(e.target.value) || 5)}
                          />
                          <Select
                            size="small"
                            style={{ width: 110 }}
                            value={bench}
                            disabled={saving !== undefined}
                            onChange={(v) => setParam(row, 'benchmark_code', v)}
                            options={[
                              { value: '000300', label: '沪深300' },
                              { value: '000905', label: '中证500' },
                              { value: '000016', label: '上证50' },
                              { value: '000852', label: '中证1000' },
                            ]}
                          />
                          <Switch
                            size="small"
                            checked={pushWh}
                            disabled={saving !== undefined}
                            onChange={(v) => setParam(row, 'push_webhook', v)}
                          />
                          <span className="qa-small">Webhook</span>
                          <Switch
                            size="small"
                            checked={aiSummary}
                            disabled={saving !== undefined}
                            onChange={(v) => setParam(row, 'include_ai_summary', v)}
                          />
                          <span className="qa-small">AI点评</span>
                          <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>
                            {t('completion.scheduleSaveParams')}
                          </Button>
                        </div>
                      )
                    }
                    return <span className="qa-dim">—</span>
                  },
                },
                {
                  title: t('completion.lastOutcome'),
                  width: 240,
                  render: (_, row) => <span className="qa-small">{outcomeLabel(row.last_outcome)}</span>,
                },
                {
                  title: tn('tasks.cron'),
                  render: (_, row) =>
                    row.kind === 'intraday_monitor' ? (
                      <span className="qa-dim qa-small">盘中每 {Number(paramsOf(row).interval_minutes ?? 15)} 分钟</span>
                    ) : (
                      <Input
                        key={row.utc_minute}
                        type="time"
                        defaultValue={scheduleTime(row.utc_minute)}
                        aria-label={scheduleLabel(row) + ' UTC'}
                        disabled={saving !== undefined}
                        onBlur={(event) => {
                          const [hour, minute] = event.currentTarget.value.split(':').map(Number)
                          const time = hour * 60 + minute
                          if (Number.isInteger(time) && time !== row.utc_minute) void save(row, { utc_minute: time })
                          else event.currentTarget.value = scheduleTime(row.utc_minute)
                        }}
                      />
                    ),
                },
                {
                  title: t('completion.frequency'),
                  render: (_, row) => (
                    <Select
                      aria-label={t('completion.frequency') + ' · ' + scheduleLabel(row)}
                      value={row.iso_weekday}
                      disabled={saving !== undefined}
                      onChange={(weekday) => void save(row, { iso_weekday: weekday })}
                      options={[
                        { value: 0, label: t('completion.daily') },
                        ...Array.from({ length: 7 }, (_, index) => ({
                          value: index + 1,
                          label: new Intl.DateTimeFormat(i18n.language, { weekday: 'long', timeZone: 'UTC' }).format(
                            new Date(Date.UTC(2024, 0, index + 1)),
                          ),
                        })),
                      ]}
                    />
                  ),
                },
                { title: tn('tasks.timezone'), width: 70, render: () => 'UTC' },
                { title: tn('tasks.missedPolicy'), width: 100, render: () => tn('tasks.runOnce') },
                {
                  title: tn('tasks.lastRun'),
                  dataIndex: 'last_run_at',
                  width: 170,
                  render: (value: string | null) => fmtCnTime(value),
                },
                {
                  title: tn('tasks.nextRun'),
                  dataIndex: 'next_run_at',
                  width: 170,
                  render: (value: string | null) => fmtCnTime(value),
                },
                {
                  title: tn('tasks.enabled'),
                  width: 80,
                  render: (_, row) => (
                    <Switch
                      aria-label={scheduleLabel(row)}
                      checked={row.enabled}
                      loading={saving === scheduleKey(row)}
                      disabled={saving !== undefined}
                      onChange={(enabled) => void save(row, { enabled })}
                    />
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>

        <Panel
          title="盘后自动策略信号日报（PIT 数据湖 · Webhook 推送）"
          testId="daily-signal-digests"
          extra={
            <Space size={8}>
              <Link to="/alerts/notifications">配置 Webhook 通道</Link>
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
          {signalNotice && <Alert type="success" showIcon message={signalNotice} style={{ marginBottom: 12 }} />}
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
                                {brief.mode === 'deepseek_live' ? 'DeepSeek 实时' : '离线规则'}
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

        <Panel
          title="模拟盘周度复盘与归因预览（每周五自动推送）"
          testId="weekly-review-panel"
          extra={
            <Space size={8}>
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
          {(weeklyAiCommentary ?? weekly.data?.ai_commentary) && (() => {
            const ai = (weeklyAiCommentary ?? weekly.data?.ai_commentary)!
            return (
              <Alert
                type="info"
                showIcon
                style={{ marginBottom: 12 }}
                message={
                  <Space size={6} wrap>
                    <strong>AI 周度复盘点评</strong>
                    <Tag color={ai.mode === 'deepseek_live' ? 'purple' : 'default'}>
                      {ai.mode === 'deepseek_live' ? 'DeepSeek 实时' : '离线规则'}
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
            )
          })()}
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

        <Panel
          title="盘中异动触发日志（同日同类自动去重）"
          testId="intraday-logs-panel"
          extra={
            <Button size="small" onClick={() => intradayLogs.reload()}>
              刷新日志
            </Button>
          }
        >
          <Loadable {...intradayLogs}>
            <Table<IntradayLog>
              size="small"
              rowKey="id"
              pagination={{ pageSize: 8 }}
              dataSource={intradayLogs.data?.items ?? []}
              columns={[
                { title: '触发时间', dataIndex: 'triggered_at', width: 170, render: (v: string | null) => fmtCnTime(v) },
                {
                  title: '事件类型',
                  dataIndex: 'event_kind',
                  width: 110,
                  render: (k: string) => {
                    const map: Record<string, [string, string]> = {
                      stop_loss: ['red', '触及止损'],
                      take_profit: ['green', '触及止盈'],
                      drop: ['orange', '大幅下跌'],
                      surge: ['blue', '强势拉升'],
                    }
                    const [col, txt] = map[k] ?? ['default', k]
                    return <Tag color={col}>{txt}</Tag>
                  },
                },
                {
                  title: '标的',
                  render: (_, r) => (
                    <span>
                      <strong>{r.instrument_id.replace(/^CN:(SH|SZ|BJ):/, '')}</strong> {r.name}
                      {r.industry ? <Tag style={{ marginLeft: 6 }}>{r.industry}</Tag> : null}
                    </span>
                  ),
                },
                { title: '触发价', dataIndex: 'price', width: 90, render: (v: number | null) => (v != null ? `¥${v.toFixed(2)}` : '—') },
                {
                  title: '涨跌幅',
                  dataIndex: 'change_pct',
                  width: 90,
                  render: (v: number | null) => (v != null ? `${v >= 0 ? '+' : ''}${v.toFixed(2)}%` : '—'),
                },
                { title: '阈值', dataIndex: 'threshold', width: 90, render: (v: number | null) => (v != null ? `${v}` : '—') },
                {
                  title: '推送状态',
                  dataIndex: 'webhook_ok',
                  width: 95,
                  render: (ok: boolean) => <Tag color={ok ? 'green' : 'default'}>{ok ? '已送达' : '未推送'}</Tag>,
                },
              ]}
            />
          </Loadable>
        </Panel>

        <Modal
          title="个股止损 / 止盈价配置（盘中实时触发企微提醒）"
          open={priceModalRow !== null}
          onCancel={() => setPriceModalRow(null)}
          onOk={() => void savePriceRulesModal()}
          okText="保存并生效"
          width={640}
        >
          <div style={{ marginBottom: 10 }}>
            <Space>
              <Button size="small" onClick={() => void importHoldingsToPriceRules()}>
                从模拟盘持仓导入（默认 -8% 止损 / +15% 止盈）
              </Button>
              <Button
                size="small"
                onClick={() => setPriceRules((prev) => [...prev, { code: '', stopLoss: '', takeProfit: '' }])}
              >
                + 新增一行
              </Button>
            </Space>
          </div>
          {priceRules.map((item, idx) => (
            <Space key={idx} style={{ display: 'flex', marginBottom: 8 }}>
              <Input
                style={{ width: 170 }}
                placeholder="如 CN:SH:600519 或 600519.SH"
                value={item.code}
                onChange={(e) =>
                  setPriceRules((prev) => prev.map((r, i) => (i === idx ? { ...r, code: e.target.value } : r)))
                }
              />
              <Input
                style={{ width: 130 }}
                type="number"
                step={0.01}
                placeholder="止损价(¥)"
                value={item.stopLoss}
                onChange={(e) =>
                  setPriceRules((prev) => prev.map((r, i) => (i === idx ? { ...r, stopLoss: e.target.value } : r)))
                }
              />
              <Input
                style={{ width: 130 }}
                type="number"
                step={0.01}
                placeholder="止盈价(¥)"
                value={item.takeProfit}
                onChange={(e) =>
                  setPriceRules((prev) => prev.map((r, i) => (i === idx ? { ...r, takeProfit: e.target.value } : r)))
                }
              />
              <Button
                size="small"
                danger
                onClick={() => setPriceRules((prev) => prev.filter((_, i) => i !== idx))}
              >
                删除
              </Button>
            </Space>
          ))}
        </Modal>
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
      </Guard>
    </FormalPage>
  )
}

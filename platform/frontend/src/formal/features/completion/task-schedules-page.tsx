import { useState } from 'react'
import { Alert, Button, Input, Modal, Select, Space, Switch, Table } from 'antd'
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
  | 'news_stream'
  | 'alert_evaluate'
  | 'intraday_monitor'
  | 'weekly_review'

type PriceRuleRow = { code: string; stopLoss: string; takeProfit: string }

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

function scheduleTimeCst(minutes: number) {
  return scheduleTime((minutes + 8 * 60) % (24 * 60))
}

function scheduleKey(row: Schedule) {
  return row.kind + ':' + row.days
}

const HALF_HOURS = Array.from({ length: 48 }, (_, index) => scheduleTime(index * 30))

function newsTimes(params: Record<string, unknown>) {
  return Array.isArray(params.times_cst) ? (params.times_cst as string[]) : []
}

export function TaskSchedulesPage() {
  const { t: tn } = useTranslation('translation')
  const { t, i18n } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const schedules = useLoad<{ items: Schedule[] }>('task-schedules', 'audit.summary')
  const accounts = useLoad<{ items: { id: string; name: string; integrity_valid: boolean }[] }>('paper-accounts', 'paper.manage')
  const [saving, setSaving] = useState<string>()
  const [priceModalRow, setPriceModalRow] = useState<Schedule | null>(null)
  const [priceRules, setPriceRules] = useState<PriceRuleRow[]>([])
  const [drafts, setDrafts] = useState<Record<string, Record<string, unknown>>>({})
  const [error, setError] = useState(false)
  const title = `${tn('nav.tasks')} · ${tn('nav.tasksSchedules')}`

  const items = schedules.data?.items ?? []
  const enabledCount = items.filter((row) => row.enabled).length

  const scheduleLabel = (row: Schedule) => t('completion.schedule.' + row.kind)

  const outcomeLabel = (row: Schedule) => {
    const outcome = row.last_outcome
    if (!outcome) return t('completion.outcome.none')
    if (outcome === 'not_submitted') return t('completion.outcome.not_submitted')
    const [state, ...rest] = outcome.split(':')
    if (row.kind === 'news_import' && state === 'submitted' && rest.length > 0) {
      const count = Number(rest[0])
      return rest[1] === 'FOCUS_LIMIT'
        ? t('completion.outcome.newsSubmittedLimit', { count, total: Number(rest[2]) })
        : t('completion.outcome.newsSubmitted', { count })
    }
    if (row.kind === 'news_import' && state === 'failed') return t('completion.outcome.newsFailed', { code: rest.join(':') })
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

  return (
    <FormalPage title={title} desc={t('desc.taskSchedules')} status="live">
      <Guard perm="audit.summary">
        <KpiRow>
          <KpiCard label={t('ui.scheduleCount')} value={schedules.data ? items.length : '—'} />
          <KpiCard label={tn('tasks.enabled')} value={schedules.data ? enabledCount : '—'} />
          <KpiCard label={t('ui.disabled')} value={schedules.data ? items.length - enabledCount : '—'} />
        </KpiRow>
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message={t('ui.prefTimezoneNote')}
          description="触发时间下方已附带北京时间（UTC+8）换算；盘中盯盘仅在工作日 09:30-11:30 / 13:00-15:00 触发，漏跑窗口最多补跑一次。"
        />
        {error && <Alert type="error" showIcon message={t('completion.scheduleError')} style={{ marginBottom: 12 }} />}
        <Panel
          title={title}
          testId="task-schedule-list"
          extra={
            <Space>
              <Link to="/tasks" className="qa-link">
                {tn('nav.tasks')}
              </Link>
            </Space>
          }
        >
          <Loadable {...schedules}>
            <Table<Schedule>
              size="small"
              rowKey={scheduleKey}
              pagination={false}
              scroll={{ x: 1180 }}
              dataSource={schedules.data?.items}
              columns={[
                { title: tn('tasks.scheduleName'), width: 155, render: (_, row) => scheduleLabel(row) },
                {
                  title: t('completion.scheduleParams'),
                  width: 300,
                  render: (_, row) => {
                    const params = paramsOf(row)
                    if (row.kind === 'news_import') {
                      const times = newsTimes(params)
                      return (
                        <div>
                          <div className="formal-toolbar">
                            <Select
                              mode="multiple"
                              style={{ minWidth: 200 }}
                              value={times}
                              maxCount={8}
                              disabled={saving !== undefined}
                              aria-label={t('completion.schedule.newsTimes')}
                              placeholder={t('completion.schedule.newsTimes')}
                              onChange={(value: string[]) => setParam(row, 'times_cst', [...value].sort())}
                              options={HALF_HOURS.map((value) => ({ value, label: value }))}
                            />
                            <span className="qa-small">{t('completion.schedule.newsMaxStocks')}</span>
                            <Input
                              style={{ width: 58 }}
                              type="number"
                              min={1}
                              max={50}
                              disabled={saving !== undefined}
                              aria-label={t('completion.schedule.newsMaxStocks')}
                              value={Number(params.max_stocks ?? 30)}
                              onChange={(e) => setParam(row, 'max_stocks', Number(e.target.value) || 30)}
                            />
                            <span className="qa-small">{t('completion.schedule.newsPerStock')}</span>
                            <Input
                              style={{ width: 58 }}
                              type="number"
                              min={5}
                              max={50}
                              disabled={saving !== undefined}
                              aria-label={t('completion.schedule.newsPerStock')}
                              value={Number(params.per_stock ?? 20)}
                              onChange={(e) => setParam(row, 'per_stock', Number(e.target.value) || 20)}
                            />
                            <Button
                              size="small"
                              disabled={saving !== undefined || times.length === 0}
                              onClick={() => void save(row, { params })}
                            >
                              {t('completion.scheduleSaveParams')}
                            </Button>
                          </div>
                          <div className="qa-dim qa-small">{t('completion.schedule.newsImportNote')}</div>
                        </div>
                      )
                    }
                    if (row.kind === 'news_stream') {
                      const sources = Array.isArray(params.sources) ? (params.sources as string[]) : ['cls', 'wallstreetcn']
                      return (
                        <div>
                          <div className="formal-toolbar">
                            <Select
                              mode="multiple"
                              style={{ minWidth: 190 }}
                              value={sources}
                              disabled={saving !== undefined}
                              aria-label={t('completion.schedule.newsSource') + ' · news_stream'}
                              onChange={(value: string[]) => setParam(row, 'sources', value)}
                              options={[
                                { value: 'cls', label: t('news.source.cls') },
                                { value: 'wallstreetcn', label: t('news.source.wallstreetcn') },
                              ]}
                            />
                            <span className="qa-small">间隔(分)</span>
                            <Input
                              style={{ width: 58 }}
                              type="number"
                              min={5}
                              max={60}
                              disabled={saving !== undefined}
                              aria-label="news-stream-interval"
                              value={Number(params.interval_minutes ?? 10)}
                              onChange={(e) => setParam(row, 'interval_minutes', Number(e.target.value) || 10)}
                            />
                            <Input
                              style={{ width: 62 }}
                              type="number"
                              min={10}
                              max={50}
                              disabled={saving !== undefined}
                              aria-label="news-stream-limit"
                              value={Number(params.limit ?? 50)}
                              onChange={(e) => setParam(row, 'limit', Number(e.target.value) || 50)}
                            />
                            <Switch
                              size="small"
                              checked={Boolean(params.only_a_share)}
                              disabled={saving !== undefined}
                              onChange={(checked) => setParam(row, 'only_a_share', checked)}
                            />
                            <span className="qa-small">仅A股</span>
                            <Button
                              size="small"
                              disabled={saving !== undefined || sources.length === 0}
                              onClick={() => void save(row, { params })}
                            >
                              {t('completion.scheduleSaveParams')}
                            </Button>
                          </div>
                          <div className="qa-dim qa-small">
                            全天按间隔抓取所选快讯源最新条目（每源一个导入任务），跨来源近似去重后入库；失败不自动重试，下个周期再抓。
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
                            <Button
                              size="small"
                              disabled={saving !== undefined}
                              onClick={() => void save(row, { params: { account_ids: selected } })}
                            >
                              {t('completion.scheduleSaveParams')}
                            </Button>
                          </div>
                          <div className="qa-dim qa-small">{t('completion.alertScheduleNote')}</div>
                        </div>
                      )
                    }
                    if (row.kind === 'daily_signal_push') {
                      const topN = params.top_n == null ? '' : Number(params.top_n)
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
                            placeholder="策略默认"
                            onChange={(e) => setParam(row, 'top_n', e.target.value === '' ? undefined : Number(e.target.value) || 10)}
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
                      const trailing = params.trailing_stop_pct != null ? Number(params.trailing_stop_pct) : ''
                      const trailingDays = Number(params.trailing_lookback_days ?? 20)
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
                            <span className="qa-small">{t('completion.intradayTrailing')}</span>
                            <Input
                              style={{ width: 62 }}
                              type="number"
                              step={1}
                              min={1}
                              max={30}
                              placeholder="8"
                              disabled={saving !== undefined}
                              aria-label="intraday-trailing-stop"
                              value={trailing}
                              onChange={(e) => {
                                const v = Number(e.target.value)
                                setParam(row, 'trailing_stop_pct', e.target.value !== '' && Number.isFinite(v) && v >= 1 ? v : null)
                              }}
                            />
                            <span className="qa-small">{t('completion.intradayTrailingDays')}</span>
                            <Input
                              style={{ width: 62 }}
                              type="number"
                              step={1}
                              min={5}
                              max={120}
                              disabled={saving !== undefined || trailing === ''}
                              aria-label="intraday-trailing-days"
                              value={trailingDays}
                              onChange={(e) => setParam(row, 'trailing_lookback_days', Number(e.target.value) || 20)}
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
                            {t('completion.intradayCostHint')}
                          </div>
                          <div className="qa-dim qa-small">{t('completion.intradayTrailingHint')}</div>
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
                  width: 185,
                  ellipsis: true,
                  render: (_, row) => (
                    <span className="qa-small" title={outcomeLabel(row)}>
                      {outcomeLabel(row)}
                    </span>
                  ),
                },
                {
                  title: `${tn('tasks.cron')} (UTC)`,
                  width: 125,
                  render: (_, row) =>
                    row.kind === 'intraday_monitor' ? (
                      <span className="qa-dim qa-small">盘中每 {Number(paramsOf(row).interval_minutes ?? 15)} 分钟</span>
                    ) : row.kind === 'news_stream' ? (
                      <span className="qa-dim qa-small">每 {Number(paramsOf(row).interval_minutes ?? 10)} 分钟</span>
                    ) : row.kind === 'news_import' ? (
                      <span className="qa-dim qa-small">北京 {newsTimes(paramsOf(row)).join(' / ') || '—'}</span>
                    ) : (
                      <div>
                        <Input
                          key={row.utc_minute}
                          type="time"
                          size="small"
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
                        <div className="qa-dim qa-small">北京 {scheduleTimeCst(row.utc_minute)}</div>
                      </div>
                    ),
                },
                {
                  title: t('completion.frequency'),
                  width: 105,
                  render: (_, row) => row.kind === 'news_import' ? (
                    <span className="qa-small">{t('completion.daily')}</span>
                  ) : (
                    <Select
                      size="small"
                      style={{ width: 92 }}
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
                {
                  title: tn('tasks.missedPolicy'),
                  width: 82,
                  render: () => <span className="qa-small" style={{ whiteSpace: 'nowrap' }}>{tn('tasks.runOnce')}</span>,
                },
                {
                  title: tn('tasks.lastRun'),
                  dataIndex: 'last_run_at',
                  width: 120,
                  render: (value: string | null) => <span className="qa-small">{fmtCnTime(value)}</span>,
                },
                {
                  title: tn('tasks.nextRun'),
                  dataIndex: 'next_run_at',
                  width: 120,
                  render: (value: string | null) => <span className="qa-small">{fmtCnTime(value)}</span>,
                },
                {
                  title: tn('tasks.enabled'),
                  width: 64,
                  fixed: 'right',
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

        <Panel title={t('ui.related')} testId="schedule-related-panel">
          <div className="formal-related">
            <Link to="/dashboard" className="qa-link">
              {tn('nav.dashboard')}（大盘风向标与择时）
            </Link>
            <Link to="/strategies" className="qa-link">
              {tn('nav.strategies')}（盘后策略信号日报与一键跟单）
            </Link>
            <Link to="/reports" className="qa-link">
              {tn('nav.reports')}（模拟盘周度复盘与归因）
            </Link>
            <Link to="/alerts/history" className="qa-link">
              {tn('nav.alerts')}（盘中异动日志与即时扫描）
            </Link>
          </div>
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
      </Guard>
    </FormalPage>
  )
}

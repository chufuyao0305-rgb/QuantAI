import { useEffect, useState } from 'react'
import { Alert, Button, Col, Divider, Input, InputNumber, Row, Select, Space, Table, Tag } from 'antd'
import {
  BuildOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  CloudSyncOutlined,
  DatabaseOutlined,
  ExclamationCircleOutlined,
  EyeOutlined,
  FundOutlined,
  HistoryOutlined,
  ReloadOutlined,
  SearchOutlined,
  SyncOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import i18n from '../../i18n'
import { errorLabel, fmtCnTime, short } from '../shared'
import { useTranslation } from 'react-i18next'

type LakeStatus = {
  lake_root: string
  instrument_count: number
  total_bar_rows: number
  tdx_day_files?: number
  tdx_bar_rows?: number
  tdx_latest_date?: string | null
  tdx_earliest_date?: string | null
  total_fundamental_rows: number
  fundamental_quarter_files?: number
  total_valuation_rows: number
  valuation_snapshot_files?: number
  valuation_latest_date?: string | null
  non_canonical_bar_files?: number
  total_bytes: number
  engine?: { duckdb: string | null; polars: string | null; primary: string }
}

type BenchmarkHealth = {
  index_code: string
  name: string
  daily_rows: number
  latest_daily: string | null
  weight_snapshots: number
  latest_weight_date: string | null
}

type MoneyFlowStatus = {
  available: boolean
  moneyflow_days: number
  moneyflow_rows: number
  moneyflow_latest_date: string | null
  margin_days: number
  margin_rows: number
  margin_latest_date: string | null
}

type LakeHealth = {
  status: 'healthy' | 'warning' | 'error'
  checked_at: string
  freshness_days: number | null
  latest_trade_date: string | null
  earliest_trade_date: string | null
  tdx_day_files: number
  instrument_count: number
  total_bar_rows: number
  valuation_snapshot_files: number
  valuation_latest_date: string | null
  non_canonical_bar_files: number
  moneyflow?: MoneyFlowStatus
  benchmarks?: BenchmarkHealth[]
  issues: { severity: 'error' | 'warning' | 'info'; code: string; message: string }[]
}

type ScheduleSlaItem = {
  kind: string
  enabled: boolean
  last_run_at: string | null
  last_outcome: string | null
  next_run_at: string | null
}

type DataCenterOverview = {
  health: LakeHealth
  industry_coverage: { total: number; mapped: number; missing: number; coverage_pct: number }
  news_domain: { total: number; last_7d: number; latest_at: string | null; sources: { source_id: string; count: number }[] }
  schedules_sla: ScheduleSlaItem[]
  version_count: number
  latest_version: { tag_id: string; name: string; short_digest: string; created_at: string } | null
  active_provider: string
}

type LakeJob = {
  job_id: string
  kind: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  created_at: string
  finished_at: string | null
  elapsed_sec: number | null
  result: Record<string, unknown> | null
  error: string | null
}

type SyncPlanResult = {
  total: number
  up_to_date: number
  needs_sync: number
  items: { instrument_id: string; cached_min: string | null; cached_max: string | null; missing_ranges: string[][] }[]
}

type CrossSectionRow = {
  instrument_id: string
  name: string
  industry: string
  trade_date: string
  close: number | null
  return_20: number | null
  pe_ttm: number | null
  pb_mrq: number | null
  net_profit_yoy: number | null
  is_st: boolean
  suspended: boolean
}

const JOB_LABELS_ZH: Record<string, string> = {
  sync_market: '全市场通达信日包同步',
  sync_universe: '指定证券增量同步',
  sync_fundamentals: '全市场东财 PIT 季报同步',
  sync_industries: '申万行业分类补齐',
  sync_benchmarks: '中证基准与成分同步',
  sync_catalog: '证券主数据目录同步',
  rebuild_reference: '重建 PIT 参考表(日历/复权/ST)',
  sync_moneyflow: '主力资金流与两融同步',
  backfill_history: '长历史周期回补 (2015+)',
}

const SCHED_LABELS_ZH: Record<string, string> = {
  market_lake_sync: '每日全市场行情与参考表自动同步',
  benchmark_sync: '每日中证基准与行业成分同步',
  news_import: '焦点股巨潮公告按披露时段增量同步',
  pit_prepare: 'PIT 数据集定时构建',
  intraday_monitor: '盘中止盈/行情监控',
}

function isoDaysAgo(days: number): string {
  const d = new Date(Date.now() - days * 86_400_000)
  return d.toISOString().slice(0, 10)
}

function summarizeJobResult(job: LakeJob, zh: boolean): string {
  if (job.error) return job.error
  const r = job.result
  if (!r) return '—'
  if (job.kind === 'sync_market') {
    return zh
      ? `新增 ${r.synced_days ?? 0} 天 · 跳过缓存 ${r.skipped_cached ?? 0} 天 · 写入 ${Number(r.total_rows_written ?? 0).toLocaleString()} 行`
      : `Synced ${r.synced_days ?? 0}d, cached ${r.skipped_cached ?? 0}d, ${Number(r.total_rows_written ?? 0).toLocaleString()} rows`
  }
  if (job.kind === 'sync_universe' || job.kind === 'backfill_history') {
    return zh
      ? `同步 ${r.synced ?? 0} 只 · 跳过 ${r.skipped_up_to_date ?? 0} 只 · 失败 ${r.failed_count ?? 0} 只 · 写入 ${Number(r.rows_written ?? 0).toLocaleString()} 行`
      : `Synced ${r.synced ?? 0}, skipped ${r.skipped_up_to_date ?? 0}, failed ${r.failed_count ?? 0}, rows ${Number(r.rows_written ?? 0).toLocaleString()}`
  }
  if (job.kind === 'sync_fundamentals') {
    return zh
      ? `写入 ${r.quarters_written ?? 0} 季度 · ${Number(r.synced_rows ?? 0).toLocaleString()} 行`
      : `${r.quarters_written ?? 0} quarters, ${Number(r.synced_rows ?? 0).toLocaleString()} rows`
  }
  if (job.kind === 'sync_moneyflow') {
    return zh
      ? `日期 ${r.trade_date ?? '—'} · 资金流 ${Number(r.moneyflow_rows ?? 0).toLocaleString()} 行 · 两融 ${Number(r.margin_rows ?? 0).toLocaleString()} 行`
      : `Date ${r.trade_date ?? '—'} · MF ${r.moneyflow_rows ?? 0} rows · Margin ${r.margin_rows ?? 0} rows`
  }
  if (job.kind === 'rebuild_reference') {
    return zh
      ? `${r.sessions ?? 0} 交易日 · 复权证券 ${r.adj_event_instruments ?? 0} 只 · 退市 ${r.delisted_in_window ?? 0} 只`
      : `${r.sessions ?? 0} sessions, ${r.adj_event_instruments ?? 0} adj instruments`
  }
  if (job.kind === 'sync_industries') {
    return zh
      ? `目录更新 ${r.catalog_updated ?? 0} 只 · 补齐 ${r.fetched ?? 0} 只`
      : `Catalog updated ${r.catalog_updated ?? 0}, fetched ${r.fetched ?? 0}`
  }
  return JSON.stringify(r).slice(0, 120)
}

export function PitLakePanel() {
  const { api, onExpired, can } = useFormal()
  const { t } = useTranslation()
  const zh = i18n.language !== 'en'

  const enabled = can('pit.manage')
  const status = useLoad<LakeStatus>(enabled ? 'pit-lake/status' : null)
  const overview = useLoad<DataCenterOverview>(enabled ? 'data-center/overview' : null)
  const jobs = useLoad<{ items: LakeJob[] }>(enabled ? 'pit-lake/jobs?limit=15' : null)

  // Full-market sync controls
  const [mktStart, setMktStart] = useState(() => isoDaysAgo(7))
  const [mktEnd, setMktEnd] = useState(() => isoDaysAgo(0))
  const [fundStartYear, setFundStartYear] = useState<number>(2023)
  const [fundEndYear, setFundEndYear] = useState<number>(() => new Date().getFullYear())

  // P2: Long-history backfill (2015+)
  const [bfPreset, setBfPreset] = useState<string>('000300')
  const [bfStart, setBfStart] = useState('2015-01-01')
  const [bfEnd, setBfEnd] = useState('2021-12-31')
  const [bfLimit, setBfLimit] = useState<number>(50)

  // Per-stock incremental sync controls
  const [codesText, setCodesText] = useState('000001.SZ,600519.SH')
  const [startDate, setStartDate] = useState('2025-01-01')
  const [endDate, setEndDate] = useState('2025-12-31')

  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [actionMsg, setActionMsg] = useState('')
  const [plan, setPlan] = useState<SyncPlanResult | null>(null)
  const [preview, setPreview] = useState<{ engine: string; as_of: string; items: CrossSectionRow[] } | null>(null)

  const jobItems = jobs.data?.items ?? []
  const hasActiveJob = jobItems.some((j) => j.status === 'queued' || j.status === 'running')

  useEffect(() => {
    if (!enabled || !hasActiveJob) return
    const timer = window.setInterval(() => {
      jobs.reload()
      status.reload()
      overview.reload()
    }, 2500)
    return () => window.clearInterval(timer)
  }, [enabled, hasActiveJob])

  if (!enabled) return null

  function parsedCodes(): string[] {
    return codesText
      .split(/[\s,，]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean)
  }

  async function submitJob(kind: string, params: Record<string, unknown>) {
    setBusy(true)
    setActionError('')
    setActionMsg('')
    try {
      const res = await api<LakeJob>('pit-lake/jobs', { kind, params })
      setActionMsg(
        zh
          ? `已提交后台作业「${JOB_LABELS_ZH[kind] || kind}」(${short(res.job_id, 8)})，完成后将自动刷新状态。`
          : `Background job ${kind} (${short(res.job_id, 8)}) submitted.`,
      )
      jobs.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else if (reason === 'JOB_ALREADY_RUNNING') {
        setActionError(zh ? '同类型数据湖同步作业正在后台运行中，请等待完成。' : 'A job of the same kind is already running.')
      } else {
        setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', 'PIT_LAKE_JOB_ERROR'))
      }
    } finally {
      setBusy(false)
    }
  }

  async function runPlan() {
    const codes = parsedCodes()
    if (codes.length === 0) return
    setBusy(true)
    setActionError('')
    try {
      const res = await api<SyncPlanResult>('pit-lake/sync-plan', {
        codes,
        start_date: startDate,
        end_date: endDate,
      })
      setPlan(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', 'PIT_LAKE_ERROR'))
    } finally {
      setBusy(false)
    }
  }

  async function loadCrossSection() {
    setBusy(true)
    setActionError('')
    try {
      const res = await api<{ engine: string; as_of: string; items: CrossSectionRow[] }>('pit-lake/cross-section?limit=50')
      setPreview(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', 'PIT_LAKE_QUERY_ERROR'))
    } finally {
      setBusy(false)
    }
  }

  const d = status.data
  const ov = overview.data
  const h = ov?.health
  const engineLabel = d?.engine
    ? `${d.engine.primary}${d.engine.duckdb ? ` (DuckDB ${d.engine.duckdb})` : ''}${d.engine.polars ? ` · Polars ${d.engine.polars}` : ''}`
    : '—'

  return (
    <>
      {/* P0: 全 7 大数据域健康总览 + 每日自动同步 SLA */}
      <Panel
        title={zh ? '全平台数据域健康总览与自动化 SLA' : 'Platform Data Domains Health & Automation SLA'}
        extra={
          <Space wrap>
            <Tag icon={<DatabaseOutlined />} color="blue">{engineLabel}</Tag>
            {ov?.active_provider && (
              <Link to="/data/sources">
                <Tag color="geekblue">{zh ? `主引擎源: ${ov.active_provider}` : `Provider: ${ov.active_provider}`}</Tag>
              </Link>
            )}
            {h && (
              <Tag
                icon={h.status === 'healthy' ? <CheckCircleOutlined /> : <ExclamationCircleOutlined />}
                color={h.status === 'healthy' ? 'success' : h.status === 'warning' ? 'warning' : 'error'}
              >
                {zh
                  ? h.status === 'healthy' ? '健康' : h.status === 'warning' ? '需关注' : '异常'
                  : h.status.toUpperCase()}
                {h.latest_trade_date ? ` · ${h.latest_trade_date}` : ''}
              </Tag>
            )}
            <Button
              size="small"
              icon={<ReloadOutlined />}
              onClick={() => {
                status.reload()
                overview.reload()
                jobs.reload()
              }}
            >
              {zh ? '刷新' : 'Refresh'}
            </Button>
          </Space>
        }
        testId="data-center-overview-panel"
      >
        <Loadable loading={status.loading && overview.loading} error={status.error || overview.error} reload={() => { status.reload(); overview.reload() }}>
          {d && (
            <KpiRow>
              <KpiCard
                label={zh ? '行情日线域（覆盖 / 天数）' : 'Daily Bars (Inst / Days)'}
                value={`${d.instrument_count.toLocaleString()} / ${d.tdx_day_files ?? 0}d`}
                foot={d.tdx_earliest_date && d.tdx_latest_date ? `${d.tdx_earliest_date} ~ ${d.tdx_latest_date}` : '—'}
              />
              <KpiCard
                label={zh ? '估值与 PIT 季报域' : 'Valuations & PIT Funds'}
                value={`${d.valuation_snapshot_files ?? 0}d / ${d.fundamental_quarter_files ?? 0}Q`}
                foot={zh ? `估值 ${d.valuation_latest_date ?? '—'} · 季报 ${d.total_fundamental_rows.toLocaleString()} 行` : `Val ${d.valuation_latest_date ?? '—'}`}
              />
              <KpiCard
                label={zh ? '申万行业覆盖率' : 'SW Industry Coverage'}
                value={ov ? `${ov.industry_coverage.coverage_pct.toFixed(1)}%` : '—'}
                foot={ov ? (zh ? `已映射 ${ov.industry_coverage.mapped}/${ov.industry_coverage.total} · 缺失 ${ov.industry_coverage.missing}` : `${ov.industry_coverage.mapped}/${ov.industry_coverage.total}`) : '—'}
              />
              <KpiCard
                label={zh ? '资金流 / 两融分区 (P2)' : 'MoneyFlow / Margin (P2)'}
                value={h?.moneyflow ? `${h.moneyflow.moneyflow_days}d / ${h.moneyflow.margin_days}d` : '0d / 0d'}
                foot={h?.moneyflow?.moneyflow_latest_date ? `${zh ? '最新' : 'Latest'} ${h.moneyflow.moneyflow_latest_date}` : (zh ? '待首次同步' : 'Not synced yet')}
              />
              <KpiCard
                label={zh ? '财经资讯与公告域' : 'News & Announcements'}
                value={ov ? ov.news_domain.total.toLocaleString() : '—'}
                foot={ov ? (zh ? `近7日 +${ov.news_domain.last_7d} · ${ov.news_domain.sources.map((s) => s.source_id).join('/') || '无'}` : `7d +${ov.news_domain.last_7d}`) : '—'}
              />
              <KpiCard
                label={zh ? '数据湖体积 / 冻结标签' : 'Lake Size / Version Tags'}
                value={`${(d.total_bytes / (1024 * 1024)).toFixed(1)} MB`}
                foot={
                  <Link to="/data/snapshots">
                    {ov?.latest_version
                      ? `${ov.version_count} 标签 · ${ov.latest_version.name}`
                      : (zh ? `${ov?.version_count ?? 0} 个冻结标签 → 管理` : `${ov?.version_count ?? 0} tags →`)}
                  </Link>
                }
              />
            </KpiRow>
          )}
        </Loadable>

        {h?.benchmarks && h.benchmarks.length > 0 && (
          <div style={{ marginTop: 12 }}>
            <div className="qa-small qa-dim" style={{ marginBottom: 6 }}>
              {zh ? '基准指数与成分权重健康状态' : 'Benchmark Indices & Constituents Health'}
            </div>
            <Space wrap size={8}>
              {h.benchmarks.map((b) => (
                <Tag
                  key={b.index_code}
                  color={b.daily_rows > 0 && b.weight_snapshots > 0 ? 'green' : b.daily_rows > 0 ? 'blue' : 'default'}
                >
                  {b.index_code} {b.name} · {zh ? '日线' : 'Daily'}: {b.latest_daily ?? '—'} ({b.daily_rows}) · {zh ? '权重' : 'Wgt'}: {b.latest_weight_date ?? '—'}
                </Tag>
              ))}
            </Space>
          </div>
        )}

        {ov && ov.schedules_sla.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <span className="qa-small qa-dim">
                <ClockCircleOutlined style={{ marginRight: 6 }} />
                {zh ? '每日自动化数据同步 SLA（后台定时任务实时状态）' : 'Automated Daily Data Pipeline SLA'}
              </span>
              <Link to="/tasks/schedules" className="qa-small">
                {zh ? '管理定时调度 →' : 'Manage Schedules →'}
              </Link>
            </div>
            <Table<ScheduleSlaItem>
              className="qa-table"
              size="small"
              rowKey="kind"
              pagination={false}
              dataSource={ov.schedules_sla}
              columns={[
                {
                  title: zh ? '自动流水线' : 'Pipeline',
                  dataIndex: 'kind',
                  render: (v: string) => <strong>{zh ? SCHED_LABELS_ZH[v] || v : v}</strong>,
                },
                {
                  title: zh ? '状态' : 'Status',
                  dataIndex: 'enabled',
                  width: 90,
                  render: (v: boolean) => <Tag color={v ? 'success' : 'default'}>{v ? (zh ? '已开启' : 'On') : (zh ? '已停用' : 'Off')}</Tag>,
                },
                {
                  title: zh ? '上次执行时间' : 'Last Run',
                  dataIndex: 'last_run_at',
                  width: 170,
                  render: (v: string | null) => (v ? fmtCnTime(v) : '—'),
                },
                {
                  title: zh ? '上次结果' : 'Last Outcome',
                  dataIndex: 'last_outcome',
                  render: (v: string | null) => <span className="qa-mono qa-small">{v || '—'}</span>,
                },
                {
                  title: zh ? '下次计划' : 'Next Run',
                  dataIndex: 'next_run_at',
                  width: 170,
                  render: (v: string | null) => (v ? fmtCnTime(v) : '—'),
                },
              ]}
            />
          </div>
        )}

        {h && h.issues.length > 0 && (
          <Space direction="vertical" style={{ width: '100%', marginTop: 10 }} size={6}>
            {h.issues.map((iss) => (
              <Alert
                key={iss.code}
                type={iss.severity === 'error' ? 'error' : iss.severity === 'warning' ? 'warning' : 'info'}
                showIcon
                message={iss.message}
              />
            ))}
          </Space>
        )}
      </Panel>

      {/* 全市场 PIT 数据湖异步同步控制面 + P2 资金流/长历史回补 */}
      <Panel
        title={zh ? 'PIT 列式数据湖同步控制台（异步后台作业）' : 'PIT Data Lake Sync Console (Async Jobs)'}
        extra={
          <Button size="small" icon={<EyeOutlined />} loading={busy} onClick={() => void loadCrossSection()}>
            {zh ? '横截面预览' : 'Cross-Section Preview'}
          </Button>
        }
        testId="pit-lake-panel"
      >
        {actionError && <Alert type="error" showIcon message={actionError} style={{ marginBottom: 10 }} />}
        {actionMsg && <Alert type="success" showIcon message={actionMsg} style={{ marginBottom: 10 }} />}

        <Row gutter={[10, 10]} align="bottom">
          <Col xs={12} md={4}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '日包开始日期' : 'TDX Start'}</div>
            <Input value={mktStart} onChange={(e) => setMktStart(e.target.value)} disabled={busy} placeholder="YYYY-MM-DD" />
          </Col>
          <Col xs={12} md={4}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '日包结束日期' : 'TDX End'}</div>
            <Input value={mktEnd} onChange={(e) => setMktEnd(e.target.value)} disabled={busy} placeholder="YYYY-MM-DD" />
          </Col>
          <Col xs={24} md={6}>
            <Button
              type="primary"
              icon={<CloudSyncOutlined />}
              loading={busy}
              onClick={() => void submitJob('sync_market', { start_date: mktStart, end_date: mktEnd, refresh_meta: true })}
            >
              {zh ? '全市场日包增量同步' : 'Sync Full-Market TDX'}
            </Button>
          </Col>

          <Col xs={12} md={2}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '财报起年' : 'Fund From'}</div>
            <InputNumber
              style={{ width: '100%' }}
              min={2018}
              max={2030}
              value={fundStartYear}
              onChange={(v) => setFundStartYear(Number(v || 2023))}
              disabled={busy}
            />
          </Col>
          <Col xs={12} md={2}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '财报止年' : 'Fund To'}</div>
            <InputNumber
              style={{ width: '100%' }}
              min={2018}
              max={2030}
              value={fundEndYear}
              onChange={(v) => setFundEndYear(Number(v || new Date().getFullYear()))}
              disabled={busy}
            />
          </Col>
          <Col xs={24} md={6}>
            <Button
              icon={<FundOutlined />}
              loading={busy}
              onClick={() => void submitJob('sync_fundamentals', { start_year: fundStartYear, end_year: fundEndYear })}
            >
              {zh ? '全市场东财 PIT 季报同步' : 'Sync PIT Fundamentals'}
            </Button>
          </Col>
        </Row>

        <Space wrap style={{ marginTop: 12 }}>
          <Button size="small" type="default" icon={<ThunderboltOutlined />} disabled={busy} onClick={() => void submitJob('sync_moneyflow', { include_margin: true })}>
            {zh ? '同步主力资金流与两融 (P2)' : 'Sync MoneyFlow & Margin'}
          </Button>
          <Button size="small" icon={<SyncOutlined />} disabled={busy} onClick={() => void submitJob('sync_industries', { max_fetch: 80 })}>
            {zh ? '申万行业补齐' : 'Sync Industries'}
          </Button>
          <Button size="small" icon={<SyncOutlined />} disabled={busy} onClick={() => void submitJob('sync_catalog', { source: 'lake' })}>
            {zh ? '同步证券主目录' : 'Sync Catalog'}
          </Button>
          <Button size="small" icon={<SyncOutlined />} disabled={busy} onClick={() => void submitJob('sync_benchmarks', { index_code: '000300' })}>
            {zh ? '沪深300基准与成分同步' : 'Sync CSI300 Benchmark'}
          </Button>
          <Button size="small" icon={<BuildOutlined />} disabled={busy} onClick={() => void submitJob('rebuild_reference', {})}>
            {zh ? '重建参考表(日历/复权/ST)' : 'Rebuild Reference Tables'}
          </Button>
        </Space>

        <Divider orientation="left" plain style={{ margin: '14px 0 10px' }}>
          {zh ? '长历史周期回补 (P2 · 突破5年窗口，按指数成分批量补齐 2015+ 历史日线)' : 'Long-History Backfill (2015+)'}
        </Divider>

        <Row gutter={[10, 10]} align="bottom">
          <Col xs={12} md={5}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '成分股票池' : 'Universe Preset'}</div>
            <Select
              style={{ width: '100%' }}
              value={bfPreset}
              onChange={setBfPreset}
              disabled={busy}
              options={[
                { value: '000300', label: zh ? '沪深 300 成分股' : 'CSI 300' },
                { value: '000905', label: zh ? '中证 500 成分股' : 'CSI 500' },
                { value: '000016', label: zh ? '上证 50 成分股' : 'SSE 50' },
                { value: '000852', label: zh ? '中证 1000 成分股' : 'CSI 1000' },
              ]}
            />
          </Col>
          <Col xs={12} md={4}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '回补开始' : 'Start'}</div>
            <Input value={bfStart} onChange={(e) => setBfStart(e.target.value)} disabled={busy} placeholder="2015-01-01" />
          </Col>
          <Col xs={12} md={4}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '回补结束' : 'End'}</div>
            <Input value={bfEnd} onChange={(e) => setBfEnd(e.target.value)} disabled={busy} placeholder="2021-12-31" />
          </Col>
          <Col xs={12} md={3}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '本批上限(只)' : 'Batch Cap'}</div>
            <InputNumber style={{ width: '100%' }} min={5} max={500} value={bfLimit} onChange={(v) => setBfLimit(Number(v || 50))} disabled={busy} />
          </Col>
          <Col xs={24} md={8}>
            <Button
              icon={<HistoryOutlined />}
              loading={busy}
              onClick={() => void submitJob('backfill_history', { preset: bfPreset, start_date: bfStart, end_date: bfEnd, max_instruments: bfLimit })}
            >
              {zh ? '启动长历史批量回补' : 'Run History Backfill'}
            </Button>
          </Col>
        </Row>

        <Divider orientation="left" plain style={{ margin: '14px 0 10px' }}>
          {zh ? '指定证券缺口预检与单股增量补充（自动规范化为 CN:EX:CODE）' : 'Per-Instrument Gap Check & Incremental Sync'}
        </Divider>

        <Row gutter={[10, 10]} align="bottom">
          <Col xs={24} md={10}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '证券代码列表（逗号分隔）' : 'Instrument Codes'}</div>
            <Input value={codesText} onChange={(e) => setCodesText(e.target.value)} disabled={busy} placeholder="000001.SZ,600519.SH" />
          </Col>
          <Col xs={12} md={4}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '开始日期' : 'Start Date'}</div>
            <Input value={startDate} onChange={(e) => setStartDate(e.target.value)} disabled={busy} placeholder="YYYY-MM-DD" />
          </Col>
          <Col xs={12} md={4}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '结束日期' : 'End Date'}</div>
            <Input value={endDate} onChange={(e) => setEndDate(e.target.value)} disabled={busy} placeholder="YYYY-MM-DD" />
          </Col>
          <Col xs={24} md={6}>
            <Space>
              <Button icon={<SearchOutlined />} loading={busy} onClick={() => void runPlan()}>
                {zh ? '预检缺口' : 'Sync Plan'}
              </Button>
              <Button
                icon={<CloudSyncOutlined />}
                loading={busy}
                onClick={() => void submitJob('sync_universe', { codes: parsedCodes(), start_date: startDate, end_date: endDate })}
              >
                {zh ? '增量同步' : 'Sync Now'}
              </Button>
            </Space>
          </Col>
        </Row>

        {jobItems.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <div className="qa-small qa-dim" style={{ marginBottom: 6 }}>
              {zh ? '数据湖后台同步作业记录' : 'PIT Lake Background Jobs'}
            </div>
            <Table<LakeJob>
              className="qa-table"
              size="small"
              rowKey="job_id"
              pagination={{ pageSize: 6, hideOnSinglePage: true }}
              dataSource={jobItems}
              columns={[
                {
                  title: zh ? '作业类型' : 'Job Kind',
                  dataIndex: 'kind',
                  width: 210,
                  render: (v: string) => <strong>{zh ? JOB_LABELS_ZH[v] || v : v}</strong>,
                },
                {
                  title: zh ? '状态' : 'Status',
                  dataIndex: 'status',
                  width: 100,
                  render: (v: string) => (
                    <Tag color={v === 'succeeded' ? 'success' : v === 'failed' ? 'error' : v === 'running' ? 'processing' : 'default'}>
                      {v}
                    </Tag>
                  ),
                },
                {
                  title: zh ? '耗时' : 'Elapsed',
                  dataIndex: 'elapsed_sec',
                  width: 80,
                  align: 'right',
                  render: (v: number | null) => (v !== null ? `${v}s` : '—'),
                },
                {
                  title: zh ? '结果 / 错误' : 'Result / Error',
                  render: (_v, r) => <span className="qa-small">{summarizeJobResult(r, zh)}</span>,
                },
                {
                  title: zh ? '创建时间' : 'Created',
                  dataIndex: 'created_at',
                  width: 160,
                  render: (v: string) => fmtCnTime(v),
                },
              ]}
            />
          </div>
        )}

        {plan && (
          <Table
            className="qa-table"
            size="small"
            style={{ marginTop: 12 }}
            rowKey="instrument_id"
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            dataSource={plan.items}
            columns={[
              { title: zh ? '标准证券 ID' : 'Canonical ID', dataIndex: 'instrument_id', render: (v: string) => <span className="qa-mono">{v}</span> },
              { title: zh ? '已缓存区间' : 'Cached Range', render: (_v, r) => (r.cached_min ? `${r.cached_min} ~ ${r.cached_max}` : '—') },
              {
                title: zh ? '待补缺失区间' : 'Missing Ranges',
                dataIndex: 'missing_ranges',
                render: (ranges: string[][]) =>
                  ranges.length === 0 ? <Tag color="success">{zh ? '已完整' : 'Up to date'}</Tag> : ranges.map((x) => `${x[0]}~${x[1]}`).join(', '),
              },
            ]}
          />
        )}

        {preview && (
          <div style={{ marginTop: 12 }}>
            <div className="qa-small qa-dim" style={{ marginBottom: 6 }}>
              {zh ? `横截面预览 · 时点 ${preview.as_of} · 引擎 ${preview.engine}` : `Cross-Section Preview · As of ${preview.as_of} · Engine ${preview.engine}`}
            </div>
            <Table<CrossSectionRow>
              className="qa-table"
              size="small"
              rowKey="instrument_id"
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              dataSource={preview.items}
              columns={[
                { title: zh ? '代码' : 'Symbol', dataIndex: 'instrument_id', render: (v: string) => <span className="qa-mono">{v}</span> },
                { title: zh ? '名称' : 'Name', dataIndex: 'name' },
                { title: zh ? '行业' : 'Industry', dataIndex: 'industry' },
                { title: zh ? '收盘价' : 'Close', dataIndex: 'close', align: 'right', render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
                { title: zh ? '20日动量(复权)' : '20D Ret(Adj)', dataIndex: 'return_20', align: 'right', render: (v: number | null) => (v !== null ? `${(v * 100).toFixed(2)}%` : '—') },
                { title: 'PE_TTM', dataIndex: 'pe_ttm', align: 'right', render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
                { title: 'PB_MRQ', dataIndex: 'pb_mrq', align: 'right', render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
                {
                  title: zh ? '状态' : 'Status',
                  render: (_v, r) => (
                    <Space size={4}>
                      {r.is_st && <Tag color="red">ST</Tag>}
                      {r.suspended && <Tag color="orange">{zh ? '停牌' : 'Halted'}</Tag>}
                      {!r.is_st && !r.suspended && <Tag color="green">{zh ? '正常' : 'Active'}</Tag>}
                    </Space>
                  ),
                },
              ]}
            />
          </div>
        )}
      </Panel>
    </>
  )
}

import { useTranslation } from 'react-i18next'
import { useRef, useEffect, useState } from 'react'
import * as echarts from 'echarts'
import { useFormal } from '../../context'
import { Input, Select, Button, Alert, Descriptions, Space, Spin, Table, Checkbox, Tag, Popconfirm, Modal } from 'antd'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { KpiRow, KpiCard, Panel } from '../../kit'
import { errorKey, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'confirmed' || status === 'ready') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'blocked' || status === 'stale' || status === 'invalid')
    return 'error'
  if (['queued', 'running', 'cancel_requested', 'evaluating', 'partial', 'retry_wait'].includes(status)) return 'processing'
  return undefined
}

/* ------------------------------------------------------------------ */
/* 策略版本与回测比较                                                   */
/* ------------------------------------------------------------------ */
type Family = { id: string; name: string; kind: string }

type StrategyVersion = {
  id: string
  family_id: string
  ordinal: number
  parent_version_id: string | null
  sha256: string
  config: {
    name: string
    kind: string
    params: { window?: number; topk?: number; n_drop?: number }
    provenance: Record<string, unknown>
  }
}

type Metric = { value: number | null; reason: string | null; unit: string }

type Metrics = {
  values: Record<string, Metric>
  initial_point?: { equity: number; drawdown: number }
  curve: { date: string; equity: number; drawdown: number }[]
}

type Manifest = { strategy?: StrategyVersion['config']; currency?: string; [key: string]: unknown }

type CompareRef = { kind: 'backtest' | 'prediction_backtest'; run_id: string }

type CompareRun = {
  task_id: string
  kind: CompareRef['kind']
  status: string
  can_cancel: boolean
  result?: {
    manifest?: Manifest
    standard_metrics?: Metrics
    strategy_version_id?: string
    reproduced_from?: string | null
    orders?: unknown[]
  }
}

type CompareReport = {
  comparison_id: string
  members: (CompareRef & {
    manifest: Manifest | null
    strategy_version_id: string | null
    reproduced_from: string | null
    metrics: Metrics
    result_sha256: string
    reason: string | null
    original_metrics?: Record<string, unknown>
  })[]
  comparability: {
    comparable: boolean
    differences: { field: string; reason: string; values: unknown[] }[]
  }
  restrictions: string[]
}

type ReportIndex = { id: string; created_at: string; members: number; comparable: boolean; integrity_valid?: boolean }

function Curves({
  report,
  field,
  label,
  initial,
}: {
  report: CompareReport
  field: 'equity' | 'drawdown'
  label: string
  initial: string
}) {
  const container = useRef<HTMLDivElement>(null)
  const { i18n: instance } = useTranslation()
  useEffect(() => {
    if (!container.current) return
    const chart = echarts.init(container.current, undefined, { locale: instance.language === 'zh' ? 'ZH' : 'EN' })
    const dates = [...new Set(report.members.flatMap((m) => m.metrics.curve.map((p) => p.date)))].sort()
    const axis = [initial, ...dates]
    chart.setOption({
      animation: false,
      aria: { enabled: true, description: label },
      tooltip: { trigger: 'axis' },
      legend: { type: 'scroll' },
      grid: { left: 75, right: 20, bottom: 50, top: 45 },
      xAxis: { type: 'category', data: axis },
      yAxis: {
        type: 'value',
        scale: true,
        name: field === 'drawdown' ? '%' : String(report.members[0].manifest?.currency ?? 'CNY'),
        axisLabel: {
          formatter: (value: number) =>
            new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', field === 'drawdown'
              ? { style: 'percent', maximumFractionDigits: 1 }
              : { maximumFractionDigits: 0 }).format(value),
        },
      },
      series: report.members.map((m, i) => {
        const points = new Map(m.metrics.curve.map((p) => [p.date, p[field]]))
        return {
          name: (m.manifest?.strategy?.name ?? m.run_id.slice(0, 8)) + ' · ' + m.run_id.slice(0, 6),
          type: 'line',
          connectNulls: false,
          symbol: ['circle', 'rect', 'triangle'][i % 3],
          lineStyle: { type: i % 2 ? 'dashed' : 'solid' },
          data: [m.metrics.initial_point?.[field] ?? null, ...dates.map((d) => points.get(d) ?? null)],
        }
      }),
    })
    const resize = () => chart.resize()
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('resize', resize)
      chart.dispose()
    }
  }, [report, field, initial, label, instance.language])
  return <div role="img" aria-label={label} ref={container} style={{ height: 300, width: '100%' }} />
}

export function BacktestComparePage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t, instance } = useLabels()
  const canManage = can('strategies.manage')
  const [revision, refresh] = useState(0)
  const [families, setFamilies] = useState<Family[]>([])
  const [family, setFamily] = useState('')
  const [versions, setVersions] = useState<StrategyVersion[]>([])
  const [version, setVersion] = useState('')
  const [predictions, setPredictions] = useState<{ id: string }[]>([])
  const [prediction, setPrediction] = useState('')
  const [kind, setKind] = useState('close_momentum')
  const [name, setName] = useState('')
  const [windowSize, setWindow] = useState(1)
  const [topk, setTopk] = useState(2)
  const [drop, setDrop] = useState(1)
  const [engine, setEngine] = useState('qlib')
  const [runs, setRuns] = useState<CompareRun[]>()
  const [selected, setSelected] = useState<string[]>([])
  const [reports, setReports] = useState<ReportIndex[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [report, setReport] = useState<CompareReport>()
  const [detail, setDetail] = useState<unknown>()
  const [versionDetail, setVersionDetail] = useState<StrategyVersion>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const keys = useRef(new Map<string, string>())
  const chosen = families.find((f) => f.id === family)
  const rank = chosen?.kind === 'prediction_topk_dropout'
  const selectedVersion = versions.find((v) => v.id === version)
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'm3bError')
    if (code) setError(code)
  }

  useEffect(() => {
    setVersions([])
  }, [family])

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: Family[] }>('strategies'),
      api<{ items: { id: string }[] }>('predictions'),
      api<{ items: CompareRun[] }>('backtests'),
      api<{ items: CompareRun[] }>('prediction-backtests'),
      api<{ items: ReportIndex[]; next_cursor: string | null }>('backtest-comparisons'),
    ])
      .then(([f, p, b, r, c]) => {
        if (!active) return
        setFamilies(f.items)
        setPredictions(p.items)
        setRuns([
          ...b.items.map((x) => ({ ...x, kind: 'backtest' as const })),
          ...r.items.map((x) => ({ ...x, kind: 'prediction_backtest' as const })),
        ])
        setReports(c.items)
        setCursor(c.next_cursor)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  useEffect(() => {
    let active = true
    if (family)
      api<{ items: StrategyVersion[] }>('strategies/' + family + '/versions')
        .then((r) => {
          if (active) {
            setVersions(r.items)
            setVersion((v) => (r.items.some((x) => x.id === v) ? v : r.items[0]?.id ?? ''))
          }
        })
        .catch((e) => {
          if (active) fail(e)
        })
    else setVersion('')
    return () => {
      active = false
    }
  }, [api, onExpired, family, revision])

  useEffect(() => {
    const v = selectedVersion
    if (v) {
      setWindow(v.config.params.window ?? 1)
      setTopk(v.config.params.topk ?? 2)
      setDrop(v.config.params.n_drop ?? 1)
      setPrediction(String(v.config.provenance.prediction_id ?? ''))
    }
  }, [version, selectedVersion?.sha256])

  useEffect(() => {
    if (!runs?.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))) return
    const timer = setTimeout(() => refresh((n) => n + 1), 3000)
    return () => clearTimeout(timer)
  }, [runs])

  useEffect(() => {
    const reload = () => refresh((n) => n + 1)
    window.addEventListener('quantai-ml-refresh', reload)
    return () => window.removeEventListener('quantai-ml-refresh', reload)
  }, [])

  async function action(signature: string, fn: (key: string) => Promise<void>) {
    setBusy(true)
    setError('')
    const key = keys.current.get(signature) ?? crypto.randomUUID()
    keys.current.set(signature, key)
    try {
      await fn(key)
      keys.current.delete(signature)
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function createFamily() {
    const body = {
      name,
      kind,
      params: kind === 'close_momentum' ? { window: windowSize } : { topk, n_drop: drop },
      ...(kind === 'prediction_topk_dropout' ? { prediction_id: prediction } : {}),
    }
    await action('family:' + JSON.stringify(body), async () => {
      const f = await api<Family>('strategies', body)
      setFamily(f.id)
      setName('')
    })
  }

  async function derive() {
    const body = {
      parent_version_id: version,
      params: rank ? { topk, n_drop: drop } : { window: windowSize },
      ...(rank && prediction ? { prediction_id: prediction } : {}),
    }
    await action('derive:' + family + JSON.stringify(body), async (key) => {
      const v = await api<StrategyVersion>('strategies/' + family + '/versions', body, key)
      setVersion(v.id)
    })
  }

  const route = (r: CompareRef) => (r.kind === 'backtest' ? 'backtests' : 'prediction-backtests')

  const parameters = (isRank: boolean) => (
    <>
      {isRank ? (
        <>
          <Input
            type="number"
            min={1}
            max={20}
            addonBefore={t('m3bTopk')}
            aria-label={t('m3bTopk')}
            disabled={busy}
            value={topk}
            onChange={(e) => setTopk(Number(e.target.value))}
            style={{ width: 170 }}
          />
          <Input
            type="number"
            min={0}
            max={topk}
            addonBefore={t('m3bDrop')}
            aria-label={t('m3bDrop')}
            disabled={busy}
            value={drop}
            onChange={(e) => setDrop(Number(e.target.value))}
            style={{ width: 190 }}
          />
        </>
      ) : (
        <Input
          type="number"
          min={1}
          max={30}
          addonBefore={t('m3bWindow')}
          aria-label={t('m3bWindow')}
          disabled={busy}
          value={windowSize}
          onChange={(e) => setWindow(Number(e.target.value))}
          style={{ width: 170 }}
        />
      )}
    </>
  )

  const predictionSelect = (
    <Select
      aria-label={t('m3bPrediction')}
      disabled={busy}
      style={{ minWidth: 200 }}
      value={prediction || undefined}
      placeholder={t('m3bEmpty')}
      onChange={setPrediction}
      options={predictions.map((p) => ({ value: p.id, label: p.id }))}
    />
  )

  function number(m?: Metric) {
    if (!m || m.value === null) return '— (' + t(m?.reason ?? 'MISSING_EQUITY') + ')'
    return new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', m.unit === 'ratio'
      ? { style: 'percent', maximumFractionDigits: 4 }
      : m.unit === 'CNY'
        ? { style: 'currency', currency: 'CNY', maximumFractionDigits: 2 }
        : { maximumFractionDigits: 6 }).format(m.value)
  }

  async function downloadReport(id: string) {
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/v1/backtest-comparisons/' + id + '/export')
      if (response.status === 401) throw 'expired'
      if (!response.ok) throw 'unavailable'
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'backtest-comparison.json'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function openRun(ref: CompareRef) {
    try {
      setDetail(await api(route(ref) + '/' + ref.run_id))
    } catch (e) {
      fail(e)
    }
  }
  async function openVersion(id: string) {
    try {
      setVersionDetail(await api<StrategyVersion>('strategy-versions/' + id))
    } catch (e) {
      fail(e)
    }
  }
  async function openReport(id: string) {
    try {
      setReport(await api<CompareReport>('backtest-comparisons/' + id))
    } catch (e) {
      fail(e)
    }
  }

  const runItems = runs ?? []
  const succeeded = runItems.filter((r) => r.status === 'succeeded').length
  const activeRuns = runItems.filter((r) => ['queued', 'running', 'cancel_requested'].includes(r.status)).length

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tn('nav.backtestsCompare')}`}
      desc={tf('desc.backtestsCompare')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={busy}
          onClick={() => {
            setError('')
            refresh((n) => n + 1)
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="comparisons.manage">
        <Alert type="warning" showIcon message={t('m3bHint')} />
        {error && <Alert type="error" showIcon message={term(t, error)} />}
        <KpiRow>
          <KpiCard label={t('m3bFamily')} value={families.length} testId="compare-families-kpi" />
          <KpiCard label={t('m3bVersion')} value={versions.length} />
          <KpiCard label={t('m3bRuns')} value={runItems.length} testId="compare-runs-kpi" />
          <KpiCard label={tf('ui.runDone')} value={succeeded} />
          <KpiCard label={tf('ui.runActive')} value={activeRuns} />
          <KpiCard label={t('m3bReports')} value={reports.length} />
        </KpiRow>
        <div className="formal-grid-2">
          <Panel title={t('m3bFamily')} testId="compare-family-panel">
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('m3bFamily')}
                disabled={busy}
                value={family || undefined}
                placeholder={t('m3bFamily')}
                onChange={(v) => {
                  setFamily(v)
                  setVersion('')
                }}
                options={families.map((f) => ({ value: f.id, label: f.name }))}
              />
              <Button
                disabled={busy}
                onClick={() => {
                  setFamily('')
                  setVersion('')
                  setName('')
                }}
              >
                {t('m3bNewFamily')}
              </Button>
            </div>
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 240 }}
                aria-label={t('m3bVersion')}
                disabled={busy}
                value={version || undefined}
                placeholder={t('m3bVersion')}
                onChange={setVersion}
                options={versions.map((v) => ({ value: v.id, label: `${v.config.name} · ${v.ordinal}` }))}
              />
              <Button disabled={busy || !version} onClick={() => version && void openVersion(version)}>
                {t('m3bViewVersion')}
              </Button>
            </div>
            {!versions.length && <p className="qa-dim formal-note">{t('m3bVersionsEmpty')}</p>}
            {family && canManage && (
              <>
                <h4 className="formal-subhead">{t('m3bNewParams')}</h4>
                <div className="formal-toolbar">
                  {parameters(rank)}
                  {rank && predictionSelect}
                  <Button type="primary" disabled={busy || !version} onClick={() => void derive()}>
                    {t('m3bDerive')}
                  </Button>
                </div>
              </>
            )}
            <h4 className="formal-subhead">{t('m3bRun')}</h4>
            <div className="formal-toolbar">
              {!rank && (
                <Select
                  style={{ width: 190 }}
                  aria-label={t('backtestEngine')}
                  disabled={busy}
                  value={engine}
                  onChange={setEngine}
                  options={[
                    { value: 'qlib', label: t('backtestQlib') },
                    { value: 'baseline', label: t('backtestBaseline') },
                  ]}
                />
              )}
              <Button
                type="primary"
                disabled={busy || !version}
                onClick={() =>
                  void action('run:' + version + engine, async (key) => {
                    await api(rank ? 'prediction-backtests' : 'backtests', {
                      strategy_version_id: version,
                      ...(!rank ? { engine } : {}),
                    }, key)
                  })
                }
              >
                {t('m3bRun')}
              </Button>
            </div>
          </Panel>
          {canManage ? (
            <Panel title={t('m3bCreate')} testId="compare-create-panel">
              <div className="formal-toolbar">
                <Input
                  placeholder={t('m3bFamilyName')}
                  aria-label={t('m3bFamilyName')}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  style={{ width: 220 }}
                />
                <Select
                  style={{ width: 220 }}
                  aria-label={t('m3bKind')}
                  value={kind}
                  onChange={setKind}
                  options={[
                    { value: 'close_momentum', label: t('m3bRule') },
                    { value: 'prediction_topk_dropout', label: t('m3bRank') },
                  ]}
                />
                {!family && parameters(kind === 'prediction_topk_dropout')}
                {kind === 'prediction_topk_dropout' && !family && predictionSelect}
                <Button
                  type="primary"
                  disabled={!name.trim() || busy || (kind === 'prediction_topk_dropout' && !prediction)}
                  onClick={() => void createFamily()}
                >
                  {t('m3bCreate')}
                </Button>
              </div>
            </Panel>
          ) : (
            <Panel title={t('m3bVersion')}>
              {selectedVersion ? (
                <Descriptions column={1} size="small" bordered>
                  <Descriptions.Item label={t('m3bFamilyName')}>{selectedVersion.config.name}</Descriptions.Item>
                  <Descriptions.Item label={t('m3bKind')}>{term(t, selectedVersion.config.kind)}</Descriptions.Item>
                  <Descriptions.Item label={t('m3bHash')}>
                    <span className="qa-mono qa-small">{selectedVersion.sha256}</span>
                  </Descriptions.Item>
                </Descriptions>
              ) : (
                <p className="qa-dim formal-note">{t('m3bVersionsEmpty')}</p>
              )}
            </Panel>
          )}
        </div>
        <Panel
          title={t('m3bRuns')}
          flush
          testId="compare-runs-panel"
          extra={
            <Space size={8}>
              <span className="qa-dim formal-note">{t('m3bSelection')}</span>
              <Button
                type="primary"
                size="small"
                disabled={busy || selected.length < 2 || selected.length > 8}
                onClick={() =>
                  void action('compare:' + selected.join(','), async (key) => {
                    const refs = selected.map((id) => ({
                      kind: runItems.find((r) => r.task_id === id)!.kind,
                      run_id: id,
                    }))
                    setReport(await api<CompareReport>('backtest-comparisons', { runs: refs }, key))
                  })
                }
              >
                {t('m3bCompare')}
              </Button>
            </Space>
          }
        >
          {!runs && !error && (
            <div className="formal-loading">
              <Spin />
            </div>
          )}
          {runs && (
            <Table<CompareRun>
              className="qa-table"
              rowKey="task_id"
              size="small"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={runItems}
              locale={{ emptyText: t('m3bRunsEmpty') }}
              columns={[
                {
                  title: t('m3bSelect'),
                  width: 90,
                  render: (_v, row) => (
                    <Checkbox
                      aria-label={t('m3bSelect') + ' ' + row.task_id}
                      checked={selected.includes(row.task_id)}
                      disabled={row.status !== 'succeeded' || (!selected.includes(row.task_id) && selected.length >= 8)}
                      onChange={(e) =>
                        setSelected((ids) =>
                          e.target.checked ? [...ids, row.task_id] : ids.filter((id) => id !== row.task_id),
                        )
                      }
                    />
                  ),
                },
                {
                  title: tf('ui.taskId'),
                  dataIndex: 'task_id',
                  render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
                },
                {
                  title: t('m3bKind'),
                  dataIndex: 'kind',
                  width: 140,
                  render: (v: string) =>
                    v === 'backtest' ? tf('ui.backtestKind') : tf('ui.predictionBacktestKind'),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 120,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: t('m3bVersion'),
                  dataIndex: ['result', 'strategy_version_id'],
                  render: (v: string | undefined) =>
                    v ? (
                      <a className="qa-link qa-mono qa-small" onClick={() => void openVersion(v)}>
                        {short(v, 12)}
                      </a>
                    ) : (
                      '—'
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 320,
                  render: (_v, row) => {
                    const ref: CompareRef = { kind: row.kind, run_id: row.task_id }
                    return (
                      <Space size={8} wrap>
                        <a className="qa-link" onClick={() => void openRun(ref)}>
                          {t('m3bViewRun')}
                        </a>
                        {row.result?.strategy_version_id && (
                          <a className="qa-link" onClick={() => void openVersion(row.result!.strategy_version_id!)}>
                            {t('m3bViewVersion')}
                          </a>
                        )}
                        <a
                          className={busy || !row.result?.manifest || row.status !== 'succeeded' ? 'qa-dim' : 'qa-link'}
                          onClick={() => {
                            if (busy || !row.result?.manifest || row.status !== 'succeeded') return
                            void action('reproduce:' + row.task_id, async (key) => {
                              await api(route(ref) + '/' + row.task_id + '/reproductions', {}, key)
                            })
                          }}
                        >
                          {t('m3bReproduce')}
                        </a>
                        {row.can_cancel && (
                          <Popconfirm
                            title={t('confirmText')}
                            okText={t('confirm')}
                            cancelText={t('keep')}
                            onConfirm={() =>
                              action('cancel:' + row.task_id, async () => {
                                await api(route(ref) + '/' + row.task_id + '/cancel', { reason: 'user_request' })
                              })
                            }
                          >
                            <a className="qa-link">{t('cancelTask')}</a>
                          </Popconfirm>
                        )}
                      </Space>
                    )
                  },
                },
              ]}
              expandable={{
                rowExpandable: (row) => !!row.result && !row.result.manifest,
                expandedRowRender: () => <p className="qa-dim formal-note">{t('m3bLegacy')}</p>,
              }}
            />
          )}
        </Panel>
        <Panel
          title={t('m3bReports')}
          flush
          testId="compare-reports-panel"
          extra={
            cursor ? (
              <Button
                size="small"
                disabled={busy}
                onClick={async () => {
                  try {
                    const page = await api<{ items: ReportIndex[]; next_cursor: string | null }>(
                      'backtest-comparisons?before=' + cursor,
                    )
                    setReports((old) => [...old, ...page.items.filter((x) => !old.some((o) => o.id === x.id))])
                    setCursor(page.next_cursor)
                  } catch (e) {
                    fail(e)
                  }
                }}
              >
                {t('m3bMore')}
              </Button>
            ) : null
          }
        >
          <Table<ReportIndex>
            className="qa-table"
            rowKey="id"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={reports}
            locale={{ emptyText: t('m3bReportsEmpty') }}
            columns={[
              {
                title: tf('ui.id'),
                dataIndex: 'id',
                render: (v: string) => <span className="qa-mono qa-small">{short(v, 18)}</span>,
              },
              {
                title: tf('ui.createdAt'),
                dataIndex: 'created_at',
                width: 200,
                render: (v: string) =>
                  new Intl.DateTimeFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', {
                    dateStyle: 'medium',
                    timeStyle: 'short',
                    timeZone: 'Asia/Shanghai',
                  }).format(new Date(v)),
              },
              { title: tf('ui.memberCount'), dataIndex: 'members', width: 110 },
              {
                title: tf('ui.status'),
                width: 230,
                render: (_v, row) => (
                  <Tag color={row.integrity_valid === false ? 'error' : row.comparable ? 'success' : 'warning'}>
                    {t(row.integrity_valid === false ? 'm3bIntegrity' : row.comparable ? 'm3bComparable' : 'm3bNotComparable')}
                  </Tag>
                ),
              },
              {
                title: tf('ui.actions'),
                width: 210,
                render: (_v, row) => (
                  <Space size={10}>
                    <a className="qa-link" onClick={() => void openReport(row.id)}>
                      {t('m3bOpen')}
                    </a>
                    <a className="qa-link" onClick={() => void downloadReport(row.id)}>
                      {t('m3bExport')}
                    </a>
                  </Space>
                ),
              },
            ]}
          />
        </Panel>
        {report && (
          <Modal
            width={1180}
            open
            title={t('m3bReport')}
            onCancel={() => setReport(undefined)}
            footer={<Button onClick={() => setReport(undefined)}>{t('m3bClose')}</Button>}
          >
            <Alert type="warning" showIcon message={t('m3bHint')} />
            <p className="qa-dim formal-note" style={{ marginTop: 8 }}>
              {t('m3bShort')}
            </p>
            <Alert
              type={report.comparability.comparable ? 'info' : 'warning'}
              showIcon
              message={t(report.comparability.comparable ? 'm3bComparable' : 'm3bNotComparable')}
            />
            <h4 className="formal-subhead">{t('m3bDifferences')}</h4>
            {report.comparability.differences.map((d) => (
              <details key={d.field}>
                <summary>
                  {t('m3bField_' + d.field)}: {term(t, d.reason)}
                </summary>
                <pre className="formal-pre">{JSON.stringify(d.values, null, 2)}</pre>
              </details>
            ))}
            <h4 className="formal-subhead">{t('m3bMetrics')}</h4>
            <Table
              className="qa-table"
              rowKey="metric"
              size="small"
              pagination={false}
              dataSource={[...new Set(report.members.flatMap((m) => Object.keys(m.metrics.values)))].map((key) => ({
                metric: key,
              }))}
              columns={[
                {
                  title: t('m3bMetrics'),
                  dataIndex: 'metric',
                  width: 200,
                  render: (v: string) => term(t, 'm3bMetric_' + v),
                },
                ...report.members.map((m) => ({
                  title: `${m.manifest?.strategy?.name ?? m.run_id.slice(0, 8)} · ${m.run_id.slice(0, 6)}`,
                  key: m.run_id,
                  render: (_v: unknown, row: { metric: string }) => number(m.metrics.values[row.metric]),
                })),
              ]}
            />
            <h4 className="formal-subhead">{t('m3bEquity')}</h4>
            <Curves report={report} field="equity" label={t('m3bEquity')} initial={t('m3bInitial')} />
            <h4 className="formal-subhead">{t('m3bDrawdown')}</h4>
            <Curves report={report} field="drawdown" label={t('m3bDrawdown')} initial={t('m3bInitial')} />
            <h4 className="formal-subhead">{t('m3bSource')}</h4>
            {report.members.map((m) => (
              <div key={m.run_id} className="formal-row-actions" style={{ marginTop: 6 }}>
                <span className="qa-dim formal-note" style={{ margin: 0 }}>
                  {t('m3bRunId')}: <span className="qa-mono qa-small">{m.run_id}</span> · {m.reproduced_from ?? '—'}
                </span>
                <span className="qa-mono qa-small">{t('m3bHash')}: {m.result_sha256}</span>
                <Button
                  size="small"
                  onClick={() => {
                    setReport(undefined)
                    void openRun(m)
                  }}
                >
                  {t('m3bViewRun')}
                </Button>
                {m.strategy_version_id && (
                  <Button
                    size="small"
                    onClick={() => {
                      setReport(undefined)
                      void openVersion(m.strategy_version_id!)
                    }}
                  >
                    {t('m3bViewVersion')}
                  </Button>
                )}
                {m.reason && <span className="qa-dim formal-note">{term(t, m.reason)}</span>}
                {m.reason && m.original_metrics && (
                  <details>
                    <summary>{t('m3bLegacyValues')}</summary>
                    <pre className="formal-pre">{JSON.stringify(m.original_metrics, null, 2)}</pre>
                  </details>
                )}
              </div>
            ))}
            {error && <Alert type="error" showIcon message={term(t, error)} />}
            <div className="formal-row-actions">
              <Button disabled={busy} onClick={() => void downloadReport(report.comparison_id)}>
                {t('m3bExport')}
              </Button>
            </div>
          </Modal>
        )}
        {detail !== undefined && (
          <Modal
            open
            width={900}
            title={t('m3bViewRun')}
            onCancel={() => setDetail(undefined)}
            footer={<Button onClick={() => setDetail(undefined)}>{t('m3bClose')}</Button>}
          >
            <Alert type="warning" showIcon message={t('m3bHint')} />
            <pre className="formal-pre" style={{ maxHeight: 500, marginTop: 10 }}>
              {JSON.stringify(detail, null, 2)}
            </pre>
          </Modal>
        )}
        {versionDetail && (
          <Modal
            open
            title={t('m3bViewVersion')}
            onCancel={() => setVersionDetail(undefined)}
            footer={<Button onClick={() => setVersionDetail(undefined)}>{t('m3bClose')}</Button>}
          >
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={t('m3bVersion')}>
                {versionDetail.config.name} · {versionDetail.ordinal}
              </Descriptions.Item>
              <Descriptions.Item label={t('m3bParent')}>
                <span className="qa-mono qa-small">{versionDetail.parent_version_id ?? '—'}</span>
              </Descriptions.Item>
              <Descriptions.Item label={t('m3bHash')}>
                <span className="qa-mono qa-small">{versionDetail.sha256}</span>
              </Descriptions.Item>
            </Descriptions>
            <pre className="formal-pre" style={{ marginTop: 10 }}>
              {JSON.stringify(versionDetail.config, null, 2)}
            </pre>
            {Boolean(versionDetail.config.provenance.prediction_id) && (
              <div className="formal-row-actions">
                <Button
                  onClick={() => {
                    setVersionDetail(undefined)
                    document.getElementById('ml-predictions')?.scrollIntoView({ behavior: 'smooth' })
                  }}
                >
                  {t('trainingPredictions')}
                </Button>
              </div>
            )}
          </Modal>
        )}
      </Guard>
    </FormalPage>
  )
}

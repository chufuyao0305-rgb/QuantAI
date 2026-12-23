import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Alert, Select, Button, Input, Space } from 'antd'
import { BackLink, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 新建回测                                                            */
/* ------------------------------------------------------------------ */
type StrategyOption = { id: string; name: string; kind: string }

type PitDataset = { id: string; instrument_count: number; start_date: string; end_date: string }

type LakeRef = { first_session: string; last_session: string; sessions: number }

export function BacktestNewPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const { i18n } = useTranslation()
  const isZh = (i18n.language || 'zh').startsWith('zh')
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const strategies = useLoad<{ items: StrategyOption[] }>('strategies')
  const [strategyId, setStrategyId] = useState(search.get('strategy') ?? '')
  const initialEngine = search.get('engine')
  const [engine, setEngine] = useState<'baseline' | 'qlib' | 'pit' | 'pit_lake'>(
    initialEngine === 'baseline' || initialEngine === 'qlib' || initialEngine === 'pit' || initialEngine === 'pit_lake'
      ? initialEngine
      : 'pit_lake',
  )
  const [pitDatasetId, setPitDatasetId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pitDatasets = useLoad<{ items: PitDataset[] }>(engine === 'pit' ? 'pit-datasets' : null)
  const lakeRef = useLoad<{ manifest: LakeRef | null }>(engine === 'pit_lake' ? 'lake-research/reference' : null)
  const [lakeStart, setLakeStart] = useState('')
  const [lakeEnd, setLakeEnd] = useState('')
  const [lakeSymbols, setLakeSymbols] = useState('')
  const [lakeUniverseSize, setLakeUniverseSize] = useState('30')

  useEffect(() => {
    const first = pitDatasets.data?.items?.[0]?.id
    if (engine === 'pit' && !pitDatasetId && first) setPitDatasetId(first)
  }, [engine, pitDatasetId, pitDatasets.data])

  useEffect(() => {
    const m = lakeRef.data?.manifest
    if (engine === 'pit_lake' && m && !lakeStart && !lakeEnd) {
      const [y, mo, d] = m.last_session.split('-').map(Number)
      const oneYrAgo = y ? `${y - 1}-${String(mo).padStart(2, '0')}-${String(d).padStart(2, '0')}` : m.first_session
      setLakeStart(oneYrAgo < m.first_session ? m.first_session : oneYrAgo)
      setLakeEnd(m.last_session)
    }
  }, [engine, lakeRef.data, lakeStart, lakeEnd])

  const [codes, setCodes] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [preparing, setPreparing] = useState(false)
  const [prepareMsg, setPrepareMsg] = useState('')
  const strategyOptions = (strategies.data?.items ?? []).filter((s) =>
    engine === 'pit' || engine === 'pit_lake'
      ? s.kind === 'close_momentum' || s.kind === 'valuation_value' || s.kind === 'dsl_rules'
      : s.kind === 'close_momentum',
  )

  async function submit() {
    if (!strategyId || (engine === 'pit' && !pitDatasetId)) return
    setBusy(true)
    setError('')
    try {
      const body: Record<string, unknown> = { strategy_id: strategyId, engine }
      if (engine === 'pit') body.pit_dataset_id = pitDatasetId
      if (engine === 'pit_lake') {
        const syms = lakeSymbols.split(/[\n,，\s]+/).map((s) => s.trim()).filter(Boolean)
        body.lake_config = {
          ...(lakeStart ? { start_date: lakeStart } : {}),
          ...(lakeEnd ? { end_date: lakeEnd } : {}),
          universe_size: Number(lakeUniverseSize) || 30,
          ...(syms.length ? { symbols: syms } : {}),
        }
      }
      const task = await api<{ task_id: string }>('backtests', body, crypto.randomUUID(), 'POST')
      navigate('/backtests/' + task.task_id)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  async function prepareDataset() {
    const codeList = codes.split(/[\n,，\s]+/).map((s) => s.trim()).filter(Boolean)
    if (!codeList.length || !startDate || !endDate) return
    setPreparing(true)
    setPrepareMsg('')
    try {
      await api<{ task_id: string }>(
        'pit-datasets',
        { codes: codeList, start_date: startDate, end_date: endDate },
        crypto.randomUUID(),
        'POST',
      )
      setPrepareMsg(t('backtestPitPreparing'))
      pitDatasets.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setPrepareMsg(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setPreparing(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tn('nav.backtestsNew')}`}
      desc={tf('desc.backtestsNew')}
      status="live"
      actions={<BackLink to="/backtests" label={tn('nav.backtests')} />}
    >
      <Guard perm="backtests.submit">
        <Alert
          type="warning"
          showIcon
          message={
            engine === 'pit_lake'
              ? isZh
                ? '5 年 PIT 湖回测直接复用本地通达信日包与派生复权/ST 参考表，执行后复权、100 股整手、T+1、分板块涨跌停、历史印花税与滑点规则，仅供研究评估。'
                : '5Y PIT Lake backtest uses local TDX bars and derived corporate-action/ST tables with hfq, 100-share lots, T+1, board limits, stamp duty, and slippage.'
              : engine === 'pit'
                ? t('backtestPitScope')
                : t('backtestExploratory')
          }
        />
        <Panel title={t('backtestsTitle')} testId="backtest-new-panel">
          <p className="qa-dim formal-note">{t('backtestsHint')}</p>
          <Loadable loading={strategies.loading} error={strategies.error} reload={strategies.reload}>
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 260 }}
                value={strategyId || undefined}
                onChange={setStrategyId}
                aria-label={t('backtestSelect')}
                placeholder={t('backtestSelect')}
                options={strategyOptions.map((s) => ({ value: s.id, label: `${s.name} · ${s.kind}` }))}
              />
              <Select
                style={{ width: 250 }}
                value={engine}
                onChange={(v) => {
                  setEngine(v)
                  const current = (strategies.data?.items ?? []).find((s) => s.id === strategyId)
                  const compatible = current && (v === 'pit' || v === 'pit_lake'
                    ? current.kind === 'close_momentum' || current.kind === 'valuation_value' || current.kind === 'dsl_rules'
                    : current.kind === 'close_momentum')
                  if (!compatible) setStrategyId('')
                }}
                aria-label={t('backtestEngine')}
                options={[
                  { value: 'pit_lake', label: isZh ? '时点湖回测（5 年 TDX 湖）' : 'PIT Lake (5Y TDX)' },
                  { value: 'pit', label: t('backtestPit') },
                  { value: 'qlib', label: t('backtestQlib') },
                  { value: 'baseline', label: t('backtestBaseline') },
                ]}
              />
              <Button
                type="primary"
                disabled={busy || !strategyId || (engine === 'pit' && !pitDatasetId)}
                onClick={() => void submit()}
              >
                {t('backtestRun')}
              </Button>
            </div>
            {!strategies.loading && strategyOptions.length === 0 && (
              <Alert
                type="info"
                showIcon
                message={t('backtestNoStrategy')}
                action={
                  <Button size="small" onClick={() => navigate('/strategies')}>
                    {t('backtestGoStrategies')}
                  </Button>
                }
              />
            )}
          </Loadable>
          {engine === 'pit_lake' && (
            <Panel title={isZh ? '5 年 PIT 湖回测区间与股票池' : '5Y PIT Lake Backtest Window & Universe'} flush>
              <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 10 }}>
                {lakeRef.data?.manifest ? (
                  <p className="qa-dim qa-small qa-mono" style={{ margin: 0 }}>
                    {isZh ? '当前湖覆盖：' : 'Lake coverage: '}
                    {lakeRef.data.manifest.first_session} → {lakeRef.data.manifest.last_session} ({lakeRef.data.manifest.sessions})
                  </p>
                ) : (
                  <Alert
                    type="warning"
                    showIcon
                    message={isZh ? 'PIT 湖参考表尚未构建，请先在「实验与训练」页重建湖参考表。' : 'PIT lake reference tables not built yet.'}
                  />
                )}
                <Space wrap>
                  <Input type="date" value={lakeStart} onChange={(e) => setLakeStart(e.target.value)} aria-label={t('backtestPitStart')} />
                  <Input type="date" value={lakeEnd} onChange={(e) => setLakeEnd(e.target.value)} aria-label={t('backtestPitEnd')} />
                  <Input
                    type="number"
                    style={{ width: 120 }}
                    value={lakeUniverseSize}
                    onChange={(e) => setLakeUniverseSize(e.target.value)}
                    addonBefore="Top"
                  />
                </Space>
                <Input.TextArea
                  rows={2}
                  value={lakeSymbols}
                  onChange={(e) => setLakeSymbols(e.target.value)}
                  placeholder={isZh ? '可选：指定证券代码（如 600519.SH, 000001.SZ）；留空则按每月末之前的成交额选取 Top N 非 ST 股票' : 'Optional symbols (e.g. 600519.SH); leave blank for a month-end point-in-time top-N universe'}
                />
              </div>
            </Panel>
          )}
          {engine === 'pit' && <Alert type="info" showIcon message={t('backtestPitScope')} />}
          {engine === 'pit' && (
            <Panel title={t('backtestPitDataset')} flush>
              <div style={{ padding: 12 }}>
                <Loadable loading={pitDatasets.loading} error={pitDatasets.error} reload={pitDatasets.reload}>
                  <Select
                    style={{ width: '100%' }}
                    value={pitDatasetId || undefined}
                    onChange={setPitDatasetId}
                    aria-label={t('backtestPitSelect')}
                    placeholder={t('backtestPitSelect')}
                    options={(pitDatasets.data?.items ?? []).map((d) => ({
                      value: d.id,
                      label: `${d.instrument_count} · ${d.start_date} → ${d.end_date} · ${d.id.slice(0, 8)}`,
                    }))}
                  />
                  {(pitDatasets.data?.items ?? []).length === 0 && !pitDatasets.loading && (
                    <p className="qa-dim">{t('backtestPitEmpty')}</p>
                  )}
                </Loadable>
              </div>
              <div style={{ padding: '0 12px 12px', display: 'flex', flexDirection: 'column', gap: 8 }}>
                <Input.TextArea
                  rows={3}
                  value={codes}
                  onChange={(e) => setCodes(e.target.value)}
                  placeholder={t('backtestPitCodes')}
                />
                <Space wrap>
                  <Input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} aria-label={t('backtestPitStart')} />
                  <Input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} aria-label={t('backtestPitEnd')} />
                  <Button disabled={preparing} onClick={() => void prepareDataset()}>
                    {t('backtestPitSubmit')}
                  </Button>
                </Space>
                {prepareMsg && <p className="qa-dim">{prepareMsg}</p>}
              </div>
            </Panel>
          )}
          {error && <Alert type="error" showIcon message={term(t, error)} />}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

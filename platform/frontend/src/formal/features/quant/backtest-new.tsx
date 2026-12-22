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

export function BacktestNewPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const strategies = useLoad<{ items: StrategyOption[] }>('strategies')
  const [strategyId, setStrategyId] = useState(search.get('strategy') ?? '')
  const initialEngine = search.get('engine')
  const [engine, setEngine] = useState<'baseline' | 'qlib' | 'pit'>(
    initialEngine === 'baseline' || initialEngine === 'qlib' || initialEngine === 'pit' ? initialEngine : 'pit',
  )
  const [pitDatasetId, setPitDatasetId] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pitDatasets = useLoad<{ items: PitDataset[] }>(engine === 'pit' ? 'pit-datasets' : null)
  useEffect(() => {
    const first = pitDatasets.data?.items?.[0]?.id
    if (engine === 'pit' && !pitDatasetId && first) setPitDatasetId(first)
  }, [engine, pitDatasetId, pitDatasets.data])
  const [codes, setCodes] = useState('')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [preparing, setPreparing] = useState(false)
  const [prepareMsg, setPrepareMsg] = useState('')
  const strategyOptions = (strategies.data?.items ?? []).filter((s) =>
    engine === 'pit' ? s.kind === 'close_momentum' || s.kind === 'valuation_value' : s.kind === 'close_momentum',
  )

  async function submit() {
    if (!strategyId || (engine === 'pit' && !pitDatasetId)) return
    setBusy(true)
    setError('')
    try {
      const body: Record<string, unknown> = { strategy_id: strategyId, engine }
      if (engine === 'pit') body.pit_dataset_id = pitDatasetId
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
        <Alert type="warning" showIcon message={engine === 'pit' ? t('backtestPitScope') : t('backtestExploratory')} />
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
                style={{ width: 220 }}
                value={engine}
                onChange={(v) => {
                  setEngine(v)
                  const current = (strategies.data?.items ?? []).find((s) => s.id === strategyId)
                  const compatible = current && (v === 'pit'
                    ? current.kind === 'close_momentum' || current.kind === 'valuation_value'
                    : current.kind === 'close_momentum')
                  if (!compatible) setStrategyId('')
                }}
                aria-label={t('backtestEngine')}
                options={[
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

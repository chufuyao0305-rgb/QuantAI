import { Alert, Button, Input, Select, Space, Table } from 'antd'
import { Panel } from '../../kit'
import { useJointLabels } from './joint-controller'
import type { JointCandidate, JointModel, JointQuote, MapVersion, Prediction } from './joint-types'

type JointSubmitPanelProps = {
  predictions: Prediction[]
  maps: MapVersion[]
  models: JointModel[]
  prediction: string
  setPrediction: (v: string) => void
  map: string
  setMap: (v: string) => void
  model: string
  setModel: (v: string) => void
  limit: number
  setLimit: (v: number) => void
  language: string
  setLanguage: (v: string) => void
  mode: string
  asOf: string
  busy: boolean
  canSubmit: boolean
  quote: JointQuote | undefined
  numeric: (value: number | null) => string
  onPrecheck: () => Promise<void>
  onSubmit: () => Promise<void>
}

export function JointSubmitPanel(props: JointSubmitPanelProps) {
  const { t } = useJointLabels()
  const {
    predictions,
    maps,
    models,
    prediction,
    setPrediction,
    map,
    setMap,
    model,
    setModel,
    limit,
    setLimit,
    language,
    setLanguage,
    mode,
    asOf,
    busy,
    canSubmit,
    quote,
    numeric,
    onPrecheck,
    onSubmit,
  } = props

  return (
    <Panel title={t('jointTitle')} testId="joint-submit-panel">
      <div className="formal-toolbar">
        <Select
          style={{ minWidth: 240 }}
          aria-label={t('jointPrediction')}
          placeholder={t('jointEmptySource')}
          disabled={busy}
          value={prediction || undefined}
          onChange={setPrediction}
          options={predictions.map((p) => ({ value: p.id, label: `${p.id} · ${p.as_of}` }))}
        />
        <Select
          style={{ minWidth: 190 }}
          aria-label={t('jointMapping')}
          placeholder={t('jointMapping')}
          disabled={busy}
          value={map || undefined}
          onChange={setMap}
          options={maps.map((m) => ({ value: m.id, label: m.config.name }))}
        />
        <Select
          style={{ minWidth: 220 }}
          aria-label={t('jointModel')}
          placeholder={t('jointModel')}
          disabled={busy}
          value={model || undefined}
          onChange={setModel}
          options={models.map((m) => ({ value: m.id, label: `${m.name} · ${m.max_output_tokens}` }))}
        />
        <Space size={6}>
          <span className="qa-dim">{t('jointLimit')}</span>
          <Input
            type="number"
            min={1}
            max={5}
            step={1}
            style={{ width: 80 }}
            aria-label={t('jointLimit')}
            disabled={busy}
            value={limit}
            onChange={(e) => setLimit(Number(e.target.value))}
          />
        </Space>
        <Select
          style={{ width: 110 }}
          aria-label={t('jointLanguage')}
          disabled={busy}
          value={language}
          onChange={setLanguage}
          options={[
            { value: 'zh', label: t('jointZh') },
            { value: 'en', label: t('jointEn') },
          ]}
        />
        <Button type="primary" disabled={!canSubmit} loading={busy} onClick={() => void onPrecheck()}>
          {t('jointPrecheck')}
        </Button>
      </div>
      <p className="qa-dim formal-note">
        {t('jointAsOf')}: <span className="qa-mono">{asOf || '—'}</span>
      </p>
      {maps.length === 0 && <Alert type="info" showIcon message={t('jointMapEmpty')} />}
      {quote && (
        <>
          <h4 className="formal-subhead">{t('jointQuote')}</h4>
          <p className="qa-dim formal-note">
            {t('jointCount')}: {quote.candidate_count} · {t('jointTokens')}: {quote.output_token_upper} ·{' '}
            {t('jointCost')}: {quote.estimated_amount} {quote.currency}
          </p>
          {mode === 'offline_contract' && <p className="qa-dim formal-note">{t('jointNoExternal')}</p>}
          <Table<JointCandidate>
            className="qa-table"
            rowKey="instrument"
            size="small"
            pagination={false}
            dataSource={quote.candidates}
            columns={[
              { title: t('jointSymbol'), dataIndex: 'instrument' },
              { title: t('jointQuantRank'), dataIndex: 'quant_rank', width: 110 },
              {
                title: t('jointOriginal'),
                dataIndex: 'raw_score',
                width: 140,
                render: (v: number) => numeric(v),
              },
              {
                title: t('jointStatus'),
                width: 160,
                render: (_v, row) => (row.selected ? t('jointEvaluating') : t('TOP_N_LIMIT')),
              },
            ]}
          />
          <div className="formal-row-actions">
            <Button type="primary" disabled={busy} onClick={() => void onSubmit()}>
              {t('jointSubmit')}
            </Button>
          </div>
        </>
      )}
    </Panel>
  )
}

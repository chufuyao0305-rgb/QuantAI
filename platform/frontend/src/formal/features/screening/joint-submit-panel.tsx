import { Alert, Button, Input, Select, Space, Table, Tag } from 'antd'
import { Panel } from '../../kit'
import { useJointLabels } from './joint-controller'
import type { JointCandidate, JointModel, JointQuote, LakeSource, MapVersion, Prediction } from './joint-types'

type JointSubmitPanelProps = {
  sourceKind: 'lake_research' | 'prediction'
  setSourceKind: (v: 'lake_research' | 'prediction') => void
  lakeSources: LakeSource[]
  lakeTaskId: string
  setLakeTaskId: (v: string) => void
  selectedLakeSource: LakeSource | undefined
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
    sourceKind,
    setSourceKind,
    lakeSources,
    lakeTaskId,
    setLakeTaskId,
    selectedLakeSource,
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
          style={{ width: 210 }}
          aria-label="Quant source kind"
          disabled={busy}
          value={sourceKind}
          onChange={setSourceKind}
          options={[
            { value: 'lake_research', label: '5年 PIT 湖滚动研究 (全市场)' },
            { value: 'prediction', label: '注册预测快照' },
          ]}
        />
        {sourceKind === 'lake_research' ? (
          <Select
            style={{ minWidth: 300 }}
            aria-label="Lake research source"
            placeholder="选择已完成的 5 年湖滚动研究"
            disabled={busy}
            value={lakeTaskId || undefined}
            onChange={setLakeTaskId}
            options={lakeSources.map((s) => ({
              value: s.task_id,
              disabled: !s.available,
              label: `${s.task_id.slice(0, 8)} · ${s.as_of} · IC=${s.evidence.oos_rank_ic_mean?.toFixed(4) ?? '—'} · ${s.evidence.reconciliation_passed ? '对账PASS' : '未对账'}`,
            }))}
          />
        ) : (
          <Select
            style={{ minWidth: 240 }}
            aria-label={t('jointPrediction')}
            placeholder={t('jointEmptySource')}
            disabled={busy}
            value={prediction || undefined}
            onChange={setPrediction}
            options={predictions.map((p) => ({ value: p.id, label: `${p.id} · ${p.as_of}` }))}
          />
        )}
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
            max={20}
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
      {sourceKind === 'lake_research' && selectedLakeSource && (
        <Space wrap size={[6, 6]} style={{ marginBottom: 10 }}>
          <Tag color="blue">全市场池 Top {selectedLakeSource.universe_size ?? '—'}</Tag>
          <Tag color="cyan">OOS Rank IC: {selectedLakeSource.evidence.oos_rank_ic_mean?.toFixed(4) ?? '—'}</Tag>
          <Tag color="cyan">Rank ICIR: {selectedLakeSource.evidence.oos_rank_icir?.toFixed(4) ?? '—'}</Tag>
          <Tag color={selectedLakeSource.evidence.reconciliation_passed ? 'green' : 'red'}>
            账本对账: {selectedLakeSource.evidence.reconciliation_passed ? 'PASS' : 'FAIL'}
          </Tag>
          {selectedLakeSource.evidence.top_features.slice(0, 3).map((f) => (
            <Tag key={f.feature}>特征 {f.feature}</Tag>
          ))}
        </Space>
      )}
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

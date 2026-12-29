import { Alert, Button, Input, Select, Space, Switch, Table, Tag, Tooltip } from 'antd'
import { Panel } from '../../kit'
import { useJointLabels } from './joint-controller'
import type { JointCandidate, JointModel, JointQuote, LakeSource, MapVersion, Prediction, ScreenSource } from './joint-types'

type JointSubmitPanelProps = {
  sourceKind: 'lake_research' | 'screen_cross_section' | 'prediction'
  setSourceKind: (v: 'lake_research' | 'screen_cross_section' | 'prediction') => void
  lakeSources: LakeSource[]
  lakeTaskId: string
  setLakeTaskId: (v: string) => void
  selectedLakeSource: LakeSource | undefined
  screenSources: ScreenSource[]
  screenTaskId: string
  setScreenTaskId: (v: string) => void
  selectedScreenSource: ScreenSource | undefined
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
  evidenceProfile: 'pit_rich_v2' | 'bars_v1'
  setEvidenceProfile: (v: 'pit_rich_v2' | 'bars_v1') => void
  blindEval: boolean
  setBlindEval: (v: boolean) => void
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
  const { t, instance } = useJointLabels()
  const isZh = (instance.language || 'zh').startsWith('zh')
  const {
    sourceKind,
    setSourceKind,
    lakeSources,
    lakeTaskId,
    setLakeTaskId,
    selectedLakeSource,
    screenSources,
    screenTaskId,
    setScreenTaskId,
    selectedScreenSource,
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
    evidenceProfile,
    setEvidenceProfile,
    blindEval,
    setBlindEval,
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
          style={{ width: 225 }}
          aria-label="Quant source kind"
          disabled={busy}
          value={sourceKind}
          onChange={setSourceKind}
          options={[
            { value: 'lake_research', label: isZh ? '5年 PIT 湖滚动研究 (全市场)' : '5Y PIT Lake Research' },
            { value: 'screen_cross_section', label: isZh ? '多因子条件选股结果池' : 'Cross-Section Screen Pool' },
            { value: 'prediction', label: isZh ? '注册预测快照' : 'Registered Prediction' },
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
        ) : sourceKind === 'screen_cross_section' ? (
          <Select
            style={{ minWidth: 300 }}
            aria-label="Cross-section screen source"
            placeholder={isZh ? '选择已完成的多因子条件选股结果' : 'Select completed screen run'}
            disabled={busy}
            value={screenTaskId || undefined}
            onChange={setScreenTaskId}
            options={screenSources.map((s) => ({
              value: s.task_id,
              label: `${s.task_id.slice(0, 8)} · ${s.as_of} · Top ${s.total}${s.matched_count != null ? `/${s.matched_count}` : ''}`,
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
        <Select
          style={{ width: 215 }}
          aria-label="Evidence profile"
          disabled={busy}
          value={evidenceProfile}
          onChange={setEvidenceProfile}
          options={[
            { value: 'pit_rich_v2', label: isZh ? 'PIT 多维证据包 (v2)' : 'PIT Rich Bundle (v2)' },
            { value: 'bars_v1', label: isZh ? '经典 4 日 K 线 (v1)' : 'Classic 4-Bar (v1)' },
          ]}
        />
        <Tooltip
          title={
            isZh
              ? '开启后将从发给 AI 的证据中移除量化排名、分数与立场，实现独立双盲打分，避免锚定偏差。'
              : 'Strips quant rank, score and stance from the LLM prompt to prevent anchoring bias.'
          }
        >
          <Space size={6}>
            <Switch size="small" checked={blindEval} onChange={setBlindEval} disabled={busy} />
            <span className="qa-small">{isZh ? '双盲去锚定' : 'Blind Eval'}</span>
          </Space>
        </Tooltip>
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
      {sourceKind === 'screen_cross_section' && selectedScreenSource && (
        <Space wrap size={[6, 6]} style={{ marginBottom: 10 }}>
          <Tag color="blue">{isZh ? `选股候选池 ${selectedScreenSource.total} 只` : `Pool ${selectedScreenSource.total}`}</Tag>
          {selectedScreenSource.matched_count != null && (
            <Tag color="cyan">{isZh ? `命中 ${selectedScreenSource.matched_count} 只` : `Matched ${selectedScreenSource.matched_count}`}</Tag>
          )}
          {Object.entries(selectedScreenSource.factor_weights || {}).slice(0, 4).map(([f, w]) => (
            <Tag key={f}>{f}: {w}</Tag>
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
          {mode === 'replay' && <p className="qa-dim formal-note">{t('jointNoExternal')}</p>}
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

import { Button, Descriptions, Input, Select } from 'antd'
import { Panel } from '../../kit'
import { term } from '../shared'
import { useCompareLabels } from './compare-controller'
import type { Family, StrategyVersion } from './compare-types'

type Props = {
  canManage: boolean
  busy: boolean
  families: Family[]
  family: string
  onSelectFamily: (id: string) => void
  onResetFamily: () => void
  versions: StrategyVersion[]
  version: string
  onSelectVersion: (id: string) => void
  onOpenVersion: (id: string) => void
  selectedVersion?: StrategyVersion
  rank: boolean
  kind: string
  onKindChange: (kind: string) => void
  name: string
  onNameChange: (name: string) => void
  windowSize: number
  onWindowChange: (value: number) => void
  topk: number
  onTopkChange: (value: number) => void
  drop: number
  onDropChange: (value: number) => void
  predictions: { id: string }[]
  prediction: string
  onPredictionChange: (id: string) => void
  engine: string
  onEngineChange: (engine: string) => void
  onDerive: () => void
  onRunBacktest: () => void
  onCreateFamily: () => void
}

export function CompareStrategyPanels({
  canManage,
  busy,
  families,
  family,
  onSelectFamily,
  onResetFamily,
  versions,
  version,
  onSelectVersion,
  onOpenVersion,
  selectedVersion,
  rank,
  kind,
  onKindChange,
  name,
  onNameChange,
  windowSize,
  onWindowChange,
  topk,
  onTopkChange,
  drop,
  onDropChange,
  predictions,
  prediction,
  onPredictionChange,
  engine,
  onEngineChange,
  onDerive,
  onRunBacktest,
  onCreateFamily,
}: Props) {
  const { t } = useCompareLabels()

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
            onChange={(e) => onTopkChange(Number(e.target.value))}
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
            onChange={(e) => onDropChange(Number(e.target.value))}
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
          onChange={(e) => onWindowChange(Number(e.target.value))}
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
      onChange={onPredictionChange}
      options={predictions.map((p) => ({ value: p.id, label: p.id }))}
    />
  )

  return (
    <div className="formal-grid-2">
      <Panel title={t('m3bFamily')} testId="compare-family-panel">
        <div className="formal-toolbar">
          <Select
            style={{ minWidth: 220 }}
            aria-label={t('m3bFamily')}
            disabled={busy}
            value={family || undefined}
            placeholder={t('m3bFamily')}
            onChange={onSelectFamily}
            options={families.map((f) => ({ value: f.id, label: f.name }))}
          />
          <Button disabled={busy} onClick={onResetFamily}>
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
            onChange={onSelectVersion}
            options={versions.map((v) => ({ value: v.id, label: `${v.config.name} · ${v.ordinal}` }))}
          />
          <Button disabled={busy || !version} onClick={() => version && onOpenVersion(version)}>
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
              <Button type="primary" disabled={busy || !version} onClick={onDerive}>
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
              onChange={onEngineChange}
              options={[
                { value: 'qlib', label: t('backtestQlib') },
                { value: 'baseline', label: t('backtestBaseline') },
              ]}
            />
          )}
          <Button type="primary" disabled={busy || !version} onClick={onRunBacktest}>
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
              onChange={(e) => onNameChange(e.target.value)}
              style={{ width: 220 }}
            />
            <Select
              style={{ width: 220 }}
              aria-label={t('m3bKind')}
              value={kind}
              onChange={onKindChange}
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
              onClick={onCreateFamily}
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
  )
}

import { Button, Descriptions, Input, Select, Space, Switch, Tag } from 'antd'
import { Panel } from '../../kit'
import { useJointLabels } from './joint-controller'
import type { MapVersion } from './joint-types'

export function JointMapDetails({ mapping }: { mapping: MapVersion }) {
  const { tf, t, instance } = useJointLabels()
  const isZh = (instance.language || 'zh').startsWith('zh')
  const isGate = mapping.config.fusion_mode === 'risk_gate'
  return (
    <Descriptions column={2} size="small" bordered>
      <Descriptions.Item label={t('jointMappingName')}>{mapping.config.name}</Descriptions.Item>
      <Descriptions.Item label={t('jointWeight')}>{mapping.config.quant_weight}</Descriptions.Item>
      <Descriptions.Item label={isZh ? '融合模式' : 'Fusion Mode'}>
        <Tag color={isGate ? 'purple' : 'default'}>
          {isGate ? (isZh ? '风险否决 + 置信度门控' : 'Risk Gate') : (isZh ? '线性加权' : 'Linear')}
        </Tag>
      </Descriptions.Item>
      <Descriptions.Item label={isZh ? '公式版本' : 'Formula'}>
        <span className="qa-mono qa-small">{mapping.config.formula_version}</span>
      </Descriptions.Item>
      {isGate ? (
        <>
          <Descriptions.Item label={isZh ? 'AI 否决阈值' : 'Veto AI Threshold'}>
            {mapping.config.veto_ai_threshold ?? 35}
          </Descriptions.Item>
          <Descriptions.Item label={isZh ? '降权系数 / 门控' : 'Penalty / Gating'}>
            {mapping.config.veto_penalty ?? '0.35'} /{' '}
            {mapping.config.confidence_gating !== false ? (isZh ? '开启' : 'On') : (isZh ? '关闭' : 'Off')}
          </Descriptions.Item>
        </>
      ) : (
        <>
          <Descriptions.Item label={t('jointUp')}>{mapping.config.up_session}</Descriptions.Item>
          <Descriptions.Item label={t('jointDown')}>{mapping.config.down_session}</Descriptions.Item>
          <Descriptions.Item label={t('jointFlat')}>{mapping.config.flat_session}</Descriptions.Item>
        </>
      )}
      <Descriptions.Item label={tf('ui.id')}>
        <span className="qa-mono qa-small">{mapping.id}</span>
      </Descriptions.Item>
      <Descriptions.Item label="SHA-256" span={2}>
        <span className="qa-mono qa-small">{mapping.sha256}</span>
      </Descriptions.Item>
    </Descriptions>
  )
}

type JointMappingPanelProps = {
  canMap: boolean
  maps: MapVersion[]
  name: string
  setName: (v: string) => void
  weight: string
  setWeight: (v: string) => void
  fusionMode: 'risk_gate' | 'linear'
  setFusionMode: (v: 'risk_gate' | 'linear') => void
  vetoAiThreshold: number
  setVetoAiThreshold: (v: number) => void
  vetoPenalty: string
  setVetoPenalty: (v: string) => void
  confidenceGating: boolean
  setConfidenceGating: (v: boolean) => void
  up: number
  setUp: (v: number) => void
  down: number
  setDown: (v: number) => void
  flat: number
  setFlat: (v: number) => void
  busy: boolean
  onSaveMap: () => Promise<void>
}

export function JointMappingPanel(props: JointMappingPanelProps) {
  const { t, instance } = useJointLabels()
  const isZh = (instance.language || 'zh').startsWith('zh')
  const {
    canMap,
    maps,
    name,
    setName,
    weight,
    setWeight,
    fusionMode,
    setFusionMode,
    vetoAiThreshold,
    setVetoAiThreshold,
    vetoPenalty,
    setVetoPenalty,
    confidenceGating,
    setConfidenceGating,
    up,
    setUp,
    down,
    setDown,
    flat,
    setFlat,
    busy,
    onSaveMap,
  } = props

  if (!canMap) {
    return (
      <Panel title={t('jointMapping')}>
        <p className="qa-dim formal-note">{t('jointMapEmpty')}</p>
        {maps.length > 0 &&
          maps.map((m) => (
            <div key={m.id}>
              <JointMapDetails mapping={m} />
            </div>
          ))}
      </Panel>
    )
  }

  return (
    <Panel title={t('jointMappingCreate')} testId="joint-mapping-panel">
      <div className="formal-toolbar">
        <Input
          placeholder={t('jointMappingName')}
          aria-label={t('jointMappingName')}
          value={name}
          onChange={(e) => setName(e.target.value)}
          style={{ width: 190 }}
        />
        <Select
          style={{ width: 205 }}
          aria-label="Fusion mode"
          value={fusionMode}
          onChange={setFusionMode}
          disabled={busy}
          options={[
            { value: 'risk_gate', label: isZh ? '风险否决 + 置信度门控' : 'Risk Gate + Confidence' },
            { value: 'linear', label: isZh ? '经典线性加权' : 'Classic Linear Blend' },
          ]}
        />
        <Input
          type="number"
          min={0}
          max={1}
          step={0.001}
          aria-label={t('jointWeight')}
          addonBefore={t('jointWeight')}
          value={weight}
          onChange={(e) => setWeight(e.target.value)}
          style={{ width: 170 }}
        />
        {fusionMode === 'risk_gate' ? (
          <>
            <Input
              type="number"
              min={0}
              max={100}
              step={1}
              aria-label="AI veto threshold"
              addonBefore={isZh ? '否决阈值' : 'Veto <'}
              value={vetoAiThreshold}
              onChange={(e) => setVetoAiThreshold(Number(e.target.value))}
              style={{ width: 155 }}
            />
            <Input
              type="number"
              min={0}
              max={1}
              step={0.05}
              aria-label="Veto penalty"
              addonBefore={isZh ? '降权比例' : 'Penalty'}
              value={vetoPenalty}
              onChange={(e) => setVetoPenalty(e.target.value)}
              style={{ width: 165 }}
            />
            <Space size={6}>
              <Switch size="small" checked={confidenceGating} onChange={setConfidenceGating} disabled={busy} />
              <span className="qa-small">{isZh ? '置信度门控' : 'Confidence Gate'}</span>
            </Space>
          </>
        ) : (
          (
            [
              ['jointUp', up, setUp],
              ['jointDown', down, setDown],
              ['jointFlat', flat, setFlat],
            ] as const
          ).map(([key, value, set]) => (
            <Input
              key={key}
              type="number"
              min={0}
              max={100}
              step={1}
              aria-label={t(key)}
              addonBefore={t(key)}
              value={value}
              onChange={(e) => set(Number(e.target.value))}
              style={{ width: 185 }}
            />
          ))
        )}
        <Button type="primary" disabled={busy || !name.trim()} onClick={() => void onSaveMap()}>
          {t('jointMappingCreate')}
        </Button>
      </div>
      <p className="qa-dim formal-note">
        {fusionMode === 'risk_gate' ? (
          isZh ? (
            <>风险否决 + 置信度门控：依据 AI 置信度动态缩放权重（高 100% / 中 70% / 低 35%）；当触发 PIT 高危财报红旗或中高置信度 AI 低分看空时执行降权与排序后置。</>
          ) : (
            <>Risk gate mode scales AI weight by confidence (high 100% / medium 70% / low 35%) and penalizes/demotes high-risk fundamental flags or confident low AI scores.</>
          )
        ) : isZh ? (
          <>注：涨 / 跌 / 平标签映射分仅在模型未返回直出 <code>ai_score</code>（或旧记录回退）时生效；当前 DeepSeek 实跑模式默认直接使用模型输出的 <code>ai_score</code> 与量化权重融合。</>
        ) : (
          <>Note: Up/Down/Flat label scores only apply as a fallback when a model returns no direct <code>ai_score</code>. Live DeepSeek runs fuse the model-supplied <code>ai_score</code> directly with the quant weight.</>
        )}
      </p>
    </Panel>
  )
}

import { Button, Descriptions, Input } from 'antd'
import { Panel } from '../../kit'
import { useJointLabels } from './joint-controller'
import type { MapVersion } from './joint-types'

export function JointMapDetails({ mapping }: { mapping: MapVersion }) {
  const { tf, t } = useJointLabels()
  return (
    <Descriptions column={2} size="small" bordered>
      <Descriptions.Item label={t('jointMappingName')}>{mapping.config.name}</Descriptions.Item>
      <Descriptions.Item label={t('jointWeight')}>{mapping.config.quant_weight}</Descriptions.Item>
      <Descriptions.Item label={t('jointUp')}>{mapping.config.up_session}</Descriptions.Item>
      <Descriptions.Item label={t('jointDown')}>{mapping.config.down_session}</Descriptions.Item>
      <Descriptions.Item label={t('jointFlat')}>{mapping.config.flat_session}</Descriptions.Item>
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
  const { t } = useJointLabels()
  const { canMap, maps, name, setName, weight, setWeight, up, setUp, down, setDown, flat, setFlat, busy, onSaveMap } =
    props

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
          style={{ width: 200 }}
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
        {(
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
            style={{ width: 190 }}
          />
        ))}
        <Button type="primary" disabled={busy || !name.trim()} onClick={() => void onSaveMap()}>
          {t('jointMappingCreate')}
        </Button>
      </div>
      <p className="qa-dim formal-note">{t('jointFormula')}</p>
    </Panel>
  )
}

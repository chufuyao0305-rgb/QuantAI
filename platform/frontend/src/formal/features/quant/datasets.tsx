import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable } from '../../kit'
import { useEffect, useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Input, Alert, Select, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import i18n from '../../i18n'
import { fmtCnTime, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

type QuantDataset = {
  id: string
  name: string
  kind?: string
  synthetic?: boolean
  config: {
    securities?: number
    sessions?: number
    seed?: number
    pit_dataset_id?: string
    prefer_adjust?: string
    instrument_count?: number
    session_count?: number
  }
  created_at: string
  factor_version: string
  factor_spec: { window_sessions: number; available_at: string; source: string; expressions: Record<string, string> }
}

type PitDatasetOption = {
  id: string
  version: string
  instrument_count: number
  start_date: string
  end_date: string
}

export function QuantDatasetsTablePage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const zh = i18n.language !== 'en'
  const { data, loading, error, reload } = useLoad<{ items: QuantDataset[] }>('datasets')
  const pitList = useLoad<{ items: PitDatasetOption[] }>('pit-datasets')
  const pitItems = pitList.data?.items ?? []
  const [kind, setKind] = useState<'pit_real' | 'synthetic_multi'>('pit_real')
  const [pitDatasetId, setPitDatasetId] = useState('')
  const [preferAdjust, setPreferAdjust] = useState<'hfq' | 'raw'>('hfq')
  const [name, setName] = useState('')
  const [securities, setSecurities] = useState('5')
  const [sessions, setSessions] = useState('60')
  const [seed, setSeed] = useState('42')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    if (!pitDatasetId && pitItems.length > 0) setPitDatasetId(pitItems[0].id)
  }, [pitItems, pitDatasetId])

  async function create() {
    setBusy(true)
    setActionError('')
    try {
      const payload =
        kind === 'pit_real'
          ? {
              name: name.trim(),
              kind: 'pit_real',
              config: { pit_dataset_id: pitDatasetId, prefer_adjust: preferAdjust },
            }
          : {
              name: name.trim(),
              kind: 'synthetic_multi',
              config: { securities: Number(securities), sessions: Number(sessions), seed: Number(seed) },
            }
      await api('datasets', payload)
      setName('')
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.quant')} · ${tn('nav.quantData')}`}
      desc={tf('desc.quantDatasets')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={() => { reload(); pitList.reload() }}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="datasets.read">
        <Panel title={t('datasetsTitle')} flush testId="datasets-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('datasetsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<QuantDataset>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('datasetsEmpty') }}
              columns={[
                { title: t('datasetName'), dataIndex: 'name' },
                {
                  title: zh ? '数据源' : 'Source',
                  width: 110,
                  render: (_v, row) =>
                    row.kind === 'pit_real' || row.synthetic === false ? (
                      <Tag color="green">{zh ? '真实 PIT' : 'Real PIT'}</Tag>
                    ) : (
                      <Tag>{zh ? '合成样本' : 'Synthetic'}</Tag>
                    ),
                },
                {
                  title: t('datasetSecurities'),
                  width: 90,
                  render: (_v, row) => row.config.instrument_count ?? row.config.securities ?? '—',
                },
                {
                  title: t('datasetSessions'),
                  width: 90,
                  render: (_v, row) => row.config.session_count ?? row.config.sessions ?? '—',
                },
                {
                  title: zh ? '复权 / 种子' : 'Basis / Seed',
                  width: 110,
                  render: (_v, row) =>
                    row.kind === 'pit_real' ? (row.config.prefer_adjust ?? 'hfq') : (row.config.seed ?? '—'),
                },
                {
                  title: t('factorTitle'),
                  render: (_v, row) => (
                    <Link to={'/quant/factors?dataset='+row.id} className="qa-link qa-mono qa-small">
                      {row.factor_version}
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
              ]}
            />
          </Loadable>
        </Panel>
        {can('datasets.manage') && (
          <Panel title={t('datasetCreate')} testId="dataset-create-panel">
            <div className="formal-toolbar">
              <Select
                style={{ width: 185 }}
                value={kind}
                onChange={setKind}
                aria-label={zh ? '数据集类型' : 'Dataset kind'}
                options={[
                  { value: 'pit_real', label: zh ? '真实 A 股 PIT 数据集' : 'Real A-share PIT' },
                  { value: 'synthetic_multi', label: zh ? '合成回归样本（测试）' : 'Synthetic (test)' },
                ]}
              />
              <Input
                placeholder={t('datasetName')}
                aria-label={t('datasetName')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 200 }}
              />
              {kind === 'pit_real' ? (
                <>
                  <Select
                    style={{ minWidth: 280 }}
                    placeholder={zh ? '选择已准备的 PIT 数据集' : 'Select prepared PIT dataset'}
                    value={pitDatasetId || undefined}
                    onChange={setPitDatasetId}
                    options={pitItems.map((p) => ({
                      value: p.id,
                      label: `${p.start_date}~${p.end_date} · ${p.instrument_count}${zh ? '只' : ' stocks'} (${p.id.slice(0, 8)})`,
                    }))}
                  />
                  <Select
                    style={{ width: 120 }}
                    value={preferAdjust}
                    onChange={setPreferAdjust}
                    options={[
                      { value: 'hfq', label: zh ? '后复权' : 'HFQ' },
                      { value: 'raw', label: zh ? '不复权' : 'Raw' },
                    ]}
                  />
                </>
              ) : (
                <>
                  <Input
                    type="number"
                    min={3}
                    max={20}
                    aria-label={t('datasetSecurities')}
                    value={securities}
                    onChange={(e) => setSecurities(e.target.value)}
                    addonBefore={t('datasetSecurities')}
                    style={{ width: 170 }}
                  />
                  <Input
                    type="number"
                    min={20}
                    max={120}
                    aria-label={t('datasetSessions')}
                    value={sessions}
                    onChange={(e) => setSessions(e.target.value)}
                    addonBefore={t('datasetSessions')}
                    style={{ width: 180 }}
                  />
                  <Input
                    type="number"
                    aria-label={t('datasetSeed')}
                    value={seed}
                    onChange={(e) => setSeed(e.target.value)}
                    addonBefore={t('datasetSeed')}
                    style={{ width: 140 }}
                  />
                </>
              )}
              <Button
                type="primary"
                disabled={busy || !name.trim() || (kind === 'pit_real' && !pitDatasetId)}
                onClick={() => void create()}
              >
                {t('datasetCreate')}
              </Button>
            </div>
            {kind === 'pit_real' && pitItems.length === 0 && (
              <Alert
                type="info"
                showIcon
                style={{ marginTop: 8 }}
                message={zh ? '暂无已准备的 PIT 数据集，请先前往「数据中心 → 数据源」准备 PIT 数据集。' : 'No PIT dataset prepared yet. Prepare one under Data Center → Sources first.'}
              />
            )}
            {actionError && <Alert type="error" showIcon message={term(t, actionError)} style={{ marginTop: 8 }} />}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Input, Alert } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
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
  config: { securities: number; sessions: number; seed: number }
  created_at: string
  factor_version: string
  factor_spec: { window_sessions: number; available_at: string; source: string; expressions: Record<string, string> }
}

export function QuantDatasetsTablePage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: QuantDataset[] }>('datasets')
  const [name, setName] = useState('')
  const [securities, setSecurities] = useState('5')
  const [sessions, setSessions] = useState('60')
  const [seed, setSeed] = useState('42')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  async function create() {
    setBusy(true)
    setActionError('')
    try {
      await api('datasets', {
        name: name.trim(),
        kind: 'synthetic_multi',
        config: { securities: Number(securities), sessions: Number(sessions), seed: Number(seed) },
      })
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
      title={`${tn('nav.quant')} · ${tn('nav.quantDatasets')}`}
      desc={tf('desc.quantDatasets')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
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
                { title: t('datasetSecurities'), dataIndex: ['config', 'securities'], width: 90 },
                { title: t('datasetSessions'), dataIndex: ['config', 'sessions'], width: 90 },
                { title: t('datasetSeed'), dataIndex: ['config', 'seed'], width: 80 },
                {
                  title: t('factorTitle'),
                  render: (_v, row) => (
                    <Link to="/quant/factors" className="qa-link qa-mono qa-small">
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
              <Input
                placeholder={t('datasetName')}
                aria-label={t('datasetName')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 220 }}
              />
              <Input
                type="number"
                min={3}
                max={20}
                aria-label={t('datasetSecurities')}
                value={securities}
                onChange={(e) => setSecurities(e.target.value)}
                addonBefore={t('datasetSecurities')}
                style={{ width: 180 }}
              />
              <Input
                type="number"
                min={20}
                max={120}
                aria-label={t('datasetSessions')}
                value={sessions}
                onChange={(e) => setSessions(e.target.value)}
                addonBefore={t('datasetSessions')}
                style={{ width: 190 }}
              />
              <Input
                type="number"
                aria-label={t('datasetSeed')}
                value={seed}
                onChange={(e) => setSeed(e.target.value)}
                addonBefore={t('datasetSeed')}
                style={{ width: 160 }}
              />
              <Button type="primary" disabled={busy || !name.trim()} onClick={() => void create()}>
                {t('datasetCreate')}
              </Button>
            </div>
            {actionError && <Alert type="error" showIcon message={term(t, actionError)} />}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

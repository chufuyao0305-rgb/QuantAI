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
    price_source?: string
    price_basis?: string
    start_date?: string
    end_date?: string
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
  const [pitDatasetId, setPitDatasetId] = useState('')
  const [preferAdjust, setPreferAdjust] = useState<'hfq' | 'raw'>('hfq')
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    if (!pitDatasetId && pitItems.length > 0) setPitDatasetId(pitItems[0].id)
  }, [pitItems, pitDatasetId])

  async function create() {
    setBusy(true)
    setActionError('')
    try {
      const payload = { name:name.trim(), kind:'pit_real',
        config:{pit_dataset_id:pitDatasetId, prefer_adjust:preferAdjust} }
      await api('datasets', payload)
      setName('')
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(reason==='INCOMPLETE_PIT_PANEL'||reason==='PIT_BAR_INVALID'
        ? zh?'行情缺失或无有效成交，请选择行情完整的股票池和交易区间。':'Incomplete or invalid trading panel.'
        : String(reason).startsWith('UNVERIFIED_') || reason==='REAL_PIT_SOURCE_REQUIRED'
          ? zh?'无法核验行情来源，请重新准备真实 PIT 数据。':'Unverified price source. Prepare a verified PIT dataset.'
          : typeof reason === 'string' ? reason : 'unavailable')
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
                  render: (_,row) => <Tag color="green">{row.config.price_source==='recorded_tencent'
                    ? zh?'腾讯历史存档':'Tencent archive' : row.config.price_source==='tencent_cache'
                    ? zh?'腾讯历史缓存':'Tencent cache' : zh?'腾讯历史行情':'Tencent history'}</Tag>,
                },
                {title:zh?'覆盖区间':'Coverage',render:(_,r)=>[r.config.start_date,r.config.end_date].filter(Boolean).join(' – ')||'—'},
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
                  title: zh ? '实际复权' : 'Price basis',
                  render: (_,row)=>row.config.price_basis??'—',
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
              <Input
                placeholder={t('datasetName')}
                aria-label={t('datasetName')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 200 }}
              />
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
              <Button
                type="primary"
                disabled={busy || !name.trim() || !pitItems.some(p=>p.id===pitDatasetId)}
                onClick={() => void create()}
              >
                {t('datasetCreate')}
              </Button>
            </div>
            {pitItems.length === 0 && (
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

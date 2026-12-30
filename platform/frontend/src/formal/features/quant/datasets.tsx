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
    calendar_version?: string
  }
  created_at: string
  factor_version: string
  factor_spec: { window_sessions: number; available_at: string; source: string; expressions: Record<string, string> }
  verification?: { verified?: boolean; channel?: string; reasons?: string[]; provider?: string }
  quality?: {
    status?: 'ready' | 'limited' | 'blocked'
    completeness?: number | null
    completeness_label?: number | string
    unexplained_gaps?: number
    confirmed_halts?: number
    expected_records?: number
    valid_records?: number
    gaps?: Array<{ instrument_id?: string; date?: string; kind?: string }>
    suggestions?: string[]
    allowed_operations?: string[]
    coverage?: Record<string, unknown>
  }
  calendar?: { version?: string; verified?: boolean }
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
  const { data, loading, error, reload } = useLoad<{ items: QuantDataset[]; isolated?: Array<{ id: string; name: string; reasons?: string[] }> }>('datasets')
  const [detail, setDetail] = useState<QuantDataset | null>(null)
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
        : String(reason).startsWith('UNVERIFIED_') || reason==='REAL_PIT_SOURCE_REQUIRED' || reason==='SOURCE_PROOF_MISSING' || reason==='CAPTURE_CONTENT_MISMATCH'
          ? zh?'无法核验行情来源，请重新准备真实 PIT 数据。':'Unverified price source. Prepare a verified PIT dataset.'
          : reason==='UNEXPLAINED_GAPS' || reason==='DATASET_QUALITY_BLOCKED' || reason==='INCOMPLETE_PIT_PANEL'
            ? zh?'质量报告阻断：存在未解释缺口，已拒绝进入研究入口。':'Quality blocked: unexplained gaps cannot enter research.'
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
                { title: t('datasetName'), dataIndex: 'name',
                  render: (v: string, row) => <a className="qa-link" onClick={() => {
                    void api<QuantDataset>('datasets/' + row.id).then(setDetail).catch((reason) => {
                      if (reason === 'expired') onExpired()
                    })
                  }}>{v}</a> },
                { title: tf('quant.quality'), render: (_: unknown, row: QuantDataset) => {
                  const status = row.quality?.status
                  const color = status === 'ready' ? 'green' : status === 'limited' ? 'gold' : 'red'
                  return <Tag color={color}>{status ? tf(('quant.quality.' + status) as 'quant.quality.ready') : '—'}</Tag>
                } },
                { title: tf('quant.completeness'), render: (_: unknown, row: QuantDataset) =>
                  row.quality?.completeness == null ? (zh ? '不可计算' : 'n/a') : `${((row.quality.completeness || 0) * 100).toFixed(2)}%` },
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
        {(data?.isolated?.length ?? 0) > 0 && (
          <Panel title={tf('quant.isolated')} testId="datasets-isolated-panel">
            <Alert type="warning" showIcon message={zh ? '以下记录保留原始内容，但因无法核验来源或质量被隔离出研究入口。' : 'These records keep original content but are isolated from research because verification or quality failed.'} />
            <Table<{ id: string; name: string; reasons?: string[] }> size="small" rowKey="id" pagination={false} dataSource={data?.isolated}
              columns={[{ title: t('datasetName'), dataIndex: 'name',
                render: (v: string, row) => <a className="qa-link" onClick={() => {
                  void api<QuantDataset>('datasets/' + row.id).then(setDetail).catch((reason) => {
                    if (reason === 'expired') onExpired()
                  })
                }}>{v}</a> }, { title: zh ? '原因' : 'Reasons', render: (_: unknown, row) => (row.reasons || []).join(', ') }]} />
          </Panel>
        )}
        {detail && (
          <Panel title={tf('quant.detail')} testId="dataset-detail-panel" extra={<Button size="small" onClick={() => setDetail(null)}>{zh ? '关闭' : 'Close'}</Button>}>
            {detail.quality?.status === 'blocked' && <Alert type="error" showIcon style={{ marginBottom: 8 }} message={zh ? '该数据集质量阻断，不能进入训练、因子或回测。' : 'This dataset is blocked and cannot enter training, factors or backtests.'} />}
            <p>{tf('quant.quality')}: {detail.quality?.status} · {tf('quant.completeness')}: {detail.quality?.completeness_label ?? '不可计算'}</p>
            <p>{detail.verification?.verified ? tf('quant.sourceVerified') : tf('quant.sourceUnverified')} · {detail.config.price_source} · {detail.config.start_date} – {detail.config.end_date}</p>
            <p>{tf('quant.calendarVersion')}: {detail.calendar?.version || detail.config.calendar_version || '—'}</p>
            <p>{zh ? '应有/有效/停牌/缺口' : 'Expected/valid/halts/gaps'}: {detail.quality?.expected_records}/{detail.quality?.valid_records}/{detail.quality?.confirmed_halts}/{detail.quality?.unexplained_gaps}</p>
            {(detail.quality?.gaps?.length ?? 0) > 0 && (
              <Table size="small" pagination={{ pageSize: 8 }} rowKey={(_, i) => String(i)} dataSource={detail.quality?.gaps}
                columns={[{ title: zh ? '证券' : 'Instrument', dataIndex: 'instrument_id' }, { title: zh ? '日期' : 'Date', dataIndex: 'date' }, { title: zh ? '分类' : 'Kind', dataIndex: 'kind' }]} />
            )}
            {(detail.quality?.suggestions || []).map((s) => <p key={s}>{s}</p>)}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

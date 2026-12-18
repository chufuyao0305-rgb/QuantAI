import { useState } from 'react'
import { Alert, Button, Col, Input, Row, Space, Table, Tag } from 'antd'
import { CloudSyncOutlined, DatabaseOutlined, EyeOutlined, SearchOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import i18n from '../../i18n'
import { errorLabel } from '../shared'
import { useTranslation } from 'react-i18next'

type LakeStatus = {
  lake_root: string
  instrument_count: number
  total_bar_rows: number
  total_fundamental_rows: number
  total_valuation_rows: number
  total_bytes: number
  engine?: { duckdb: string | null; polars: string | null; primary: string }
}

type SyncPlanResult = {
  total: number
  up_to_date: number
  needs_sync: number
  items: { instrument_id: string; cached_min: string | null; cached_max: string | null; missing_ranges: string[][] }[]
}

type SyncRunResult = {
  engine: string
  requested: number
  synced: number
  skipped_up_to_date: number
  failed_count: number
  rows_written: number
}

type CrossSectionRow = {
  instrument_id: string
  name: string
  industry: string
  trade_date: string
  close: number | null
  return_20: number | null
  pe_ttm: number | null
  pb_mrq: number | null
  net_profit_yoy: number | null
  is_st: boolean
  suspended: boolean
}

export function PitLakePanel() {
  const { api, onExpired, can } = useFormal()
  const { t } = useTranslation()
  const zh = i18n.language !== 'en'

  const status = useLoad<LakeStatus>(can('pit.manage') ? 'pit-lake/status' : null)
  const [codesText, setCodesText] = useState('000001.SZ,600519.SH')
  const [startDate, setStartDate] = useState('2025-01-01')
  const [endDate, setEndDate] = useState('2025-12-31')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [plan, setPlan] = useState<SyncPlanResult | null>(null)
  const [syncRes, setSyncRes] = useState<SyncRunResult | null>(null)
  const [preview, setPreview] = useState<{ engine: string; as_of: string; items: CrossSectionRow[] } | null>(null)

  if (!can('pit.manage')) return null

  function parsedCodes(): string[] {
    return codesText
      .split(/[\s,，]+/)
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean)
  }

  async function runPlan() {
    const codes = parsedCodes()
    if (codes.length === 0) return
    setBusy(true)
    setActionError('')
    try {
      const res = await api<SyncPlanResult>('pit-lake/sync-plan', {
        codes,
        start_date: startDate,
        end_date: endDate,
      })
      setPlan(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', 'PIT_LAKE_ERROR'))
    } finally {
      setBusy(false)
    }
  }

  async function runSync() {
    const codes = parsedCodes()
    if (codes.length === 0) return
    setBusy(true)
    setActionError('')
    try {
      const res = await api<SyncRunResult>('pit-lake/sync', {
        codes,
        start_date: startDate,
        end_date: endDate,
      })
      setSyncRes(res)
      status.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', 'PIT_LAKE_SYNC_ERROR'))
    } finally {
      setBusy(false)
    }
  }

  async function loadCrossSection() {
    setBusy(true)
    setActionError('')
    try {
      const res = await api<{ engine: string; as_of: string; items: CrossSectionRow[] }>('pit-lake/cross-section?limit=50')
      setPreview(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', 'PIT_LAKE_QUERY_ERROR'))
    } finally {
      setBusy(false)
    }
  }

  const d = status.data
  const engineLabel = d?.engine
    ? `${d.engine.primary}${d.engine.duckdb ? ` (DuckDB ${d.engine.duckdb})` : ''}${d.engine.polars ? ` · Polars ${d.engine.polars}` : ''}`
    : '—'

  return (
    <Panel
      title={zh ? 'PIT 列式数据湖与全市场增量同步' : 'PIT Columnar Data Lake & Incremental Sync'}
      extra={
        <Space>
          <Tag icon={<DatabaseOutlined />} color="blue">{engineLabel}</Tag>
          <Button size="small" icon={<EyeOutlined />} loading={busy} onClick={() => void loadCrossSection()}>
            {zh ? '横截面预览' : 'Cross-Section Preview'}
          </Button>
        </Space>
      }
      testId="pit-lake-panel"
    >
      <Loadable loading={status.loading} error={status.error} reload={status.reload}>
        {d && (
          <KpiRow>
            <KpiCard label={zh ? '入湖证券数' : 'Instruments'} value={d.instrument_count} />
            <KpiCard label={zh ? '日线总行数' : 'Bar Rows'} value={d.total_bar_rows.toLocaleString()} />
            <KpiCard label={zh ? '估值 / 财报行数' : 'Val / Fund Rows'} value={`${d.total_valuation_rows.toLocaleString()} / ${d.total_fundamental_rows.toLocaleString()}`} />
            <KpiCard label={zh ? '磁盘占用' : 'Disk Usage'} value={`${(d.total_bytes / (1024 * 1024)).toFixed(2)} MB`} />
          </KpiRow>
        )}
      </Loadable>

      <Row gutter={[10, 10]} style={{ marginTop: 12 }} align="bottom">
        <Col xs={24} md={10}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '证券代码列表（逗号分隔）' : 'Instrument Codes (comma separated)'}</div>
          <Input value={codesText} onChange={(e) => setCodesText(e.target.value)} disabled={busy} placeholder="000001.SZ,600519.SH" />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '开始日期' : 'Start Date'}</div>
          <Input value={startDate} onChange={(e) => setStartDate(e.target.value)} disabled={busy} placeholder="YYYY-MM-DD" />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '结束日期' : 'End Date'}</div>
          <Input value={endDate} onChange={(e) => setEndDate(e.target.value)} disabled={busy} placeholder="YYYY-MM-DD" />
        </Col>
        <Col xs={24} md={6}>
          <Space>
            <Button icon={<SearchOutlined />} loading={busy} onClick={() => void runPlan()}>
              {zh ? '预检缺口' : 'Sync Plan'}
            </Button>
            <Button type="primary" icon={<CloudSyncOutlined />} loading={busy} onClick={() => void runSync()}>
              {zh ? '增量同步' : 'Sync Now'}
            </Button>
          </Space>
        </Col>
      </Row>

      {actionError && <Alert type="error" showIcon message={actionError} style={{ marginTop: 10 }} />}

      {syncRes && (
        <Alert
          type={syncRes.failed_count > 0 ? 'warning' : 'success'}
          showIcon
          style={{ marginTop: 10 }}
          message={
            zh
              ? `增量同步完成：同步 ${syncRes.synced} 只、已是最新跳过 ${syncRes.skipped_up_to_date} 只、失败 ${syncRes.failed_count} 只、写入 ${syncRes.rows_written} 行 (${syncRes.engine})`
              : `Sync done: ${syncRes.synced} synced, ${syncRes.skipped_up_to_date} skipped, ${syncRes.failed_count} failed, ${syncRes.rows_written} rows written (${syncRes.engine})`
          }
        />
      )}

      {plan && (
        <Table
          className="qa-table"
          size="small"
          style={{ marginTop: 12 }}
          rowKey="instrument_id"
          pagination={{ pageSize: 10, hideOnSinglePage: true }}
          dataSource={plan.items}
          columns={[
            { title: zh ? '证券' : 'Instrument', dataIndex: 'instrument_id', render: (v: string) => <span className="qa-mono">{v}</span> },
            { title: zh ? '已缓存区间' : 'Cached Range', render: (_v, r) => (r.cached_min ? `${r.cached_min} ~ ${r.cached_max}` : '—') },
            {
              title: zh ? '待补缺失区间' : 'Missing Ranges',
              dataIndex: 'missing_ranges',
              render: (ranges: string[][]) =>
                ranges.length === 0 ? <Tag color="success">{zh ? '已完整' : 'Up to date'}</Tag> : ranges.map((x) => `${x[0]}~${x[1]}`).join(', '),
            },
          ]}
        />
      )}

      {preview && (
        <div style={{ marginTop: 12 }}>
          <div className="qa-small qa-dim" style={{ marginBottom: 6 }}>
            {zh ? `横截面预览 · 时点 ${preview.as_of} · 引擎 ${preview.engine}` : `Cross-Section Preview · As of ${preview.as_of} · Engine ${preview.engine}`}
          </div>
          <Table<CrossSectionRow>
            className="qa-table"
            size="small"
            rowKey="instrument_id"
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            dataSource={preview.items}
            columns={[
              { title: zh ? '代码' : 'Symbol', dataIndex: 'instrument_id', render: (v: string) => <span className="qa-mono">{v}</span> },
              { title: zh ? '名称' : 'Name', dataIndex: 'name' },
              { title: zh ? '行业' : 'Industry', dataIndex: 'industry' },
              { title: zh ? '收盘价' : 'Close', dataIndex: 'close', align: 'right', render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
              { title: zh ? '20日动量' : '20D Ret', dataIndex: 'return_20', align: 'right', render: (v: number | null) => (v !== null ? `${(v * 100).toFixed(2)}%` : '—') },
              { title: 'PE_TTM', dataIndex: 'pe_ttm', align: 'right', render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
              { title: 'PB_MRQ', dataIndex: 'pb_mrq', align: 'right', render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
              {
                title: zh ? '状态' : 'Status',
                render: (_v, r) => (
                  <Space size={4}>
                    {r.is_st && <Tag color="red">ST</Tag>}
                    {r.suspended && <Tag color="orange">{zh ? '停牌' : 'Halted'}</Tag>}
                    {!r.is_st && !r.suspended && <Tag color="green">{zh ? '正常' : 'Active'}</Tag>}
                  </Space>
                ),
              },
            ]}
          />
        </div>
      )}
    </Panel>
  )
}

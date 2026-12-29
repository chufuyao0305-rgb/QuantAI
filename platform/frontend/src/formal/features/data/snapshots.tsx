import { useState, type ComponentProps } from 'react'
import DailyHistory from '@/identity/DailyHistory'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable, KpiRow, KpiCard } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Table, Tag, Descriptions, Input, Space, Modal, Popconfirm } from 'antd'
import {
  CheckCircleOutlined,
  DeleteOutlined,
  ExclamationCircleOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  TagOutlined,
} from '@ant-design/icons'
import { fmtCnTime, short, errorLabel } from '../shared'
import i18n from '../../i18n'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 数据中心 · PIT 参考表、数据湖不可变版本标签(P1) 与冻结数据集资产       */
/* ------------------------------------------------------------------ */
type PitDataset = {
  id: string
  version: string
  instrument_count: number
  start_date: string
  end_date: string
  requests_used: number
  created_at: string
}

type ReferenceManifest = {
  source: string
  built_at: string
  first_session: string
  last_session: string
  sessions: number
  adj_event_instruments: number
  adj_ratio_anomalies_dropped: number
  ipo_in_window: number
  delisted_in_window: number
  code_migrations: number
  rows?: Record<string, number>
}

type VersionTag = {
  tag_id: string
  name: string
  note: string
  created_at: string
  short_digest: string
  lake_digest: string
  coverage: {
    instrument_count: number
    tdx_day_files: number
    bars_earliest: string | null
    bars_latest: string | null
    valuation_days: number
    fundamental_quarters: number
    moneyflow_days: number
    margin_days: number
    total_bytes: number
  }
}

type VerifyResult = {
  tag_id: string
  name: string
  exact_match: boolean
  saved_digest: string
  live_digest: string
  changed_domains: string[]
  added_count: number
  removed_count: number
  modified_count: number
  sample_added: string[]
  sample_removed: string[]
  sample_modified: string[]
  checked_at: string
}

function SnapshotHistory() {
  const { t: tf } = useTranslation('formal')
  const { api, onExpired, space } = useFormal()
  type Snapshots = ComponentProps<typeof DailyHistory>['snapshots']
  const snaps = useLoad<{ items: Snapshots }>('snapshots')
  const items = snaps.data?.items ?? []
  if (!snaps.error && !items.some((s) => s.instrument_id && s.manifest)) return null
  return (
    <Panel title={tf('mkt.snapshotHistory')} testId="snapshot-history-panel">
      <Loadable loading={snaps.loading} error={snaps.error} reload={snaps.reload}>
        <DailyHistory snapshots={items} api={api} onExpired={onExpired} space={space} hideWatchlists />
      </Loadable>
    </Panel>
  )
}

export function DataSnapshotsPage() {
  const { tn, tf, t } = useLabels()
  const { api, onExpired, can } = useFormal()
  const zh = i18n.language !== 'en'

  const pitDatasets = useLoad<{ items: PitDataset[] }>(can('pit.manage') ? 'pit-datasets' : null)
  const lakeStatus = useLoad<{ reference: ReferenceManifest | null }>(can('pit.manage') ? 'pit-lake/status' : null)
  const versions = useLoad<{ items: VersionTag[] }>(can('pit.manage') ? 'pit-lake/versions' : null)

  const [tagName, setTagName] = useState('')
  const [tagNote, setTagNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [verifyModal, setVerifyModal] = useState<VerifyResult | null>(null)

  const ref = lakeStatus.data?.reference ?? null

  async function createTag() {
    const clean = tagName.trim()
    if (!clean) return
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      const created = await api<VersionTag>('pit-lake/versions', { name: clean, note: tagNote.trim() })
      setTagName('')
      setTagNote('')
      setMsg(zh ? `已冻结数据湖版本标签「${created.name}」(${created.short_digest})` : `Version tag ${created.name} (${created.short_digest}) created.`)
      versions.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setErr(errorLabel(t, typeof reason === 'string' ? reason : '', 'VERSION_CREATE_FAILED'))
    } finally {
      setBusy(false)
    }
  }

  async function verifyTag(tagId: string) {
    setBusy(true)
    setErr('')
    try {
      const res = await api<VerifyResult>(`pit-lake/versions/${encodeURIComponent(tagId)}/verify`)
      setVerifyModal(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setErr(errorLabel(t, typeof reason === 'string' ? reason : '', 'VERSION_VERIFY_FAILED'))
    } finally {
      setBusy(false)
    }
  }

  async function deleteTag(tagId: string) {
    setBusy(true)
    setErr('')
    try {
      await api(`pit-lake/versions/${encodeURIComponent(tagId)}`, undefined, undefined, 'DELETE')
      versions.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setErr(errorLabel(t, typeof reason === 'string' ? reason : '', 'VERSION_DELETE_FAILED'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSnapshots')}`}
      desc={tf('desc.dataSnapshots')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          onClick={() => {
            pitDatasets.reload()
            lakeStatus.reload()
            versions.reload()
          }}
        >
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="snapshots.manage">
        {can('pit.manage') && (
          <Panel
            title={zh ? 'PIT 数据湖参考表版本（交易日历 / 复权事件 / 退市与代码迁移）' : 'PIT Lake Reference Tables'}
            testId="pit-lake-reference-panel"
          >
            <Loadable loading={lakeStatus.loading} error={lakeStatus.error} reload={lakeStatus.reload}>
              {ref ? (
                <>
                  <KpiRow>
                    <KpiCard label={zh ? '覆盖交易日数' : 'Trading Sessions'} value={ref.sessions.toLocaleString()} />
                    <KpiCard label={zh ? '复权覆盖证券' : 'Adj Instruments'} value={ref.adj_event_instruments.toLocaleString()} />
                    <KpiCard label={zh ? '窗口内新股 / 退市' : 'IPO / Delisted'} value={`${ref.ipo_in_window} / ${ref.delisted_in_window}`} />
                    <KpiCard label={zh ? '北交所代码迁移' : 'BJ Migrations'} value={ref.code_migrations} />
                  </KpiRow>
                  <Descriptions size="small" bordered column={2} style={{ marginTop: 12 }}>
                    <Descriptions.Item label={zh ? '交易日区间' : 'Session Window'}>
                      <span className="qa-mono">{ref.first_session} ~ {ref.last_session}</span>
                    </Descriptions.Item>
                    <Descriptions.Item label={zh ? '构建时间' : 'Built At'}>
                      {fmtCnTime(ref.built_at)}
                    </Descriptions.Item>
                    <Descriptions.Item label={zh ? '衍生表行数' : 'Table Rows'}>
                      <span className="qa-mono qa-small">
                        calendar={ref.rows?.calendar ?? 0} · adj_events={ref.rows?.adj_events ?? 0} · instruments={ref.rows?.instruments ?? 0} · st_intervals={ref.rows?.status_intervals ?? 0}
                      </span>
                    </Descriptions.Item>
                    <Descriptions.Item label={zh ? '异常除权过滤' : 'Anomalies Dropped'}>
                      <Tag color={ref.adj_ratio_anomalies_dropped > 0 ? 'warning' : 'success'}>
                        {ref.adj_ratio_anomalies_dropped}
                      </Tag>
                    </Descriptions.Item>
                  </Descriptions>
                </>
              ) : (
                <Alert
                  type="info"
                  showIcon
                  message={zh ? '尚未生成 PIT 参考表，请前往「数据同步」页执行「重建参考表」。' : 'PIT reference tables not built yet.'}
                />
              )}
            </Loadable>
          </Panel>
        )}

        {/* P1: 数据湖不可变版本冻结标签与漂移核验 */}
        {can('pit.manage') && (
          <Panel
            title={zh ? '数据湖版本冻结标签与漂移核验 (P1 · 保障回测与训练实验可复现)' : 'PIT Lake Immutable Version Tags & Drift Verification'}
            testId="pit-lake-versions-panel"
          >
            {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 10 }} />}
            {msg && <Alert type="success" showIcon message={msg} style={{ marginBottom: 10 }} />}

            <Space wrap style={{ marginBottom: 12 }}>
              <Input
                style={{ width: 220 }}
                value={tagName}
                onChange={(e) => setTagName(e.target.value)}
                placeholder={zh ? '标签名，如 baseline-2026Q4' : 'Tag name, e.g. baseline-2026Q4'}
                disabled={busy}
              />
              <Input
                style={{ width: 300 }}
                value={tagNote}
                onChange={(e) => setTagNote(e.target.value)}
                placeholder={zh ? '备注（可选，如：沪深300多因子基线数据版本）' : 'Optional note'}
                disabled={busy}
              />
              <Button type="primary" icon={<TagOutlined />} loading={busy} disabled={!tagName.trim()} onClick={() => void createTag()}>
                {zh ? '冻结当前数据湖版本' : 'Freeze Lake Version'}
              </Button>
            </Space>

            <Loadable loading={versions.loading} error={versions.error} reload={versions.reload}>
              <Table<VersionTag>
                className="qa-table"
                size="small"
                rowKey="tag_id"
                dataSource={versions.data?.items ?? []}
                pagination={{ pageSize: 8, hideOnSinglePage: true }}
                locale={{ emptyText: zh ? '尚未创建冻结标签，建议在重要回测或模型训练前冻结当前数据版本。' : 'No version tags yet.' }}
                columns={[
                  {
                    title: zh ? '版本标签' : 'Tag Name',
                    dataIndex: 'name',
                    render: (v: string, r) => (
                      <div>
                        <strong>{v}</strong>
                        {r.note && <div className="qa-dim qa-small">{r.note}</div>}
                      </div>
                    ),
                  },
                  {
                    title: zh ? 'SHA-256 指纹' : 'Digest',
                    dataIndex: 'short_digest',
                    width: 130,
                    render: (v: string) => <Tag icon={<SafetyCertificateOutlined />} color="blue"><span className="qa-mono">{v}</span></Tag>,
                  },
                  {
                    title: zh ? '行情窗口' : 'Bars Window',
                    width: 200,
                    render: (_v, r) => <span className="qa-mono qa-small">{r.coverage.bars_earliest ?? '—'} ~ {r.coverage.bars_latest ?? '—'}</span>,
                  },
                  {
                    title: zh ? '资产规模' : 'Coverage',
                    render: (_v, r) => (
                      <span className="qa-small">
                        {r.coverage.instrument_count} 股 · {r.coverage.tdx_day_files}d 日包 · {r.coverage.fundamental_quarters}Q 季报 · {r.coverage.moneyflow_days}d 资金流
                      </span>
                    ),
                  },
                  {
                    title: zh ? '冻结时间' : 'Frozen At',
                    dataIndex: 'created_at',
                    width: 160,
                    render: (v: string) => fmtCnTime(v),
                  },
                  {
                    title: tf('ui.actions'),
                    width: 160,
                    render: (_v, r) => (
                      <Space size={6}>
                        <Button size="small" loading={busy} onClick={() => void verifyTag(r.tag_id)}>
                          {zh ? '漂移核验' : 'Verify'}
                        </Button>
                        <Popconfirm
                          title={zh ? '确认删除该冻结标签？' : 'Delete this version tag?'}
                          onConfirm={() => void deleteTag(r.tag_id)}
                        >
                          <Button size="small" danger icon={<DeleteOutlined />} disabled={busy} />
                        </Popconfirm>
                      </Space>
                    ),
                  },
                ]}
              />
            </Loadable>
          </Panel>
        )}

        {can('pit.manage') && (
          <Panel
            title={zh ? '已冻结的 PIT 回测数据集资产（pit_datasets）' : 'Frozen PIT Datasets'}
            flush
            testId="pit-datasets-panel"
          >
            <Loadable loading={pitDatasets.loading} error={pitDatasets.error} reload={pitDatasets.reload}>
              <Table<PitDataset>
                className="qa-table"
                rowKey="id"
                size="small"
                dataSource={pitDatasets.data?.items ?? []}
                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                locale={{ emptyText: zh ? '暂无独立冻结的 PIT 回测数据集。' : 'No frozen PIT datasets.' }}
                columns={[
                  { title: tf('ui.id'), dataIndex: 'id', width: 120, render: (v: string) => <span className="qa-mono">{short(v)}</span> },
                  { title: zh ? '版本指纹' : 'Version', dataIndex: 'version', width: 130, render: (v: string) => <span className="qa-mono qa-small">{short(v, 10)}</span> },
                  { title: zh ? '证券数' : 'Instruments', dataIndex: 'instrument_count', width: 90, align: 'right' },
                  {
                    title: zh ? '数据区间' : 'Date Window',
                    width: 210,
                    render: (_v, r) => <span className="qa-mono qa-small">{r.start_date} ~ {r.end_date}</span>,
                  },
                  { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                ]}
              />
            </Loadable>
          </Panel>
        )}

        <SnapshotHistory />

        <Modal
          open={!!verifyModal}
          title={verifyModal ? (zh ? `数据漂移核验 · ${verifyModal.name}` : `Drift Verification · ${verifyModal.name}`) : ''}
          footer={<Button onClick={() => setVerifyModal(null)}>{zh ? '关闭' : 'Close'}</Button>}
          onCancel={() => setVerifyModal(null)}
          width={680}
        >
          {verifyModal && (
            <>
              <Alert
                type={verifyModal.exact_match ? 'success' : 'warning'}
                showIcon
                icon={verifyModal.exact_match ? <CheckCircleOutlined /> : <ExclamationCircleOutlined />}
                message={
                  verifyModal.exact_match
                    ? (zh ? '当前数据湖与该冻结标签 100% 比特级一致，实验完全可复现。' : 'Live data lake matches this version tag 100%.')
                    : (zh
                        ? `检测到数据变更（变更域: ${verifyModal.changed_domains.join(', ') || '—'}）：新增 ${verifyModal.added_count} 文件、修改 ${verifyModal.modified_count} 文件、删除 ${verifyModal.removed_count} 文件。`
                        : `Data drift detected: +${verifyModal.added_count} added, ${verifyModal.modified_count} modified, -${verifyModal.removed_count} removed.`)
                }
                style={{ marginBottom: 12 }}
              />
              <Descriptions size="small" bordered column={1}>
                <Descriptions.Item label={zh ? '冻结时指纹' : 'Saved Digest'}>
                  <span className="qa-mono qa-small">{verifyModal.saved_digest}</span>
                </Descriptions.Item>
                <Descriptions.Item label={zh ? '当前湖指纹' : 'Live Digest'}>
                  <span className="qa-mono qa-small">{verifyModal.live_digest}</span>
                </Descriptions.Item>
                {verifyModal.sample_added.length > 0 && (
                  <Descriptions.Item label={zh ? '新增分区样本' : 'Sample Added'}>
                    <span className="qa-mono qa-small">{verifyModal.sample_added.join(', ')}</span>
                  </Descriptions.Item>
                )}
                {verifyModal.sample_modified.length > 0 && (
                  <Descriptions.Item label={zh ? '变更分区样本' : 'Sample Modified'}>
                    <span className="qa-mono qa-small">{verifyModal.sample_modified.join(', ')}</span>
                  </Descriptions.Item>
                )}
              </Descriptions>
            </>
          )}
        </Modal>
      </Guard>
    </FormalPage>
  )
}

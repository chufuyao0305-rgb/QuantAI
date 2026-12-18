import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Table, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import MarketReference from '@/identity/MarketReference'
import { fmtCnTime, short, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 数据中心 · 快照 / 同步                                              */
/* ------------------------------------------------------------------ */
type Snapshot = {
  id: string
  version: number
  source_id: string
  instrument_id: string | null
  alias_id: string | null
  calendar_version_id: string | null
  artifact_id: string
  task_id: string
  current: boolean
  created_at: string
  manifest: { instrument: string; rows: number; start_date: string; end_date: string } | null
}

export function DataSnapshotsPage() {
  const { tn, tf, t } = useLabels()
  const { api, onExpired } = useFormal()
  const { data, loading, error, reload } = useLoad<{ zhitu: boolean; items: Snapshot[] }>('snapshots')
  const rows = data?.items ?? []
  const current = rows.find((r) => r.current && r.manifest && r.instrument_id && r.calendar_version_id)
  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSnapshots')}`}
      desc={tf('desc.dataSnapshots')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="snapshots.manage">
        <Alert type="info" showIcon message={t('restricted')} />
        <Panel title={t('snapshots')} flush testId="data-snapshots-panel">
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<Snapshot>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={rows}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('emptySnapshots') }}
              columns={[
                {
                  title: tf('ui.version'),
                  dataIndex: 'version',
                  width: 100,
                  render: (v: number, row) => (
                    <span>
                      v{v} {row.current && <Tag color="success">{t('currentVersion')}</Tag>}
                    </span>
                  ),
                },
                { title: tf('ui.source'), dataIndex: 'source_id', width: 110, render: (v: string) => term(t, v) },
                {
                  title: tf('ui.snapshotInstrument'),
                  dataIndex: 'manifest',
                  render: (v: Snapshot['manifest'], row) =>
                    v ? (
                      <span>
                        <strong>{v.instrument}</strong> · {t('rows', { n: v.rows })}
                        <div className="qa-dim formal-note">
                          {v.start_date} – {v.end_date}
                        </div>
                      </span>
                    ) : (
                      <Link to={'/stocks/' + row.instrument_id} className="qa-link">
                        {short(row.instrument_id, 8)}
                      </Link>
                    ),
                },
                {
                  title: tf('ui.taskId'),
                  dataIndex: 'task_id',
                  width: 150,
                  render: (v: string) => (
                    <Link to={'/tasks/' + v} className="qa-link qa-mono qa-small">
                      {short(v, 8)}
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                {
                  title: tf('ui.actions'),
                  width: 140,
                  render: (_v, row) => (
                    <a className="qa-link" href={'/api/v1/artifacts/' + row.artifact_id + '/download'}>
                      {t('download')}
                    </a>
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>
        {current && (
          <Panel title={t('showReference')} testId="snapshot-reference">
            <MarketReference snapshot={current} api={api} onExpired={onExpired} />
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

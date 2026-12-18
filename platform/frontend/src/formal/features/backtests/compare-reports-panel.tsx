import { Button, Space, Table, Tag } from 'antd'
import { Panel } from '../../kit'
import { short } from '../shared'
import { useCompareLabels } from './compare-controller'
import type { ReportIndex } from './compare-types'

type Props = {
  busy: boolean
  reports: ReportIndex[]
  cursor: string | null
  onLoadMore: () => void
  onOpenReport: (id: string) => void
  onDownloadReport: (id: string) => void
}

export function CompareReportsPanel({
  busy,
  reports,
  cursor,
  onLoadMore,
  onOpenReport,
  onDownloadReport,
}: Props) {
  const { tf, t, instance } = useCompareLabels()

  return (
    <Panel
      title={t('m3bReports')}
      flush
      testId="compare-reports-panel"
      extra={
        cursor ? (
          <Button size="small" disabled={busy} onClick={onLoadMore}>
            {t('m3bMore')}
          </Button>
        ) : null
      }
    >
      <Table<ReportIndex>
        className="qa-table"
        rowKey="id"
        size="small"
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        dataSource={reports}
        locale={{ emptyText: t('m3bReportsEmpty') }}
        columns={[
          {
            title: tf('ui.id'),
            dataIndex: 'id',
            render: (v: string) => <span className="qa-mono qa-small">{short(v, 18)}</span>,
          },
          {
            title: tf('ui.createdAt'),
            dataIndex: 'created_at',
            width: 200,
            render: (v: string) =>
              new Intl.DateTimeFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', {
                dateStyle: 'medium',
                timeStyle: 'short',
                timeZone: 'Asia/Shanghai',
              }).format(new Date(v)),
          },
          { title: tf('ui.memberCount'), dataIndex: 'members', width: 110 },
          {
            title: tf('ui.status'),
            width: 230,
            render: (_v, row) => (
              <Tag color={row.integrity_valid === false ? 'error' : row.comparable ? 'success' : 'warning'}>
                {t(
                  row.integrity_valid === false
                    ? 'm3bIntegrity'
                    : row.comparable
                      ? 'm3bComparable'
                      : 'm3bNotComparable',
                )}
              </Tag>
            ),
          },
          {
            title: tf('ui.actions'),
            width: 210,
            render: (_v, row) => (
              <Space size={10}>
                <a className="qa-link" onClick={() => onOpenReport(row.id)}>
                  {t('m3bOpen')}
                </a>
                <a className="qa-link" onClick={() => onDownloadReport(row.id)}>
                  {t('m3bExport')}
                </a>
              </Space>
            ),
          },
        ]}
      />
    </Panel>
  )
}

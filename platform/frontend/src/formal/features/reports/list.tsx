import { useTranslation } from 'react-i18next'
import { useState } from 'react'
import { useLoad, Panel, Loadable } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Space } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { ReportItem, fmtCnTime, short } from '../shared'
import { WeeklyReviewPanel } from './weekly-review-panel'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

export function ReportsListPage() {
  const { tn, tf, t } = useLabels()
  const [cursor, setCursor] = useState<string | null>(null)
  const [history, setHistory] = useState<(string | null)[]>([])
  const path = 'reports' + (cursor ? '?cursor=' + encodeURIComponent(cursor) : '')
  const { data, loading, error, reload } = useLoad<{ items: ReportItem[]; next_cursor: string | null }>(path)
  return (
    <FormalPage
      title={tn('nav.reports')}
      desc={tf('desc.reports')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="models.read">
        <Panel title={t('reportsTitle')} flush testId="reports-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('reportsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<ReportItem>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={false}
              locale={{ emptyText: t('reportsEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (_v, row) => (
                    <Link to={'/reports/' + row.id} className="qa-link">
                      <span className="qa-mono qa-small">{row.id}</span>
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                {
                  title: t('reportHash'),
                  dataIndex: 'sha256',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.actions'),
                  width: 280,
                  render: (_v, row) => (
                    <Space size={10}>
                      <Link to={'/reports/' + row.id} className="qa-link">
                        {t('reportOpen')}
                      </Link>
                      <a className="qa-link" href={'/api/v1/reports/' + row.id + '/download'}>
                        {t('reportDownload')}
                      </a>
                      <Link to={'/strategies?source=' + row.id} className="qa-link">
                        {t('reportStrategy')}
                      </Link>
                    </Space>
                  ),
                },
              ]}
            />
          </Loadable>
          <div className="formal-pager">
            <Button
              size="small"
              disabled={!history.length}
              onClick={() => {
                setCursor(history[history.length - 1])
                setHistory(history.slice(0, -1))
              }}
            >
              {t('qualityPrevious')}
            </Button>
            <Button
              size="small"
              disabled={!data?.next_cursor}
              onClick={() => {
                setHistory([...history, cursor])
                setCursor(data?.next_cursor ?? null)
              }}
            >
              {t('qualityNext')}
            </Button>
          </div>
        </Panel>
        <WeeklyReviewPanel />
      </Guard>
    </FormalPage>
  )
}

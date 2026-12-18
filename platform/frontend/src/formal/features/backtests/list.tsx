import { useTranslation } from 'react-i18next'
import { useLoad, KpiRow, KpiCard, Panel, Loadable } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Space, Button, Table, Tag } from 'antd'
import { Link } from 'react-router-dom'
import { ReloadOutlined } from '@ant-design/icons'
import { ACTIVE, fmtCnTime, term, useAutoReload } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'error') return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial'].includes(status)) return 'processing'
  return undefined
}

/* ------------------------------------------------------------------ */
/* 回测中心：运行列表                                                   */
/* ------------------------------------------------------------------ */
type BacktestTask = { task_id: string; status: string; created_at: string }

export function BacktestsPage() {
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: BacktestTask[] }>('backtests', 'backtests.submit')
  const items = data?.items ?? []
  const active = items.some((r) => ACTIVE.includes(r.status))
  useAutoReload(reload, active, 3000)

  return (
    <FormalPage
      title={tn('nav.backtests')}
      desc={tf('desc.backtests')}
      status="live"
      actions={
        <Space size={8}>
          <Link to="/backtests/new">
            <Button size="small" type="primary">
              {tn('nav.backtestsNew')}
            </Button>
          </Link>
          <Link to="/backtests/compare">
            <Button size="small">{tn('nav.backtestsCompare')}</Button>
          </Link>
          <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
            {t('reload')}
          </Button>
        </Space>
      }
    >
      <Guard perm="backtests.submit">
        <KpiRow>
          <KpiCard label={tf('ui.runTotal')} value={items.length} />
          <KpiCard label={tf('ui.runDone')} value={items.filter((r) => r.status === 'succeeded').length} />
          <KpiCard label={tf('ui.runActive')} value={items.filter((r) => ACTIVE.includes(r.status)).length} />
        </KpiRow>
        <Panel title={t('backtestsTitle')} flush testId="backtests-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('backtestsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<BacktestTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('backtestsEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'task_id',
                  render: (v: string) => (
                    <Link to={'/backtests/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                {
                  title: tf('ui.actions'),
                  width: 130,
                  render: (_v, row) => (
                    <Link to={'/backtests/' + row.task_id} className="qa-link">
                      {t('backtestView')}
                    </Link>
                  ),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

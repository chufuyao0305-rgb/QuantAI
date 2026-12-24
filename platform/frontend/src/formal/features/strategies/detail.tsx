import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useLoad, Loadable, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Descriptions, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { BackLink, Strategy, fmtCnTime, short } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

type StrategyVersion = {
  id: string
  family_id: string
  ordinal: number
  parent_version_id: string | null
  config: Record<string, unknown>
  sha256: string
  created_at: string
}

export function StrategyDetailPage() {
  const { strategyId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const { i18n } = useTranslation()
  const navigate = useNavigate()
  const list = useLoad<{ items: Strategy[] }>('strategies')
  const versions = useLoad<{ items: StrategyVersion[] }>(strategyId ? 'strategies/' + strategyId + '/versions' : null)
  const strategy = list.data?.items.find((s) => s.id === strategyId)

  return (
    <FormalPage
      title={`${tn('nav.strategies')} · ${tf('title.strategyDetail')}`}
      desc={tf('desc.strategyDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/strategies" label={tn('nav.strategies')} />
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => {
              list.reload()
              versions.reload()
            }}
          >
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="strategies.read">
        <Loadable loading={list.loading} error={list.error} reload={list.reload}>
          {!strategy && !list.loading && <Alert type="warning" showIcon message={tf('ui.recordMissing')} />}
          {strategy && (
            <Panel title={tf('ui.overview')} testId="strategy-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={t('strategyName')}>{strategy.name}</Descriptions.Item>
                <Descriptions.Item label={t('strategyKind')}>{strategy.kind}</Descriptions.Item>
                <Descriptions.Item
                  label={
                    strategy.kind === 'close_momentum'
                      ? t('strategyWindow')
                      : i18n.language === 'en'
                        ? 'Parameters'
                        : '策略参数'
                  }
                >
                  {String(strategy.params.window ?? JSON.stringify(strategy.params))}
                </Descriptions.Item>
                <Descriptions.Item label={tf('ui.createdAt')}>{fmtCnTime(strategy.created_at)}</Descriptions.Item>
                <Descriptions.Item label={t('strategySource')} span={2}>
                  {strategy.provenance?.report_id ? (
                    <Link to={'/reports/' + strategy.provenance.report_id} className="qa-link">
                      {strategy.provenance.report_id}
                    </Link>
                  ) : (
                    tf('ui.unknown')
                  )}
                </Descriptions.Item>
                <Descriptions.Item label={tf('ui.id')} span={2}>
                  <span className="qa-mono">{strategy.id}</span>
                </Descriptions.Item>
              </Descriptions>
              <div className="formal-row-actions">
                <Button
                  size="small"
                  onClick={() =>
                    navigate(
                      '/backtests/new?strategy=' + strategy.id + (strategy.kind === 'valuation_value' ? '&engine=pit' : ''),
                    )
                  }
                >
                  {t('strategyBacktest')}
                </Button>
              </div>
            </Panel>
          )}
        </Loadable>
        <Panel title={tf('ui.strategyVersions')} flush testId="strategy-versions">
          <Loadable loading={versions.loading} error={versions.error} reload={versions.reload}>
            <Table<StrategyVersion>
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={versions.data?.items ?? []}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                { title: tf('ui.versionOrdinal'), dataIndex: 'ordinal', width: 70 },
                {
                  title: tf('ui.versionHash'),
                  dataIndex: 'sha256',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
                {
                  title: tf('ui.versionConfig'),
                  render: (_v, row) => <code className="formal-code">{JSON.stringify(row.config.params ?? row.config)}</code>,
                },
                {
                  title: tf('ui.versionParent'),
                  dataIndex: 'parent_version_id',
                  render: (v: string | null) => <span className="qa-mono qa-small">{short(v, 8)}</span>,
                },
                { title: tf('ui.versionCreated'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

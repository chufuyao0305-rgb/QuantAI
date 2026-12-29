import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useLoad, Loadable, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Alert, Button, Descriptions, Input, Select, Space, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { useEffect, useState } from 'react'
import { BackLink, Strategy, fmtCnTime, short, term } from '../shared'
import { DslEditor, dslFromParams, dslToParams, type DslDraft } from './dsl-editor'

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

type Deployment = {
  id: string
  name: string
  strategy_id: string
  account_id: string
  status: string
  max_orders_per_run: number
  created_at: string | null
}

function ParamView({ strategy }: { strategy: Strategy }) {
  const params = strategy.params ?? {}
  if (strategy.kind === 'close_momentum') {
    return <span>window = {String(params.window ?? '—')}</span>
  }
  if (strategy.kind === 'valuation_value') {
    return (
      <span>
        {String(params.field)} · top {String(params.top_n)} · hold {String(params.hold_days)}
      </span>
    )
  }
  if (strategy.kind === 'dsl_rules') {
    const rules = Array.isArray(params.entry_rules) ? params.entry_rules : []
    return (
      <div>
        <div>
          {String(params.entry_logic)} · rank {String(params.rank_by)} {String(params.rank_order)} · top {String(params.top_n)} · hold{' '}
          {String(params.hold_days)}
        </div>
        <div className="qa-small">
          {rules.map((rule, idx) => {
            const item = rule as { indicator?: string; op?: string; value?: number }
            return (
              <span key={idx} style={{ marginRight: 8 }}>
                {item.indicator} {item.op} {item.value}
              </span>
            )
          })}
        </div>
        <div className="qa-small">
          止损 {params.stop_loss_pct == null ? '—' : String(params.stop_loss_pct)} · 止盈 {params.take_profit_pct == null ? '—' : String(params.take_profit_pct)} ·
          单票上限 {String(params.max_position_weight ?? '—')}
          {params.regime_timing ? ' · 慢变量择时' : ''}
        </div>
      </div>
    )
  }
  return <code className="formal-code">{JSON.stringify(params)}</code>
}

export function StrategyDetailPage() {
  const { strategyId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const { api, onExpired, can } = useFormal()
  const navigate = useNavigate()
  const detail = useLoad<Strategy>(strategyId ? 'strategies/' + strategyId : null)
  const versions = useLoad<{ items: StrategyVersion[] }>(strategyId ? 'strategies/' + strategyId + '/versions' : null)
  const deployments = useLoad<{ items: Deployment[] }>('strategy-deployments', 'strategies.read')
  const accounts = useLoad<{ items: { id: string; name: string }[] }>('paper-accounts', 'paper.manage')
  const strategy = detail.data
  const ruleStrategy = !!strategy && ['close_momentum', 'valuation_value', 'dsl_rules'].includes(strategy.kind)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [window_, setWindow] = useState('1')
  const [field, setField] = useState('pe_ttm')
  const [topN, setTopN] = useState('1')
  const [holdDays, setHoldDays] = useState('5')
  const [dsl, setDsl] = useState<DslDraft>(dslFromParams(undefined))
  const [depName, setDepName] = useState('')
  const [accountId, setAccountId] = useState('')
  const familyDeployments = (deployments.data?.items ?? []).filter((row) => row.strategy_id === strategyId)
  useEffect(() => {
    if (strategy) hydrateEditors(strategy)
  }, [strategy?.id, strategy?.latest_version_id])

  function hydrateEditors(row: Strategy) {
    if (row.kind === 'close_momentum') setWindow(String(row.params.window ?? 1))
    if (row.kind === 'valuation_value') {
      setField(String(row.params.field ?? 'pe_ttm'))
      setTopN(String(row.params.top_n ?? 1))
      setHoldDays(String(row.params.hold_days ?? 5))
    }
    if (row.kind === 'dsl_rules') setDsl(dslFromParams(row.params))
  }

  async function publish() {
    if (!strategy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const params =
        strategy.kind === 'valuation_value'
          ? { field, top_n: Number(topN) || 1, hold_days: Number(holdDays) || 5 }
          : strategy.kind === 'dsl_rules'
            ? dslToParams(dsl)
            : { window: Number(window_) || 1 }
      const saved = await api<StrategyVersion>('strategies/' + strategy.id + '/versions', { params }, crypto.randomUUID(), 'POST')
      setNotice(saved.id === strategy.latest_version_id ? '参数未变化，沿用当前版本' : `已保存为 v${saved.ordinal}`)
      versions.reload()
      detail.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    if (!strategy) return
    setBusy(true)
    setError('')
    try {
      const saved = (await api('strategies/' + strategy.id + '/copies', {}, undefined, 'POST')) as { id: string }
      if (saved?.id) navigate('/strategies/' + saved.id)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  async function deploy() {
    if (!strategy || !accountId || !depName.trim()) return
    setBusy(true)
    setError('')
    try {
      await api('strategy-deployments', { name: depName.trim(), strategy_id: strategy.id, account_id: accountId, max_orders_per_run: 5 }, undefined, 'POST')
      setDepName('')
      deployments.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  async function setStatus(id: string, status: 'active' | 'paused') {
    setBusy(true)
    setError('')
    try {
      await api('strategy-deployments/' + id + '/status', { status }, undefined, 'PATCH')
      deployments.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  async function runDep(id: string) {
    setBusy(true)
    setError('')
    try {
      const run = await api<{ as_of: string; hold_reuse?: boolean; orders_submitted: { order_id?: string }[] }>(
        'strategy-deployments/' + id + '/run', {}, crypto.randomUUID(), 'POST',
      )
      const placed = run.orders_submitted.filter((o) => o.order_id).length
      setNotice(`${run.as_of} 运行完成：提交 ${placed} 笔模拟委托${run.hold_reuse ? '（持有期内）' : ''}`)
      deployments.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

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
              detail.reload()
              versions.reload()
              deployments.reload()
            }}
          >
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="strategies.read">
        {error && <Alert type="error" showIcon closable onClose={() => setError('')} message={term(t, error)} style={{ marginBottom: 8 }} />}
        {notice && <Alert type="success" showIcon closable onClose={() => setNotice('')} message={notice} style={{ marginBottom: 8 }} />}
        <Loadable loading={detail.loading} error={detail.error} reload={detail.reload}>
          {!strategy && !detail.loading && <Alert type="warning" showIcon message={tf('ui.recordMissing')} />}
          {strategy && (
            <Panel title={tf('ui.overview')} testId="strategy-overview">
              <Descriptions column={2} size="small" bordered>
                <Descriptions.Item label={t('strategyName')}>{strategy.name}</Descriptions.Item>
                <Descriptions.Item label={t('strategyKind')}>{strategy.kind}</Descriptions.Item>
                <Descriptions.Item label={t('strategyParams')} span={2}>
                  <ParamView strategy={strategy} />
                </Descriptions.Item>
                <Descriptions.Item label={tf('ui.versionOrdinal')}>
                  v{strategy.latest_ordinal ?? 1}
                  {strategy.latest_version_id ? ` · ${short(strategy.latest_version_id, 8)}` : ''}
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
                <Space wrap>
                  {can('backtests.submit') && <Button
                    size="small"
                    onClick={() =>
                      navigate(
                        '/backtests/new?strategy=' +
                          strategy.id +
                          (strategy.latest_version_id ? '&version=' + strategy.latest_version_id : '') +
                          (strategy.kind === 'valuation_value' || strategy.kind === 'dsl_rules' ? '&engine=pit_lake' : ''),
                      )
                    }
                  >
                    {t('strategyBacktest')}
                  </Button>}
                  {can('strategies.manage') && (
                    <Button size="small" disabled={busy} onClick={() => void copy()}>
                      {t('strategyCopy')}
                    </Button>
                  )}
                </Space>
              </div>
            </Panel>
          )}
        </Loadable>
        {strategy && ruleStrategy && can('strategies.manage') && (
          <Panel title={t('strategyPublish')} testId="strategy-publish">
            {strategy.kind === 'close_momentum' && (
              <Input addonBefore={t('strategyWindow')} type="number" min={1} max={30} value={window_} onChange={(e) => setWindow(e.target.value)} style={{ width: 220 }} />
            )}
            {strategy.kind === 'valuation_value' && (
              <Space wrap>
                <Select
                  style={{ width: 140 }}
                  value={field}
                  onChange={setField}
                  options={['pe_ttm', 'pb_mrq', 'ps_ttm', 'pcf_ncf_ttm'].map((item) => ({ value: item, label: item }))}
                />
                <Input addonBefore={t('strategyTopN')} type="number" min={1} max={20} value={topN} onChange={(e) => setTopN(e.target.value)} style={{ width: 180 }} />
                <Input addonBefore={t('strategyHoldDays')} type="number" min={1} max={20} value={holdDays} onChange={(e) => setHoldDays(e.target.value)} style={{ width: 250 }} />
              </Space>
            )}
            {strategy.kind === 'dsl_rules' && <DslEditor value={dsl} onChange={setDsl} disabled={busy} />}
            <div style={{ marginTop: 12 }}>
              <Space>
                <Button size="small" onClick={() => hydrateEditors(strategy)}>
                  载入当前参数
                </Button>
                <Button type="primary" size="small" disabled={busy} onClick={() => void publish()}>
                  {t('strategyPublish')}
                </Button>
              </Space>
            </div>
          </Panel>
        )}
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
                {
                  title: tf('ui.actions'),
                  width: 140,
                  render: (_v, row) =>
                    can('backtests.submit') ? (
                      <a
                        className="qa-link"
                        onClick={() =>
                          navigate(
                            '/backtests/new?strategy=' +
                              strategyId +
                              '&version=' +
                              row.id +
                              (strategy?.kind === 'valuation_value' || strategy?.kind === 'dsl_rules' ? '&engine=pit_lake' : ''),
                          )
                        }
                      >
                        {t('strategyBacktest')}
                      </a>
                    ) : null,
                },
              ]}
            />
          </Loadable>
        </Panel>
        {ruleStrategy && <Panel title={t('strategyDeploy')} testId="strategy-deployments">
          {can('strategies.manage') && (
            <Space wrap style={{ marginBottom: 12 }}>
              <Input placeholder="部署名称" value={depName} onChange={(e) => setDepName(e.target.value)} style={{ width: 180 }} />
              <Select
                style={{ width: 220 }}
                placeholder="模拟账户"
                value={accountId || undefined}
                onChange={setAccountId}
                options={(accounts.data?.items ?? []).map((item) => ({ value: item.id, label: item.name }))}
              />
              <Button type="primary" size="small" disabled={busy || !depName.trim() || !accountId} onClick={() => void deploy()}>
                绑定并启用
              </Button>
            </Space>
          )}
          <Loadable loading={deployments.loading} error={deployments.error} reload={deployments.reload}>
            <Table<Deployment>
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={familyDeployments}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                { title: t('strategyName'), dataIndex: 'name' },
                { title: '状态', dataIndex: 'status', width: 90, render: (v: string) => (v === 'active' ? '启用' : '暂停') },
                { title: '账户', dataIndex: 'account_id', render: (v: string) => accounts.data?.items.find((a) => a.id === v)?.name ?? short(v, 8) },
                {
                  title: tf('ui.actions'),
                  width: 220,
                  render: (_v, row) =>
                    can('strategies.manage') ? (
                      <Space>
                        <Button size="small" disabled={busy || row.status !== 'active'} onClick={() => void runDep(row.id)}>
                          运行
                        </Button>
                        <Button size="small" disabled={busy} onClick={() => void setStatus(row.id, row.status === 'active' ? 'paused' : 'active')}>
                          {row.status === 'active' ? '暂停' : '启用'}
                        </Button>
                      </Space>
                    ) : null,
                },
              ]}
            />
          </Loadable>
        </Panel>}
      </Guard>
    </FormalPage>
  )
}

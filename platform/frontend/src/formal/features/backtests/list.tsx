import { useTranslation } from 'react-i18next'
import { useLoad, KpiRow, KpiCard, Panel, Loadable } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Space, Button, Table, Tag, Input, Select } from 'antd'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { engineOf, periodOf, metric, formatValue, type ResearchResult, type RunConfig } from './research-model'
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
type BacktestTask = { task_id: string; status: string; created_at: string; strategy_name?: string; strategy_ordinal?: number; config?: RunConfig; result?: ResearchResult | null }

export function BacktestsPage() {
  const { tn, tf, t } = useLabels()
  const { i18n } = useTranslation()
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState('')
  const [engine, setEngine] = useState('')
  const [selected, setSelected] = useState<React.Key[]>([])
  const { data, loading, error, reload } = useLoad<{ items: BacktestTask[] }>('backtests', 'backtests.submit')
  const items = data?.items ?? []
  const filtered = items.filter(r => (!status || r.status === status) && (!engine || engineOf(r.result, r.config) === engine) && `${r.result?.strategy?.name ?? r.strategy_name ?? ''} ${r.task_id}`.toLowerCase().includes(query.trim().toLowerCase()))
  const eligibleSelected = selected.filter(id => items.some(r => r.task_id === id && r.status === 'succeeded'))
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
          <div className="formal-toolbar" style={{ padding: 12, flexWrap: 'wrap' }}>
            <Input value={query} onChange={e => setQuery(e.target.value)} placeholder={tf('bt.search')} aria-label={tf('bt.search')} style={{ width: 240 }} allowClear />
            <Select value={status} onChange={setStatus} aria-label={tf('ui.status')} style={{ width: 150 }} options={[{ value: '', label: tf('bt.all') }, ...['succeeded', 'running', 'queued', 'failed', 'cancelled'].map(value => ({ value, label: term(t, value) }))]} />
            <Select value={engine} onChange={setEngine} aria-label={tf('bt.engine')} style={{ width: 170 }} options={[{ value: '', label: tf('bt.all') }, ...['pit_lake', 'pit', 'qlib', 'baseline'].map(value => ({ value, label: value }))]} />
            <Button disabled={eligibleSelected.length < 2 || eligibleSelected.length > 8} onClick={() => navigate('/backtests/compare?ids=' + eligibleSelected.join(','))}>{tf('bt.compare')}</Button>
            <span>{tf('bt.selected', { count: eligibleSelected.length })}</span>
          </div>
          <p className="qa-dim formal-inner-note">{tf('bt.recent', { count: items.length })}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<BacktestTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={filtered}
              scroll={{ x: 1450 }}
              rowSelection={{ selectedRowKeys: eligibleSelected, onChange: setSelected, preserveSelectedRowKeys: true, getCheckboxProps: row => ({ disabled: row.status !== 'succeeded' || (!eligibleSelected.includes(row.task_id) && eligibleSelected.length >= 8) }) }}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('backtestsEmpty') }}
              columns={[
                {
                  title: tf('bt.strategy'), width: 250,
                  render: (_v, row) => <>
                    <Link to={'/backtests/' + row.task_id} className="qa-link">{row.result?.strategy?.name ?? row.strategy_name ?? row.task_id.slice(0, 8)}</Link>
                    <div className="qa-dim qa-small">{row.strategy_ordinal ? `v${row.strategy_ordinal}` : tf('bt.noVersion')} · {row.task_id.slice(0, 8)}</div>
                  </>,
                },
                { title: tf('bt.engine'), width: 120, render: (_v, row) => <>{engineOf(row.result, row.config) || '—'}<div className="qa-small qa-dim">{row.result?.synthetic === true ? tf('bt.synthetic') : row.result?.synthetic === false ? tf('bt.real') : '—'}</div></> },
                { title: tf('bt.period'), width: 210, render: (_v, row) => periodOf(row.result, row.config).map(v => v ?? '—').join(' → ') },
                { title: tf('bt.universe'), width: 100, render: (_v, row) => row.result?.manifest?.universe?.length ?? row.result?.input_evidence?.instrument_count ?? row.config?.lake_config?.symbols?.length ?? row.config?.lake_config?.universe_size ?? '—' },
                ...(['total_return', 'max_drawdown', 'sharpe'] as const).map((key, i) => ({
                  title: tf(['bt.return', 'bt.drawdown', 'bt.sharpe'][i]), key, width: 130, align: 'right' as const,
                  render: (_v: unknown, row: BacktestTask) => formatValue(metric(row.result, key), i18n.language, key === 'sharpe' ? 'number' : 'ratio'),
                  sorter: (a: BacktestTask, b: BacktestTask) => (metric(a.result, key) ?? -Infinity) - (metric(b.result, key) ?? -Infinity),
                })),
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

import type { Dispatch, SetStateAction } from 'react'
import { Button, Checkbox, Popconfirm, Space, Spin, Table, Tag } from 'antd'
import { Panel } from '../../kit'
import { engineOf, metric, formatValue, periodOf } from './research-model'
import { short, term } from '../shared'
import { useCompareLabels } from './compare-controller'
import { statusColor, type CompareRef, type CompareRun } from './compare-types'

type Props = {
  busy: boolean
  error: string
  runs?: CompareRun[]
  runItems: CompareRun[]
  selected: string[]
  setSelected: Dispatch<SetStateAction<string[]>>
  onCompare: () => void
  onOpenRun: (ref: CompareRef) => void
  onOpenVersion: (id: string) => void
  onReproduceRun: (row: CompareRun) => void
  onCancelRun: (row: CompareRun) => Promise<void>
}

export function CompareRunsPanel({
  busy,
  error,
  runs,
  runItems,
  selected,
  setSelected,
  onCompare,
  onOpenRun,
  onOpenVersion,
  onReproduceRun,
  onCancelRun,
}: Props) {
  const { tf, t, instance } = useCompareLabels()

  return (
    <Panel
      title={t('m3bRuns')}
      flush
      testId="compare-runs-panel"
      extra={
        <Space size={8}>
          <span className="qa-dim formal-note">{t('m3bSelection')}</span>
          <Button
            type="primary"
            size="small"
            disabled={busy || selected.length < 2 || selected.length > 8}
            onClick={onCompare}
          >
            {t('m3bCompare')}
          </Button>
        </Space>
      }
    >
      {!runs && !error && (
        <div className="formal-loading">
          <Spin />
        </div>
      )}
      {runs && (
        <Table<CompareRun>
          className="qa-table"
          rowKey="task_id"
          size="small"
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          dataSource={runItems}
          scroll={{ x: 1500 }}
          locale={{ emptyText: t('m3bRunsEmpty') }}
          columns={[
            {
              title: t('m3bSelect'),
              width: 90,
              render: (_v, row) => (
                <Checkbox
                  aria-label={t('m3bSelect') + ' ' + row.task_id}
                  checked={selected.includes(row.task_id)}
                  disabled={row.status !== 'succeeded' || (!selected.includes(row.task_id) && selected.length >= 8)}
                  onChange={(e) =>
                    setSelected((ids) =>
                      e.target.checked ? [...ids, row.task_id] : ids.filter((id) => id !== row.task_id),
                    )
                  }
                />
              ),
            },
            {
              title: tf('bt.strategy'),
              dataIndex: 'task_id',
              render: (v: string, row) => <><div>{row.result?.strategy?.name ?? row.strategy_name ?? '—'}</div><span className="qa-mono qa-small">{short(v, 16)}</span></>,
            },
            {
              title: t('m3bKind'),
              dataIndex: 'kind',
              width: 140,
              render: (v: string) => (v === 'backtest' ? tf('ui.backtestKind') : tf('ui.predictionBacktestKind')),
            },
            {
              title: tf('ui.status'),
              dataIndex: 'status',
              width: 120,
              render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
            },
            {
              title: t('m3bVersion'),
              dataIndex: ['result', 'strategy_version_id'],
              render: (v: string | undefined) =>
                v ? (
                  <a className="qa-link qa-mono qa-small" onClick={() => onOpenVersion(v)}>
                    {short(v, 12)}
                  </a>
                ) : (
                  '—'
                ),
            },
            { title: tf('bt.engine'), render: (_v, row) => engineOf(row.result, row.config) || '—' },
            { title: tf('bt.period'), render: (_v, row) => periodOf(row.result, row.config).map(v => v ?? '—').join(' → ') },
            ...(['total_return', 'max_drawdown', 'sharpe'] as const).map((key, i) => ({
              title: tf(['bt.return', 'bt.drawdown', 'bt.sharpe'][i]), key, align: 'right' as const,
              render: (_v: unknown, row: CompareRun) => formatValue(metric(row.result, key), instance.language, key === 'sharpe' ? 'number' : 'ratio'),
            })),
            {
              title: tf('ui.actions'),
              width: 320,
              render: (_v, row) => {
                const ref: CompareRef = { kind: row.kind, run_id: row.task_id }
                return (
                  <Space size={8} wrap>
                    <a className="qa-link" onClick={() => onOpenRun(ref)}>
                      {t('m3bViewRun')}
                    </a>
                    {row.result?.strategy_version_id && (
                      <a className="qa-link" onClick={() => onOpenVersion(row.result!.strategy_version_id!)}>
                        {t('m3bViewVersion')}
                      </a>
                    )}
                    <a
                      className={busy || !row.result?.manifest || row.status !== 'succeeded' ? 'qa-dim' : 'qa-link'}
                      onClick={() => {
                        if (busy || !row.result?.manifest || row.status !== 'succeeded') return
                        onReproduceRun(row)
                      }}
                    >
                      {t('m3bReproduce')}
                    </a>
                    {row.can_cancel && (
                      <Popconfirm
                        title={t('confirmText')}
                        okText={t('confirm')}
                        cancelText={t('keep')}
                        onConfirm={() => onCancelRun(row)}
                      >
                        <a className="qa-link">{t('cancelTask')}</a>
                      </Popconfirm>
                    )}
                  </Space>
                )
              },
            },
          ]}
          expandable={{
            rowExpandable: (row) => !!row.result && !row.result.manifest,
            expandedRowRender: () => <p className="qa-dim formal-note">{t('m3bLegacy')}</p>,
          }}
        />
      )}
    </Panel>
  )
}

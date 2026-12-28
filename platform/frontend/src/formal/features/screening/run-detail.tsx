import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { useState, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Table } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Loadable, KpiRow, KpiCard, Panel } from '../../kit'
import { BackLink, fmtCnTime, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 选股运行详情                                                        */
/* ------------------------------------------------------------------ */
type ScreenCandidate = {
  instrument_id: string
  close: number | null
  momentum?: number
  volume: number | null
  symbol?: string
  name?: string
  industry?: string
  return_20?: number | null
  pe_ttm?: number | null
  pb_mrq?: number | null
  roe?: number | null
  net_profit_yoy?: number | null
  debt_to_assets?: number | null
  cfo_to_np?: number | null
  fundamental_report_period?: string | null
  fundamental_disclosed_at?: string | null
  composite_score?: number
  dataset_version_id?: string
}

type ScreenTask = {
  task_id: string
  workspace_id?: string
  operation?: string
  status: string
  created_at: string
  error_code?: string | null
  result?: { kind: string; engine?: string; synthetic?: boolean; total: number; total_scanned?: number; as_of: string; candidates: ScreenCandidate[] } | null
}

export function ScreenRunDetailPage() {
  const { runId = '' } = useParams()
  const { tn, tf, t } = useLabels()
  const { api, onExpired } = useFormal()
  const navigate = useNavigate()
  const [task, setTask] = useState<ScreenTask>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let stale = false
    setLoading(true)
    setError('')
    api<ScreenTask>('tasks/' + runId)
      .then((res) => {
        if (stale) return
        if (res.task_id !== runId || res.operation !== 'screen') {
          setError('missing')
          setLoading(false)
          return
        }
        setTask(res)
        setLoading(false)
      })
      .catch((reason) => {
        if (stale) return
        if (reason === 'expired') {
          onExpired()
          return
        }
        setError(typeof reason === 'string' ? reason : 'unavailable')
        setLoading(false)
      })
    return () => {
      stale = true
    }
  }, [api, onExpired, runId, revision])

  const candidates = task?.result?.candidates ?? []

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tf('title.screenRunDetail')}`}
      desc={tf('desc.screenRunDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/screening/rules" label={tn('nav.screeningRules')} />
          <Button size="small" icon={<ReloadOutlined />} onClick={() => setRevision((n) => n + 1)}>
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="screens.submit">
        <Loadable loading={loading} error={error} reload={() => setRevision((n) => n + 1)}>
          {task && (
            <>
              <KpiRow>
                <KpiCard label={tf('ui.status')} value={term(t, task.status)} />
                <KpiCard label={tf('ui.screenRunTotal')} value={task.result?.total ?? '—'} />
                <KpiCard label={tf('ui.screenRunAsOf')} value={task.result?.as_of ?? '—'} />
                <KpiCard label={tf('ui.createdAt')} value={<span className="formal-kpi-small">{fmtCnTime(task.created_at)}</span>} />
              </KpiRow>
              <Panel title={tf('ui.screenRunCandidates')} flush testId="screen-run-candidates">
                {task.error_code && <Alert type="error" message={task.error_code} className="formal-inner-alert" />}
                {!task.result ? (
                  <Alert type="info" showIcon message={tf('ui.screenRunNotReady')} className="formal-inner-alert" />
                ) : (
                  <Table<ScreenCandidate>
                    className="qa-table"
                    rowKey="instrument_id"
                    size="small"
                    pagination={false}
                    dataSource={candidates}
                    locale={{ emptyText: t('screenNone') }}
                    columns={
                      task.result.kind === 'cross_section_screen'
                        ? [
                            {
                              title: tf('ui.marketSymbol'),
                              render: (_v, row) => (
                                <Link to={'/stocks/' + row.instrument_id} className="qa-link qa-mono">
                                  {row.symbol ?? row.instrument_id}{row.name ? ` · ${row.name}` : ''}
                                </Link>
                              ),
                            },
                            { title: 'Industry', dataIndex: 'industry' },
                            { title: 'Score', dataIndex: 'composite_score', align: 'right', render: (v?: number) => (v !== undefined ? v.toFixed(4) : '—') },
                            { title: t('screenClosePrice'), dataIndex: 'close', align: 'right', render: (v: number | null) => (v !== null ? v.toFixed(2) : '—') },
                            { title: '20D Ret', dataIndex: 'return_20', align: 'right', render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(2)}%` : '—') },
                            { title: 'PE_TTM', dataIndex: 'pe_ttm', align: 'right', render: (v?: number | null) => (v !== null && v !== undefined ? v.toFixed(2) : '—') },
                            { title: 'PB_MRQ', dataIndex: 'pb_mrq', align: 'right', render: (v?: number | null) => (v !== null && v !== undefined ? v.toFixed(2) : '—') },
                            { title: 'ROE', dataIndex: 'roe', align: 'right', render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(2)}%` : '—') },
                            { title: 'YoY NI', dataIndex: 'net_profit_yoy', align: 'right', render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(1)}%` : '—') },
                            { title: 'Debt/Asset', dataIndex: 'debt_to_assets', align: 'right', render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(1)}%` : '—') },
                            { title: 'PIT PubDate', dataIndex: 'fundamental_disclosed_at', render: (v?: string | null) => v ?? '—' },
                          ]
                        : [
                            {
                              title: tf('ui.marketSymbol'),
                              render: (_v, row) => (
                                <Link to={'/stocks/' + row.instrument_id} className="qa-link">
                                  {row.symbol ?? row.instrument_id}
                                </Link>
                              ),
                            },
                            { title: t('screenClosePrice'), dataIndex: 'close', align: 'right' },
                            { title: t('screenMomentum'), dataIndex: 'momentum', align: 'right' },
                            { title: t('screenVolume'), dataIndex: 'volume', align: 'right' },
                            {
                              title: tf('ui.actions'),
                              width: 140,
                              render: (_v, row) =>
                                row.dataset_version_id && !task?.result?.synthetic ? (
                                  <Button
                                    size="small"
                                    onClick={() => navigate('/ai-research/new?snapshot=' + row.dataset_version_id)}
                                  >
                                    {t('screenResearch')}
                                  </Button>
                                ) : (
                                  '—'
                                ),
                            },
                          ]
                    }
                  />
                )}
              </Panel>
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

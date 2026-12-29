import { useTranslation } from 'react-i18next'
import { useParams, useNavigate, Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { useState, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Space, Table, Tag, message } from 'antd'
import { CopyOutlined, DownloadOutlined, FundProjectionScreenOutlined, ReloadOutlined } from '@ant-design/icons'
import { Loadable, KpiRow, KpiCard, Panel } from '../../kit'
import { BackLink, fmtCnTime, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n } = useTranslation()
  const isZh = (i18n.language || 'zh').startsWith('zh')
  return { tn, tf, t, isZh }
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
  factor_coverage?: number
  factor_scores?: Record<string, number | null>
  dataset_version_id?: string
}

type ScreenTask = {
  task_id: string
  workspace_id?: string
  operation?: string
  status: string
  created_at: string
  error_code?: string | null
  result?: {
    kind: string
    engine?: string
    synthetic?: boolean
    total: number
    total_scanned?: number
    matched_count?: number
    as_of: string
    industry_distribution?: { industry: string; count: number }[]
    uncertainties?: string[]
    candidates: ScreenCandidate[]
  } | null
}

function downloadJson(task: ScreenTask) {
  const blob = new Blob([JSON.stringify(task, null, 2)], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `screen-${task.task_id}.json`
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function ScreenRunDetailPage() {
  const { runId = '' } = useParams()
  const { tn, tf, t, isZh } = useLabels()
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
  const isCrossSection = task?.result?.kind === 'cross_section_screen'

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tf('title.screenRunDetail')}`}
      desc={tf('desc.screenRunDetail')}
      status="live"
      actions={
        <>
          <BackLink to="/screening/rules" label={tn('nav.screeningRules')} />
          {task?.result && isCrossSection && candidates.length > 0 && (
            <>
              <Button
                size="small"
                type="primary"
                icon={<FundProjectionScreenOutlined />}
                onClick={() => navigate(`/screening/joint?screenTaskId=${task.task_id}`)}
              >
                {isZh ? '送入 AI 联合评审' : 'Send to Joint Screen'}
              </Button>
              <Button
                size="small"
                icon={<CopyOutlined />}
                onClick={() => {
                  const codes = candidates.map((c) => c.instrument_id).join(',')
                  void navigator.clipboard?.writeText(codes)
                  void message.success(isZh ? `已复制 ${candidates.length} 只候选代码` : `Copied ${candidates.length} codes`)
                }}
              >
                {isZh ? '复制候选代码' : 'Copy Codes'}
              </Button>
            </>
          )}
          {task?.result && (
            <Button size="small" icon={<DownloadOutlined />} onClick={() => downloadJson(task)}>
              {isZh ? '导出 JSON' : 'Export JSON'}
            </Button>
          )}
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
                {isCrossSection && (
                  <KpiCard
                    label={isZh ? '扫描总数' : 'Total Scanned'}
                    value={task.result?.total_scanned ?? '—'}
                  />
                )}
                {isCrossSection && (
                  <KpiCard
                    label={isZh ? '命中条件数' : 'Matched'}
                    value={task.result?.matched_count ?? '—'}
                  />
                )}
                <KpiCard label={tf('ui.screenRunTotal')} value={task.result?.total ?? '—'} />
                <KpiCard label={tf('ui.screenRunAsOf')} value={task.result?.as_of ?? '—'} />
                <KpiCard label={tf('ui.createdAt')} value={<span className="formal-kpi-small">{fmtCnTime(task.created_at)}</span>} />
              </KpiRow>
              <Panel title={tf('ui.screenRunCandidates')} flush testId="screen-run-candidates">
                {task.error_code && <Alert type="error" message={task.error_code} className="formal-inner-alert" />}
                {task.result?.industry_distribution && task.result.industry_distribution.length > 0 && (
                  <div style={{ padding: '10px 16px 0' }}>
                    <Space wrap size={[6, 6]}>
                      <span className="qa-small qa-dim">{isZh ? '行业分布：' : 'Industry mix:'}</span>
                      {task.result.industry_distribution.slice(0, 12).map((item) => (
                        <Tag key={item.industry} color="geekblue">
                          {item.industry} {item.count}
                        </Tag>
                      ))}
                    </Space>
                  </div>
                )}
                {task.result?.uncertainties && task.result.uncertainties.length > 0 && (
                  <Alert
                    type="info"
                    showIcon
                    className="formal-inner-alert"
                    message={
                      isZh
                        ? `数据范围提示：${task.result.uncertainties.join('、')}`
                        : `Data coverage notes: ${task.result.uncertainties.join(', ')}`
                    }
                  />
                )}
                {!task.result ? (
                  <Alert type="info" showIcon message={tf('ui.screenRunNotReady')} className="formal-inner-alert" />
                ) : (
                  <Table<ScreenCandidate>
                    className="qa-table"
                    rowKey="instrument_id"
                    size="small"
                    pagination={{ pageSize: 50, hideOnSinglePage: true }}
                    dataSource={candidates}
                    locale={{ emptyText: t('screenNone') }}
                    columns={
                      isCrossSection
                        ? [
                            {
                              title: tf('ui.marketSymbol'),
                              render: (_v, row) => (
                                <Link to={'/stocks/' + row.instrument_id} className="qa-link qa-mono">
                                  {row.symbol ?? row.instrument_id}{row.name ? ` · ${row.name}` : ''}
                                </Link>
                              ),
                            },
                            { title: isZh ? '行业' : 'Industry', dataIndex: 'industry' },
                            {
                              title: isZh ? '综合分' : 'Score',
                              dataIndex: 'composite_score',
                              align: 'right',
                              render: (v?: number) => (v !== undefined ? v.toFixed(4) : '—'),
                            },
                            {
                              title: isZh ? '因子覆盖率' : 'Coverage',
                              dataIndex: 'factor_coverage',
                              align: 'right',
                              render: (v?: number) => {
                                if (v === undefined || v === null) return '—'
                                const pct = `${(v * 100).toFixed(0)}%`
                                return v < 1 ? <Tag color="gold">{pct}</Tag> : pct
                              },
                            },
                            {
                              title: t('screenClosePrice'),
                              dataIndex: 'close',
                              align: 'right',
                              render: (v: number | null) => (v !== null ? v.toFixed(2) : '—'),
                            },
                            {
                              title: isZh ? '20日涨跌' : '20D Ret',
                              dataIndex: 'return_20',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(2)}%` : '—'),
                            },
                            {
                              title: 'PE_TTM',
                              dataIndex: 'pe_ttm',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? v.toFixed(2) : '—'),
                            },
                            {
                              title: 'PB_MRQ',
                              dataIndex: 'pb_mrq',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? v.toFixed(2) : '—'),
                            },
                            {
                              title: 'ROE',
                              dataIndex: 'roe',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(2)}%` : '—'),
                            },
                            {
                              title: isZh ? '净利同比' : 'YoY NI',
                              dataIndex: 'net_profit_yoy',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(1)}%` : '—'),
                            },
                            {
                              title: isZh ? '负债率' : 'Debt/Asset',
                              dataIndex: 'debt_to_assets',
                              align: 'right',
                              render: (v?: number | null) => (v !== null && v !== undefined ? `${(v * 100).toFixed(1)}%` : '—'),
                            },
                            {
                              title: isZh ? '财报公告日' : 'PIT PubDate',
                              dataIndex: 'fundamental_disclosed_at',
                              render: (v?: string | null) => v ?? '—',
                            },
                            {
                              title: tf('ui.actions'),
                              width: 110,
                              render: (_v, row) => (
                                <Link to={'/stocks/' + row.instrument_id} className="qa-link">
                                  {isZh ? '个股详情' : 'Detail'}
                                </Link>
                              ),
                            },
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

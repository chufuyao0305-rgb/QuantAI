import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Alert, Button, Input, Modal, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined, SlidersOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { addManyToWatchlist, createScreenFromRun, createStrategy } from '@/mock/api'
import type { ScreenCandidate } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtNum } from '@/utils/format'

export default function ScreenRunDetail() {
  const { t } = useTranslation()
  const { runId = '' } = useParams()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad([runId])
  const { canRun } = usePermission()
  const [watchOpen, setWatchOpen] = useState(false)
  const [watchName, setWatchName] = useState('')
  const [busy, setBusy] = useState(false)

  const run = db.screenRuns.find((r) => r.id === runId)
  const task = db.tasks.find((x) => x.id === run?.taskId)

  const nameOf = (id: string) => {
    const ins = db.instruments.find((i) => i.id === id)
    return ins ? (locale === 'zh-CN' ? ins.nameZh : ins.nameEn) : id
  }
  const symbolOf = (id: string) => db.instruments.find((i) => i.id === id)?.symbol ?? id

  const columns: ColumnsType<ScreenCandidate> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <a className="qa-link" onClick={() => navigate(`/stocks/${row.instrumentId}`)} data-testid={`link-candidate-${symbolOf(row.instrumentId)}`}>
            {nameOf(row.instrumentId)}
          </a>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {symbolOf(row.instrumentId)}
          </div>
        </div>
      ),
    },
    {
      title: t('screening.quantScore'),
      align: 'right',
      width: 100,
      render: (_v, row) => <span className="qa-num">{row.quantScore ? fmtNum(row.quantScore, 1) : '—'}</span>,
      sorter: (a, b) => a.quantScore - b.quantScore,
      defaultSortOrder: 'descend',
    },
    {
      title: t('screening.aiLabel'),
      width: 110,
      render: (_v, row) => (
        <StatusTag
          status={row.aiLabel === 'positive' ? 'positive' : row.aiLabel === 'negative' ? 'negative' : row.aiLabel === 'neutral' ? 'neutral_label' : 'unevaluated'}
          text={t(`screening.${row.aiLabel === 'neutral' ? 'neutral' : row.aiLabel}` as never)}
        />
      ),
    },
    {
      title: t('screening.reasonLabel'),
      render: (_v, row) => <span className="qa-small">{locale === 'zh-CN' ? row.reasonZh : row.reasonEn}</span>,
    },
    {
      title: t('screening.evidence'),
      width: 160,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 3, flexWrap: 'wrap' }}>
          {(row.evidenceRefs.length ? row.evidenceRefs : ['—']).map((ref) => (
            <Tag key={ref} bordered={false} className="qa-mini-tag">
              {ref}
            </Tag>
          ))}
        </div>
      ),
    },
  ]

  if (!run) {
    return (
      <Panel>
        <div className="qa-muted" style={{ padding: 20 }} data-testid="state-empty">
          {t('error.runMissing')} · {runId}
          <div className="qa-mt8">
            <Button size="small" onClick={() => navigate('/screening/rules')}>
              {t('common.back')}
            </Button>
          </div>
        </div>
      </Panel>
    )
  }

  const toWatchlist = async () => {
    setBusy(true)
    try {
      const groupId = await addManyToWatchlist(
        run.candidates.map((c) => c.instrumentId),
        undefined,
        watchName.trim() || `${run.screenName} 候选池`,
      )
      message.success(t('screening.toWatchlistDone', { name: watchName.trim() || `${run.screenName} 候选池` }))
      setWatchOpen(false)
      void groupId
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const toStrategy = async () => {
    setBusy(true)
    try {
      const id = await createStrategy({
        name: `${run.screenName} 策略草稿`,
        template: run.mode === 'joint' ? 'ai-screen' : 'factor-long',
        universe: '自定义候选池',
        signalSource: run.id,
        maxPositionPct: 8,
        maxIndustryPct: 25,
        maxDrawdownPct: 20,
        params: { topN: run.candidates.length, rebalance: 'weekly', weight: 'score' },
        note: `由运行 ${run.id} 派生`,
      })
      message.success(t('screening.toStrategyDone', { name: `${run.screenName} 策略草稿` }))
      navigate(`/strategies/${id}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const derive = async () => {
    try {
      const id = await createScreenFromRun(run.id)
      message.success(t('common.success'))
      navigate('/screening/rules')
      void id
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    }
  }

  return (
    <>
      <PageHeader
        title={`${t('screening.runHistory')} · ${run.id}`}
        desc={run.screenName}
        actions={
          <>
            <Button size="small" disabled={!canRun || !run.candidates.length} onClick={() => setWatchOpen(true)} data-testid="button-to-watchlist">
              <PlusOutlined /> {t('screening.toWatchlist')}
            </Button>
            <Button size="small" disabled={!canRun || !run.candidates.length} icon={<SlidersOutlined />} onClick={toStrategy} data-testid="button-to-strategy">
              {t('screening.toStrategy')}
            </Button>
            <Button size="small" disabled={!canRun || run.status !== 'succeeded'} onClick={derive} data-testid="button-derive">
              {t('screening.derived')}
            </Button>
            <Button size="small" onClick={() => navigate('/screening/rules')}>
              {t('common.back')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            {run.status === 'failed' ? (
              <Alert type="error" showIcon message={t('screening.failedHint')} description={task?.failureCode ? `${t('tasks.failureCode')}: ${task.failureCode}` : undefined} data-testid="alert-run-failed" />
            ) : null}
            {run.status === 'running' || run.status === 'queued' ? (
              <Alert type="info" showIcon message={`${t('common.loading')} ${run.status === 'queued' ? t('taskStatus.queued') : t('taskStatus.running')}`} />
            ) : null}
            <Panel title={t('common.detail')}>
              <FieldGrid
                items={[
                  { label: t('common.status'), value: <StatusTag status={run.status} text={t(`taskStatus.${run.status}` as never)} /> },
                  { label: t('common.version'), value: <span className="qa-mono">v{run.screenVersion}</span> },
                  { label: t('common.asOf'), value: <span className="qa-mono">{run.asOf}</span> },
                  { label: t('screening.snapshot'), value: <span className="qa-mono">{run.dataSnapshot}</span> },
                  { label: t('common.time'), value: <span className="qa-mono qa-small">{fmtDateTime(run.createdAt, locale)}</span> },
                  {
                    label: t('common.task'),
                    value: task ? (
                      <a className="qa-link" onClick={() => navigate(`/tasks/${task.id}`)} data-testid="link-run-task">
                        {task.id}
                      </a>
                    ) : (
                      '—'
                    ),
                  },
                  { label: t('screening.candidates'), value: run.candidates.length },
                  { label: t('screening.excluded'), value: run.excluded.length },
                ]}
              />
            </Panel>

            <Panel title={`${t('screening.candidates')} · ${run.candidates.length}`} flush>
              <DataTable rowKey="instrumentId" columns={columns} dataSource={run.candidates} testId="table-run-candidates" emptyText={t('screening.emptyCandidates')} />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={`${t('screening.excluded')} · ${run.excluded.length}`} flush>
                <DataTable
                  rowKey="instrumentId"
                  columns={columns.filter((c) => (c as { title?: string }).title !== t('screening.evidence'))}
                  dataSource={run.excluded}
                  pagination={false}
                  testId="table-run-excluded"
                />
              </Panel>
              <Panel title={`${t('screening.unevaluated')} · ${run.unevaluated.length}`} flush>
                <DataTable
                  rowKey="instrumentId"
                  columns={columns.filter((c) => (c as { title?: string }).title !== t('screening.evidence'))}
                  dataSource={run.unevaluated}
                  pagination={false}
                  testId="table-run-unevaluated"
                />
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={watchOpen}
        title={t('screening.toWatchlist')}
        onCancel={() => setWatchOpen(false)}
        onOk={toWatchlist}
        confirmLoading={busy}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <div className="qa-col">
          <div className="qa-small qa-muted">{t('screening.candidates')}: {run.candidates.length}</div>
          <Input value={watchName} onChange={(e) => setWatchName(e.target.value)} placeholder={t('screening.toWatchlistName')} data-testid="input-watch-name" />
        </div>
      </Modal>
    </>
  )
}

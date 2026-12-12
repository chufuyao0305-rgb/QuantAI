import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, InputNumber, Select, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ThunderboltOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createScreen, runScreen } from '@/mock/api'
import type { ScreenRun } from '@/mock/types'
import {
  AsyncBoundary,
  FieldGrid,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  RunConfirmModal,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtUsd } from '@/utils/format'

export default function ScreeningJoint() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [quantSignal, setQuantSignal] = useState(db.predictions[0]?.id ?? '')
  const [workflowId, setWorkflowId] = useState(db.workflows.find((w) => w.published)?.id ?? '')
  const [candidateLimit, setCandidateLimit] = useState(5)
  const [budgetUsd, setBudgetUsd] = useState(3)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [busy, setBusy] = useState(false)

  const jointScreens = useMemo(() => db.screens.filter((s) => s.mode === 'joint'), [db.screens])
  const runs = db.screenRuns.filter((r) => r.mode === 'joint')
  const workflow = db.workflows.find((w) => w.id === workflowId)
  const prediction = db.predictions.find((p) => p.id === quantSignal)
  const budget = db.budgets.find((b) => b.scope === 'global')
  const remaining = (budget?.monthlyLimitUsd ?? 0) - (budget?.usedUsd ?? 0) - (budget?.reservedUsd ?? 0)

  const createAndRun = async () => {
    setBusy(true)
    try {
      const screenId = await createScreen({
        name: `AI + 量化联合选股（${new Date().toISOString().slice(0, 10)}）`,
        mode: 'joint',
        universe: '沪深 300 + 中证 500',
        conditions: [{ id: 'c1', field: 'quantSignal', op: 'gte', value: 60, missingPolicy: 'exclude' }],
        asOf: new Date().toISOString().slice(0, 10),
        quantSignal,
        workflowId,
        candidateLimit,
      })
      const result = await runScreen(screenId)
      setConfirmOpen(false)
      message.success(t('common.success'))
      navigate(`/screening/runs/${result.runId}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<ScreenRun> = [
    {
      title: t('common.code'),
      width: 90,
      render: (_v, row) => (
        <a className="qa-link" onClick={() => navigate(`/screening/runs/${row.id}`)}>
          {row.id}
        </a>
      ),
    },
    { title: t('common.name'), render: (_v, row) => row.screenName },
    { title: t('common.status'), width: 100, render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} /> },
    { title: t('screening.candidates'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{row.candidates.length}</span> },
    { title: t('screening.unevaluated'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{row.unevaluated.length}</span> },
    { title: t('common.time'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 100,
      render: (_v, row) => (
        <Button size="small" type="link" onClick={() => navigate(`/screening/runs/${row.id}`)}>
          {t('common.detail')}
        </Button>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('screening.title')} · ${t('screening.joint')}`}
        desc={t('screening.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/screening/rules')}>
            {t('screening.rules')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel
              title={t('screening.jointTitle')}
              extra={<Tag bordered={false}>mode = joint</Tag>}
            >
              <div className="qa-grid-2">
                <div className="qa-col">
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('screening.quantSignal')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={quantSignal}
                      onChange={setQuantSignal}
                      data-testid="select-quant-signal"
                      options={db.predictions.map((p) => ({
                        value: p.id,
                        label: `${p.id} · ${p.modelId} · ${p.asOf}`,
                      }))}
                    />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('screening.workflow')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={workflowId}
                      onChange={setWorkflowId}
                      data-testid="select-workflow"
                      options={db.workflows.map((w) => ({
                        value: w.id,
                        label: `${locale === 'zh-CN' ? w.nameZh : w.nameEn} v${w.version}${w.published ? '' : ` (${t('ai.unpublished')})`}`,
                        disabled: !w.published,
                      }))}
                    />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('screening.candidateLimit')}</div>
                    <InputNumber min={1} max={20} value={candidateLimit} onChange={(v) => setCandidateLimit(v ?? 5)} style={{ width: '100%' }} data-testid="input-candidate-limit" />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('screening.budget')} (USD)</div>
                    <InputNumber min={0.1} step={0.5} value={budgetUsd} onChange={(v) => setBudgetUsd(v ?? 3)} style={{ width: '100%' }} data-testid="input-budget" />
                  </div>
                </div>
                <div className="qa-col">
                  <div className="qa-small qa-muted">{t('screening.labelMappingHint')}</div>
                  <DataTable
                    rowKey={(row) => row.label}
                    pagination={false}
                    testId="table-label-mapping"
                    columns={[
                      { title: t('screening.quantScore'), render: (_v, row: { label: string; range: string }) => <span className="qa-mono">{row.range}</span> },
                      { title: t('screening.aiLabel'), render: (_v, row: { label: string; range: string }) => <Tag bordered={false}>{row.label}</Tag> },
                    ]}
                    dataSource={[
                      { label: t('screening.positive'), range: '≥ 85 (top 5%)' },
                      { label: t('screening.neutral'), range: '60 ~ 85' },
                      { label: t('screening.negative'), range: '< 60' },
                      { label: t('screening.unevaluatedLabel'), range: 'missing evidence' },
                    ]}
                  />
                  <FieldGrid
                    items={[
                      { label: t('common.budget'), value: <span className="qa-mono">{fmtUsd(budgetUsd)}</span> },
                      { label: t('ai.remaining'), value: <span className="qa-mono">{fmtUsd(remaining)}</span> },
                      { label: t('screening.snapshot'), value: <span className="qa-mono">{prediction?.asOf ?? '—'}</span> },
                      { label: t('common.model'), value: <span className="qa-mono">{prediction?.modelId ?? '—'}</span> },
                    ]}
                  />
                  <div>
                    <Button
                      type="primary"
                      icon={<ThunderboltOutlined />}
                      disabled={!canRun || !workflow?.published}
                      onClick={() => setConfirmOpen(true)}
                      data-testid="button-run-joint"
                    >
                      {t('screening.runScreen')}
                    </Button>
                    {budgetUsd > remaining ? <div className="qa-small" style={{ color: 'var(--qa-danger)', marginTop: 6 }}>{t('precheck.budgetExceeded')}</div> : null}
                  </div>
                </div>
              </div>
            </Panel>

            <Panel title={t('screening.runHistory')} extra={<span className="qa-dim qa-small">{jointScreens.length} condition sets</span>} flush>
              <DataTable rowKey="id" columns={columns} dataSource={runs} pagination={{ pageSize: 8 }} testId="table-joint-runs" />
            </Panel>
          </div>
        )}
      </AsyncBoundary>

      <RunConfirmModal
        open={confirmOpen}
        title={t('screening.runScreen')}
        summary={
          <FieldGrid
            items={[
              { label: t('screening.quantSignal'), value: <span className="qa-mono">{quantSignal}</span> },
              { label: t('screening.workflow'), value: workflow ? `${locale === 'zh-CN' ? workflow.nameZh : workflow.nameEn} v${workflow.version}` : '—' },
              { label: t('screening.candidateLimit'), value: candidateLimit },
              { label: t('common.budget'), value: <span className="qa-mono">{fmtUsd(budgetUsd)}</span> },
              { label: t('ai.remaining'), value: <span className="qa-mono">{fmtUsd(remaining)}</span> },
              { label: t('screening.snapshot'), value: <span className="qa-mono">{prediction?.asOf ?? '—'}</span> },
            ]}
          />
        }
        warnings={t('ai.stWarning')}
        estimateUsd={budgetUsd * 0.7}
        onCancel={() => setConfirmOpen(false)}
        onConfirm={createAndRun}
        loading={busy}
      />
    </>
  )
}

import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Alert, Button, InputNumber, Select, Tag, message } from 'antd'
import { CheckCircleOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createAnalysis, precheckAnalysis, type PrecheckResult } from '@/mock/api'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtUsd } from '@/utils/format'

export default function AiNew() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const initial = useMemo(() => {
    const raw = params.get('instruments')
    const list = raw ? raw.split(',').filter(Boolean) : []
    return list.length ? list : [db.instruments[0]?.id ?? '']
  }, [params, db.instruments])

  const [instrumentIds, setInstrumentIds] = useState<string[]>(initial)
  const [workflowId, setWorkflowId] = useState(db.workflows.find((w) => w.published)?.id ?? '')
  const [modelConfigId, setModelConfigId] = useState(db.modelConfigs.find((m) => m.status === 'active')?.id ?? '')
  const [language, setLanguage] = useState<'zh-CN' | 'en-US'>(locale)
  const [budgetUsd, setBudgetUsd] = useState(3)
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10))
  const [precheck, setPrecheck] = useState<PrecheckResult | null>(null)
  const [precheckAt, setPrecheckAt] = useState<string | null>(null)
  const [stale, setStale] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    setInstrumentIds(initial)
  }, [initial])

  const invalidate = () => {
    if (precheck) setStale(true)
    setPrecheck(null)
    setPrecheckAt(null)
  }

  const workflow = db.workflows.find((w) => w.id === workflowId)

  const doPrecheck = async () => {
    setBusy(true)
    try {
      const result = await precheckAnalysis({ instrumentIds, workflowId, modelConfigId, asOf, language, budgetUsd })
      setPrecheck(result)
      setPrecheckAt(new Date().toISOString())
      setStale(false)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const submit = async () => {
    if (!precheck || precheck.blocking.length) {
      message.warning(t('ai.precheckRequired'))
      return
    }
    setBusy(true)
    try {
      const result = await createAnalysis({ instrumentIds, workflowId, modelConfigId, asOf, language, budgetUsd })
      message.success(t('ai.queueHint'))
      navigate(`/ai-research/runs/${result.analysisId}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const canSubmit = Boolean(precheck && precheck.blocking.length === 0 && !stale && canRun)

  return (
    <>
      <PageHeader
        title={`${t('ai.title')} · ${t('ai.new')}`}
        desc={t('ai.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/ai-research/runs')}>
            {t('ai.runs')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(360px, 1fr) minmax(340px, 480px)', gap: 12, alignItems: 'start' }}>
            <Panel title={t('ai.new')}>
              <div className="qa-col">
                <div>
                  <div className="qa-small qa-muted qa-mb8">{t('ai.instruments')}</div>
                  <Select
                    mode="multiple"
                    style={{ width: '100%' }}
                    value={instrumentIds}
                    onChange={(value) => {
                      setInstrumentIds(value)
                      invalidate()
                    }}
                    data-testid="select-instruments"
                    maxTagCount={4}
                    options={db.instruments.map((i) => ({
                      value: i.id,
                      label: `${locale === 'zh-CN' ? i.nameZh : i.nameEn} (${i.symbol})`,
                    }))}
                  />
                  <div className="qa-flex" style={{ gap: 6, marginTop: 6 }}>
                    <Button
                      size="small"
                      onClick={() => {
                        setInstrumentIds(db.instruments.slice(0, 3).map((i) => i.id))
                        invalidate()
                      }}
                    >
                      top 3
                    </Button>
                    <Button
                      size="small"
                      onClick={() => {
                        const suspended = db.instruments.find((i) => i.status === 'suspended') ?? db.instruments.find((i) => i.status === 'st')
                        if (suspended) {
                          setInstrumentIds([suspended.id])
                          invalidate()
                        }
                      }}
                      data-testid="button-pick-risk"
                    >
                      ST / 停牌样例
                    </Button>
                  </div>
                </div>
                <div className="qa-grid-2" style={{ gap: 10 }}>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('ai.workflow')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={workflowId}
                      onChange={(value) => {
                        setWorkflowId(value)
                        invalidate()
                      }}
                      data-testid="select-analysis-workflow"
                      options={db.workflows.map((w) => ({
                        value: w.id,
                        label: `${locale === 'zh-CN' ? w.nameZh : w.nameEn} v${w.version}${w.published ? '' : ` · ${t('ai.unpublished')}`}`,
                        disabled: !w.published,
                      }))}
                    />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('ai.model')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={modelConfigId}
                      onChange={(value) => {
                        setModelConfigId(value)
                        invalidate()
                      }}
                      data-testid="select-analysis-model"
                      options={db.modelConfigs.map((m) => ({
                        value: m.id,
                        label: `${m.displayName} · ${m.model}${m.status === 'active' ? '' : ` · ${t('aiAdmin.disabled')}`}`,
                      }))}
                    />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('ai.language')}</div>
                    <Select
                      style={{ width: '100%' }}
                      value={language}
                      onChange={setLanguage}
                      options={[
                        { value: 'zh-CN', label: '中文' },
                        { value: 'en-US', label: 'English' },
                      ]}
                    />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('ai.budget')} (USD)</div>
                    <InputNumber
                      style={{ width: '100%' }}
                      min={0.1}
                      step={0.5}
                      value={budgetUsd}
                      onChange={(value) => {
                        setBudgetUsd(value ?? 3)
                        invalidate()
                      }}
                      data-testid="input-analysis-budget"
                    />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('ai.asOf')}</div>
                    <input
                      type="date"
                      className="qa-date-input"
                      value={asOf}
                      onChange={(e) => {
                        setAsOf(e.target.value)
                        invalidate()
                      }}
                      data-testid="input-as-of"
                    />
                  </div>
                  <div>
                    <div className="qa-small qa-muted qa-mb8">{t('ai.precheck')}</div>
                    <Button icon={<CheckCircleOutlined />} onClick={doPrecheck} loading={busy} disabled={!canRun} data-testid="button-precheck">
                      {t('ai.precheck')}
                    </Button>
                  </div>
                </div>
                <div className="qa-dim qa-small">
                  {t('ai.workflowReadonly')} · {t('common.estimateOnly')}
                </div>
                <div className="qa-flex">
                  <Button type="primary" icon={<PlayCircleOutlined />} onClick={submit} disabled={!canSubmit} loading={busy} data-testid="button-submit-analysis">
                    {t('ai.runAnalysis')}
                  </Button>
                  {!canRun ? <span className="qa-small qa-dim">{t('common.readOnlyHint')}</span> : null}
                  {canRun && stale ? <span className="qa-small" style={{ color: 'var(--qa-warn)' }}>{t('ai.precheckStale')}</span> : null}
                  {canRun && !precheck && !stale ? <span className="qa-small qa-dim">{t('ai.precheckRequired')}</span> : null}
                </div>
              </div>
            </Panel>

            <div className="qa-col">
              <Panel title={t('ai.precheckTitle')} extra={precheckAt ? <StatusTag status={precheck?.blocking.length ? 'failed' : 'succeeded'} text={precheck?.blocking.length ? t('precheck.blocked') : t('precheck.passed')} /> : null}>
                {!precheck ? (
                  <div className="qa-muted qa-small" data-testid="precheck-empty">
                    {stale ? t('ai.precheckStale') : t('ai.precheckRequired')}
                  </div>
                ) : (
                  <div className="qa-col">
                    <FieldGrid
                      items={[
                        { label: t('ai.estimate'), value: <span className="qa-mono">{fmtUsd(precheck.estimateUsd)}</span> },
                        { label: t('ai.estimatedTokens'), value: <span className="qa-mono">{precheck.estimatedTokens.toLocaleString()}</span> },
                        { label: t('ai.snapshot'), value: <span className="qa-mono">{precheck.snapshot}</span> },
                        { label: t('ai.remaining'), value: <span className="qa-mono">{fmtUsd(precheck.budgetRemainingUsd)}</span> },
                      ]}
                    />
                    <div className="qa-small qa-dim">{locale === 'zh-CN' ? precheck.basisZh : precheck.basisEn}</div>
                    {precheck.blocking.length ? (
                      <Alert
                        type="error"
                        showIcon
                        message={t('ai.blocking')}
                        description={
                          <ul style={{ margin: 0, paddingLeft: 16 }}>
                            {precheck.blocking.map((b) => (
                              <li key={b.code} className="qa-small">
                                {locale === 'zh-CN' ? b.detailZh : b.detailEn} <Tag bordered={false}>{b.code}</Tag>
                              </li>
                            ))}
                          </ul>
                        }
                        data-testid="alert-precheck-blocking"
                      />
                    ) : (
                      <Alert type="success" showIcon message={t('ai.noBlocking')} data-testid="alert-precheck-ok" />
                    )}
                    {precheck.warnings.length ? (
                      <Alert
                        type="warning"
                        showIcon
                        message={t('ai.warnings')}
                        description={
                          <ul style={{ margin: 0, paddingLeft: 16 }}>
                            {precheck.warnings.map((w) => (
                              <li key={w.code} className="qa-small">
                                {locale === 'zh-CN' ? w.detailZh : w.detailEn}
                              </li>
                            ))}
                          </ul>
                        }
                        data-testid="alert-precheck-warning"
                      />
                    ) : null}
                  </div>
                )}
              </Panel>

              <Panel title={t('ai.steps')} flush>
                <DataTable
                  rowKey="key"
                  pagination={false}
                  testId="table-workflow-nodes"
                  columns={[
                    { title: t('ai.nodes'), render: (_v, row) => (
                      <div>
                        <div className="qa-small" style={{ fontWeight: 600 }}>{locale === 'zh-CN' ? row.nameZh : row.nameEn}</div>
                        <div className="qa-dim" style={{ fontSize: 10.5 }}>{row.capability}</div>
                      </div>
                    ) },
                    { title: t('ai.tools'), render: (_v, row) => (
                      <div className="qa-flex" style={{ gap: 3, flexWrap: 'wrap' }}>
                        {row.tools.map((tool) => (
                          <Tag key={tool} bordered={false} className="qa-mini-tag">{tool}</Tag>
                        ))}
                      </div>
                    ) },
                    { title: t('ai.estCost'), align: 'right', width: 90, render: (_v, row) => <span className="qa-num">{fmtUsd(row.estCostUsd)}</span> },
                  ]}
                  dataSource={workflow?.nodes ?? []}
                />
              </Panel>
              <div className="qa-dim qa-small">
                {t('ai.queueHint')} · {t('ai.cancelledHint')}
              </div>
            </div>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

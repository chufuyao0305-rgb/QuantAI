import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useSearchParams, Link } from 'react-router-dom'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState, useRef, useEffect } from 'react'
import i18n from '../../i18n'
import { FormalPage, Guard } from '../../components'
import { Button, Select, Alert, Input, Space, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { errorLabel, Instrument } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* AI 研究：多智能体 + 单股预检与提交（支持全市场真实证券直连 PIT 日线）  */
/* ------------------------------------------------------------------ */
type ResearchInput = {
  id: string
  source_id: string
  instrument_id: string | null
  manifest: { instrument: string; end_date: string } | null
}

type ModelOption = { id: string; name: string; enabled?: boolean }
type CapabilityScope = { available: string[]; data_domains: string[]; unsupported: string[] }

export function AiNewPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const [search] = useSearchParams()
  const defaultInstrument = search.get('instrument') ?? ''
  const defaultSnapshot = search.get('snapshot') ?? ''
  const workflows = useLoad<{ active: string; items?: { id: string; modes?: string[] }[] }>('analysis-workflows')
  const requestedWorkflow = search.get('workflow') ?? workflows.data?.active
  const [workflow, setWorkflow] = useState(requestedWorkflow || 'offline-evidence-v2')
  const workflowMeta = (workflows.data?.items ?? []).find((w) => w.id === workflow)
  const runnable = workflow === 'offline-evidence-v2' || Boolean(workflowMeta?.modes?.includes('deepseek_live'))
  const inputs = useLoad<{ items: ResearchInput[] }>('research-inputs')
  const models = useLoad<{ items: ModelOption[] }>('model-configs')

  const [focus, setFocus] = useState('general')
  const [sourceKind, setSourceKind] = useState<'pit_lake' | 'snapshot'>(defaultSnapshot ? 'snapshot' : 'pit_lake')
  const [instQuery, setInstQuery] = useState('')
  const [instOptions, setInstOptions] = useState<Instrument[]>([])
  const [instLoading, setInstLoading] = useState(false)
  const [instrumentId, setInstrumentId] = useState(defaultInstrument)
  const [asOf, setAsOf] = useState(() => search.get('as_of') || new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 10))
  const [snapshot, setSnapshot] = useState(defaultSnapshot)
  const [model, setModel] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [hash, setHash] = useState('')
  const [token, setToken] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [mode, setMode] = useState('deepseek_live')
  const [executionMode, setExecutionMode] = useState<'single_agent' | 'multi_agent'>('single_agent')
  const [capabilities, setCapabilities] = useState<CapabilityScope | null>(null)
  const [submittedTaskId, setSubmittedTaskId] = useState('')
  const [estimatedAmount, setEstimatedAmount] = useState('')
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    if (requestedWorkflow) {
      setWorkflow(requestedWorkflow)
      setExecutionMode('single_agent')
      const requestedFocus = search.get('focus')
      setFocus(requestedWorkflow === 'offline-evidence-v2' && (requestedFocus === 'trend' || requestedFocus === 'earnings') ? requestedFocus : 'general')
    }
  }, [requestedWorkflow, search])

  useEffect(() => {
    setHash('')
    setToken('')
    setSubmitted(false)
    setSubmittedTaskId('')
    setCapabilities(null)
    setActionError('')
  }, [sourceKind, instrumentId, asOf, snapshot, model, mode, executionMode, workflow, focus])

  const modelItems = (models.data?.items ?? []).filter((m) => m.enabled !== false)

  useEffect(() => {
    if (!model && modelItems.length) setModel(modelItems[0].id)
  }, [model, modelItems])

  useEffect(() => {
    if (sourceKind !== 'pit_lake' || (!can('market.read') && !can('snapshots.manage'))) return
    let active = true
    setInstLoading(true)
    const timer = setTimeout(() => {
      api<{ items: Instrument[] }>('instruments?page_size=30&query=' + encodeURIComponent(instQuery.trim()))
        .then((res) => {
          if (active) setInstOptions(res.items ?? [])
        })
        .catch(() => {
          if (active) setInstOptions([])
        })
        .finally(() => {
          if (active) setInstLoading(false)
        })
    }, 200)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [api, can, instQuery, sourceKind])

  const preset = useLoad<Instrument>(
    defaultInstrument && !instOptions.some((o) => o.instrument_id === defaultInstrument) ? 'instruments/' + defaultInstrument : null,
    'market.read',
  )

  const snapshots = (inputs.data?.items ?? []).filter(
    (v) =>
      v.source_id !== 'fixture' &&
      v.manifest &&
      v.instrument_id &&
      (!defaultInstrument || v.instrument_id === defaultInstrument),
  )
  const selectedSnapshot = snapshots.find((s) => s.id === snapshot)
  const language = i18n.language === 'en' ? 'en' : 'zh'
  const reloadAll = () => {
    inputs.reload()
    models.reload()
  }

  const resolvedInstrument = sourceKind === 'snapshot' ? selectedSnapshot?.instrument_id ?? '' : instrumentId
  const resolvedAsOf = sourceKind === 'snapshot' ? selectedSnapshot?.manifest?.end_date ?? '' : asOf
  const canPrecheck =
    !workflows.loading &&
    runnable &&
    !busy &&
    Boolean(resolvedInstrument) &&
    Boolean(resolvedAsOf) &&
    modelItems.some((m) => m.id === model) &&
    (sourceKind === 'pit_lake' || Boolean(selectedSnapshot))

  async function precheck() {
    if (!canPrecheck) return
    setBusy(true)
    setActionError('')
    setHash('')
    setToken('')
    setSubmitted(false)
    try {
      const payload: Record<string, unknown> = {
        instrument_id: resolvedInstrument,
        model_config_version_id: model,
        as_of: resolvedAsOf,
        language,
        mode,
        workflow_version_id: workflow,
      }
      if (sourceKind === 'snapshot' && snapshot) payload.dataset_version_id = snapshot
      const result = await api<{
        input_hash: string
        precheck_token: string
        estimated_amount: string
        capabilities: CapabilityScope
      }>(
        'analyses/precheck',
        { ...payload, focus, execution_mode: executionMode },
      )
      setHash(result.input_hash)
      setEstimatedAmount(result.estimated_amount)
      setToken(result.precheck_token)
      setCapabilities(result.capabilities)
      submitKey.current = crypto.randomUUID()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('admissionError')))
    } finally {
      setBusy(false)
    }
  }

  async function submit() {
    if (!canPrecheck || !token) return
    setBusy(true)
    setActionError('')
    try {
      const payload: Record<string, unknown> = {
        instrument_id: resolvedInstrument,
        model_config_version_id: model,
        as_of: resolvedAsOf,
        language,
        mode,
        workflow_version_id: workflow,
        precheck_token: token,
      }
      if (sourceKind === 'snapshot' && snapshot) payload.dataset_version_id = snapshot
      const result = await api<{ task_id: string }>('analyses', { ...payload, focus, execution_mode: executionMode }, submitKey.current)
      setSubmittedTaskId(result.task_id)
      setSubmitted(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('admissionError')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiResearch')} · ${tn('nav.aiNew')}`}
      desc={tf('desc.aiNew')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reloadAll}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="analyses.submit">
        <Panel title={t('admissionTitle')} testId="ai-new-panel">
          <p className="qa-dim formal-note">
            {mode === 'deepseek_live'
              ? language === 'zh'
                ? '所选股票真实日线与财报/资讯证据将发送给 DeepSeek，共用上海自然月 20 元共享预算。'
                : 'Real daily bars and evidence for the selected stock are sent to DeepSeek under the shared CNY 20 monthly budget.'
              : t('admissionHint')}
          </p>
          {!workflows.loading && !runnable && <Alert type="warning" showIcon message={t('ANALYSIS_WORKFLOW_RETIRED')} />}
          <div className="formal-toolbar" style={{ marginBottom: 12 }}>
            <strong>{language === 'zh' ? '研究重点' : 'Research focus'}</strong>
            <Select style={{ width: 210 }} value={focus} disabled={busy || workflow !== 'offline-evidence-v2'}
              onChange={setFocus} options={['general','earnings','risk','trend'].map((value,i) => ({
                value, label: (language === 'zh' ? ['综合研判','盈利质量','风险排查','价格趋势'] : ['Overview','Earnings quality','Risk review','Price trend'])[i]
              }))} />
            <Tag>{mode === 'replay' ? (language === 'zh' ? '历史回放' : 'Replay') : 'DeepSeek'}</Tag>
            <Tag>{executionMode === 'multi_agent' ? (language === 'zh' ? '多智能体' : 'Multi-agent') : (language === 'zh' ? '单智能体' : 'Single agent')}</Tag>
          </div>
          <details style={{ marginBottom: 16 }}>
            <summary style={{ cursor: 'pointer', marginBottom: 8 }}>{language === 'zh' ? '高级配置 · 工作流、模型、智能体与数据来源' : 'Advanced · Workflow, model, agents and data'}</summary>
          <div className="formal-toolbar" style={{ marginBottom: 8 }}>
            <Select
              style={{ width: 220 }}
              aria-label={language === 'zh' ? '研究工作流' : 'Research workflow'}
              value={workflow}
              onChange={v => { setWorkflow(v); setExecutionMode('single_agent'); setFocus('general') }}
              disabled={busy}
              options={(workflows.data?.items ?? [{ id: 'offline-evidence-v2' }]).map((item) => ({
                value: item.id,
                label: item.id,
              }))}
            />
            <Select
              style={{ width: 170 }}
              aria-label="Model transport"
              value={mode}
              onChange={setMode}
              disabled={busy}
              options={[
                { value: 'deepseek_live', label: 'DeepSeek Flash' },
                { value: 'replay', label: language === 'zh' ? '回放实网录制（0 费用）' : 'Replay recording (0 cost)' },
              ]}
            />
            <Select
              style={{ width: 210 }}
              aria-label={language === 'zh' ? '智能体执行模式' : 'Agent execution mode'}
              value={executionMode}
              onChange={setExecutionMode}
              disabled={busy || workflow !== 'offline-evidence-v2'}
              options={[
                { value: 'single_agent', label: language === 'zh' ? '单智能体' : 'Single agent' },
                { value: 'multi_agent', label: language === 'zh' ? '多智能体协作' : 'Multi-agent collaboration' },
              ]}
            />
            <Select
              style={{ width: 220 }}
              value={sourceKind}
              onChange={setSourceKind}
              disabled={busy}
              options={[
                { value: 'pit_lake', label: language === 'zh' ? '全市场真实证券（PIT 日线）' : 'Real A-share (PIT bars)' },
                { value: 'snapshot', label: language === 'zh' ? '已导入历史快照（旧管道）' : 'Imported snapshot (legacy)' },
              ]}
            />
                  <Select
                    style={{ minWidth: 260 }}
                    aria-label={t('admissionModel')}
                    placeholder={t('admissionSelect')}
                    value={model || undefined}
                    onChange={setModel}
                    disabled={busy}
                    options={modelItems.map((m) => ({ value: m.id, label: `${m.name} · ${m.id}` }))}
                  />
          </div>
          </details>
          <Loadable loading={inputs.loading || models.loading} error={inputs.error || models.error} reload={reloadAll}>
            {modelItems.length === 0 ? (
              <Alert type="info" showIcon message={t('admissionEmpty')} />
            ) : (
              <>
                <div className="formal-toolbar">
                  {sourceKind === 'pit_lake' ? (
                    <>
                      <Select
                        showSearch
                        filterOption={false}
                        onSearch={setInstQuery}
                        loading={instLoading}
                        aria-label={language === 'zh' ? '研究标的' : 'Research instrument'}
                        style={{ minWidth: 280 }}
                        placeholder={language === 'zh' ? '输入代码或名称搜索真实 A 股（如 600519）' : 'Search A-share symbol or name'}
                        value={instrumentId || undefined}
                        onChange={setInstrumentId}
                        disabled={busy}
                        options={(preset.data?.instrument_id && !instOptions.some((o) => o.instrument_id === preset.data?.instrument_id)
                          ? [preset.data, ...instOptions] : instOptions).map((item) => ({
                          value: item.instrument_id,
                          label: [item.local_symbol, item.name, item.market].filter(Boolean).join(' · '),
                        }))}
                      />
                      <Input
                        type="date"
                        style={{ width: 165 }}
                        aria-label={t('admissionAsOf')}
                        value={asOf}
                        onChange={(e) => setAsOf(e.target.value)}
                        disabled={busy}
                      />
                    </>
                  ) : (
                    <Select
                      style={{ minWidth: 320 }}
                      aria-label={t('admissionSnapshot')}
                      placeholder={t('admissionSelect')}
                      value={snapshot || undefined}
                      onChange={setSnapshot}
                      disabled={busy}
                      options={snapshots.map((s) => ({
                        value: s.id,
                        label: `${s.manifest?.instrument ?? s.id} · ${s.id}`,
                      }))}
                    />
                  )}
                  <Button type="primary" disabled={!canPrecheck} onClick={() => void precheck()}>
                    {t('admissionRun')}
                  </Button>
                  {token && (
                    <Button disabled={busy || submitted} onClick={() => void submit()}>
                      {t('analysisSubmit')}
                    </Button>
                  )}
                </div>
                {sourceKind === 'snapshot' && selectedSnapshot && (
                  <p className="qa-dim formal-note">
                    {t('admissionAsOf')}: {selectedSnapshot.manifest?.end_date}
                  </p>
                )}
              </>
            )}
          </Loadable>
          {actionError && <Alert type="error" showIcon message={actionError} />}
          {hash && (
            <Alert
              type="success"
              showIcon
              message={t('admissionReady', { amount: estimatedAmount || '0' })}
              description={
                <p className="qa-mono qa-small">
                  {t('admissionHash')}: {hash}
                </p>
              }
            />
          )}
          {capabilities && (
            <div className="formal-row-actions" aria-label={language === 'zh' ? '当前数据能力' : 'Current data capabilities'}>
              <Space wrap size={[6, 6]}>
                {capabilities.available.map((capability) => <Tag color="blue" key={capability}>{capability}</Tag>)}
                {capabilities.data_domains.map((domain) => <Tag color="cyan" key={domain}>{domain}</Tag>)}
                {capabilities.unsupported.map((item) => <Tag key={item}>{language === 'zh' ? `未支持/无可用数据：${item}` : `Unsupported/unavailable: ${item}`}</Tag>)}
              </Space>
            </div>
          )}
          {submitted && (
            <Alert
              type="success"
              showIcon
              message={t('analysisSubmitted')}
              action={
                <Space>
                  <Link to={'/ai-research/runs/' + submittedTaskId} className="qa-link">
                    {language === 'zh' ? '查看任务' : 'Open task'}
                  </Link>
                  <Link to="/ai-research/runs" className="qa-link">{tn('nav.aiRuns')}</Link>
                </Space>
              }
            />
          )}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useSearchParams, Link } from 'react-router-dom'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState, useRef, useEffect } from 'react'
import i18n from '../../i18n'
import { FormalPage, Guard } from '../../components'
import { Button, Select, Alert } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { errorLabel } from '../shared'
import { MultiAgentResearchPanel } from './multi-agent-panel'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* AI 研究：预检与提交                                                  */
/* ------------------------------------------------------------------ */
type ResearchInput = {
  id: string
  source_id: string
  instrument_id: string | null
  manifest: { instrument: string; end_date: string } | null
}

type ModelOption = { id: string; name: string }

export function AiNewPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const [search] = useSearchParams()
  const instrument = search.get('instrument')
  const workflows = useLoad<{ active: string; items?: { id: string; modes?: string[] }[] }>('analysis-workflows')
  const requestedWorkflow = search.get('workflow') ?? workflows.data?.active
  const workflow = requestedWorkflow || 'offline-evidence-v2'
  const workflowMeta = (workflows.data?.items ?? []).find((w) => w.id === workflow)
  const supportsLive = workflow === 'offline-evidence-v2' || Boolean(workflowMeta?.modes?.includes('deepseek_live'))
  const inputs = useLoad<{ items: ResearchInput[] }>('research-inputs')
  const models = useLoad<{ items: ModelOption[] }>('model-configs')
  const [snapshot, setSnapshot] = useState(search.get('snapshot') ?? '')
  const [model, setModel] = useState('')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [hash, setHash] = useState('')
  const [token, setToken] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [mode, setMode] = useState('offline_contract')
  const [estimatedAmount, setEstimatedAmount] = useState('')
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    setHash('')
    setToken('')
    setSubmitted(false)
    setActionError('')
  }, [snapshot, model, mode, workflow])

  // Only the built-in v2 workflow has a live contract; any other selection falls back to offline.
  useEffect(() => {
    if (!supportsLive) setMode('offline_contract')
  }, [supportsLive])

  const snapshots = (inputs.data?.items ?? []).filter((v) => (mode === 'deepseek_live' || v.source_id === 'fixture') && v.manifest && v.instrument_id && (!instrument || v.instrument_id === instrument))
  const modelItems = models.data?.items ?? []
  const selected = snapshots.find((s) => s.id === snapshot)
  const language = i18n.language === 'en' ? 'en' : 'zh'
  const reloadAll = () => {
    inputs.reload()
    models.reload()
  }

  async function precheck() {
    if (!selected || !selected.manifest || !selected.instrument_id) return
    setBusy(true)
    setActionError('')
    setHash('')
    setToken('')
    setSubmitted(false)
    try {
      const result = await api<{ input_hash: string; precheck_token: string; estimated_amount: string }>('analyses/precheck', {
        instrument_id: selected.instrument_id,
        dataset_version_id: snapshot,
        model_config_version_id: model,
        as_of: selected.manifest.end_date,
        language,
        mode,
        workflow_version_id: workflow,
      })
      setHash(result.input_hash)
      setEstimatedAmount(result.estimated_amount)
      setToken(result.precheck_token)
      submitKey.current = crypto.randomUUID()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('admissionError')))
    } finally {
      setBusy(false)
    }
  }

  async function submit() {
    if (!selected || !selected.manifest || !selected.instrument_id) return
    setBusy(true)
    setActionError('')
    try {
      await api(
        'analyses',
        {
          instrument_id: selected.instrument_id,
          dataset_version_id: snapshot,
          model_config_version_id: model,
          as_of: selected.manifest.end_date,
          language,
          mode,
          workflow_version_id: workflow,
          precheck_token: token,
        },
        submitKey.current,
      )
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
          <p className="qa-dim formal-note">{mode === 'deepseek_live'
            ? (language === 'zh' ? '所选快照日线将发送给 DeepSeek，共用上海自然月 20 元共享预算。' : 'The selected daily bars are sent to DeepSeek under the shared CNY 20 monthly budget (Asia/Shanghai).')
            : t('admissionHint')}</p>
          <Select aria-label="Model transport" value={mode} onChange={setMode} disabled={busy} options={[
            { value: 'offline_contract', label: language === 'zh' ? '离线测试' : 'Offline test' },
            { value: 'deepseek_live', label: 'DeepSeek Flash', disabled: !supportsLive },
          ]} />
          <Loadable loading={inputs.loading || models.loading} error={inputs.error || models.error} reload={reloadAll}>
            {snapshots.length === 0 || modelItems.length === 0 ? (
              <Alert type="info" showIcon message={t('admissionEmpty')} />
            ) : (
              <>
                <div className="formal-toolbar">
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
                  <Select
                    style={{ minWidth: 300 }}
                    aria-label={mode === 'deepseek_live' ? (language === 'zh' ? '输出限制配置' : 'Output limit configuration') : t('admissionModel')}
                    placeholder={t('admissionSelect')}
                    value={model || undefined}
                    onChange={setModel}
                    disabled={busy}
                    options={modelItems.map((m) => ({ value: m.id, label: `${m.name} · ${m.id}` }))}
                  />
                  <Button
                    type="primary"
                    disabled={workflows.loading || busy || !selected || !modelItems.some((m) => m.id === model)}
                    onClick={() => void precheck()}
                  >
                    {t('admissionRun')}
                  </Button>
                  {token && (
                    <Button disabled={busy || submitted} onClick={() => void submit()}>
                      {t('analysisSubmit')}
                    </Button>
                  )}
                </div>
                {selected && (
                  <p className="qa-dim formal-note">
                    {t('admissionAsOf')}: {selected.manifest?.end_date}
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
              message={t('admissionReady')}
              description={
                <p className="qa-mono qa-small">
                  {t('admissionHash')}: {hash}{mode === 'deepseek_live' && ` · ≤ ${estimatedAmount} CNY`}
                </p>
              }
            />
          )}
          {submitted && (
            <Alert
              type="success"
              showIcon
              message={t('analysisSubmitted')}
              action={
                <Link to="/ai-research/runs" className="qa-link">
                  {tn('nav.aiRuns')}
                </Link>
              }
            />
          )}
        </Panel>
        <MultiAgentResearchPanel defaultInstrument={instrument} />
      </Guard>
    </FormalPage>
  )
}

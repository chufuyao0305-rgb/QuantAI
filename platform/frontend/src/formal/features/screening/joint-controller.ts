import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { useFormal } from '../../context'
import i18n from '../../i18n'
import { errorKey } from '../shared'
import type {
  DraftIndex,
  JointDetail,
  JointDraft,
  JointEntry,
  JointModel,
  JointQuote,
  LakeSource,
  MapVersion,
  Prediction,
  ScreenSource,
} from './joint-types'

export function useJointLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  return { tn, tf, t, instance }
}

export function useJointController() {
  const { api, onExpired, can } = useFormal()
  const [searchParams] = useSearchParams()
  const paramScreenTaskId = searchParams.get('screenTaskId') || ''
  const { tn, tf, t, instance } = useJointLabels()
  const i18nInstance = instance
  const canMap = can('joint.mapping.manage')
  const [predictions, setPredictions] = useState<Prediction[]>([])
  const [lakeSources, setLakeSources] = useState<LakeSource[]>([])
  const [screenSources, setScreenSources] = useState<ScreenSource[]>([])
  const [sourceKind, setSourceKind] = useState<'lake_research' | 'screen_cross_section' | 'prediction'>(
    paramScreenTaskId ? 'screen_cross_section' : 'lake_research',
  )
  const [lakeTaskId, setLakeTaskId] = useState('')
  const [screenTaskId, setScreenTaskId] = useState(paramScreenTaskId)
  const [maps, setMaps] = useState<MapVersion[]>([])
  const [models, setModels] = useState<JointModel[]>([])
  const [prediction, setPrediction] = useState('')
  const [map, setMap] = useState('')
  const [model, setModel] = useState('')
  const [limit, setLimit] = useState(3)
  const [language, setLanguage] = useState('zh')
  const [evidenceProfile, setEvidenceProfile] = useState<'pit_rich_v2' | 'bars_v1'>('pit_rich_v2')
  const [blindEval, setBlindEval] = useState(true)
  const [name, setName] = useState('')
  const [weight, setWeight] = useState('0.8')
  const [fusionMode, setFusionMode] = useState<'risk_gate' | 'linear'>('risk_gate')
  const [vetoAiThreshold, setVetoAiThreshold] = useState(35)
  const [vetoPenalty, setVetoPenalty] = useState('0.35')
  const [confidenceGating, setConfidenceGating] = useState(true)
  const [up, setUp] = useState(75)
  const [down, setDown] = useState(25)
  const [flat, setFlat] = useState(50)
  const [revision, refresh] = useState(0)
  const [items, setItems] = useState<JointEntry[]>()
  const [cursor, setCursor] = useState<string | null>(null)
  const [drafts, setDrafts] = useState<DraftIndex[]>([])
  const [draftCursor, setDraftCursor] = useState<string | null>(null)
  const [quote, setQuote] = useState<JointQuote>()
  const [view, setView] = useState<JointDetail>()
  const [draftView, setDraftView] = useState<JointDraft>()
  const [selection, setSelection] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState('deepseek_live')
  const [error, setError] = useState('')
  const submitKey = useRef(crypto.randomUUID())
  const draftKeys = useRef(new Map<string, string>())
  const selectedLakeSource = lakeSources.find((s) => s.task_id === lakeTaskId)
  const selectedScreenSource = screenSources.find((s) => s.task_id === screenTaskId)
  const asOf =
    sourceKind === 'lake_research'
      ? (selectedLakeSource?.as_of ?? '')
      : sourceKind === 'screen_cross_section'
        ? (selectedScreenSource?.as_of ?? '')
        : (predictions.find((p) => p.id === prediction)?.as_of ?? '')
  const body =
    sourceKind === 'lake_research'
      ? {
          lake_research_task_id: lakeTaskId,
          mapping_version_id: map,
          model_config_version_id: model,
          as_of: asOf,
          candidate_limit: limit,
          language,
          mode,
          evidence_profile: evidenceProfile,
          blind_eval: blindEval,
        }
      : sourceKind === 'screen_cross_section'
        ? {
            screen_task_id: screenTaskId,
            mapping_version_id: map,
            model_config_version_id: model,
            as_of: asOf,
            candidate_limit: limit,
            language,
            mode,
            evidence_profile: evidenceProfile,
            blind_eval: blindEval,
          }
        : {
            prediction_id: prediction,
            mapping_version_id: map,
            model_config_version_id: model,
            as_of: asOf,
            candidate_limit: limit,
            language,
            mode,
            evidence_profile: evidenceProfile,
            blind_eval: blindEval,
          }
  const signature = JSON.stringify(body)
  const reason = (code: string | null) => (code && i18n.exists(code, { ns: 'identity' }) ? t(code) : t('jointMissing'))
  const fail = (e: unknown) => {
    const code = errorKey(e, onExpired, 'jointError')
    if (code) setError(code)
  }

  useEffect(() => {
    setQuote(undefined)
    submitKey.current = crypto.randomUUID()
  }, [signature])

  useEffect(() => {
    let active = true
    Promise.all([
      api<{ items: Prediction[] }>('predictions'),
      api<{ items: LakeSource[] }>('joint-screens/lake-sources').catch(() => ({ items: [] })),
      api<{ items: ScreenSource[] }>('joint-screens/screen-sources').catch(() => ({ items: [] })),
      api<{ items: MapVersion[] }>('joint-mappings'),
      api<{ items: JointModel[] }>('model-configs'),
      api<{ items: JointEntry[]; next_cursor: string | null }>('joint-screens'),
      api<{ items: DraftIndex[]; next_cursor: string | null }>('joint-drafts'),
    ])
      .then(([p, ls, ss, m, c, r, d]) => {
        if (!active) return
        setPredictions(p.items)
        setLakeSources(ls.items)
        setScreenSources(ss.items)
        const availScreen = ss.items.find((x) => x.available)
        if (paramScreenTaskId && ss.items.some((x) => x.task_id === paramScreenTaskId)) {
          setSourceKind('screen_cross_section')
          setScreenTaskId(paramScreenTaskId)
        } else if (paramScreenTaskId) {
          setSourceKind('screen_cross_section')
          setScreenTaskId(paramScreenTaskId)
          setError('JOINT_SCREEN_SOURCE_MISSING')
        } else if (availScreen) {
          setScreenTaskId((cur) => cur || availScreen.task_id)
        }
        const availLake = ls.items.find((x) => x.available)
        if (availLake) {
          setLakeTaskId((cur) => cur || availLake.task_id)
        } else if (!paramScreenTaskId && availScreen) {
          setSourceKind('screen_cross_section')
        } else if (!paramScreenTaskId && p.items.length > 0) {
          setSourceKind('prediction')
        }
        setMaps(m.items)
        setModels(c.items.filter((model) => model.enabled !== false))
        setItems(r.items)
        setCursor(r.next_cursor)
        setDrafts(d.items)
        setDraftCursor(d.next_cursor)
      })
      .catch((e) => {
        if (active) fail(e)
      })
    return () => {
      active = false
    }
  }, [api, onExpired, revision])

  useEffect(() => {
    if (!items?.some((r) => ['queued', 'running', 'cancel_requested'].includes(r.status))) return
    const timer = setTimeout(() => refresh((n) => n + 1), 2500)
    return () => clearTimeout(timer)
  }, [items])

  useEffect(() => {
    const reload = () => refresh((n) => n + 1)
    window.addEventListener('quantai-ml-refresh', reload)
    return () => window.removeEventListener('quantai-ml-refresh', reload)
  }, [])

  async function saveMap() {
    setBusy(true)
    setError('')
    try {
      const payload =
        fusionMode === 'risk_gate'
          ? {
              name,
              quant_weight: weight,
              up_session: up,
              down_session: down,
              flat_session: flat,
              fusion_mode: fusionMode,
              veto_ai_threshold: vetoAiThreshold,
              veto_penalty: vetoPenalty,
              confidence_gating: confidenceGating,
            }
          : {
              name,
              quant_weight: weight,
              up_session: up,
              down_session: down,
              flat_session: flat,
              fusion_mode: fusionMode,
            }
      const saved = await api<MapVersion>('joint-mappings', payload)
      setMap(saved.id)
      setName('')
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function precheck() {
    setBusy(true)
    setError('')
    setQuote(undefined)
    try {
      setQuote(await api<JointQuote>('joint-screens/precheck', body))
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function submit() {
    if (!quote) return
    setBusy(true)
    setError('')
    try {
      await api('joint-screens', { ...body, precheck_token: quote.precheck_token }, submitKey.current)
      submitKey.current = crypto.randomUUID()
      setQuote(undefined)
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function open(id: string) {
    setBusy(true)
    setError('')
    try {
      setView(await api<JointDetail>('joint-screens/' + id))
      setSelection([])
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    const inspect = (event: Event) => {
      const id = (event as CustomEvent<string>).detail
      if (typeof id === 'string') void open(id)
    }
    window.addEventListener('quantai-joint-open', inspect)
    return () => window.removeEventListener('quantai-joint-open', inspect)
  }, [api, onExpired])

  async function cancel(id: string) {
    setBusy(true)
    setError('')
    try {
      await api('joint-screens/' + id + '/cancel', { reason: 'user_request' })
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function createDraft() {
    if (!view?.result) return
    const instruments = view.result.joint_order.filter((s) => selection.includes(s))
    const draftSignature = view.task_id + instruments.join(',')
    const key = draftKeys.current.get(draftSignature) ?? crypto.randomUUID()
    draftKeys.current.set(draftSignature, key)
    setBusy(true)
    setError('')
    try {
      const draft = await api<JointDraft>('joint-screens/' + view.task_id + '/drafts', { instruments }, key)
      draftKeys.current.delete(draftSignature)
      setView(undefined)
      setDraftView(draft)
      refresh((n) => n + 1)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function openDraft(id: string) {
    setBusy(true)
    setError('')
    try {
      setDraftView(await api<JointDraft>('joint-drafts/' + id))
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function download(id: string) {
    setBusy(true)
    setError('')
    try {
      const response = await fetch('/api/v1/joint-screens/' + id + '/export')
      if (response.status === 401) throw 'expired'
      if (!response.ok) throw 'jointError'
      const url = URL.createObjectURL(await response.blob())
      const a = document.createElement('a')
      a.href = url
      a.download = 'joint-screen.json'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  async function loadMoreRuns() {
    if (!cursor) return
    try {
      const next = await api<{ items: JointEntry[]; next_cursor: string | null }>('joint-screens?before=' + cursor)
      setItems((old) => [
        ...(old ?? []),
        ...next.items.filter((n) => !old?.some((o) => o.task_id === n.task_id)),
      ])
      setCursor(next.next_cursor)
    } catch (e) {
      fail(e)
    }
  }

  async function loadMoreDrafts() {
    if (!draftCursor) return
    try {
      const next = await api<{ items: DraftIndex[]; next_cursor: string | null }>('joint-drafts?before=' + draftCursor)
      setDrafts((old) => [...old, ...next.items.filter((n) => !old.some((o) => o.id === n.id))])
      setDraftCursor(next.next_cursor)
    } catch (e) {
      fail(e)
    }
  }

  const numeric = (value: number | null) =>
    value === null
      ? '—'
      : new Intl.NumberFormat(i18nInstance.language === 'zh' ? 'zh-CN' : 'en-US', { maximumFractionDigits: 6 }).format(
          value,
        )

  const runs = items ?? []
  const done = runs.filter((r) => r.status === 'succeeded').length
  const active = runs.filter((r) => ['queued', 'running', 'cancel_requested'].includes(r.status)).length
  const hasSource =
    sourceKind === 'lake_research'
      ? !!lakeTaskId && !!selectedLakeSource?.available
      : sourceKind === 'screen_cross_section'
        ? !!screenTaskId && !!selectedScreenSource?.available
        : !!prediction
  // 与后端 Input.candidate_limit (ge=1, le=20) 和提交面板 Input max=20 保持一致
  const canSubmit = !busy && hasSource && !!map && !!model && Number.isInteger(limit) && limit >= 1 && limit <= 20

  return {
    tn, tf, t, canMap,
    predictions, lakeSources, screenSources, sourceKind, setSourceKind, lakeTaskId, setLakeTaskId, selectedLakeSource,
    screenTaskId, setScreenTaskId, selectedScreenSource,
    maps, models,
    prediction, setPrediction, map, setMap, model, setModel,
    limit, setLimit, language, setLanguage,
    evidenceProfile, setEvidenceProfile, blindEval, setBlindEval,
    name, setName, weight, setWeight,
    fusionMode, setFusionMode, vetoAiThreshold, setVetoAiThreshold, vetoPenalty, setVetoPenalty, confidenceGating, setConfidenceGating,
    up, setUp, down, setDown, flat, setFlat,
    items, runs, done, active, cursor, drafts, draftCursor,
    quote, view, setView, draftView, setDraftView, selection, setSelection,
    busy, mode, setMode, error, setError, asOf, canSubmit, reason, numeric,
    reload: () => {
      setError('')
      refresh((n) => n + 1)
    },
    saveMap, precheck, submit, open, cancel, createDraft, openDraft, download, loadMoreRuns, loadMoreDrafts,
  }
}

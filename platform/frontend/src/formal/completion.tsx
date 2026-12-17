import { useEffect, useState } from 'react'
import { Alert, Button, Input, Popconfirm, Select, Switch, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from './components'
import { useFormal } from './context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from './kit'

type WorkflowNode = 'evidence' | 'prompt' | 'model' | 'limitations'
type GraphNode = { id: string; kind: WorkflowNode; dependencies: string[]; prompt?: string | null }
type Workflow = { id: string; version: number; engine: string; modes: string[]; name?: string; nodes?: WorkflowNode[]; prompt?: string; graph?: GraphNode[] }
const nodeKinds: WorkflowNode[] = ['evidence', 'prompt', 'model', 'limitations']
const initialGraph: GraphNode[] = [
  { id: 'evidence', kind: 'evidence', dependencies: [] },
  { id: 'prompt', kind: 'prompt', dependencies: ['evidence'], prompt: '' },
  { id: 'model', kind: 'model', dependencies: ['prompt'] },
]

function workflowLabel(row: Workflow) {
  return row.name ?? row.id
}

function workflowNodeCount(row: Workflow) {
  return row.graph?.length ?? row.nodes?.length ?? 0
}

function graphFromWorkflow(version: Workflow): GraphNode[] {
  if (version.graph?.length) {
    return version.graph.map((node) => ({ ...node, dependencies: [...node.dependencies], prompt: node.prompt ?? null }))
  }
  if (version.nodes?.length) {
    return version.nodes.map((kind, index) => ({
      id: kind,
      kind,
      dependencies: index === 0 ? [] : [version.nodes![index - 1]],
      ...(kind === 'prompt' ? { prompt: version.prompt ?? '' } : {}),
    }))
  }
  return initialGraph.map((node) => node.kind === 'prompt' ? { ...node, prompt: version.prompt ?? '' } : { ...node })
}

function displayNodes(row: Workflow): GraphNode[] {
  if (row.graph?.length) return row.graph
  if (row.nodes?.length) {
    return row.nodes.map((kind, index) => ({
      id: kind,
      kind,
      dependencies: index === 0 ? [] : [row.nodes![index - 1]],
      ...(kind === 'prompt' ? { prompt: row.prompt ?? '' } : {}),
    }))
  }
  return []
}

function isBuiltin(row: Workflow) {
  return !row.nodes && !row.graph
}

// Mirrors the server's publish rules so authors see reasons before submitting; the server remains authoritative.
function graphProblems(graph: GraphNode[]): string[] {
  const byId = new Map(graph.map((node) => [node.id, node]))
  const problems = new Set<string>()
  if (!graph.some((node) => node.kind === 'model')) problems.add('workflow.problem.noModel')
  for (const node of graph) {
    const deps = node.dependencies
    if (deps.some((dependency) => !byId.has(dependency))) problems.add('workflow.problem.missingDependency')
    if (node.kind === 'evidence' && deps.length) problems.add('workflow.problem.evidenceDependency')
    if (node.kind === 'prompt' && (!deps.length || !(node.prompt ?? '').trim())) problems.add('workflow.problem.promptInput')
    if (node.kind === 'model' && (deps.length !== 1 || byId.get(deps[0])?.kind !== 'prompt')) problems.add('workflow.problem.modelPrompt')
  }
  // Depth-first search for dependency cycles.
  const state = new Map<string, 'visiting' | 'done'>()
  const visit = (id: string): boolean => {
    if (state.get(id) === 'visiting') return true
    if (state.get(id) === 'done') return false
    state.set(id, 'visiting')
    const cyclic = (byId.get(id)?.dependencies ?? []).some((dependency) => byId.has(dependency) && visit(dependency))
    state.set(id, 'done')
    return cyclic
  }
  if (graph.some((node) => visit(node.id))) problems.add('workflow.problem.cycle')
  return [...problems]
}

function WorkflowEditor({
  versions,
  seed,
  onPublished,
}: {
  versions: Workflow[]
  seed?: Workflow | null
  onPublished?: (created: Workflow) => void
}) {
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const [name, setName] = useState('')
  const [graph, setGraph] = useState(initialGraph)
  const [kind, setKind] = useState<WorkflowNode>('limitations')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<'saved' | 'error'>()
  const [serverCode, setServerCode] = useState('')
  const problems = graphProblems(graph)

  useEffect(() => {
    if (!seed) return
    setName(seed.name ?? '')
    setGraph(graphFromWorkflow(seed))
    setStatus(undefined)
    setServerCode('')
  }, [seed])

  function update(id: string, patch: Partial<GraphNode>) {
    setGraph((nodes) => nodes.map((node) => node.id === id ? { ...node, ...patch } : node))
  }

  function addNode() {
    setGraph((nodes) => [...nodes, { id: 'step-' + crypto.randomUUID().slice(0, 8), kind, dependencies: [],
      ...(kind === 'prompt' ? { prompt: '' } : {}) }])
  }

  function loadVersion(id: string) {
    const version = versions.find((entry) => entry.id === id)
    if (!version) return
    setName(version.name ?? '')
    setGraph(graphFromWorkflow(version))
    setStatus(undefined)
    setServerCode('')
  }

  async function publish() {
    setBusy(true)
    setStatus(undefined)
    setServerCode('')
    try {
      const created = await api('analysis-workflow-versions', { name: name.trim(), graph }) as Workflow
      setStatus('saved')
      onPublished?.(created)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else {
        setStatus('error')
        setServerCode(typeof reason === 'string' ? reason : '')
      }
    } finally {
      setBusy(false)
    }
  }

  const prompts = graph.filter((node) => node.kind === 'prompt')

  return <Panel title={t('workflow.newVersion')} testId="workflow-editor">
    <div className="formal-toolbar">
      {!!versions.length && <Select
        aria-label={t('workflow.loadVersion')} placeholder={t('workflow.loadVersion')} value={undefined}
        options={versions.map((version) => ({ value: version.id, label: workflowLabel(version) + ' · v' + version.version }))}
        onChange={loadVersion}
      />}
      <Input aria-label={t('workflow.name')} placeholder={t('workflow.name')} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
    </div>
    <p className="qa-dim formal-note">{t('workflow.offlineNote')}</p>
    {graph.map((node) => <div key={node.id} className="formal-toolbar" data-testid={'workflow-node-' + node.id}>
      <strong>{node.id} · {t('workflow.node.' + node.kind)}</strong>
      {node.kind !== 'evidence' && <Select mode="multiple" value={node.dependencies} style={{ minWidth: 220 }}
        aria-label={t('workflow.dependencies') + ' ' + node.id}
        placeholder={t('workflow.dependencies')}
        options={graph.filter((other) => other.id !== node.id && (node.kind !== 'model' || other.kind === 'prompt'))
          .map((other) => ({value: other.id, label: other.id}))}
        onChange={(dependencies) => update(node.id, { dependencies })} />}
      <Button size="small" onClick={() => setGraph((nodes) => nodes.filter((other) => other.id !== node.id)
        .map((other) => ({ ...other, dependencies: other.dependencies.filter((dependency) => dependency !== node.id) })))}>
        {t('workflow.remove')}
      </Button>
    </div>)}
    <Panel title={t('workflow.prompt')}>
      {prompts.length === 0 && <div className="qa-dim">{t('workflow.noPrompt')}</div>}
      {prompts.map((node) => (
        <div key={node.id} className="qa-mb12" data-testid={'workflow-node-prompt-' + node.id}>
          <div className="qa-dim qa-mb8">{node.id}</div>
          <Input.TextArea aria-label={t('workflow.prompt')} placeholder={t('workflow.prompt')} rows={8}
            maxLength={2000} showCount value={node.prompt ?? ''} onChange={(e) => update(node.id, { prompt: e.target.value })} />
        </div>
      ))}
    </Panel>
    <div className="formal-toolbar">
      <Select value={kind} onChange={setKind} aria-label={t('workflow.nodeType')}
        options={nodeKinds.map((value) => ({ value, label: t('workflow.node.' + value) }))} />
      <Button disabled={graph.length >= 12} onClick={addNode}>{t('workflow.addNode')}</Button>
      <Button type="primary" loading={busy} disabled={!name.trim() || problems.length > 0} onClick={() => void publish()}>{t('workflow.publish')}</Button>
    </div>
    {problems.length > 0 && <Alert className="qa-mt12" type="warning" showIcon message={t('workflow.problem.title')}
      description={<ul data-testid="workflow-problems">{problems.map((key) => <li key={key}>{t(key)}</li>)}</ul>} />}
    {status && <Alert showIcon type={status === 'saved' ? 'success' : 'error'} message={
      status === 'saved' ? t('workflow.saved') : serverCode === 'invalid' ? t('workflow.problem.server') : t('workflow.error')} />}
  </Panel>
}

export function WorkflowsPage({ admin = false }: { admin?: boolean }) {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const workflows = useLoad<{ items: Workflow[]; active: string }>('analysis-workflows', admin ? 'models.manage' : 'models.read')
  const [selectedId, setSelectedId] = useState('')
  const [seed, setSeed] = useState<Workflow | null>(null)
  const [publishing, setPublishing] = useState(false)
  const [error, setError] = useState(false)

  const items = workflows.data?.items ?? []
  const activeId = workflows.data?.active
  const selected = items.find((row) => row.id === selectedId) ?? items[0]
  const nodes = selected ? displayNodes(selected) : []
  const editableVersions = items.filter((item) => item.nodes || item.graph)

  useEffect(() => {
    if (!items.length) return
    if (!selectedId) setSelectedId(items[0].id)
    else if (!items.some((row) => row.id === selectedId) && !workflows.loading) setSelectedId(items[0].id)
  }, [items, selectedId, workflows.loading])

  async function publishDefault(workflowId: string) {
    setPublishing(true)
    setError(false)
    try {
      workflows.setData(await api('analysis-workflows', { workflow_id: workflowId }, undefined, 'PUT'))
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setPublishing(false)
    }
  }

  function acceptPublished(created: Workflow) {
    if (workflows.data) {
      workflows.setData({
        ...workflows.data,
        items: [created, ...workflows.data.items.filter((item) => item.id !== created.id)],
      })
    }
    setSelectedId(created.id)
    setSeed(null)
  }

  const title = tn(admin ? 'nav.aiAdminWorkflows' : 'nav.aiWorkflows')
  return <FormalPage title={title} desc={t(admin ? 'desc.aiAdminWorkflows' : 'desc.aiWorkflows')} status="live">
    <Guard perm={admin ? 'models.manage' : 'models.read'}>
      {admin && <Alert type="info" showIcon message={t('completion.workflowFrozen')} />}
      {error && <Alert type="error" showIcon message={t('completion.publishError')} />}
      {workflows.error ? <Loadable {...workflows}><></></Loadable>
        : workflows.loading && !workflows.data ? <div className="formal-loading"><span className="qa-dim">…</span></div>
        : <div className="qa-split" data-testid="workflow-catalog" style={{ display: 'grid', gridTemplateColumns: '320px minmax(0, 1fr)', gap: 12 }}>
          <Panel title={t('workflow.catalog')} flush>
            <div style={{ padding: 8 }}>
              {items.map((row) => {
                const active = selected?.id === row.id
                return <button
                  key={row.id}
                  type="button"
                  className={'qa-list-item' + (active ? ' active' : '')}
                  data-testid={'workflow-item-' + row.id}
                  onClick={() => { setSelectedId(row.id); setSeed(null) }}
                >
                  <div className="qa-flex-between">
                    <span style={{ fontWeight: 600 }}>{workflowLabel(row)}</span>
                    {row.id === activeId && <Tag color="success">{t('completion.activeWorkflow')}</Tag>}
                  </div>
                  <div className="qa-dim" style={{ fontSize: 10.5, marginTop: 3 }}>
                    {row.id} · v{row.version} · {workflowNodeCount(row)} {t('workflow.nodeCount')}
                  </div>
                </button>
              })}
            </div>
          </Panel>

          {selected ? <div className="qa-col">
            <Panel
              title={workflowLabel(selected) + ' · v' + selected.version}
              testId="workflow-detail"
              extra={<div className="formal-toolbar">
                {selected.id === activeId && <Tag color="success">{t('completion.activeWorkflow')}</Tag>}
                <Link to={'/ai-research/new?workflow=' + selected.id}>{tn('nav.aiNew')}</Link>
                {admin && isBuiltin(selected) && selected.id !== activeId && <Popconfirm
                  title={t('completion.publishWorkflow')}
                  onConfirm={() => void publishDefault(selected.id)}
                ><Button size="small" disabled={publishing}>{t('completion.publishWorkflow')}</Button></Popconfirm>}
                {admin && <Button size="small" onClick={() => setSeed({ ...selected })}>{t('workflow.forkVersion')}</Button>}
              </div>}
            >
              <div className="qa-dim">
                {t('completion.engine')}: {selected.engine}
                {' · '}
                {t('completion.modes')}: {selected.modes.join(' · ')}
              </div>
              {isBuiltin(selected) && <Alert className="qa-mt12" type="info" showIcon message={t('workflow.builtinReadonly')} />}
            </Panel>

            <Panel title={t('workflow.nodes')} flush>
              <Table<GraphNode> size="small" rowKey="id" pagination={false} dataSource={nodes} locale={{ emptyText: t('workflow.noNodes') }} columns={[
                { title: '#', width: 46, render: (_, __, index) => index + 1 },
                { title: t('ui.id'), dataIndex: 'id' },
                { title: t('workflow.nodeType'), render: (_, row) => t('workflow.node.' + row.kind) },
                { title: t('workflow.dependencies'), render: (_, row) => row.dependencies.join(', ') || '—' },
              ]} />
              {nodes.filter((node) => node.kind === 'prompt' && node.prompt).map((node) => (
                <div key={node.id} className="qa-panel-body">
                  <div className="qa-dim qa-mb8">{t('workflow.prompt')} · {node.id}</div>
                  <Input.TextArea readOnly rows={8} value={node.prompt ?? ''} aria-label={t('workflow.prompt') + ' ' + node.id} />
                </div>
              ))}
              {!nodes.length && selected.prompt && <div className="qa-panel-body">
                <div className="qa-dim qa-mb8">{t('workflow.prompt')}</div>
                <Input.TextArea readOnly rows={8} value={selected.prompt} aria-label={t('workflow.prompt')} />
              </div>}
            </Panel>

            {admin && <WorkflowEditor
              versions={editableVersions}
              seed={seed}
              onPublished={acceptPublished}
            />}
          </div> : null}
        </div>}
    </Guard>
  </FormalPage>
}

type NewsTopic = { instrument: string; total: number; positive: number; negative: number; mixed: number; unassessed: number }

type TopicArticle = {
  id: string
  content: { title: Record<string, string>; summary: Record<string, string>; rights: string }
  annotation: { label: string }
  sources: { source_id: string; canonical_uri: string; published_at: string }[]
}

function TopicArticles({ topic, cutoff }: { topic: NewsTopic; cutoff: string }) {
  const { t, i18n } = useTranslation('formal')
  const language = i18n.language === 'en' ? 'en' : 'zh'
  const query = new URLSearchParams({ instrument: topic.instrument, as_of: cutoff, limit: '50' })
  const articles = useLoad<{ items: TopicArticle[] }>('news?' + query)
  return <Panel title={topic.instrument} testId="news-topic-detail">
    <KpiRow>
      <KpiCard label={t('completion.total')} value={topic.total} />
      <KpiCard label={t('completion.positive')} value={topic.positive} />
      <KpiCard label={t('completion.negative')} value={topic.negative} />
    </KpiRow>
    <Loadable {...articles}>
      <Table<TopicArticle> size="small" rowKey="id" dataSource={articles.data?.items} columns={[
        { title: t('completion.article'), render: (_, row) => <>
          <strong>{row.content.title[language]}</strong>
          <div className="qa-dim">{row.content.summary[language]}</div>
        </> },
        { title: t('completion.label'), render: (_, row) => <Tag>{t('completion.' + row.annotation.label)}</Tag> },
        { title: t('completion.source'), render: (_, row) => row.sources[0]?.source_id ?? '—' },
        { title: t('completion.publishedAt'), render: (_, row) => row.sources[0]?.published_at
          ? new Date(row.sources[0].published_at).toLocaleString(language === 'en' ? 'en-US' : 'zh-CN', { hour12: false })
          : '—' },
        { title: t('completion.rights'), render: (_, row) => row.content.rights === 'summary_link_only' ? t('completion.summaryOnly') : row.content.rights },
        { title: t('completion.originalLink'), render: (_, row) => {
          const uri = row.sources[0]?.canonical_uri
          return uri && /^https?:\/\//.test(uri)
            ? <a className="qa-link" href={uri} target="_blank" rel="noreferrer">{t('completion.originalLink')}</a>
            : <span className="qa-dim">{t('completion.noOriginalLink')}</span>
        } },
      ]} />
    </Loadable>
  </Panel>
}

export function NewsTopicsPage() {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const topics = useLoad<{ items: NewsTopic[]; as_of: string }>('news/topics', 'news.manage')
  const [selected, setSelected] = useState('')
  const topic = topics.data?.items.find((item) => item.instrument === selected)
  const title = tn('nav.newsTopics')
  return <FormalPage title={title} desc={t('desc.newsTopics')} status="live">
    <Guard perm="news.manage">
      <Alert type="info" showIcon message={t('completion.newsScope')} />
      <Panel title={title} testId="news-topic-list" extra={<Link to="/news">{tn('nav.news')}</Link>}>
        <Loadable {...topics}>
          <Table<NewsTopic> size="small" rowKey="instrument" dataSource={topics.data?.items} columns={[
            { title: t('ui.marketSymbol'), render: (_, row) => <Button type="link" onClick={() => setSelected(row.instrument)}>{row.instrument}</Button> },
            ...(['total', 'positive', 'negative', 'mixed', 'unassessed'] as const).map((key) => ({
              title: t('completion.' + key), dataIndex: key, sorter: (a: NewsTopic, b: NewsTopic) => a[key] - b[key],
            })),
          ]} />
        </Loadable>
      </Panel>
      {topic && topics.data && <TopicArticles key={topic.instrument} topic={topic} cutoff={topics.data.as_of} />}
    </Guard>
  </FormalPage>
}

type ScheduleKind = 'login_summary' | 'fixture_import' | 'news_import' | 'online_sync' | 'pit_prepare' | 'alert_evaluate'
type Schedule = {
  kind: ScheduleKind
  days: number
  enabled: boolean
  utc_minute: number
  iso_weekday: number
  params: Record<string, unknown>
  last_run_at: string | null
  next_run_at: string | null
  last_outcome: string | null
}

function scheduleTime(minutes: number) {
  return [Math.floor(minutes / 60), minutes % 60].map((value) => String(value).padStart(2, '0')).join(':')
}

function scheduleKey(row: Schedule) {
  return row.kind + ':' + row.days
}

export function TaskSchedulesPage() {
  const { t: tn } = useTranslation('translation')
  const { t, i18n } = useTranslation('formal')
  const { api, onExpired, prefs } = useFormal()
  const schedules = useLoad<{ items: Schedule[] }>('task-schedules', 'audit.summary')
  const accounts = useLoad<{ items: { id: string; name: string; valid: boolean }[] }>('paper-accounts', 'paper.manage')
  const [saving, setSaving] = useState<string>()
  const [drafts, setDrafts] = useState<Record<string, Record<string, unknown>>>({})
  const [error, setError] = useState(false)
  const title = `${tn('nav.tasks')} · ${tn('nav.tasksSchedules')}`

  const scheduleLabel = (row: Schedule) => {
    if (row.kind === 'login_summary') return t('completion.summary', { days: row.days })
    return t('completion.schedule.' + row.kind)
  }

  const outcomeLabel = (outcome: string | null) => {
    if (!outcome) return t('completion.outcome.none')
    if (outcome === 'not_submitted') return t('completion.outcome.not_submitted')
    const [state, ...rest] = outcome.split(':')
    if (state === 'submitted') {
      if (rest.length === 0) return t('completion.outcome.plain')
      const count = Number(rest[0])
      return rest[1] === 'RULE_LIMIT'
        ? t('completion.outcome.submittedLimit', { count })
        : t('completion.outcome.submitted', { count })
    }
    if (state === 'skipped') return t('completion.outcome.skipped_' + rest.join(':'), { defaultValue: outcome })
    if (state === 'failed') return t('completion.outcome.failed', { code: rest.join(':') })
    return outcome
  }

  const paramsOf = (row: Schedule) => drafts[scheduleKey(row)] ?? row.params

  async function save(row: Schedule, patch: {
    enabled?: boolean
    utc_minute?: number
    iso_weekday?: number
    params?: Record<string, unknown>
  }) {
    const key = scheduleKey(row)
    setSaving(key)
    setError(false)
    const params = patch.params ?? paramsOf(row)
    try {
      const body = {
        enabled: patch.enabled ?? row.enabled,
        utc_minute: patch.utc_minute ?? row.utc_minute,
        iso_weekday: patch.iso_weekday ?? row.iso_weekday,
        params,
        ...(row.kind === 'login_summary' ? { days: row.days } : {}),
      }
      schedules.setData(await api('task-schedules/by-kind/' + row.kind, body, undefined, 'PUT'))
      setDrafts((current) => {
        const next = { ...current }
        delete next[key]
        return next
      })
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setSaving(undefined)
    }
  }

  function setParam(row: Schedule, field: string, value: unknown) {
    const key = scheduleKey(row)
    setDrafts((current) => ({ ...current, [key]: { ...paramsOf(row), [field]: value } }))
  }

  return <FormalPage title={title} desc={t('desc.taskSchedules')} status="live">
    <Guard perm="audit.summary">
      <KpiRow><KpiCard label={tn('tasks.enabled')} value={schedules.data?.items.filter((row) => row.enabled).length ?? '—'} /></KpiRow>
      <Alert type="info" showIcon message={t('ui.prefTimezoneNote')} />
      {error && <Alert type="error" showIcon message={t('completion.scheduleError')} />}
      <Panel title={title} testId="task-schedule-list" extra={<Link to="/tasks">{tn('nav.tasks')}</Link>}>
        <Loadable {...schedules}>
          <Table<Schedule> size="small" rowKey={scheduleKey} pagination={false} dataSource={schedules.data?.items} columns={[
            { title: tn('tasks.scheduleName'), width: 200, render: (_, row) => scheduleLabel(row) },
            { title: t('completion.scheduleParams'), width: 320, render: (_, row) => {
              const params = paramsOf(row)
              if (row.kind === 'news_import') {
                const source = String(params.source ?? 'cls')
                const perStock = source === 'cninfo' || source === 'eastmoney'
                return <div className="formal-toolbar">
                  <Select style={{ width: 130 }} value={source} disabled={saving !== undefined}
                    aria-label={t('completion.schedule.newsSource')}
                    onChange={(value) => {
                      const key = scheduleKey(row)
                      const next: Record<string, unknown> = { ...paramsOf(row), source: value }
                      if (value !== 'cninfo' && value !== 'eastmoney') delete next.code
                      setDrafts((current) => ({ ...current, [key]: next }))
                    }}
                    options={['cls', 'wallstreetcn', 'cninfo', 'eastmoney'].map((value) => ({ value, label: value }))} />
                  {perStock && <Input style={{ width: 110 }} placeholder="600519.SH" disabled={saving !== undefined}
                    aria-label={t('completion.schedule.newsCode')}
                    value={String(params.code ?? '')}
                    onChange={(e) => setParam(row, 'code', e.target.value.trim().toUpperCase() || undefined)} />}
                  <Input style={{ width: 70 }} type="number" min={1} max={50} disabled={saving !== undefined}
                    aria-label={t('completion.schedule.newsLimit')}
                    value={Number(params.limit ?? 20)}
                    onChange={(e) => setParam(row, 'limit', Number(e.target.value) || 20)} />
                  <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>{t('completion.scheduleSaveParams')}</Button>
                </div>
              }
              if (row.kind === 'online_sync') {
                return <div className="formal-toolbar">
                  <Input style={{ width: 140 }} placeholder="000001.SZ" disabled={saving !== undefined}
                    aria-label={t('completion.schedule.onlineCode')}
                    value={String(params.provider_code ?? '')}
                    onChange={(e) => setParam(row, 'provider_code', e.target.value.trim().toUpperCase() || undefined)} />
                  <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>{t('completion.scheduleSaveParams')}</Button>
                </div>
              }
              if (row.kind === 'pit_prepare') {
                return <div className="formal-toolbar">
                  <Input style={{ width: 180 }} placeholder="000001.SZ,600519.SH" disabled={saving !== undefined}
                    aria-label={t('completion.schedule.pitCodes')}
                    value={Array.isArray(params.codes) ? (params.codes as string[]).join(',') : ''}
                    onChange={(e) => setParam(row, 'codes', e.target.value.split(/[\s,，]+/).map((s) => s.trim().toUpperCase()).filter(Boolean))} />
                  <Input style={{ width: 90 }} type="number" min={7} max={365} disabled={saving !== undefined}
                    aria-label={t('completion.schedule.pitLookback')}
                    value={Number(params.lookback_days ?? 45)}
                    onChange={(e) => setParam(row, 'lookback_days', Number(e.target.value) || 45)} />
                  <Button size="small" disabled={saving !== undefined} onClick={() => void save(row, { params })}>{t('completion.scheduleSaveParams')}</Button>
                </div>
              }
              if (row.kind === 'alert_evaluate') {
                const accountId = typeof params.account_id === 'string' ? params.account_id : undefined
                return <div>
                  <div className="formal-toolbar">
                    <Select style={{ width: 200 }} value={accountId} placeholder={t('completion.alertAccountPick')}
                      disabled={saving !== undefined} aria-label={t('completion.alertAccount')}
                      onChange={(value) => setParam(row, 'account_id', value)}
                      options={(accounts.data?.items ?? []).filter((item) => item.valid).map((item) => ({ value: item.id, label: item.name }))} />
                    <Button size="small" disabled={saving !== undefined || !accountId} onClick={() => void save(row, { params })}>{t('completion.scheduleSaveParams')}</Button>
                  </div>
                  <div className="qa-dim qa-small">{t('completion.alertScheduleNote')}</div>
                </div>
              }
              return <span className="qa-dim">—</span>
            } },
            { title: t('completion.lastOutcome'), width: 240, render: (_, row) => <span className="qa-small">{outcomeLabel(row.last_outcome)}</span> },
            { title: tn('tasks.cron'), render: (_, row) => <Input
              key={row.utc_minute} type="time" defaultValue={scheduleTime(row.utc_minute)}
              aria-label={scheduleLabel(row) + ' UTC'}
              disabled={saving !== undefined}
              onBlur={(event) => {
                const [hour, minute] = event.currentTarget.value.split(':').map(Number)
                const time = hour * 60 + minute
                if (Number.isInteger(time) && time !== row.utc_minute) void save(row, { utc_minute: time })
                else event.currentTarget.value = scheduleTime(row.utc_minute)
              }}
            /> },
            { title: t('completion.frequency'), render: (_, row) => <Select
              aria-label={t('completion.frequency') + ' · ' + scheduleLabel(row)}
              value={row.iso_weekday} disabled={saving !== undefined}
              onChange={(weekday) => void save(row, { iso_weekday: weekday })}
              options={[
                { value: 0, label: t('completion.daily') },
                ...Array.from({ length: 7 }, (_, index) => ({
                  value: index + 1,
                  label: new Intl.DateTimeFormat(i18n.language, { weekday: 'long', timeZone: 'UTC' })
                    .format(new Date(Date.UTC(2024, 0, index + 1))),
                })),
              ]}
            /> },
            { title: tn('tasks.timezone'), width: 70, render: () => 'UTC' },
            { title: tn('tasks.missedPolicy'), width: 100, render: () => tn('tasks.runOnce') },
            { title: tn('tasks.lastRun'), dataIndex: 'last_run_at', width: 150, render: (value: string | null) => timestamp(value, prefs.timezone, prefs.locale) },
            { title: tn('tasks.nextRun'), dataIndex: 'next_run_at', width: 150, render: (value: string | null) => timestamp(value, prefs.timezone, prefs.locale) },
            { title: tn('tasks.enabled'), width: 80, render: (_, row) => <Switch
              aria-label={scheduleLabel(row)}
              checked={row.enabled} loading={saving === scheduleKey(row)} disabled={saving !== undefined}
              onChange={(enabled) => void save(row, { enabled })}
            /> },
          ]} />
        </Loadable>
      </Panel>
    </Guard>
  </FormalPage>
}

function timestamp(value: string | null, timeZone = 'Asia/Shanghai', locale: 'zh' | 'en' = 'zh') {
  return value
    ? new Date(value).toLocaleString(locale === 'en' ? 'en-US' : 'zh-CN', { timeZone, hour12: false })
    : '—'
}

type Backup = { release_id: string; source_revision: string; target_revision: string; backup_manifest_sha256: string; applied_at: string }
type ApplicationBackupList = {
  enabled: boolean
  configured: boolean
  operator_ok: boolean
  items: { id: string }[]
}
type RehearsalBackupList = { enabled: boolean; configured: boolean; items: { id: string }[] }

function applicationStatusKey(data: ApplicationBackupList | undefined) {
  if (!data) return '—'
  if (data.enabled) return 'appBackup.statusEnabled'
  if (!data.configured) return 'appBackup.statusUnconfigured'
  if (!data.operator_ok) return 'appBackup.statusOperator'
  return 'appBackup.statusUnconfigured'
}

function ApplicationBackups({ backups }: {
  backups: { data?: ApplicationBackupList; loading: boolean; error: string; reload: () => void; setData: (value: ApplicationBackupList) => void }
}) {
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const [id, setId] = useState('')
  const [busy, setBusy] = useState(false)
  const [created, setCreated] = useState(false)
  const [restored, setRestored] = useState<{ database: string; workspace_count: number; task_count: number }>()
  const [failed, setFailed] = useState(false)
  const endpoint = 'maintenance/application-backups'
  const enabled = !!backups.data?.enabled

  async function run(operation: 'create' | 'restore') {
    setBusy(true)
    setCreated(false)
    setRestored(undefined)
    setFailed(false)
    try {
      if (operation === 'create') {
        const result = await api<{ id: string }>(endpoint, {})
        setId(result.id)
        setCreated(true)
        backups.reload()
      } else {
        setRestored(await api(endpoint + '/' + id + '/restore', {}))
      }
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  return <Panel title={t('appBackup.title')} testId="application-backup">
    <Loadable {...backups}>
      {enabled ? <div className="formal-toolbar">
        <Popconfirm title={t('appBackup.createConfirm')} onConfirm={() => void run('create')}>
          <Button disabled={busy}>{t('appBackup.create')}</Button>
        </Popconfirm>
        <Select value={id || undefined} onChange={setId} disabled={busy} style={{ minWidth: 300 }}
          aria-label={t('appBackup.select')} placeholder={t('appBackup.select')}
          options={(backups.data?.items ?? []).map((item) => ({ label: item.id, value: item.id }))} />
        <Popconfirm title={t('appBackup.restoreConfirm')} onConfirm={() => void run('restore')}>
          <Button disabled={!id || busy || backups.loading}>{t('appBackup.restore')}</Button>
        </Popconfirm>
      </div> : <Alert type="info" showIcon message={t(applicationStatusKey(backups.data))}
        description={t('appBackup.setupHint')} />}
    </Loadable>
    {created && <Alert type="success" showIcon message={t('appBackup.created')} />}
    {restored && <Alert type="success" showIcon message={t('appBackup.restored', restored)} />}
    {failed && <Alert type="error" showIcon message={t('appBackup.failed')} />}
  </Panel>
}

export function SettingsBackupsPage() {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const application = useLoad<ApplicationBackupList>('maintenance/application-backups', 'members.manage')
  const rehearsals = useLoad<RehearsalBackupList>('maintenance/backup-rehearsals', 'members.manage')
  const [busy, setBusy] = useState(false)
  const [selected, setSelected] = useState('')
  const [outcome, setOutcome] = useState<{ files_verified: number; rows_verified: number }>()
  const [created, setCreated] = useState('')
  const [rehearsalError, setRehearsalError] = useState('')
  async function runRehearsal(operation: 'create' | 'restore') {
    setBusy(true)
    setOutcome(undefined)
    setCreated('')
    setRehearsalError('')
    try {
      if (operation === 'create') {
        const result = await api<{ id: string }>('maintenance/backup-rehearsals', {})
        setCreated(result.id)
        setSelected(result.id)
        rehearsals.reload()
      } else {
        setOutcome(await api('maintenance/backup-rehearsals/' + selected + '/restore', {}))
      }
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setRehearsalError(reason === 'BACKUP_REHEARSAL_DISABLED' ? 'disabled' : 'failed')
    } finally {
      setBusy(false)
    }
  }
  const backups = useLoad<{ items: Backup[] }>('maintenance/backups', 'members.manage')
  const title = `${tn('nav.settings')} · ${tn('nav.settingsBackups')}`
  const appStatus = applicationStatusKey(application.data)
  const rehearsalStatus = !rehearsals.data ? '—'
    : rehearsals.data.enabled ? t('backup.statusEnabled') : t('backup.statusUnconfigured')
  return <FormalPage title={title} desc={t('desc.settingsBackups')} status="live">
    <Guard perm="members.manage">
      <Alert type="info" showIcon message={t('completion.backupScope')} />
      <KpiRow>
        <KpiCard label={t('appBackup.title')} value={appStatus === '—' ? '—' : t(appStatus)} />
        <KpiCard label={t('backup.rehearsal')} value={rehearsalStatus} />
      </KpiRow>
      <ApplicationBackups backups={application} />
      <Panel title={t('backup.rehearsal')} testId="backup-rehearsal">
        <Loadable {...rehearsals}>
          {rehearsals.data?.enabled ? <div className="formal-toolbar">
            <Button loading={busy} onClick={() => void runRehearsal('create')}>{t('backup.create')}</Button>
            <Select
              aria-label={t('backup.choose')} placeholder={t('backup.choose')}
              value={selected || undefined} onChange={setSelected}
              options={rehearsals.data.items.map(({ id }) => ({ value: id, label: id }))}
              disabled={busy} style={{ minWidth: 300 }}
            />
            <Popconfirm title={t('backup.confirm')} onConfirm={() => void runRehearsal('restore')}>
              <Button disabled={!selected || busy || rehearsals.loading}>{t('backup.restore')}</Button>
            </Popconfirm>
          </div> : <Alert type="info" showIcon message={t('backup.disabled')} description={t('backup.setupHint')} />}
        </Loadable>
        {created && <Alert type="success" showIcon message={t('backup.created')} />}
        {outcome && <Alert type="success" showIcon message={t('backup.success', outcome)} />}
        {rehearsalError && <Alert type="error" showIcon message={t('backup.' + rehearsalError)} />}
      </Panel>
      <Panel title={t('completion.backupHistory')} testId="backup-history" extra={
        <Button size="small" onClick={backups.reload}>{t('completion.reload')}</Button>
      }>
        <Loadable {...backups}>
          <Table<Backup> size="small" rowKey={(row) => row.release_id + row.applied_at} dataSource={backups.data?.items} columns={[
            { title: t('completion.sourceRevision'), dataIndex: 'source_revision' },
            { title: t('completion.targetRevision'), dataIndex: 'target_revision' },
            { title: t('completion.manifest'), dataIndex: 'backup_manifest_sha256', render: (value: string) => <code>{value}</code> },
            { title: t('completion.appliedAt'), dataIndex: 'applied_at', render: (value: string | null) => timestamp(value) },
          ]} />
        </Loadable>
      </Panel>
    </Guard>
  </FormalPage>
}

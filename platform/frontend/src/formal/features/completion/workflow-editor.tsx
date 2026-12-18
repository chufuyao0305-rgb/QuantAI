import { useEffect, useState } from 'react'
import { Alert, Button, Input, Select, Switch } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { Panel } from '../../kit'

export type WorkflowNode = 'evidence' | 'prompt' | 'model' | 'limitations'
export type GraphNode = { id: string; kind: WorkflowNode; dependencies: string[]; prompt?: string | null }
export type Workflow = {
  id: string
  version: number
  engine: string
  modes: string[]
  name?: string
  nodes?: WorkflowNode[]
  prompt?: string
  graph?: GraphNode[]
  allow_live?: boolean
}

const nodeKinds: WorkflowNode[] = ['evidence', 'prompt', 'model', 'limitations']
const initialGraph: GraphNode[] = [
  { id: 'evidence', kind: 'evidence', dependencies: [] },
  { id: 'prompt', kind: 'prompt', dependencies: ['evidence'], prompt: '' },
  { id: 'model', kind: 'model', dependencies: ['prompt'] },
]

export function workflowLabel(row: Workflow) {
  return row.name ?? row.id
}

export function workflowNodeCount(row: Workflow) {
  return row.graph?.length ?? row.nodes?.length ?? 0
}

export function graphFromWorkflow(version: Workflow): GraphNode[] {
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
  return initialGraph.map((node) => (node.kind === 'prompt' ? { ...node, prompt: version.prompt ?? '' } : { ...node }))
}

export function displayNodes(row: Workflow): GraphNode[] {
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

function graphProblems(graph: GraphNode[]): string[] {
  const byId = new Map(graph.map((node) => [node.id, node]))
  const problems = new Set<string>()
  if (!graph.some((node) => node.kind === 'model')) problems.add('workflow.problem.noModel')
  for (const node of graph) {
    const deps = node.dependencies
    if (deps.some((dependency) => !byId.has(dependency))) problems.add('workflow.problem.missingDependency')
    if (node.kind === 'evidence' && deps.length) problems.add('workflow.problem.evidenceDependency')
    if (node.kind === 'prompt' && (!deps.length || !(node.prompt ?? '').trim())) problems.add('workflow.problem.promptInput')
    if (node.kind === 'model' && (deps.length !== 1 || byId.get(deps[0])?.kind !== 'prompt'))
      problems.add('workflow.problem.modelPrompt')
  }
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

export function WorkflowEditor({
  versions,
  seed,
  onPublished,
}: {
  versions: Workflow[]
  seed?: Workflow | null
  onPublished?: (created: Workflow) => void
}) {
  const { t, i18n } = useTranslation('formal')
  const zh = i18n.language !== 'en'
  const { api, onExpired } = useFormal()
  const [name, setName] = useState('')
  const [graph, setGraph] = useState(initialGraph)
  const [allowLive, setAllowLive] = useState(false)
  const [kind, setKind] = useState<WorkflowNode>('limitations')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<'saved' | 'error'>()
  const [serverCode, setServerCode] = useState('')
  const problems = graphProblems(graph)
  const modelCount = graph.filter((node) => node.kind === 'model').length
  const liveTooManyModels = allowLive && modelCount > 3

  useEffect(() => {
    if (!seed) return
    setName(seed.name ?? '')
    setGraph(graphFromWorkflow(seed))
    setAllowLive(Boolean(seed.allow_live || seed.modes?.includes('deepseek_live')))
    setStatus(undefined)
    setServerCode('')
  }, [seed])

  function update(id: string, patch: Partial<GraphNode>) {
    setGraph((nodes) => nodes.map((node) => (node.id === id ? { ...node, ...patch } : node)))
  }

  function addNode() {
    setGraph((nodes) => [
      ...nodes,
      { id: 'step-' + crypto.randomUUID().slice(0, 8), kind, dependencies: [], ...(kind === 'prompt' ? { prompt: '' } : {}) },
    ])
  }

  function loadVersion(id: string) {
    const version = versions.find((entry) => entry.id === id)
    if (!version) return
    setName(version.name ?? '')
    setGraph(graphFromWorkflow(version))
    setAllowLive(Boolean(version.allow_live || version.modes?.includes('deepseek_live')))
    setStatus(undefined)
    setServerCode('')
  }

  async function publish() {
    setBusy(true)
    setStatus(undefined)
    setServerCode('')
    try {
      const created = (await api('analysis-workflow-versions', { name: name.trim(), graph, allow_live: allowLive })) as Workflow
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

  return (
    <Panel title={t('workflow.newVersion')} testId="workflow-editor">
      <div className="formal-toolbar">
        {!!versions.length && (
          <Select
            aria-label={t('workflow.loadVersion')}
            placeholder={t('workflow.loadVersion')}
            value={undefined}
            options={versions.map((v) => ({ value: v.id, label: workflowLabel(v) + ' · v' + v.version }))}
            onChange={loadVersion}
          />
        )}
        <Input aria-label={t('workflow.name')} placeholder={t('workflow.name')} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <Switch checked={allowLive} onChange={setAllowLive} data-testid="workflow-allow-live" />
          <span className="qa-small">{zh ? '允许实盘模型(DeepSeek Live)' : 'Allow DeepSeek Live'}</span>
        </span>
      </div>
      <p className="qa-dim formal-note">
        {allowLive
          ? zh
            ? '已开启实盘模型执行：每个 model 节点经由预算与速率闸门调用 DeepSeek Live（最多 3 个 model 节点）。'
            : 'Live LLM enabled: each model node executes via DeepSeek Live budget/rate gates (max 3 model nodes).'
          : t('workflow.offlineNote')}
      </p>
      {graph.map((node) => (
        <div key={node.id} className="formal-toolbar" data-testid={'workflow-node-' + node.id}>
          <strong>
            {node.id} · {t('workflow.node.' + node.kind)}
          </strong>
          {node.kind !== 'evidence' && (
            <Select
              mode="multiple"
              value={node.dependencies}
              style={{ minWidth: 220 }}
              aria-label={t('workflow.dependencies') + ' ' + node.id}
              placeholder={t('workflow.dependencies')}
              options={graph
                .filter((other) => other.id !== node.id && (node.kind !== 'model' || other.kind === 'prompt'))
                .map((other) => ({ value: other.id, label: other.id }))}
              onChange={(dependencies) => update(node.id, { dependencies })}
            />
          )}
          <Button
            size="small"
            onClick={() =>
              setGraph((nodes) =>
                nodes
                  .filter((other) => other.id !== node.id)
                  .map((other) => ({ ...other, dependencies: other.dependencies.filter((d) => d !== node.id) })),
              )
            }
          >
            {t('workflow.remove')}
          </Button>
        </div>
      ))}
      <Panel title={t('workflow.prompt')}>
        {prompts.length === 0 && <div className="qa-dim">{t('workflow.noPrompt')}</div>}
        {prompts.map((node) => (
          <div key={node.id} className="qa-mb12" data-testid={'workflow-node-prompt-' + node.id}>
            <div className="qa-dim qa-mb8">{node.id}</div>
            <Input.TextArea
              aria-label={t('workflow.prompt')}
              placeholder={t('workflow.prompt')}
              rows={8}
              maxLength={2000}
              showCount
              value={node.prompt ?? ''}
              onChange={(e) => update(node.id, { prompt: e.target.value })}
            />
          </div>
        ))}
      </Panel>
      <div className="formal-toolbar">
        <Select value={kind} onChange={setKind} aria-label={t('workflow.nodeType')} options={nodeKinds.map((value) => ({ value, label: t('workflow.node.' + value) }))} />
        <Button disabled={graph.length >= 12} onClick={addNode}>
          {t('workflow.addNode')}
        </Button>
        <Button type="primary" loading={busy} disabled={!name.trim() || problems.length > 0 || liveTooManyModels} onClick={() => void publish()}>
          {t('workflow.publish')}
        </Button>
      </div>
      {liveTooManyModels && (
        <Alert className="qa-mt12" type="warning" showIcon message={zh ? '实盘模型模式下最多支持 3 个 model 节点' : 'At most 3 model nodes allowed in live mode'} />
      )}
      {problems.length > 0 && (
        <Alert
          className="qa-mt12"
          type="warning"
          showIcon
          message={t('workflow.problem.title')}
          description={
            <ul data-testid="workflow-problems">
              {problems.map((key) => (
                <li key={key}>{t(key)}</li>
              ))}
            </ul>
          }
        />
      )}
      {status && (
        <Alert
          showIcon
          type={status === 'saved' ? 'success' : 'error'}
          message={status === 'saved' ? t('workflow.saved') : serverCode === 'invalid' ? t('workflow.problem.server') : t('workflow.error')}
        />
      )}
    </Panel>
  )
}

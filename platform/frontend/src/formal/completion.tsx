import { useState } from 'react'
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

function WorkflowEditor({ saved, versions }: { saved: () => void; versions: Workflow[] }) {
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const [name, setName] = useState('')
  const [graph, setGraph] = useState(initialGraph)
  const [kind, setKind] = useState<WorkflowNode>('limitations')
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<'saved' | 'error'>()

  function update(id: string, patch: Partial<GraphNode>) {
    setGraph((nodes) => nodes.map((node) => node.id === id ? { ...node, ...patch } : node))
  }

  function addNode() {
    setGraph((nodes) => [...nodes, { id: 'step-' + crypto.randomUUID().slice(0, 8), kind, dependencies: [],
      ...(kind === 'prompt' ? { prompt: '' } : {}) }])
  }

  async function publish() {
    setBusy(true)
    setStatus(undefined)
    try {
      await api('analysis-workflow-versions', { name: name.trim(), graph })
      setStatus('saved')
      saved()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setStatus('error')
    } finally {
      setBusy(false)
    }
  }

  return <Panel title={t('workflow.newVersion')} testId="workflow-editor">
    <div className="formal-toolbar">
      {!!versions.length && <Select
        aria-label={t('workflow.loadVersion')} placeholder={t('workflow.loadVersion')} value={undefined}
        options={versions.map((version) => ({ value: version.id, label: version.name + ' · v' + version.version }))}
        onChange={(id) => {
          const version = versions.find((entry) => entry.id === id)
          if (!version) return
          setName(version.name ?? '')
          setGraph(version.graph ?? initialGraph.map((node) => node.kind === 'prompt' ? { ...node, prompt: version.prompt ?? '' } : node))
          setStatus(undefined)
        }}
      />}
      <Input aria-label={t('workflow.name')} placeholder={t('workflow.name')} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
    </div>
    {graph.map((node) => <div key={node.id} className="formal-toolbar" data-testid={'workflow-node-' + node.id}>
      <strong>{node.id} · {t('workflow.node.' + node.kind)}</strong>
      {node.kind !== 'evidence' && <Select mode="multiple" value={node.dependencies} style={{ minWidth: 220 }}
        aria-label={t('workflow.dependencies') + ' ' + node.id}
        placeholder={t('workflow.dependencies')}
        options={graph.filter((other) => other.id !== node.id && (node.kind !== 'model' || other.kind === 'prompt'))
          .map((other) => ({value: other.id, label: other.id}))}
        onChange={(dependencies) => update(node.id, { dependencies })} />}
      {node.kind === 'prompt' && <Input.TextArea aria-label={t('workflow.prompt')} placeholder={t('workflow.prompt')} rows={3}
        maxLength={2000} value={node.prompt ?? ''} onChange={(e) => update(node.id, { prompt: e.target.value })} />}
      <Button size="small" onClick={() => setGraph((nodes) => nodes.filter((other) => other.id !== node.id)
        .map((other) => ({ ...other, dependencies: other.dependencies.filter((dependency) => dependency !== node.id) })))}>
        {t('workflow.remove')}
      </Button>
    </div>)}
    <div className="formal-toolbar">
      <Select value={kind} onChange={setKind} aria-label={t('workflow.nodeType')}
        options={nodeKinds.map((value) => ({ value, label: t('workflow.node.' + value) }))} />
      <Button disabled={graph.length >= 12} onClick={addNode}>{t('workflow.addNode')}</Button>
      <Button type="primary" loading={busy} disabled={!name.trim()} onClick={() => void publish()}>{t('workflow.publish')}</Button>
    </div>
    {status && <Alert showIcon type={status === 'saved' ? 'success' : 'error'} message={t('workflow.' + status)} />}
  </Panel>
}

export function WorkflowsPage({ admin = false }: { admin?: boolean }) {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const workflows = useLoad<{ items: Workflow[]; active: string }>('analysis-workflows')
  const [publishing, setPublishing] = useState(false)
  const [error, setError] = useState(false)
  async function publish(workflowId: string) {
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
  const title = tn(admin ? 'nav.aiAdminWorkflows' : 'nav.aiWorkflows')
  return <FormalPage title={title} desc={t(admin ? 'desc.aiAdminWorkflows' : 'desc.aiWorkflows')} status="live">
    <Guard perm={admin ? 'models.manage' : 'models.read'}>
      <Panel title={title} testId="workflow-catalog">
        {admin && <Alert type="info" showIcon message={t('completion.workflowFrozen')} />}
        {error && <Alert type="error" showIcon message={t('completion.publishError')} />}
        <Loadable {...workflows}>
          <Table<Workflow> size="small" rowKey="id" pagination={false} dataSource={workflows.data?.items} columns={[
            { title: t('ui.id'), render: (_, row) => row.name ?? row.id },
            { title: t('completion.version'), render: (_, row) => <>
              <Tag>v{row.version}</Tag>
              {row.id === workflows.data?.active && <Tag color="success">{t('completion.activeWorkflow')}</Tag>}
            </> },
            { title: t('completion.engine'), dataIndex: 'engine' },
            { title: t('completion.modes'), render: (_, row) => row.modes.join(' · ') },
            { title: t('ui.actions'), render: (_, row) => <div className="formal-toolbar">
              <Link to={'/ai-research/new?workflow=' + row.id}>{tn('nav.aiNew')}</Link>
              {admin && !row.nodes && !row.graph && row.id !== workflows.data?.active && <Popconfirm
                title={t('completion.publishWorkflow')}
                onConfirm={() => publish(row.id)}
              ><Button size="small" disabled={publishing}>{t('completion.publishWorkflow')}</Button></Popconfirm>}
            </div> },
          ]} expandable={{ rowExpandable: (row) => !!(row.nodes || row.graph), expandedRowRender: (row) => <>
            <p>{row.nodes?.map((node) => t('workflow.node.' + node)).join(' → ')}</p>
            {row.graph?.map((node) => <p key={node.id}>{node.id} · {t('workflow.node.' + node.kind)} {node.dependencies.join(', ')} {node.prompt}</p>)}
            <pre style={{ whiteSpace: 'pre-wrap' }}>{row.prompt}</pre>
          </> }} />
        </Loadable>
      </Panel>
      {admin && <WorkflowEditor saved={workflows.reload} versions={(workflows.data?.items ?? []).filter((item) => item.nodes || item.graph)} />}
    </Guard>
  </FormalPage>
}

type NewsTopic = { instrument: string; total: number; positive: number; negative: number; mixed: number; unassessed: number }

type TopicArticle = {
  id: string
  content: { title: Record<string, string>; summary: Record<string, string> }
  annotation: { label: string }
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
      ]} />
    </Loadable>
  </Panel>
}

export function NewsTopicsPage() {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const topics = useLoad<{ items: NewsTopic[]; as_of: string }>('news/topics')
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

type Schedule = { days: number; enabled: boolean; utc_minute: number; iso_weekday: number; last_run_at: string | null; next_run_at: string | null }

function scheduleTime(minutes: number) {
  return [Math.floor(minutes / 60), minutes % 60].map((value) => String(value).padStart(2, '0')).join(':')
}

export function TaskSchedulesPage() {
  const { t: tn } = useTranslation('translation')
  const { t, i18n } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const schedules = useLoad<{ items: Schedule[] }>('task-schedules')
  const [saving, setSaving] = useState<number>()
  const [error, setError] = useState(false)
  const title = tn('nav.tasksSchedules')

  const scheduleLabel = (days: number) =>
    days ? t('completion.summary', { days }) : t('completion.fixtureSchedule')

  async function toggle(days: number, enabled: boolean, utcMinute?: number, isoWeekday?: number) {
    setSaving(days)
    setError(false)
    try {
      schedules.setData(await api('task-schedules/' + days, { enabled, utc_minute: utcMinute, iso_weekday: isoWeekday }, undefined, 'PUT'))
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally {
      setSaving(undefined)
    }
  }

  return <FormalPage title={title} desc={t('desc.taskSchedules')} status="live">
    <Guard perm="audit.summary">
      <KpiRow><KpiCard label={tn('tasks.enabled')} value={schedules.data?.items.filter((row) => row.enabled).length ?? '—'} /></KpiRow>
      {error && <Alert type="error" showIcon message={t('completion.scheduleError')} />}
      <Panel title={title} testId="task-schedule-list" extra={<Link to="/tasks">{tn('nav.tasks')}</Link>}>
        <Loadable {...schedules}>
          <Table<Schedule> size="small" rowKey="days" pagination={false} dataSource={schedules.data?.items} columns={[
            { title: tn('tasks.scheduleName'), render: (_, row) => scheduleLabel(row.days) },
            { title: tn('tasks.cron'), render: (_, row) => <Input
              key={row.utc_minute} type="time" defaultValue={scheduleTime(row.utc_minute)}
              aria-label={scheduleLabel(row.days) + ' UTC'}
              disabled={saving !== undefined}
              onBlur={(event) => {
                const [hour, minute] = event.currentTarget.value.split(':').map(Number)
                const time = hour * 60 + minute
                if (Number.isInteger(time) && time !== row.utc_minute) void toggle(row.days, row.enabled, time)
                else event.currentTarget.value = scheduleTime(row.utc_minute)
              }}
            /> },
            { title: t('completion.frequency'), render: (_, row) => <Select
              aria-label={t('completion.frequency') + ' · ' + scheduleLabel(row.days)}
              value={row.iso_weekday} disabled={saving !== undefined}
              onChange={(weekday) => void toggle(row.days, row.enabled, undefined, weekday)}
              options={[
                { value: 0, label: t('completion.daily') },
                ...Array.from({ length: 7 }, (_, index) => ({
                  value: index + 1,
                  label: new Intl.DateTimeFormat(i18n.language, { weekday: 'long', timeZone: 'UTC' })
                    .format(new Date(Date.UTC(2024, 0, index + 1))),
                })),
              ]}
            /> },
            { title: tn('tasks.timezone'), render: () => 'UTC' },
            { title: tn('tasks.missedPolicy'), render: () => tn('tasks.runOnce') },
            { title: tn('tasks.lastRun'), dataIndex: 'last_run_at', render: timestamp },
            { title: tn('tasks.nextRun'), dataIndex: 'next_run_at', render: timestamp },
            { title: tn('tasks.enabled'), render: (_, row) => <Switch
              aria-label={scheduleLabel(row.days)}
              checked={row.enabled} loading={saving === row.days} disabled={saving !== undefined}
              onChange={(enabled) => void toggle(row.days, enabled)}
            /> },
          ]} />
        </Loadable>
      </Panel>
    </Guard>
  </FormalPage>
}

function timestamp(value: string | null) {
  return value ? new Date(value).toLocaleString() : '—'
}

type Backup = { release_id: string; source_revision: string; target_revision: string; backup_manifest_sha256: string; applied_at: string }

function ApplicationBackups() {
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const backups = useLoad<{ enabled: boolean; items: { id: string }[] }>('maintenance/application-backups')
  const [id, setId] = useState('')
  const [busy, setBusy] = useState(false)
  const [created, setCreated] = useState(false)
  const [restored, setRestored] = useState<{ database: string; workspace_count: number; task_count: number }>()
  const [failed, setFailed] = useState(false)
  const endpoint = 'maintenance/application-backups'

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

  if (!backups.data?.enabled) return null

  return <Panel title={t('appBackup.title')} testId="application-backup">
    <div className="formal-toolbar">
      <Popconfirm title={t('appBackup.createConfirm')} onConfirm={() => void run('create')}>
        <Button disabled={busy}>{t('appBackup.create')}</Button>
      </Popconfirm>
      <Select value={id || undefined} onChange={setId} disabled={busy} style={{ minWidth: 300 }}
        aria-label={t('appBackup.select')} placeholder={t('appBackup.select')}
        options={backups.data.items.map((item) => ({ label: item.id, value: item.id }))} />
      <Popconfirm title={t('appBackup.restoreConfirm')} onConfirm={() => void run('restore')}>
        <Button disabled={!id || busy || backups.loading}>{t('appBackup.restore')}</Button>
      </Popconfirm>
    </div>
    {created && <Alert type="success" showIcon message={t('appBackup.created')} />}
    {restored && <Alert type="success" showIcon message={t('appBackup.restored', restored)} />}
    {failed && <Alert type="error" showIcon message={t('appBackup.failed')} />}
  </Panel>
}

export function SettingsBackupsPage() {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const rehearsals = useLoad<{ enabled: boolean; items: { id: string }[] }>('maintenance/backup-rehearsals')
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
  const backups = useLoad<{ items: Backup[] }>('maintenance/backups')
  const title = tn('nav.settingsBackups')
  return <FormalPage title={title} desc={t('desc.settingsBackups')} status="live">
    <Guard perm="members.manage">
      <ApplicationBackups />
      <Alert type="info" showIcon message={t('completion.backupScope')} />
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
          </div> : <Alert type="info" showIcon message={t('backup.disabled')} />}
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
            { title: t('completion.appliedAt'), dataIndex: 'applied_at', render: timestamp },
          ]} />
        </Loadable>
      </Panel>
    </Guard>
  </FormalPage>
}

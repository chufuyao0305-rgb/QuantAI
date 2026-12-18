import { useEffect, useState } from 'react'
import { Alert, Button, Input, Popconfirm, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { Loadable, Panel, useLoad } from '../../kit'
import { displayNodes, GraphNode, Workflow, WorkflowEditor, workflowLabel, workflowNodeCount } from './workflow-editor'

function isBuiltin(row: Workflow) {
  return !row.nodes && !row.graph
}

export function WorkflowsPage({ admin = false }: { admin?: boolean }) {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const workflows = useLoad<{ items: Workflow[]; active: string }>(
    'analysis-workflows',
    admin ? 'models.manage' : 'models.read',
  )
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
  return (
    <FormalPage title={title} desc={t(admin ? 'desc.aiAdminWorkflows' : 'desc.aiWorkflows')} status="live">
      <Guard perm={admin ? 'models.manage' : 'models.read'}>
        {admin && <Alert type="info" showIcon message={t('completion.workflowFrozen')} />}
        {error && <Alert type="error" showIcon message={t('completion.publishError')} />}
        {workflows.error ? (
          <Loadable {...workflows}>
            <></>
          </Loadable>
        ) : workflows.loading && !workflows.data ? (
          <div className="formal-loading">
            <span className="qa-dim">…</span>
          </div>
        ) : (
          <div
            className="qa-split"
            data-testid="workflow-catalog"
            style={{ display: 'grid', gridTemplateColumns: '320px minmax(0, 1fr)', gap: 12 }}
          >
            <Panel title={t('workflow.catalog')} flush>
              <div style={{ padding: 8 }}>
                {items.map((row) => {
                  const active = selected?.id === row.id
                  return (
                    <button
                      key={row.id}
                      type="button"
                      className={'qa-list-item' + (active ? ' active' : '')}
                      data-testid={'workflow-item-' + row.id}
                      onClick={() => {
                        setSelectedId(row.id)
                        setSeed(null)
                      }}
                    >
                      <div className="qa-flex-between">
                        <span style={{ fontWeight: 600 }}>{workflowLabel(row)}</span>
                        {row.id === activeId && <Tag color="success">{t('completion.activeWorkflow')}</Tag>}
                      </div>
                      <div className="qa-dim" style={{ fontSize: 10.5, marginTop: 3 }}>
                        {row.id} · v{row.version} · {workflowNodeCount(row)} {t('workflow.nodeCount')}
                        {row.modes?.includes('deepseek_live') ? ' · LIVE' : ''}
                      </div>
                    </button>
                  )
                })}
              </div>
            </Panel>

            {selected ? (
              <div className="qa-col">
                <Panel
                  title={workflowLabel(selected) + ' · v' + selected.version}
                  testId="workflow-detail"
                  extra={
                    <div className="formal-toolbar">
                      {selected.id === activeId && <Tag color="success">{t('completion.activeWorkflow')}</Tag>}
                      <Link to={'/ai-research/new?workflow=' + selected.id}>{tn('nav.aiNew')}</Link>
                      {admin && isBuiltin(selected) && selected.id !== activeId && (
                        <Popconfirm title={t('completion.publishWorkflow')} onConfirm={() => void publishDefault(selected.id)}>
                          <Button size="small" disabled={publishing}>
                            {t('completion.publishWorkflow')}
                          </Button>
                        </Popconfirm>
                      )}
                      {admin && (
                        <Button size="small" onClick={() => setSeed({ ...selected })}>
                          {t('workflow.forkVersion')}
                        </Button>
                      )}
                    </div>
                  }
                >
                  <div className="qa-dim">
                    {t('completion.engine')}: {selected.engine}
                    {' · '}
                    {t('completion.modes')}: {selected.modes.join(' · ')}
                  </div>
                  {isBuiltin(selected) && <Alert className="qa-mt12" type="info" showIcon message={t('workflow.builtinReadonly')} />}
                </Panel>

                <Panel title={t('workflow.nodes')} flush>
                  <Table<GraphNode>
                    size="small"
                    rowKey="id"
                    pagination={false}
                    dataSource={nodes}
                    locale={{ emptyText: t('workflow.noNodes') }}
                    columns={[
                      { title: '#', width: 46, render: (_, __, index) => index + 1 },
                      { title: t('ui.id'), dataIndex: 'id' },
                      { title: t('workflow.nodeType'), render: (_, row) => t('workflow.node.' + row.kind) },
                      { title: t('workflow.dependencies'), render: (_, row) => row.dependencies.join(', ') || '—' },
                    ]}
                  />
                  {nodes
                    .filter((node) => node.kind === 'prompt' && node.prompt)
                    .map((node) => (
                      <div key={node.id} className="qa-panel-body">
                        <div className="qa-dim qa-mb8">
                          {t('workflow.prompt')} · {node.id}
                        </div>
                        <Input.TextArea readOnly rows={8} value={node.prompt ?? ''} aria-label={t('workflow.prompt') + ' ' + node.id} />
                      </div>
                    ))}
                  {!nodes.length && selected.prompt && (
                    <div className="qa-panel-body">
                      <div className="qa-dim qa-mb8">{t('workflow.prompt')}</div>
                      <Input.TextArea readOnly rows={8} value={selected.prompt} aria-label={t('workflow.prompt')} />
                    </div>
                  )}
                </Panel>

                {admin && <WorkflowEditor versions={editableVersions} seed={seed} onPublished={acceptPublished} />}
              </div>
            ) : null}
          </div>
        )}
      </Guard>
    </FormalPage>
  )
}

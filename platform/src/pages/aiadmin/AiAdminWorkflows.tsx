import { useMemo, useState } from 'react'
import { Alert, Button, Form, Input, Modal, Switch, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createWorkflowVersion } from '@/mock/api'
import type { Workflow, WorkflowNode } from '@/mock/types'
import {
  AsyncBoundary,
  FieldGrid,
  Mono,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtUsd, pickName } from '@/utils/format'

export default function AiAdminWorkflows() {
  const { t } = useTranslation()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const [selectedId, setSelectedId] = useState<string>('')
  const [publishOpen, setPublishOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const workflows = db.workflows
  const selected: Workflow | undefined = useMemo(
    () => workflows.find((w) => w.id === selectedId) ?? workflows[0],
    [workflows, selectedId],
  )

  const submitPublish = async () => {
    if (!selected) return
    const values = await form.validateFields()
    setBusy(true)
    try {
      const version = await createWorkflowVersion(selected.id, {
        descriptionZh: values.descriptionZh,
        descriptionEn: values.descriptionEn,
        publish: values.publish,
      })
      message.success(`${t('common.version')} v${version}`)
      setPublishOpen(false)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const nodeColumns: ColumnsType<WorkflowNode> = [
    { title: '#', width: 46, render: (_v, _r, index) => <span className="qa-dim qa-mono">{index + 1}</span> },
    {
      title: t('aiAdmin.nodeList'),
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{pickName(row, locale)}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.key}</Mono>
          </div>
        </div>
      ),
    },
    { title: t('common.type'), width: 150, render: (_v, row) => <Tag bordered={false}>{row.capability}</Tag> },
    {
      title: t('common.actions'),
      width: 240,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 3, flexWrap: 'wrap' }}>
          {row.tools.map((tool) => (
            <Tag key={tool} bordered={false} className="qa-mini-tag">
              {tool}
            </Tag>
          ))}
        </div>
      ),
    },
    { title: t('aiAdmin.costLimit'), width: 100, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtUsd(row.estCostUsd)}</span> },
  ]

  return (
    <>
      <PageHeader
        title={`${t('aiAdmin.title')} · ${t('aiAdmin.workflows')}`}
        desc={t('aiAdmin.desc')}
        actions={
          <Button
            size="small"
            icon={<PlusOutlined />}
            disabled={!canRun}
            onClick={() => {
              if (!selected) return
              form.setFieldsValue({
                descriptionZh: selected.descriptionZh,
                descriptionEn: selected.descriptionEn,
                publish: false,
              })
              setPublishOpen(true)
            }}
            data-testid="button-publish-workflow"
          >
            {t('aiAdmin.publish')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-split" style={{ display: 'grid', gridTemplateColumns: '320px minmax(0, 1fr)', gap: 12 }}>
            <Panel title={t('aiAdmin.workflows')} flush>
              <div style={{ padding: 8 }}>
                {workflows.map((w) => {
                  const active = selected?.id === w.id
                  return (
                    <button
                      key={w.id}
                      type="button"
                      className={`qa-list-item${active ? ' active' : ''}`}
                      onClick={() => setSelectedId(w.id)}
                      data-testid={`workflow-item-${w.id}`}
                    >
                      <div className="qa-flex-between">
                        <span style={{ fontWeight: 600 }}>{pickName(w, locale)}</span>
                        <StatusTag
                          status={w.published ? 'published' : 'draft'}
                          text={w.published ? t('common.enabled') : t('common.disabled')}
                        />
                      </div>
                      <div className="qa-dim" style={{ fontSize: 10.5, marginTop: 3 }}>
                        {w.id} · v{w.version} · {w.nodes.length} {t('aiAdmin.nodeList')}
                      </div>
                    </button>
                  )
                })}
              </div>
            </Panel>

            {selected ? (
              <div className="qa-col">
                <Panel
                  title={`${pickName(selected, locale)} · v${selected.version}`}
                  extra={
                    <>
                      <StatusTag
                        status={selected.published ? 'published' : 'draft'}
                        text={selected.published ? t('common.enabled') : t('common.disabled')}
                      />
                      <Button
                        size="small"
                        disabled={!canRun}
                        onClick={() => {
                          form.setFieldsValue({
                            descriptionZh: selected.descriptionZh,
                            descriptionEn: selected.descriptionEn,
                            publish: true,
                          })
                          setPublishOpen(true)
                        }}
                      >
                        {t('aiAdmin.publish')}
                      </Button>
                    </>
                  }
                >
                  <FieldGrid
                    items={[
                      { label: t('common.description'), value: locale === 'zh-CN' ? selected.descriptionZh : selected.descriptionEn },
                      { label: t('aiAdmin.costLimit'), value: <Mono>{fmtUsd(selected.costLimitUsd)}</Mono> },
                      { label: t('common.owner'), value: selected.createdBy },
                      { label: t('common.createdAt'), value: fmtDateTime(selected.createdAt, locale) },
                    ]}
                  />
                  <Alert
                    type="info"
                    showIcon
                    style={{ marginTop: 10 }}
                    message={t('common.estimateOnly')}
                    description={t('common.unsupported')}
                  />
                </Panel>

                <Panel title={t('aiAdmin.nodeList')} flush>
                  <DataTable rowKey="key" columns={nodeColumns} dataSource={selected.nodes} pagination={false} testId="table-workflow-nodes" />
                </Panel>
              </div>
            ) : null}
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={publishOpen}
        title={`${t('aiAdmin.publish')} · ${selected ? pickName(selected, locale) : ''}`}
        onCancel={() => setPublishOpen(false)}
        onOk={submitPublish}
        confirmLoading={busy}
        okText={t('common.save')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item name="descriptionZh" label={`${t('common.description')} (中文)`} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input.TextArea rows={3} maxLength={200} showCount />
          </Form.Item>
          <Form.Item name="descriptionEn" label={`${t('common.description')} (EN)`} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input.TextArea rows={3} maxLength={200} showCount />
          </Form.Item>
          <Form.Item name="publish" label={t('common.enabled')} valuePropName="checked" extra={t('common.unsupported')}>
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

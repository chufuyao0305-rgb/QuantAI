import { useState } from 'react'
import { Button, Form, Input, Modal, Select, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { ApiOutlined, PlusOutlined, SyncOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAppStore } from '@/store/app'
import { createDataSource, testDataSource, triggerSync } from '@/mock/api'
import type { DataSource } from '@/mock/types'
import {
  AsyncBoundary,
  FieldGrid,
  KpiCard,
  Mono,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

const TYPE_LABEL: Record<DataSource['type'], string> = {
  market: 'market',
  fundamental: 'fundamental',
  news: 'news',
  calendar: 'calendar',
}

export default function DataSources() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const statusText = (status: DataSource['status']) =>
    status === 'connected' ? t('data.connected') : status === 'degraded' ? t('data.degraded') : t('data.disabled')

  const submit = async () => {
    const values = await form.validateFields()
    setBusy(true)
    try {
      const id = await createDataSource(values)
      message.success(`${t('common.success')} · ${id}`)
      setOpen(false)
      form.resetFields()
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<DataSource> = [
    {
      title: t('data.sourceName'),
      width: 230,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.name}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono> · {row.type}
          </div>
        </div>
      ),
    },
    { title: t('data.provider'), width: 120, dataIndex: 'provider' },
    {
      title: t('data.capability'),
      width: 200,
      render: (_v, row) => (
        <span className="qa-small qa-muted">{locale === 'zh-CN' ? row.coverageZh : row.coverageEn}</span>
      ),
    },
    {
      title: t('data.status'),
      width: 90,
      render: (_v, row) => <StatusTag status={row.status} text={statusText(row.status)} />,
    },
    { title: t('data.license'), width: 190, render: (_v, row) => <span className="qa-small">{row.license}</span> },
    { title: t('data.rateLimit'), width: 130, render: (_v, row) => <Mono>{row.rateLimit}</Mono> },
    { title: t('data.lastSync'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.lastSyncAt, locale)}</span> },
    { title: t('data.credentials'), width: 200, render: (_v, row) => <span className="qa-small qa-dim"><Mono>{row.credentialRef}</Mono></span> },
    {
      title: t('common.actions'),
      width: 220,
      fixed: 'right',
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 2 }}>
          <Button
            size="small"
            type="link"
            icon={<ApiOutlined />}
            disabled={!canRun}
            onClick={async () => {
              try {
                const result = await testDataSource(row.id)
                message.success(`${t('data.sourceTestOk')} · ${result.latencyMs}ms`)
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
            data-testid={`button-test-source-${row.id}`}
          >
            {t('data.testSource')}
          </Button>
          <Button
            size="small"
            type="link"
            icon={<SyncOutlined />}
            disabled={!canRun}
            onClick={async () => {
              try {
                const result = await triggerSync(row.id, row.coverageZh)
                message.success(`${t('data.syncStarted')} · ${result.taskId}`)
                navigate(`/tasks/${result.taskId}`)
              } catch (error) {
                message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
              }
            }}
            data-testid={`button-sync-source-${row.id}`}
          >
            {t('data.triggerSync')}
          </Button>
        </div>
      ),
    },
  ]

  const connected = db.dataSources.filter((s) => s.status === 'connected').length
  const degraded = db.dataSources.filter((s) => s.status === 'degraded').length
  const totalGaps = db.dataSyncs.reduce((s, d) => s + d.gaps, 0)

  return (
    <>
      <PageHeader
        title={t('data.title')}
        desc={t('data.desc')}
        actions={
          <>
            <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-source">
              {t('data.newSource')}
            </Button>
            <Button size="small" onClick={() => navigate('/data/syncs')}>
              {t('data.syncs')}
            </Button>
            <Button size="small" onClick={() => navigate('/data/snapshots')}>
              {t('data.snapshots')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('data.sources')} value={db.dataSources.length} foot={`${connected} ${t('data.connected')}`} />
              <KpiCard label={t('data.degraded')} value={degraded} tone={degraded > 0 ? 'down' : 'flat'} foot={t('data.status')} />
              <KpiCard label={t('data.gaps')} value={totalGaps} tone={totalGaps > 0 ? 'down' : 'flat'} foot={t('data.partialHint')} />
              <KpiCard label={t('data.snapshots')} value={db.snapshots.length} foot={`${db.dictionary.length} ${t('data.dictionary')}`} />
            </div>

            <Panel title={t('data.sources')} flush extra={<span className="qa-dim qa-small">{t('data.sourceTestOk')}</span>}>
              <DataTable rowKey="id" columns={columns} dataSource={db.dataSources} testId="table-data-sources" />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={t('data.license')}>
                <FieldGrid
                  items={[
                    { label: t('data.capability'), value: `${db.dataSources.filter((s) => s.type === 'market').length} market` },
                    { label: t('data.provider'), value: [...new Set(db.dataSources.map((s) => s.provider))].join(' · ') },
                    { label: t('data.status'), value: `${connected} / ${db.dataSources.length}` },
                    { label: t('data.credentials'), value: t('common.notConfigured') },
                  ]}
                />
              </Panel>
              <Panel title={t('data.syncs')} flush extra={<Button size="small" type="link" onClick={() => navigate('/data/syncs')}>{t('common.detail')}</Button>}>
                <DataTable
                  rowKey="id"
                  pagination={false}
                  testId="table-sync-preview"
                  columns={[
                    { title: t('data.syncTable'), render: (_v, row) => <span className="qa-small qa-clamp2">{row.table}</span> },
                    { title: t('data.status'), width: 90, render: (_v, row) => <StatusTag status={row.status} text={t(`runStatus.${row.status}` as never)} /> },
                    { title: t('data.gaps'), width: 70, align: 'right', render: (_v, row) => <span className={row.gaps > 0 ? 'down qa-mono' : 'qa-mono'}>{row.gaps}</span> },
                  ]}
                  dataSource={db.dataSyncs.slice(0, 5)}
                />
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('data.newSource')}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical" initialValues={{ type: 'market', license: '内部研究用途', rateLimit: '60/min' }}>
          <Form.Item name="name" label={t('data.sourceName')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-source-name" />
          </Form.Item>
          <Form.Item name="type" label={t('data.capability')}>
            <Select
              options={Object.keys(TYPE_LABEL).map((k) => ({ value: k, label: TYPE_LABEL[k as DataSource['type']] }))}
            />
          </Form.Item>
          <Form.Item name="provider" label={t('data.provider')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input />
          </Form.Item>
          <Form.Item name="license" label={t('data.license')}>
            <Input />
          </Form.Item>
          <Form.Item name="rateLimit" label={t('data.rateLimit')}>
            <Input placeholder="60/min" />
          </Form.Item>
          <div className="qa-small qa-dim">
            {t('data.credentials')}: <Tag bordered={false} className="qa-mini-tag">secret://demo/new-source</Tag>
          </div>
        </Form>
      </Modal>
    </>
  )
}

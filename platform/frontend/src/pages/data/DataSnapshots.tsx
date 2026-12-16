import { useState } from 'react'
import { Button, Form, Input, Modal, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createSnapshot } from '@/mock/api'
import type { DictionaryEntry, Snapshot } from '@/mock/types'
import {
  AsyncBoundary,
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
import { fmtDateTime, fmtInt, fmtNum } from '@/utils/format'

export default function DataSnapshots() {
  const { t } = useTranslation()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()

  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const submit = async () => {
    const values = await form.validateFields()
    setBusy(true)
    try {
      const id = await createSnapshot(values.name)
      message.success(`${t('common.success')} · ${id}`)
      setOpen(false)
      form.resetFields()
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const snapshotColumns: ColumnsType<Snapshot> = [
    {
      title: t('data.snapshotName'),
      width: 240,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.name}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono>
          </div>
        </div>
      ),
    },
    { title: t('data.asOf'), width: 110, render: (_v, row) => <span className="qa-small">{row.asOf}</span> },
    { title: t('data.snapshotRows'), width: 110, align: 'right', render: (_v, row) => <span className="qa-mono">{fmtInt(row.rows)}</span> },
    {
      title: t('data.snapshotQuality'),
      width: 130,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 6 }}>
          <div className="qa-bar" style={{ width: 70 }}>
            <div className="qa-bar-used" style={{ width: `${Math.min(100, row.quality)}%` }} />
          </div>
          <span className="qa-mono qa-small">{fmtNum(row.quality, 1)}</span>
        </div>
      ),
    },
    { title: t('common.hash'), width: 200, render: (_v, row) => <span className="qa-small qa-dim"><Mono>{row.hash}</Mono></span> },
    { title: t('common.createdAt'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
    {
      title: t('common.status'),
      width: 100,
      render: (_v, row) => <StatusTag status={row.status} text={row.status === 'ready' ? t('data.pass') : t('common.loading')} />,
    },
  ]

  const dictColumns: ColumnsType<DictionaryEntry> = [
    { title: t('data.field'), width: 150, render: (_v, row) => <Mono>{row.field}</Mono> },
    {
      title: t('data.label'),
      width: 180,
      render: (_v, row) => <span className="qa-small">{locale === 'zh-CN' ? row.labelZh : row.labelEn}</span>,
    },
    { title: t('data.type'), width: 100, render: (_v, row) => <Tag bordered={false} className="qa-mini-tag">{row.type}</Tag> },
    { title: t('data.unit'), width: 80, render: (_v, row) => row.unit || '—' },
    { title: t('common.source'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{row.source}</span> },
    { title: t('data.noteZh'), render: (_v, row) => <span className="qa-small qa-muted">{row.noteZh}</span> },
  ]

  const avgQuality = db.snapshots.length
    ? db.snapshots.reduce((s, x) => s + x.quality, 0) / db.snapshots.length
    : 0

  return (
    <>
      <PageHeader
        title={`${t('data.title')} · ${t('data.snapshots')}`}
        desc={t('data.desc')}
        actions={
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-snapshot">
            {t('data.createSnapshot')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('data.snapshots')} value={db.snapshots.length} foot={`${db.snapshots.filter((s) => s.status === 'ready').length} ready`} />
              <KpiCard label={t('data.snapshotQuality')} value={fmtNum(avgQuality, 1)} foot={t('data.qualityChecks')} />
              <KpiCard label={t('data.snapshotRows')} value={fmtInt(db.snapshots.reduce((s, x) => s + x.rows, 0))} foot={t('common.rows')} />
              <KpiCard label={t('data.dictionary')} value={db.dictionary.length} foot={t('data.field')} />
            </div>

            <Panel title={t('data.snapshots')} flush extra={<span className="qa-dim qa-small">{t('data.asOf')}</span>}>
              <DataTable rowKey="id" columns={snapshotColumns} dataSource={db.snapshots} testId="table-snapshots" pagination={false} />
            </Panel>

            <Panel title={t('data.dictionary')} flush extra={<span className="qa-dim qa-small">{t('data.noteZh')}</span>}>
              <DataTable rowKey="field" columns={dictColumns} dataSource={db.dictionary} testId="table-dictionary" />
            </Panel>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={open}
        title={t('data.createSnapshot')}
        onCancel={() => setOpen(false)}
        onOk={submit}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item name="name" label={t('data.snapshotName')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input placeholder="2026-12-13 快照" data-testid="input-snapshot-name" />
          </Form.Item>
          <div className="qa-small qa-muted">
            快照为只读指纹（hash），生成后不可修改；历史数据集引用旧快照不会随新快照变化。
          </div>
        </Form>
      </Modal>
    </>
  )
}

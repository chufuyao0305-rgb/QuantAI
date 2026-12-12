import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Form, Input, Modal, Select, Switch, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createAlertRule, testAlertRule, toggleAlertRule } from '@/mock/api'
import type { AlertRule } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

export default function AlertRules() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const typeOptions = [
    { value: 'price', label: t('alerts.price') },
    { value: 'quality', label: t('alerts.quality') },
    { value: 'task', label: t('alerts.task') },
    { value: 'risk', label: t('alerts.risk') },
    { value: 'calendar', label: t('alerts.calendar') },
  ]

  const submit = async () => {
    const values = await form.validateFields()
    setBusy(true)
    try {
      await createAlertRule({
        name: values.name,
        type: values.type,
        scope: values.scope,
        threshold: values.threshold,
        channels: values.channels,
        enabled: false,
        silentWindow: values.silentWindow ?? '无',
      })
      message.success(t('common.success'))
      setOpen(false)
      form.resetFields()
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const columns: ColumnsType<AlertRule> = [
    {
      title: t('alerts.ruleName'),
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{row.name}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>{row.id} · {row.scope}</div>
        </div>
      ),
    },
    { title: t('alerts.ruleType'), width: 100, render: (_v, row) => <Tag bordered={false}>{typeOptions.find((o) => o.value === row.type)?.label ?? row.type}</Tag> },
    { title: t('alerts.threshold'), width: 170, render: (_v, row) => <span className="qa-code">{row.threshold}</span> },
    {
      title: t('alerts.channels'),
      width: 170,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 3 }}>
          {row.channels.map((c) => (
            <Tag key={c} bordered={false} className="qa-mini-tag">
              {c === 'inapp' ? t('alerts.inapp') : c === 'email' ? t('alerts.email') : t('alerts.wecom')}
            </Tag>
          ))}
        </div>
      ),
    },
    { title: t('alerts.silentWindow'), width: 130, dataIndex: 'silentWindow' },
    {
      title: t('alerts.lastTest'),
      width: 230,
      render: (_v, row) => (
        <span className="qa-small qa-dim">
          {row.lastTestResult ? `${row.lastTestResult}` : '—'}
        </span>
      ),
    },
    {
      title: t('common.enabled'),
      width: 90,
      render: (_v, row) => (
        <Switch
          size="small"
          checked={row.enabled}
          disabled={!canRun}
          onChange={async (checked) => {
            try {
              await toggleAlertRule(row.id, checked)
              message.success(checked ? t('common.enabled') : t('common.disabled'))
            } catch (error) {
              message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
            }
          }}
          data-testid={`switch-rule-${row.id}`}
        />
      ),
    },
    {
      title: t('common.actions'),
      width: 120,
      render: (_v, row) => (
        <Button
          size="small"
          type="link"
          disabled={!canRun}
          onClick={async () => {
            try {
              const result = await testAlertRule(row.id)
              message.success(`${t('alerts.testDone')}: ${result}`)
            } catch (error) {
              message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
            }
          }}
          data-testid={`button-test-rule-${row.id}`}
        >
          {t('alerts.testRule')}
        </Button>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('alerts.title')} · ${t('alerts.rules')}`}
        desc={t('alerts.desc')}
        actions={
          <>
            <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setOpen(true)} data-testid="button-new-rule">
              {t('alerts.newRule')}
            </Button>
            <Button size="small" onClick={() => navigate('/alerts/history')}>
              {t('alerts.history')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('alerts.rules')} flush extra={<span className="qa-dim qa-small">{t('alerts.testHint')}</span>}>
              <DataTable rowKey="id" columns={columns} dataSource={db.alertRules} testId="table-alert-rules" pagination={false} />
            </Panel>
            <div className="qa-grid-2">
              <Panel title={t('common.hint')}>
                <ul className="qa-small qa-muted" style={{ margin: 0, paddingLeft: 16, lineHeight: 1.9 }}>
                  <li>{t('alerts.enableHint')}</li>
                  <li>{t('alerts.testHint')}</li>
                  <li>外发渠道（邮件/企业微信）需单独启用授权渠道</li>
                </ul>
              </Panel>
              <Panel title={t('alerts.history')} flush extra={<Button size="small" type="link" onClick={() => navigate('/alerts/history')}>{t('common.detail')}</Button>}>
                <DataTable
                  rowKey="id"
                  pagination={false}
                  testId="table-alert-preview"
                  columns={[
                    { title: t('alerts.triggeredAt'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.triggeredAt, locale)}</span> },
                    { title: t('alerts.ruleName'), render: (_v, row) => <span className="qa-small">{row.ruleName}</span> },
                    { title: t('common.status'), width: 90, render: (_v, row) => <StatusTag status={row.ack ? 'succeeded' : 'running'} text={row.ack ? t('alerts.acked') : t('alerts.unread')} /> },
                  ]}
                  dataSource={db.alerts.slice(0, 4)}
                />
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal open={open} title={t('alerts.newRule')} onCancel={() => setOpen(false)} onOk={submit} confirmLoading={busy} okText={t('common.create')} cancelText={t('common.cancel')} destroyOnClose>
        <Form form={form} layout="vertical" initialValues={{ type: 'price', channels: ['inapp'], silentWindow: '无' }}>
          <Form.Item name="name" label={t('alerts.ruleName')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-rule-name" />
          </Form.Item>
          <Form.Item name="type" label={t('alerts.ruleType')}>
            <Select options={typeOptions} />
          </Form.Item>
          <Form.Item name="scope" label={t('common.scope')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input placeholder="wl-core / pf-1 / 全部数据源" />
          </Form.Item>
          <Form.Item name="threshold" label={t('alerts.threshold')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input placeholder="|涨跌| ≥ 5%" data-testid="input-rule-threshold" />
          </Form.Item>
          <Form.Item name="channels" label={t('alerts.channels')}>
            <Select
              mode="multiple"
              options={[
                { value: 'inapp', label: t('alerts.inapp') },
                { value: 'email', label: t('alerts.email') },
                { value: 'wecom', label: t('alerts.wecom') },
              ]}
            />
          </Form.Item>
          <Form.Item name="silentWindow" label={t('alerts.silentWindow')}>
            <Input />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

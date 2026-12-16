import { useState } from 'react'
import { Alert, Button, Form, Input, Modal, Select, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { updateMemberRole } from '@/mock/api'
import type { Member, Role } from '@/mock/types'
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
import { fmtDateTime, pickName } from '@/utils/format'

export default function SettingsMembers() {
  const { t } = useTranslation()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const currentUserId = useAppStore((s) => s.currentUserId)
  const mutate = useAppStore((s) => s.mutate)
  const load = usePageLoad()
  const { canRun, role } = usePermission()

  const [inviteOpen, setInviteOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form] = Form.useForm()

  const submitInvite = async () => {
    const values = await form.validateFields()
    setBusy(true)
    try {
      mutate((draft) => {
        const seq = draft.members.length + 1
        const member: Member = {
          id: `u-new-${seq}`,
          name: values.name,
          email: values.email,
          roleId: values.roleId,
          workspace: values.workspace ?? '主工作区',
          status: 'invited',
          lastActiveAt: new Date().toISOString(),
        }
        draft.members.push(member)
        draft.audit.unshift({
          id: `aud-invite-${seq}`,
          at: new Date().toISOString(),
          actor: currentUserId,
          action: 'member.invite',
          target: member.id,
          result: 'success',
          detailZh: '创建待激活成员记录（原型阶段未发送邮件）',
        })
      })
      message.success(t('settings.inviteHint'))
      setInviteOpen(false)
      form.resetFields()
    } finally {
      setBusy(false)
    }
  }

  const roleColumns: ColumnsType<Role> = [
    {
      title: t('settings.role'),
      width: 180,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{pickName(row, locale)}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono>
          </div>
        </div>
      ),
    },
    {
      title: t('common.scope'),
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 3, flexWrap: 'wrap' }}>
          {row.permissions.map((p) => (
            <Tag key={p} bordered={false} className="qa-mini-tag">
              {p}
            </Tag>
          ))}
        </div>
      ),
    },
    {
      title: t('common.status'),
      width: 110,
      render: (_v, row) => (
        <StatusTag status={row.readOnly ? 'archived' : 'active'} text={row.readOnly ? t('common.readOnlyTitle') : t('common.yes')} />
      ),
    },
  ]

  const memberColumns: ColumnsType<Member> = [
    {
      title: t('settings.memberName'),
      width: 220,
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>
            {row.name}
            {row.id === currentUserId ? <Tag bordered={false} className="qa-mini-tag" style={{ marginLeft: 6 }}>{locale === 'zh-CN' ? '当前' : 'you'}</Tag> : null}
          </div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            <Mono>{row.id}</Mono>
          </div>
        </div>
      ),
    },
    { title: t('settings.email'), width: 210, render: (_v, row) => <span className="qa-small qa-muted">{row.email}</span> },
    {
      title: t('settings.role'),
      width: 220,
      render: (_v, row) => (
        <Select
          size="small"
          style={{ width: 180 }}
          value={row.roleId}
          disabled={!canRun}
          onChange={async (value) => {
            try {
              await updateMemberRole(row.id, value)
              message.success(t('common.success'))
            } catch (error) {
              message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
            }
          }}
          options={db.roles.map((r) => ({ value: r.id, label: pickName(r, locale) }))}
          data-testid={`select-role-${row.id}`}
        />
      ),
    },
    { title: t('settings.workspace'), width: 130, render: (_v, row) => <span className="qa-small">{row.workspace}</span> },
    {
      title: t('settings.status'),
      width: 140,
      render: (_v, row) => (
        <StatusTag
          status={row.status}
          text={row.status === 'active' ? t('settings.active') : row.status === 'invited' ? t('settings.invited') : t('settings.disabledMember')}
        />
      ),
    },
    { title: t('settings.lastActive'), width: 160, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.lastActiveAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 130,
      render: (_v, row) => (
        <Button
          size="small"
          type="link"
          disabled={!canRun || row.id === currentUserId}
          onClick={() => {
            mutate((draft) => {
              const m = draft.members.find((x) => x.id === row.id)
              if (m) m.status = m.status === 'disabled' ? 'active' : 'disabled'
            })
            message.success(t('common.success'))
          }}
        >
          {row.status === 'disabled' ? t('common.enabled') : t('common.disabled')}
        </Button>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={t('settings.title')}
        desc={t('settings.desc')}
        actions={
          <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setInviteOpen(true)} data-testid="button-invite-member">
            {t('settings.invite')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <div className="qa-kpi-row">
              <KpiCard label={t('settings.members')} value={db.members.length} foot={`${db.roles.length} ${t('settings.role')}`} />
              <KpiCard label={t('settings.active')} value={db.members.filter((m) => m.status === 'active').length} foot={t('settings.status')} />
              <KpiCard label={t('settings.invited')} value={db.members.filter((m) => m.status === 'invited').length} foot={t('settings.inviteHint')} />
              <KpiCard label={t('common.readOnlyTitle')} value={db.roles.filter((r) => r.readOnly).length} foot={t('settings.role')} />
            </div>

            <Alert type="warning" showIcon message={t('settings.inviteHint')} data-testid="alert-invite-hint" />

            <Panel title={t('settings.members')} flush>
              <DataTable rowKey="id" columns={memberColumns} dataSource={db.members} pagination={false} testId="table-members" />
            </Panel>

            <div className="qa-grid-2">
              <Panel title={t('settings.role')} flush>
                <DataTable rowKey="id" columns={roleColumns} dataSource={db.roles} pagination={false} testId="table-roles" />
              </Panel>
              <Panel title={t('common.hint')}>
                <FieldGrid
                  items={[
                    { label: t('common.owner'), value: db.members.find((m) => m.id === currentUserId)?.name ?? '—' },
                    { label: t('settings.role'), value: pickName(role, locale) },
                    { label: t('common.readOnlyTitle'), value: role?.readOnly ? t('common.yes') : t('common.no') },
                    { label: t('common.status'), value: role ? pickName(role, locale) : '—' },
                  ]}
                />
                <ul className="qa-small qa-muted" style={{ margin: '10px 0 0', paddingLeft: 16, lineHeight: 1.9 }}>
                  <li>{t('common.readOnlyHint')}</li>
                  <li>{t('error.selfDemote')}</li>
                  <li>{t('settings.adminOnly')}</li>
                </ul>
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={inviteOpen}
        title={t('settings.invite')}
        onCancel={() => setInviteOpen(false)}
        onOk={submitInvite}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Alert type="info" showIcon message={t('settings.inviteHint')} style={{ marginBottom: 10 }} />
        <Form form={form} layout="vertical" initialValues={{ roleId: 'role-analyst', workspace: '主工作区' }}>
          <Form.Item name="name" label={t('settings.memberName')} rules={[{ required: true, message: t('common.pleaseInput') }]}>
            <Input data-testid="input-member-name" />
          </Form.Item>
          <Form.Item
            name="email"
            label={t('settings.email')}
            rules={[{ required: true, type: 'email', message: t('common.invalid') }]}
          >
            <Input data-testid="input-member-email" />
          </Form.Item>
          <Form.Item name="roleId" label={t('settings.role')}>
            <Select options={db.roles.map((r) => ({ value: r.id, label: pickName(r, locale) }))} />
          </Form.Item>
          <Form.Item name="workspace" label={t('settings.workspace')}>
            <Input />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}

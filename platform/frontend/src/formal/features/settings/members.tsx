import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import type { Person } from '../../context'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Input, Select, Alert, Table, Tag, Popconfirm } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { errorLabel } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 系统管理：成员与角色                                                 */
/* ------------------------------------------------------------------ */
export function SettingsMembersPage() {
  const { api, space, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ workspace_id: string; items: Person[] }>('members', 'members.read')
  const [login, setLogin] = useState('')
  const [createLogin, setCreateLogin] = useState('')
  const [createPassword, setCreatePassword] = useState('')
  const [createRole, setCreateRole] = useState<'admin' | 'researcher' | 'viewer'>('viewer')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const manage = can('members.manage')

  const mismatch = Boolean(data && data.workspace_id !== space)
  const members = data && !mismatch ? data.items : []

  async function act(work: () => Promise<unknown>) {
    setBusy(true)
    setActionError('')
    try {
      await work()
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.settings')} · ${tn('nav.settingsMembers')}`}
      desc={tf('desc.settingsMembers')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="members.read">
        {manage && (
          <Panel title={t('memberCreate')} testId="member-create-panel">
            <p className="qa-dim formal-note formal-inner-note">{t('memberCreateHint')}</p>
            <div className="formal-toolbar">
              <Input
                aria-label={t('account')}
                placeholder={t('account')}
                value={createLogin}
                disabled={busy}
                onChange={(e) => setCreateLogin(e.target.value)}
                style={{ width: 180 }}
              />
              <Input.Password
                aria-label={t('memberPassword')}
                placeholder={t('memberPassword')}
                value={createPassword}
                disabled={busy}
                onChange={(e) => setCreatePassword(e.target.value)}
                style={{ width: 240 }}
              />
              <Select
                style={{ width: 140 }}
                aria-label={t('memberRole')}
                value={createRole}
                disabled={busy}
                onChange={setCreateRole}
                options={['admin', 'researcher', 'viewer'].map((role) => ({ value: role, label: t(role) }))}
              />
              <Button
                type="primary"
                disabled={busy || !createLogin.trim() || createPassword.length < 12}
                onClick={() =>
                  void act(async () => {
                    await api('users', {
                      login: createLogin.trim(),
                      password: createPassword,
                      role: createRole,
                    })
                    setCreateLogin('')
                    setCreatePassword('')
                    setCreateRole('viewer')
                  })
                }
              >
                {t('memberCreate')}
              </Button>
            </div>
          </Panel>
        )}
        {manage && (
          <Panel title={t('memberAdd')} testId="member-add-panel">
            <div className="formal-toolbar">
              <Input
                aria-label={t('memberLogin')}
                placeholder={t('memberLogin')}
                value={login}
                disabled={busy}
                onChange={(e) => setLogin(e.target.value)}
                style={{ width: 240 }}
              />
              <Button
                type="primary"
                disabled={busy || !login.trim()}
                onClick={() =>
                  void act(async () => {
                    await api('members', { login: login.trim(), role: 'viewer' })
                    setLogin('')
                  })
                }
              >
                {t('memberAdd')}
              </Button>
            </div>
          </Panel>
        )}
        <Panel title={tf('ui.membersTitle')} flush testId="members-panel">
          <p className="qa-dim formal-note formal-inner-note">{tf('ui.membersHint')}</p>
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-inner-alert" />}
          <Loadable loading={loading} error={mismatch ? 'missing' : error} reload={reload}>
            <Table<Person>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={members}
              pagination={false}
              locale={{ emptyText: tf('ui.empty') }}
              columns={[
                {
                  title: tf('ui.member'),
                  dataIndex: 'login',
                  render: (v: string) => <strong>{v}</strong>,
                },
                {
                  title: tf('ui.role'),
                  width: 200,
                  render: (_v, row) =>
                    manage ? (
                      <Select
                        size="small"
                        style={{ width: 150 }}
                        aria-label={t('memberRole') + ' ' + row.login}
                        value={row.role}
                        disabled={busy}
                        onChange={(role: string) =>
                          void act(() =>
                            api('members/' + row.id + '/role', { role, expected_role: row.role }, undefined, 'PUT'),
                          )
                        }
                        options={['admin', 'researcher', 'viewer'].map((role) => ({ value: role, label: t(role) }))}
                      />
                    ) : (
                      <Tag>{t(row.role)}</Tag>
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 130,
                  render: (_v, row) =>
                    manage ? (
                      <Popconfirm
                        title={t('memberRemoveAsk')}
                        okText={t('memberRemove')}
                        cancelText={t('keepSession')}
                        onConfirm={() => void act(() => api('members/' + row.id, {}, undefined, 'DELETE'))}
                      >
                        <Button size="small" danger disabled={busy}>
                          {t('memberRemove')}
                        </Button>
                      </Popconfirm>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
          {members.length === 50 && <p className="qa-dim formal-note formal-inner-note">{t('more')}</p>}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

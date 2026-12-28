import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Input, Popconfirm, Select, Space, Table, Tag, Typography } from 'antd'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { fmtCnTime } from '../shared'

type Webhook = {
  id: string
  name: string
  channel: 'wecom' | 'feishu' | 'generic'
  url_masked: string
  has_secret: boolean
  enabled: boolean
  last_status: string | null
  last_error: string | null
  last_sent_at: string | null
  created_at: string
}

type Notice = { type: 'success' | 'error'; text: string }

const CHANNELS = ['wecom', 'feishu', 'generic'] as const
const KNOWN_ERRORS = ['WEBHOOK_URL_INVALID', 'WEBHOOK_SSRF_BLOCKED', 'WEBHOOK_LIMIT_EXCEEDED', 'WEBHOOK_INVALID_PAYLOAD', 'WEBHOOK_MISSING']

function ChannelsContent() {
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const list = useLoad<{ items: Webhook[] }>('alert-webhooks', 'alerts.manage')
  const [name, setName] = useState('')
  const [channel, setChannel] = useState<Webhook['channel']>('wecom')
  const [url, setUrl] = useState('')
  const [secret, setSecret] = useState('')
  const [busy, setBusy] = useState('')
  const [notice, setNotice] = useState<Notice>()

  const errorText = (e: unknown) => {
    const code = typeof e === 'string' ? e : 'unavailable'
    return KNOWN_ERRORS.includes(code) ? t('alerts.err.' + code) : t('alerts.err.generic', { code })
  }

  async function run(tag: string, f: () => Promise<Notice | void>) {
    setBusy(tag)
    setNotice(undefined)
    try {
      const result = await f()
      if (result) setNotice(result)
      list.reload()
    } catch (e) {
      if (e === 'expired') onExpired()
      else setNotice({ type: 'error', text: errorText(e) })
    } finally {
      setBusy('')
    }
  }

  const create = () =>
    run('create', async () => {
      await api('alert-webhooks', {
        name: name.trim(),
        channel,
        url: url.trim(),
        enabled: true,
        ...(channel === 'generic' && secret ? { secret } : {}),
      })
      setName('')
      setUrl('')
      setSecret('')
    })

  const toggle = (w: Webhook) => run('toggle:' + w.id, () => api('alert-webhooks/' + w.id, { enabled: !w.enabled }, undefined, 'PUT'))

  const test = (w: Webhook) =>
    run('test:' + w.id, async () => {
      const r = await api<{ ok: boolean; detail: string }>('alert-webhooks/' + w.id + '/test', {})
      return r.ok ? { type: 'success', text: t('alerts.testOk') } : { type: 'error', text: t('alerts.testFailed', { detail: r.detail }) }
    })

  const remove = (w: Webhook) => run('delete:' + w.id, () => api('alert-webhooks/' + w.id, {}, undefined, 'DELETE'))

  const items = list.data?.items ?? []
  const enabled = items.filter((w) => w.enabled).length
  const failing = items.filter((w) => w.enabled && w.last_status && w.last_status !== 'ok').length
  const canCreate = !busy && name.trim().length > 0 && url.trim().startsWith('https://')

  return (
    <>
      <div className="formal-toolbar" style={{ justifyContent: 'flex-end', marginBottom: 12 }}>
        <Button size="small" icon={<ReloadOutlined />} disabled={!!busy} onClick={list.reload}>
          {t('alerts.refresh')}
        </Button>
      </div>
      <Alert type="info" showIcon message={t('alerts.rateNote')} style={{ marginBottom: 12 }} />
      {notice && (
        <Alert type={notice.type} showIcon closable message={notice.text} onClose={() => setNotice(undefined)} style={{ marginBottom: 12 }} />
      )}
      <KpiRow>
        <KpiCard label={t('alerts.channelsTitle')} value={items.length} testId="webhook-count-kpi" />
        <KpiCard label={t('alerts.kpiEnabled')} value={enabled} />
        <KpiCard label={t('alerts.statusFailed')} value={failing} />
      </KpiRow>
      <Panel title={t('ui.webhookAdd')} testId="webhook-create-panel">
        <p className="qa-dim formal-note">{t('ui.webhooksHint')}</p>
        <div className="formal-toolbar">
          <Input
            style={{ width: 180 }}
            maxLength={80}
            placeholder={t('ui.webhookName')}
            aria-label={t('ui.webhookName')}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <Select
            style={{ width: 180 }}
            aria-label={t('ui.webhookChannel')}
            value={channel}
            onChange={setChannel}
            options={CHANNELS.map((c) => ({ value: c, label: t('alerts.channel.' + c) }))}
          />
          <Input
            style={{ width: 420 }}
            placeholder={t('alerts.urlPlaceholder')}
            aria-label={t('ui.webhookUrl')}
            value={url}
            onChange={(e) => setUrl(e.target.value)}
          />
          {channel === 'generic' && (
            <Input.Password
              style={{ width: 220 }}
              placeholder={t('ui.webhookSecret')}
              aria-label={t('ui.webhookSecret')}
              value={secret}
              autoComplete="new-password"
              onChange={(e) => setSecret(e.target.value)}
            />
          )}
          <Button type="primary" loading={busy === 'create'} disabled={!canCreate} onClick={() => void create()}>
            {t('ui.webhookAdd')}
          </Button>
        </div>
        <p className="qa-dim formal-note">
          {channel === 'generic' ? t('alerts.secretGenericNote') : channel === 'wecom' ? t('alerts.secretWecomNote') : null}
        </p>
      </Panel>
      <Panel title={t('ui.webhooksTitle')} flush testId="webhook-list-panel">
        <Loadable {...list}>
          <Table<Webhook>
            className="qa-table"
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={items}
            locale={{ emptyText: t('ui.webhookEmpty') }}
            columns={[
              {
                title: t('ui.webhookName'),
                render: (_v, w) => (
                  <div>
                    <strong>{w.name}</strong>
                    <div className="qa-dim formal-note" style={{ margin: 0 }}>
                      {w.url_masked}
                    </div>
                  </div>
                ),
              },
              {
                title: t('ui.webhookChannel'),
                dataIndex: 'channel',
                width: 150,
                render: (c: string) => <Tag>{t('alerts.channel.' + c, { defaultValue: c })}</Tag>,
              },
              {
                title: t('ui.status'),
                width: 90,
                render: (_v, w) => (
                  <Tag color={w.enabled ? 'success' : undefined}>{w.enabled ? t('alerts.cfgOn') : t('alerts.cfgOff')}</Tag>
                ),
              },
              {
                title: t('ui.webhookLastStatus'),
                width: 300,
                render: (_v, w) =>
                  !w.last_status ? (
                    <span className="qa-dim">{t('alerts.statusNever')}</span>
                  ) : (
                    <div>
                      <Tag color={w.last_status === 'ok' ? 'success' : 'error'}>
                        {w.last_status === 'ok' ? t('alerts.statusOk') : t('alerts.statusFailed')}
                      </Tag>
                      <span className="qa-dim">
                        {t('alerts.lastSentAt')} {fmtCnTime(w.last_sent_at)}
                      </span>
                      {w.last_status !== 'ok' && w.last_error && (
                        <div className="formal-note" style={{ margin: 0 }}>
                          <Typography.Text type="danger">
                            {t('alerts.lastError')}: {w.last_error}
                          </Typography.Text>
                        </div>
                      )}
                    </div>
                  ),
              },
              {
                title: t('ui.actions'),
                width: 230,
                render: (_v, w) => (
                  <Space size={8}>
                    <Button size="small" loading={busy === 'test:' + w.id} disabled={!!busy} onClick={() => void test(w)}>
                      {t('ui.webhookTest')}
                    </Button>
                    <Button size="small" loading={busy === 'toggle:' + w.id} disabled={!!busy} onClick={() => void toggle(w)}>
                      {w.enabled ? t('ui.webhookDisable') : t('ui.webhookEnable')}
                    </Button>
                    <Popconfirm title={t('alerts.deleteConfirm', { name: w.name })} onConfirm={() => void remove(w)}>
                      <Button size="small" danger loading={busy === 'delete:' + w.id} disabled={!!busy}>
                        {t('ui.webhookDelete')}
                      </Button>
                    </Popconfirm>
                  </Space>
                ),
              },
            ]}
          />
        </Loadable>
      </Panel>
    </>
  )
}

export function AlertChannelsPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  return (
    <FormalPage title={`${tn('nav.alerts')} · ${tn('nav.alertsChannels')}`} desc={tf('alerts.desc.channels')} status="live">
      <Guard perm="alerts.manage">
        <ChannelsContent />
      </Guard>
    </FormalPage>
  )
}

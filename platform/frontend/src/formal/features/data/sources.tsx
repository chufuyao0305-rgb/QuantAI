import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState, useRef } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Tag, Alert } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { OnlineHistoryForm } from '../../../identity/OnlineHistoryForm'
import { errorLabel, term } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 数据中心：数据源配置                                                 */
/* ------------------------------------------------------------------ */
type SourceItem = { source_id: string; enabled: boolean; version: number; authorized: boolean }

export function DataSourcesPage() {
  const { api, space, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: SourceItem[] }>('data-sources', 'snapshots.manage')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [fixtureSubmitted, setFixtureSubmitted] = useState(false)
  const [snapshotSubmitted, setSnapshotSubmitted] = useState(false)
  const fixtureKey = useRef(crypto.randomUUID())
  const snapshotKey = useRef(crypto.randomUUID())

  const items = data?.items ?? []
  const fixtureReady = items.some((s) => s.source_id === 'fixture' && s.enabled)
  const onlineReady = items.some((s) => s.source_id === 'zhitu' && s.authorized && s.enabled)

  async function toggle(source: SourceItem) {
    setBusy(true)
    setActionError('')
    try {
      await api(
        'data-sources/' + source.source_id,
        { enabled: !source.enabled, expected_version: source.version },
        undefined,
        'PUT',
      )
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  async function importFixture() {
    setBusy(true)
    setActionError('')
    try {
      await api(
        'data-syncs',
        { workspace_id: space, source_id: 'fixture', fixture_version: 'fixture-v2' },
        fixtureKey.current,
      )
      fixtureKey.current = crypto.randomUUID()
      setFixtureSubmitted(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  async function importSnapshot() {
    setBusy(true)
    setActionError('')
    try {
      await api('data-syncs', { workspace_id: space, source_id: 'fixture' }, snapshotKey.current)
      snapshotKey.current = crypto.randomUUID()
      setSnapshotSubmitted(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('unavailable')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.data')} · ${tn('nav.dataSources')}`}
      desc={tf('desc.dataSources')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="snapshots.manage">
        <Panel title={t('sourcesTitle')} flush testId="data-sources-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('sourceHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<SourceItem>
              className="qa-table"
              rowKey="source_id"
              size="small"
              dataSource={items}
              pagination={false}
              columns={[
                {
                  title: tf('ui.source'),
                  dataIndex: 'source_id',
                  render: (v: string) => <strong>{term(t, v)}</strong>,
                },
                { title: t('sourceVersion'), dataIndex: 'version', width: 120 },
                {
                  title: tf('ui.status'),
                  width: 180,
                  render: (_v, row) =>
                    row.authorized ? (
                      <Tag color={row.enabled ? 'success' : 'default'}>
                        {tf(row.enabled ? 'ui.enabled' : 'ui.disabled')}
                      </Tag>
                    ) : (
                      <Tag color="warning">{t('sourceUnauthorized')}</Tag>
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 160,
                  render: (_v, row) =>
                    row.authorized ? (
                      <Button size="small" disabled={busy} onClick={() => void toggle(row)}>
                        {t(row.enabled ? 'sourceOff' : 'sourceOn')}
                      </Button>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
        </Panel>
        <Panel title={tf('ui.syncActions')} testId="data-sync-actions-panel">
          {actionError && <Alert type="error" showIcon message={actionError} className="formal-note" />}
          {onlineReady && <OnlineHistoryForm api={api} onExpired={onExpired} disabled={busy} />}
          {fixtureReady && (
            <details style={{ marginTop: 12 }}>
              <summary className="qa-dim" style={{ cursor: 'pointer', fontSize: 12 }}>
                开发 / 回归测试：本地合成样本导入（fixture / SYNTH_01）
              </summary>
              <div className="formal-toolbar" style={{ marginTop: 8 }}>
                <Button size="small" disabled={busy || snapshotSubmitted} onClick={() => void importSnapshot()}>
                  {t('sync')}
                </Button>
                {snapshotSubmitted && <Alert type="success" showIcon message={tf('ui.syncSubmitted')} />}
                <Button size="small" disabled={busy || fixtureSubmitted} onClick={() => void importFixture()}>
                  {t('researchFixture')}
                </Button>
                {fixtureSubmitted && <Alert type="success" showIcon message={t('researchFixtureSubmitted')} />}
              </div>
            </details>
          )}
          {!fixtureReady && !onlineReady && !actionError && (
            <p className="qa-dim formal-note">{t('sourceUnauthorized')}</p>
          )}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

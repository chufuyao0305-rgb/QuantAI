import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable, KpiRow, KpiCard } from '../../kit'
import { useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Space, Tag, Input, Alert, Popconfirm, Select } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { ModelConnectivity } from '../../modelManagement'
import { errorLabel, fmtCnTime, short } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* AI 管理：模型配置                                                    */
/* ------------------------------------------------------------------ */
type ModelConf = {
  id: string
  name: string
  provider: string
  model: string
  legacy: boolean
  max_output_tokens: number
  input_hash: string
  created_at: string
  enabled: boolean
  disabled_at: string | null
  analysis_runs: number
}

type Catalog = {
  providers: { id: string; label: string; models: { id: string; label: string; max_output_tokens: number; price_version: string }[] }[]
}

export function AiAdminModelsPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: ModelConf[] }>('model-configs')
  const catalog = useLoad<Catalog>('model-catalog').data
  const choices = (catalog?.providers ?? []).flatMap((p) => p.models.map((m) => ({ provider: p.id, providerLabel: p.label, ...m })))
  const [choice, setChoice] = useState('')
  const selected = choices.find((c) => c.provider + '/' + c.id === choice) ?? choices[0]
  const [name, setName] = useState('')
  const [tokens, setTokens] = useState('4096')
  const [busy, setBusy] = useState(false)
  const [toggling, setToggling] = useState('')
  const [actionError, setActionError] = useState('')
  const [saved, setSaved] = useState<'' | 'created' | 'existing'>('')
  const manage = can('models.manage')
  const tokenValue = Number(tokens)
  const maxTokens = selected?.max_output_tokens ?? 4096
  const tokenValid = Number.isInteger(tokenValue) && tokenValue >= 64 && tokenValue <= maxTokens
  const items = data?.items ?? []

  function fail(reason: unknown) {
    if (reason === 'expired') onExpired()
    else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('modelsFailure')))
  }

  async function save() {
    setBusy(true)
    setActionError('')
    setSaved('')
    try {
      const result = await api<ModelConf>('model-configs', {
        name: name.trim(), provider: selected?.provider, model: selected?.id, max_output_tokens: tokenValue,
      })
      setName('')
      setSaved(items.some((item) => item.id === result.id) ? 'existing' : 'created')
      reload()
    } catch (reason) {
      fail(reason)
    } finally {
      setBusy(false)
    }
  }

  async function toggle(row: ModelConf) {
    setToggling(row.id)
    setActionError('')
    setSaved('')
    try {
      await api(`model-configs/${row.id}/status`, { enabled: !row.enabled }, undefined, 'PUT')
      reload()
    } catch (reason) {
      fail(reason)
    } finally {
      setToggling('')
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiAdmin')} · ${tn('nav.aiAdminModels')}`}
      desc={tf('desc.aiAdminModels')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="models.read">
        {data && (
          <KpiRow>
            <KpiCard label={t('modelsTotal')} value={items.length} />
            <KpiCard label={t('modelsActiveCount')} value={items.filter((item) => item.enabled).length} />
            <KpiCard label={t('modelsRuns')} value={items.reduce((sum, item) => sum + item.analysis_runs, 0)} />
          </KpiRow>
        )}
        <ModelConnectivity />
        <Panel title={t('modelsTitle')} flush testId="model-configs-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('modelsHint')}</p>
          {actionError && <Alert type="error" showIcon message={actionError} />}
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<ModelConf>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('modelsEmpty') }}
              columns={[
                { title: t('modelsName'), dataIndex: 'name' },
                {
                  title: t('modelsOffline'),
                  width: 180,
                  render: (_v, row) => (
                    <Space size={6}>
                      {row.legacy
                        ? <Tag title={t('modelsLegacyHint')}>{t('modelsLegacy')}</Tag>
                        : <Tag color="blue">{row.provider}</Tag>}
                      <span className="qa-mono qa-small">{row.model}</span>
                    </Space>
                  ),
                },
                { title: t('modelsTokens'), dataIndex: 'max_output_tokens', width: 130, align: 'right' },
                {
                  title: t('modelsStatus'),
                  width: 110,
                  render: (_v, row) =>
                    row.enabled ? (
                      <Tag color="green">{t('modelsEnabled')}</Tag>
                    ) : (
                      <span title={row.disabled_at ?? undefined}>
                        <Tag>{t('modelsDisabled')}</Tag>
                      </span>
                    ),
                },
                { title: t('modelsRuns'), dataIndex: 'analysis_runs', width: 110, align: 'right' },
                {
                  title: t('modelsCreated'),
                  dataIndex: 'created_at',
                  width: 180,
                  render: (v: string) => fmtCnTime(v),
                },
                {
                  title: tf('ui.versionHash'),
                  dataIndex: 'input_hash',
                  render: (v: string, row) => (
                    <span className="qa-mono qa-small" title={`${row.id}\n${v}`}>
                      {short(v)}
                    </span>
                  ),
                },
                ...(manage
                  ? [
                      {
                        title: '',
                        width: 110,
                        render: (_v: unknown, row: ModelConf) =>
                          row.enabled ? (
                            <Popconfirm title={t('modelsDisableConfirm')} onConfirm={() => void toggle(row)}>
                              <Button size="small" type="link" danger loading={toggling === row.id}>
                                {t('modelsDisable')}
                              </Button>
                            </Popconfirm>
                          ) : row.legacy ? null : (
                            <Button size="small" type="link" loading={toggling === row.id} onClick={() => void toggle(row)}>
                              {t('modelsEnable')}
                            </Button>
                          ),
                      },
                    ]
                  : []),
              ]}
            />
          </Loadable>
          <p className="qa-dim formal-note formal-inner-note">{t('modelsLimit')}</p>
        </Panel>
        {manage && (
          <Panel title={t('modelsSave')} testId="model-config-create-panel">
            <div className="formal-toolbar">
              <Select
                aria-label={t('modelsOffline')}
                style={{ width: 240 }}
                disabled={busy || choices.length === 0}
                value={selected ? selected.provider + '/' + selected.id : undefined}
                onChange={(value: string) => {
                  setChoice(value)
                  setSaved('')
                }}
                options={choices.map((c) => ({ value: c.provider + '/' + c.id, label: c.providerLabel + ' · ' + c.label }))}
              />
              <Input
                aria-label={t('modelsName')}
                placeholder={t('modelsName')}
                maxLength={80}
                value={name}
                disabled={busy}
                onChange={(e) => {
                  setName(e.target.value)
                  setSaved('')
                }}
                style={{ width: 260 }}
              />
              <Input
                aria-label={t('modelsTokens')}
                addonBefore={t('modelsTokens')}
                type="number"
                min={64}
                max={maxTokens}
                step={1}
                value={tokens}
                disabled={busy}
                onChange={(e) => {
                  setTokens(e.target.value)
                  setSaved('')
                }}
                style={{ width: 250 }}
              />
              <Button type="primary" disabled={busy || !selected || !name.trim() || !tokenValid} onClick={() => void save()}>
                {t('modelsSave')}
              </Button>
            </div>
            {saved === 'created' && <Alert type="success" showIcon message={t('modelsSaved')} />}
            {saved === 'existing' && <Alert type="info" showIcon message={t('modelsExisting')} />}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

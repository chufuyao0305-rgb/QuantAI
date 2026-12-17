import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable } from '../../kit'
import { useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Space, Tag, Input, Alert } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { ModelConnectivity } from '../../modelManagement'
import { errorLabel, short } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* AI 管理：模型配置                                                    */
/* ------------------------------------------------------------------ */
type ModelConf = { id: string; name: string; model: string; max_output_tokens: number; input_hash: string }

export function AiAdminModelsPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload } = useLoad<{ items: ModelConf[] }>('model-configs')
  const [name, setName] = useState('')
  const [tokens, setTokens] = useState('512')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [saved, setSaved] = useState(false)
  const manage = can('models.manage')
  const tokenValue = Number(tokens)
  const tokenValid = Number.isInteger(tokenValue) && tokenValue >= 64 && tokenValue <= 4096

  async function save() {
    setBusy(true)
    setActionError('')
    setSaved(false)
    try {
      await api('model-configs', { name: name.trim(), max_output_tokens: tokenValue })
      setName('')
      setSaved(true)
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('modelsFailure')))
    } finally {
      setBusy(false)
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
        <ModelConnectivity />
        <Panel title={t('modelsTitle')} flush testId="model-configs-panel">
          <p className="qa-dim formal-note formal-inner-note">{t('modelsHint')}</p>
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<ModelConf>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('modelsEmpty') }}
              columns={[
                { title: t('modelsName'), dataIndex: 'name' },
                {
                  title: t('modelsOffline'),
                  width: 180,
                  render: (_v, row) => (
                    <Space size={6}>
                      <Tag color="blue">{t('modelsOffline')}</Tag>
                      <span className="qa-mono qa-small">{row.model}</span>
                    </Space>
                  ),
                },
                { title: t('modelsTokens'), dataIndex: 'max_output_tokens', width: 150, align: 'right' },
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
                },
                {
                  title: tf('ui.versionHash'),
                  dataIndex: 'input_hash',
                  render: (v: string) => (
                    <span className="qa-mono qa-small" title={v}>
                      {short(v)}
                    </span>
                  ),
                },
              ]}
            />
          </Loadable>
          <p className="qa-dim formal-note formal-inner-note">{t('modelsLimit')}</p>
        </Panel>
        {manage && (
          <Panel title={t('modelsSave')} testId="model-config-create-panel">
            <div className="formal-toolbar">
              <Input
                aria-label={t('modelsName')}
                placeholder={t('modelsName')}
                maxLength={80}
                value={name}
                disabled={busy}
                onChange={(e) => {
                  setName(e.target.value)
                  setSaved(false)
                }}
                style={{ width: 260 }}
              />
              <Input
                aria-label={t('modelsTokens')}
                addonBefore={t('modelsTokens')}
                type="number"
                min={64}
                max={4096}
                step={1}
                value={tokens}
                disabled={busy}
                onChange={(e) => {
                  setTokens(e.target.value)
                  setSaved(false)
                }}
                style={{ width: 250 }}
              />
              <Button type="primary" disabled={busy || !name.trim() || !tokenValid} onClick={() => void save()}>
                {t('modelsSave')}
              </Button>
            </div>
            {actionError && <Alert type="error" showIcon message={actionError} />}
            {saved && <Alert type="success" showIcon message={t('modelsSaved')} />}
          </Panel>
        )}
      </Guard>
    </FormalPage>
  )
}

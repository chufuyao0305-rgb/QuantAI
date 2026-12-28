import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Panel, Loadable } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Tag, Alert, Space } from 'antd'
import {
  ApiOutlined,
  CheckCircleOutlined,
  DatabaseOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import { Link } from 'react-router-dom'
import i18n from '../../i18n'
import { errorLabel } from '../shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 数据中心：P3 可插拔商业/公开数据源适配层 + 合规分级目录               */
/* ------------------------------------------------------------------ */
type CatalogSource = {
  source_id: string
  name?: string
  domain?: string
  tier: 'S' | 'B' | 'C' | 'D'
  label: string
  commercial_allowed: boolean
  redistribution_allowed: boolean
  description: string
}
type SourcesResponse = {
  catalog?: {
    tiers: { tier: string; label: string; description: string }[]
    sources: CatalogSource[]
  }
}

type ProviderItem = {
  provider_id: string
  name: string
  tier: 'S' | 'B' | 'C'
  commercial_allowed: boolean
  redistribution_allowed: boolean
  description: string
  required_env: string[]
  capabilities: string[]
  configured: boolean
  status_detail: string
  active: boolean
}

type ProvidersResponse = {
  active_provider: string
  updated_at: string | null
  items: ProviderItem[]
}

const TIER_COLORS: Record<string, string> = {
  S: 'green',
  B: 'blue',
  C: 'orange',
}

const DOMAIN_ZH: Record<string, string> = {
  market: '行情日线/实时',
  valuation: '每日估值',
  fundamental: '财务基本面',
  moneyflow: '资金流与两融',
  reference: '参考与行业',
  benchmark: '基准与成分',
  news: '资讯与公告',
  other: '其他',
}

const RETIRED_SOURCES = new Set(['fixture', 'synthetic', 'zhitu', 'zhitu_free'])

export function DataSourcesPage() {
  const { api, onExpired } = useFormal()
  const { tn, tf, t } = useLabels()
  const zh = i18n.language !== 'en'

  const { data, loading, error, reload } = useLoad<SourcesResponse>('data-sources', 'snapshots.manage')
  const providers = useLoad<ProvidersResponse>('data-center/providers', 'snapshots.manage')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const catalogSources = (data?.catalog?.sources ?? []).filter(
    (s) => s.tier !== 'D' && s.domain !== 'synthetic' && !RETIRED_SOURCES.has(s.source_id),
  )

  async function switchProvider(providerId: string) {
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      await api('data-center/providers/active', { provider_id: providerId }, undefined, 'PUT')
      setMsg(zh ? `已将主数据引擎切换为 ${providerId}` : `Switched active provider to ${providerId}`)
      providers.reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setErr(errorLabel(t, typeof reason === 'string' ? reason : '', 'PROVIDER_SWITCH_FAILED'))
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
        <Space size={8}>
          <Link to="/data/syncs">
            <Button size="small" type="primary" icon={<DatabaseOutlined />}>
              {zh ? '前往 PIT 数据湖同步' : 'Open PIT Lake Sync'}
            </Button>
          </Link>
          <Button
            size="small"
            icon={<ReloadOutlined />}
            onClick={() => {
              reload()
              providers.reload()
            }}
          >
            {t('reload')}
          </Button>
        </Space>
      }
    >
      <Guard perm="snapshots.manage">
        {/* P3: 可插拔数据源适配层（个人公开底座 ↔ 商业/机构 S/B 级授权源） */}
        <Panel
          title={
            <Space size={6}>
              <ApiOutlined />
              <span>{zh ? '可插拔数据源适配层 (P3 · 支持平滑升级商业/机构授权源)' : 'Pluggable Market Data Provider Adapters (P3)'}</span>
            </Space>
          }
          flush
          testId="data-providers-panel"
        >
          {err && <Alert type="error" showIcon message={err} style={{ margin: '10px 16px' }} />}
          {msg && <Alert type="success" showIcon message={msg} style={{ margin: '10px 16px' }} />}
          <Loadable loading={providers.loading} error={providers.error} reload={providers.reload}>
            <Table<ProviderItem>
              className="qa-table"
              rowKey="provider_id"
              size="small"
              pagination={false}
              dataSource={providers.data?.items ?? []}
              columns={[
                {
                  title: zh ? '适配器' : 'Provider',
                  width: 260,
                  render: (_v, r) => (
                    <div>
                      <strong>{r.name}</strong>
                      <div className="qa-mono qa-dim qa-small">{r.provider_id}</div>
                    </div>
                  ),
                },
                {
                  title: zh ? '合规分级' : 'Tier',
                  width: 110,
                  render: (_v, r) => (
                    <Tag color={TIER_COLORS[r.tier] || 'default'}>
                      {r.tier} · {r.commercial_allowed ? (zh ? '可商用' : 'Commercial') : (zh ? '个人研究' : 'Personal')}
                    </Tag>
                  ),
                },
                {
                  title: zh ? '支持能力' : 'Capabilities',
                  render: (_v, r) => (
                    <Space size={4} wrap>
                      {r.capabilities.map((c) => <Tag key={c}>{c}</Tag>)}
                    </Space>
                  ),
                },
                {
                  title: zh ? '凭证状态' : 'Config Status',
                  width: 230,
                  render: (_v, r) => (
                    <div>
                      <Tag color={r.configured ? 'success' : 'default'}>
                        {r.configured ? (zh ? '已就绪' : 'Ready') : (zh ? '待配置凭证' : 'Not Configured')}
                      </Tag>
                      <div className="qa-dim qa-small">{r.status_detail}</div>
                    </div>
                  ),
                },
                {
                  title: tf('ui.actions'),
                  width: 130,
                  render: (_v, r) =>
                    r.active ? (
                      <Tag icon={<CheckCircleOutlined />} color="processing">{zh ? '当前生效' : 'Active'}</Tag>
                    ) : (
                      <Button
                        size="small"
                        disabled={!r.configured || busy}
                        onClick={() => void switchProvider(r.provider_id)}
                      >
                        {zh ? '切换启用' : 'Activate'}
                      </Button>
                    ),
                },
              ]}
            />
          </Loadable>
        </Panel>

        <Panel
          title={zh ? '全平台在用与预留数据源合规目录 (S / B / C)' : 'Platform Data Sources & Compliance Catalog'}
          extra={
            <Space size={4}>
              <Tag icon={<SafetyCertificateOutlined />} color="green">{zh ? 'S 官方/交易所' : 'S Official'}</Tag>
              <Tag color="blue">{zh ? 'B 商业授权 API' : 'B Commercial API'}</Tag>
              <Tag color="orange">{zh ? 'C 公开采集(仅个人研究)' : 'C Public (Personal)'}</Tag>
            </Space>
          }
          flush
          testId="data-sources-catalog-panel"
        >
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<CatalogSource>
              className="qa-table"
              rowKey="source_id"
              size="small"
              pagination={{ pageSize: 16, hideOnSinglePage: true }}
              dataSource={catalogSources}
              columns={[
                {
                  title: zh ? '数据源标识' : 'Source ID',
                  dataIndex: 'source_id',
                  width: 200,
                  render: (v: string) => <code className="qa-mono qa-small">{v}</code>,
                },
                {
                  title: zh ? '名称' : 'Name',
                  dataIndex: 'name',
                  width: 240,
                  render: (v: string | undefined, r) => <strong>{v || r.source_id}</strong>,
                },
                {
                  title: zh ? '数据域' : 'Domain',
                  dataIndex: 'domain',
                  width: 120,
                  render: (v: string | undefined) => (
                    <Tag>{zh ? DOMAIN_ZH[v || 'other'] || v || '其他' : v || 'other'}</Tag>
                  ),
                },
                {
                  title: zh ? '合规分级' : 'Tier',
                  dataIndex: 'tier',
                  width: 160,
                  render: (v: string, r) => (
                    <Tag color={TIER_COLORS[v] || 'default'}>
                      {v} · {r.label}
                    </Tag>
                  ),
                },
                {
                  title: zh ? '授权边界' : 'License Scope',
                  width: 130,
                  render: (_v, r) => (
                    <Tag color={r.commercial_allowed ? 'success' : 'warning'}>
                      {r.commercial_allowed ? (zh ? '官方/商用口径' : 'Official/Comm') : (zh ? '仅限个人研究' : 'Personal Only')}
                    </Tag>
                  ),
                },
                {
                  title: zh ? '说明' : 'Description',
                  dataIndex: 'description',
                  render: (v: string) => <span className="qa-dim qa-small">{v}</span>,
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useNavigate, useSearchParams, Link } from 'react-router-dom'
import { useLoad, Loadable, Panel } from '../../kit'
import { useState } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Table, Space, Input, Select, Alert } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Strategy, fmtCnTime, short, term } from '../shared'
import { DailySignalsPanel } from './daily-signals-panel'
import { DEFAULT_DSL, DslEditor, dslToParams, type DslDraft } from './dsl-editor'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* 原型表格化：策略中心 / 研究报告 / 量化数据集                          */
/* ------------------------------------------------------------------ */
export function StrategiesListPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const navigate = useNavigate()
  const [search] = useSearchParams()
  const { data, loading, error, reload } = useLoad<{ items: Strategy[] }>('strategies')
  const [name, setName] = useState('')
  const [kind, setKind] = useState<'close_momentum' | 'valuation_value' | 'dsl_rules'>('close_momentum')
  const [dsl, setDsl] = useState<DslDraft>(DEFAULT_DSL)
  const [window_, setWindow] = useState('1')
  const [field, setField] = useState('pe_ttm')
  const [topN, setTopN] = useState('1')
  const [holdDays, setHoldDays] = useState('5')
  const [source, setSource] = useState(search.get('source') ?? '')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [aiPrompt, setAiPrompt] = useState('')
  const [aiName, setAiName] = useState('')
  const [aiMode, setAiMode] = useState<'live' | 'rules'>('live')
  const [aiDraft, setAiDraft] = useState<{
    name: string
    kind: string
    params: Record<string, unknown>
    rationale: string[]
    warnings: string[]
    validation: { valid: boolean; safe_no_exec: boolean }
    engine_mode?: string
    actual_amount?: string | null
  } | null>(null)
  const [aiBusy, setAiBusy] = useState(false)
  const [aiError, setAiError] = useState('')

  async function generateAiDraft() {
    setAiBusy(true)
    setAiError('')
    try {
      const res = await api('strategies/ai-draft', {
        prompt: aiPrompt.trim(),
        ...(aiName.trim() ? { name: aiName.trim() } : {}),
        mode: aiMode,
      })
      setAiDraft(res as typeof aiDraft)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setAiError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setAiBusy(false)
    }
  }

  async function confirmAiDraft() {
    if (!aiDraft) return
    setAiBusy(true)
    setAiError('')
    try {
      const saved = (await api('strategies', {
        name: aiDraft.name,
        kind: aiDraft.kind,
        params: aiDraft.params,
      })) as { id: string }
      setAiDraft(null)
      setAiPrompt('')
      setAiName('')
      reload()
      if (saved?.id && can('backtests.submit')) {
        navigate('/backtests/new?strategy=' + saved.id + '&engine=pit')
      }
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setAiError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setAiBusy(false)
    }
  }

  async function create() {
    setBusy(true)
    setActionError('')
    try {
      const body =
        kind === 'valuation_value'
          ? {
              name: name.trim(),
              kind,
              params: {
                field,
                top_n: Number(topN) || 1,
                hold_days: Number(holdDays) || 5,
              },
            }
          : kind === 'dsl_rules'
            ? { name: name.trim(), kind, params: dslToParams(dsl) }
            : {
                name: name.trim(),
                kind: 'close_momentum' as const,
                params: { window: Number(window_) || 1 },
                ...(source.trim() ? { source_report_id: source.trim() } : {}),
              }
      await api('strategies', body)
      setName('')
      setSource('')
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(typeof reason === 'string' ? reason : 'unavailable')
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={tn('nav.strategies')}
      desc={tf('desc.strategies')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="strategies.read">
        <Loadable loading={loading} error={error} reload={reload}>
          <Panel title={t('strategiesTitle')} flush testId="strategies-panel">
            <p className="qa-dim formal-note formal-inner-note">{t('strategiesHint')}</p>
            <Table<Strategy>
              className="qa-table"
              rowKey="id"
              size="small"
              dataSource={data?.items ?? []}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('strategiesEmpty') }}
              columns={[
                {
                  title: t('strategyName'),
                  dataIndex: 'name',
                  render: (_v, row) => (
                    <Link to={'/strategies/' + row.id} className="qa-link">
                      <strong>{row.name}</strong>
                    </Link>
                  ),
                },
                { title: t('strategyKind'), dataIndex: 'kind', width: 160 },
                {
                  title: tf('ui.versionOrdinal'),
                  width: 80,
                  render: (_v, row) => (row.latest_ordinal ? `v${row.latest_ordinal}` : 'v1'),
                },
                {
                  title: t('strategyParams'),
                  width: 220,
                  render: (_v, row) =>
                    row.kind === 'valuation_value'
                      ? `${row.params.field} · top ${row.params.top_n} · hold ${row.params.hold_days}`
                      : row.kind === 'dsl_rules'
                        ? `DSL · rank ${row.params.rank_by} · top ${row.params.top_n} · hold ${row.params.hold_days}${row.params.regime_timing ? ' · 慢变量择时' : ''}`
                        : String(row.params.window ?? '—'),
                },
                {
                  title: t('strategySource'),
                  render: (_v, row) =>
                    row.provenance?.report_id ? (
                      <Link to={'/reports/' + row.provenance.report_id} className="qa-link qa-mono qa-small">
                        {short(row.provenance.report_id, 8)}
                      </Link>
                    ) : (
                      tf('ui.unknown')
                    ),
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                {
                  title: tf('ui.actions'),
                  width: 220,
                  render: (_v, row) => (
                    <Space size={10}>
                      <Link to={'/strategies/' + row.id} className="qa-link">
                        {tf('ui.view')}
                      </Link>
                      {can('strategies.manage') && (
                        <a
                          className="qa-link"
                          onClick={() => {
                            void api('strategies/' + row.id + '/copies', {}, undefined, 'POST')
                              .then(() => reload())
                              .catch((reason) => {
                                if (reason === 'expired') onExpired()
                                else setActionError(typeof reason === 'string' ? reason : 'unavailable')
                              })
                          }}
                        >
                          {t('strategyCopy')}
                        </a>
                      )}
                      {can('backtests.submit') && (
                        <a
                          className="qa-link"
                          onClick={() =>
                            navigate(
                              '/backtests/new?strategy=' +
                                row.id +
                                (row.latest_version_id ? '&version=' + row.latest_version_id : '') +
                                (row.kind === 'valuation_value' || row.kind === 'dsl_rules' ? '&engine=pit' : ''),
                            )
                          }
                        >
                          {t('strategyBacktest')}
                        </a>
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          </Panel>
        </Loadable>
        {can('strategies.manage') && (
          <Panel title={t('strategyCreate')} testId="strategy-create-panel">
            {source && kind === 'close_momentum' && (
              <p className="qa-dim formal-note">
                {t('strategySource')}: <span className="qa-mono qa-small">{source}</span>
              </p>
            )}
            <div className="formal-toolbar">
              <Input
                placeholder={t('strategyName')}
                aria-label={t('strategyName')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 200 }}
              />
              <Select
                style={{ width: 170 }}
                aria-label={t('strategyKind')}
                value={kind}
                onChange={setKind}
                options={[
                  { value: 'close_momentum', label: t('strategyKindMomentum') },
                  { value: 'valuation_value', label: t('strategyKindValuation') },
                  { value: 'dsl_rules', label: t('strategyKindDsl') },
                ]}
              />
              {kind === 'close_momentum' ? (
                <>
                  <Input
                    placeholder={t('strategyWindow')}
                    aria-label={t('strategyWindow')}
                    type="number"
                    min={1}
                    max={30}
                    value={window_}
                    onChange={(e) => setWindow(e.target.value)}
                    style={{ width: 120 }}
                  />
                  <Input
                    placeholder={t('strategySource')}
                    aria-label={t('strategySource')}
                    value={source}
                    onChange={(e) => setSource(e.target.value)}
                    style={{ width: 280 }}
                  />
                </>
              ) : kind === 'valuation_value' ? (
                <>
                  <Select
                    style={{ width: 130 }}
                    aria-label={t('strategyValuationField')}
                    value={field}
                    onChange={setField}
                    options={['pe_ttm', 'pb_mrq', 'ps_ttm', 'pcf_ncf_ttm'].map((f) => ({
                      value: f,
                      label: f,
                    }))}
                  />
                  <Input
                    placeholder={t('strategyTopN')}
                    aria-label={t('strategyTopN')}
                    type="number"
                    min={1}
                    max={20}
                    value={topN}
                    onChange={(e) => setTopN(e.target.value)}
                    style={{ width: 100 }}
                  />
                  <Input
                    placeholder={t('strategyHoldDays')}
                    aria-label={t('strategyHoldDays')}
                    type="number"
                    min={1}
                    max={20}
                    value={holdDays}
                    onChange={(e) => setHoldDays(e.target.value)}
                    style={{ width: 110 }}
                  />
                </>
              ) : null}
              {kind === 'dsl_rules' && <DslEditor value={dsl} onChange={setDsl} disabled={busy} />}
              <Button type="primary" disabled={busy || !name.trim()} onClick={() => void create()}>
                {t('strategyCreate')}
              </Button>
            </div>
            {kind === 'valuation_value' && (
              <p className="qa-dim formal-note">{t('strategyValuationNote')}</p>
            )}
            {actionError && <Alert type="error" showIcon message={term(t, actionError)} />}
          </Panel>
        )}
        {can('strategies.manage') && (
          <Panel title="AI 策略草稿（声明式 DSL · 人工确认落库）" testId="strategy-ai-draft-panel">
            <div className="formal-toolbar">
              <Input
                placeholder="输入策略需求，如：低估值 PE<25 且动量上涨，选前3只，持有5天，止损8%"
                aria-label="AI Strategy Prompt"
                value={aiPrompt}
                onChange={(e) => setAiPrompt(e.target.value)}
                style={{ width: 420 }}
              />
              <Input
                placeholder="草稿名称（可选）"
                aria-label="AI Draft Name"
                value={aiName}
                onChange={(e) => setAiName(e.target.value)}
                style={{ width: 180 }}
              />
              <Select
                aria-label="AI Draft Mode"
                value={aiMode}
                onChange={setAiMode}
                disabled={aiBusy}
                style={{ width: 220 }}
                options={[
                  { value: 'live', label: 'DeepSeek 实网生成（计入月预算）' },
                  { value: 'rules', label: '规则草稿（不调用 AI）' },
                ]}
              />
              <Button type="primary" disabled={aiBusy || aiPrompt.trim().length < 2} onClick={() => void generateAiDraft()}>
                生成 DSL 草稿
              </Button>
            </div>
            {aiError && <Alert type="error" showIcon message={term(t, aiError)} />}
            {aiDraft && (
              <div style={{ marginTop: 12 }}>
                <Alert
                  type="info"
                  showIcon
                  message={`已通过静态安全校验（无 eval/exec）：${aiDraft.name}，请审阅参数后手动确认保存`}
                  description={aiDraft.engine_mode === 'rules'
                    ? '规则草稿：按关键词匹配生成，未调用 AI'
                    : `DeepSeek 实网生成${aiDraft.actual_amount ? ' · ' + aiDraft.actual_amount + ' CNY' : ''}`}
                />
                {aiDraft.rationale.length > 0 && (
                  <p className="qa-dim formal-note">{aiDraft.rationale.join(' ')}</p>
                )}
                {aiDraft.warnings.length > 0 && (
                  <Alert type="warning" showIcon message={aiDraft.warnings.join(' ')} style={{ marginBottom: 8 }} />
                )}
                <pre className="formal-pre">{JSON.stringify(aiDraft.params, null, 2)}</pre>
                <Space wrap>
                  <Button
                    size="small"
                    type={aiDraft.params.regime_timing ? 'primary' : 'default'}
                    onClick={() =>
                      setAiDraft({
                        ...aiDraft,
                        params: {
                          ...aiDraft.params,
                          regime_timing: !Boolean(aiDraft.params.regime_timing),
                        },
                      })
                    }
                  >
                    {aiDraft.params.regime_timing
                      ? '慢变量择时（Guard PE5Y + SlowTrend）：已开启'
                      : '慢变量择时（Guard PE5Y + SlowTrend）：未开启（点击启用）'}
                  </Button>
                  <Button type="primary" disabled={aiBusy} onClick={() => void confirmAiDraft()}>
                    确认保存策略并去回测
                  </Button>
                  <Button disabled={aiBusy} onClick={() => setAiDraft(null)}>
                    取消草稿
                  </Button>
                </Space>
              </div>
            )}
          </Panel>
        )}
        <DailySignalsPanel />
      </Guard>
    </FormalPage>
  )
}

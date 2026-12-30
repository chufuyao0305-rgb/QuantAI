import { useEffect, useMemo, useRef, useState } from 'react'
import { Alert, Button, Col, Input, InputNumber, Modal, Row, Select, Space, Switch, Tag, Tooltip } from 'antd'
import { PlusOutlined, DeleteOutlined, ThunderboltOutlined, EyeOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { Panel, useLoad } from '../../kit'
import { useTranslation } from 'react-i18next'
import { errorLabel } from '../shared'
import {
  DEFAULT_FORM,
  FACTOR_OPTIONS,
  TEMPLATES,
  acceptPreview,
  applyTemplate,
  applyWeightsOnly,
  buildScreenPayload,
  duplicateFactors,
  formFingerprint,
  invertedRanges,
  validateForm,
  type ScreenFormState,
} from './screening-contract'

type PitDatasetOption = { id: string; version: string; instrument_count: number; start_date: string; end_date: string }
type ScreenMeta = {
  engine: string
  as_of: string
  total_scanned: number
  instrument_count?: number
  coverage_scope?: string
  coverage_note?: string
  industries: string[]
}
type ScreenPreview = {
  as_of: string
  source?: string
  total_scanned: number
  matched_count: number
  eligible_count?: number
  coverage_excluded_count?: number
  total: number
  scoring_policy?: string
  data_provenance?: { data_frozen?: boolean; note?: string | null }
  industry_distribution: { industry: string; count: number }[]
  top_preview: {
    instrument_id: string
    name: string
    industry: string
    composite_score: number | null
    factor_coverage?: number | null
    missing_factors?: string[]
    coverage_warning?: string | null
  }[]
}

export function CrossSectionScreenPanel({
  form,
  setForm,
  onSubmitted,
  professional,
}: {
  form: ScreenFormState
  setForm: (next: ScreenFormState | ((old: ScreenFormState) => ScreenFormState)) => void
  onSubmitted: () => void
  professional: boolean
}) {
  const { api, onExpired, can } = useFormal()
  const { t: tf } = useTranslation('formal')
  const { t, i18n } = useTranslation()
  const zh = i18n.language !== 'en'
  const pitDatasets = useLoad<{ items: PitDatasetOption[] }>(can('pit.manage') ? 'pit-datasets' : null)
  const screenMeta = useLoad<ScreenMeta>('screens/meta')

  const [busy, setBusy] = useState(false)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [previewData, setPreviewData] = useState<ScreenPreview | null>(null)
  const [previewError, setPreviewError] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [successId, setSuccessId] = useState('')
  const submitKey = useRef(crypto.randomUUID())
  const previewSeq = useRef(0)
  const fingerprint = formFingerprint(form)

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
    previewSeq.current += 1
    setPreviewData(null)
    setPreviewError('')
    setPreviewBusy(false)
  }, [fingerprint])

  function patch(partial: Partial<ScreenFormState>) {
    setForm((old) => ({ ...old, ...partial }))
  }

  function confirmTemplate(key: string) {
    const template = TEMPLATES[key]
    if (!template) return
    Modal.confirm({
      title: tf('screen.templateConfirmTitle'),
      content: tf('screen.templateConfirmBody'),
      okText: tf('screen.templateConfirmOk'),
      cancelText: zh ? '取消' : 'Cancel',
      onOk: () => setForm((old) => applyTemplate(old, template)),
    })
  }

  function addFactor() {
    const used = new Set(form.weights.map((row) => row.factor))
    const next = FACTOR_OPTIONS.find((item) => !used.has(item.value))
    if (!next) return
    patch({ weights: [...form.weights, { id: crypto.randomUUID(), factor: next.value, weight: 0.2 }] })
  }

  function localError(): string | null {
    const code = validateForm(form)
    if (!code) return null
    if (code.startsWith('screen.')) {
      const fields = invertedRanges(form)
      return fields.length ? `${tf('screen.rangeInvalid')}: ${fields.join(', ')}` : tf(code as 'screen.rangeInvalid')
    }
    return code
  }

  async function runPreview() {
    const err = localError()
    if (err) {
      setPreviewError(err)
      return
    }
    const payload = buildScreenPayload(form)
    const seq = previewSeq.current + 1
    previewSeq.current = seq
    setPreviewBusy(true)
    setPreviewError('')
    try {
      const res = await api<ScreenPreview>('screens/preview', payload, undefined, 'POST')
      if (!acceptPreview(seq, previewSeq.current)) return
      setPreviewData(res)
    } catch (reason) {
      if (!acceptPreview(seq, previewSeq.current)) return
      if (reason === 'expired') onExpired()
      else setPreviewError(errorLabel(t, typeof reason === 'string' ? reason : '', tf('screen.previewError')))
    } finally {
      if (seq === previewSeq.current) setPreviewBusy(false)
    }
  }

  async function submit() {
    const err = localError()
    if (err) {
      setSubmitError(err)
      return
    }
    const payload = buildScreenPayload(form)
    setBusy(true)
    setSubmitError('')
    setSuccessId('')
    try {
      const res = await api<{ task_id: string }>('screens', payload, submitKey.current)
      submitKey.current = crypto.randomUUID()
      setSuccessId(res.task_id)
      onSubmitted()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setSubmitError(errorLabel(t, typeof reason === 'string' ? reason : '', tf('screen.submitError')))
    } finally {
      setBusy(false)
    }
  }

  const usedFactors = useMemo(() => new Set(form.weights.map((row) => row.factor)), [form.weights])
  const dups = duplicateFactors(form.weights)
  const lakeCount = screenMeta.data?.instrument_count ?? screenMeta.data?.total_scanned

  return (
    <Panel
      title={tf('screen.workbenchTitle')}
      extra={
        <Space size={6} wrap>
          {screenMeta.data?.as_of && (
            <Tag>
              {tf('screen.asOfActual')} {screenMeta.data.as_of}
            </Tag>
          )}
          {lakeCount != null && (
            <Tag>
              {tf('screen.coverageScope')} {lakeCount}
            </Tag>
          )}
          <Tag color="blue">DuckDB + Polars · PIT</Tag>
        </Space>
      }
      testId="cross-section-screen-panel"
    >
      <p className="qa-dim formal-note">{tf('screen.coverageBounded')}</p>
      {screenMeta.error && <Alert type="warning" showIcon message={tf('screen.noLake')} action={<Link to="/data/syncs">{tf('screen.prepareData')}</Link>} />}
      {screenMeta.data && lakeCount === 0 && (
        <Alert type="warning" showIcon message={tf('screen.noLake')} action={<Link to="/data/syncs">{tf('screen.prepareData')}</Link>} />
      )}

      <div style={{ marginBottom: 12 }}>
        <div className="qa-small qa-dim" style={{ marginBottom: 6 }}>{tf('screen.templates')}</div>
        <Space wrap>
          {Object.values(TEMPLATES).map((template) => (
            <Button key={template.id} size="small" onClick={() => confirmTemplate(template.id)} disabled={busy}>
              {zh ? template.zh : template.en}
            </Button>
          ))}
          <Button size="small" disabled={busy} aria-pressed="true">
            {tf('screen.templateCustom')}
          </Button>
          {Object.values(TEMPLATES).map((template) => (
            <Button
              key={`${template.id}-weights`}
              size="small"
              type="dashed"
              disabled={busy}
              onClick={() => setForm((old) => applyWeightsOnly(old, template))}
            >
              {tf('screen.applyWeightsOnly')} · {zh ? template.zh : template.en}
            </Button>
          ))}
        </Space>
      </div>

      <Row gutter={[12, 12]}>
        <Col xs={24} md={5}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{tf('screen.dataSource')}</div>
          <Select
            style={{ width: '100%' }}
            value={form.source}
            onChange={(value) => patch({ source: value })}
            disabled={busy}
            options={[
              { value: 'pit_lake', label: zh ? '本地 PIT 列式数据湖' : 'Local PIT Columnar Lake' },
              { value: 'pit_dataset', label: tf('screen.frozenDataset') },
            ]}
          />
        </Col>
        {form.source === 'pit_dataset' && (
          <Col xs={24} md={7}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '选择 PIT 数据集' : 'PIT Dataset'}</div>
            <Select
              style={{ width: '100%' }}
              placeholder={zh ? '选择已准备的 PIT 数据集' : 'Select prepared PIT dataset'}
              value={form.pitDatasetId || undefined}
              onChange={(value) => patch({ pitDatasetId: value })}
              disabled={busy}
              options={(pitDatasets.data?.items ?? []).map((item) => ({
                value: item.id,
                label: `${item.start_date}~${item.end_date} (${item.instrument_count} ${zh ? '只' : 'stocks'}) · ${item.id.slice(0, 8)}`,
              }))}
            />
          </Col>
        )}
        <Col xs={24} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '时点日期 (留空最新)' : 'As-of Date'}</div>
          <Input placeholder="YYYY-MM-DD" value={form.asOf} onChange={(e) => patch({ asOf: e.target.value })} disabled={busy} />
        </Col>
        <Col xs={24} md={5}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '交易所范围' : 'Exchanges'}</div>
          <Select
            mode="multiple"
            style={{ width: '100%' }}
            placeholder={zh ? '全部市场 (SH/SZ/BJ)' : 'All (SH/SZ/BJ)'}
            value={form.exchanges}
            onChange={(value) => patch({ exchanges: value })}
            disabled={busy}
            options={[
              { value: 'SH', label: zh ? '上交所 (SH)' : 'SSE (SH)' },
              { value: 'SZ', label: zh ? '深交所 (SZ)' : 'SZSE (SZ)' },
              { value: 'BJ', label: zh ? '北交所 (BJ)' : 'BSE (BJ)' },
            ]}
          />
        </Col>
        <Col xs={24} md={form.source === 'pit_dataset' ? 24 : 10}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '行业筛选 (留空全行业)' : 'Industries (optional)'}</div>
          <Select
            mode="multiple"
            allowClear
            showSearch
            style={{ width: '100%' }}
            placeholder={zh ? '选择申万行业（支持多选搜索）' : 'Select industries'}
            value={form.industries}
            onChange={(value) => patch({ industries: value })}
            disabled={busy}
            options={(screenMeta.data?.industries ?? []).map((ind) => ({ value: ind, label: ind }))}
          />
        </Col>
      </Row>

      <div className="qa-small qa-dim" style={{ margin: '12px 0 6px' }}>{tf('screen.currentConditions')}</div>
      <Row gutter={[12, 12]}>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PE_TTM ≥ · {tf('screen.unitRatio')}</div>
          <InputNumber aria-label="PE_TTM min" style={{ width: '100%' }} value={form.peMin} onChange={(value) => patch({ peMin: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PE_TTM ≤ · {tf('screen.unitRatio')}</div>
          <InputNumber aria-label="PE_TTM max" style={{ width: '100%' }} value={form.peMax} onChange={(value) => patch({ peMax: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PB_MRQ ≥</div>
          <InputNumber style={{ width: '100%' }} value={form.pbMin} onChange={(value) => patch({ pbMin: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PB_MRQ ≤</div>
          <InputNumber style={{ width: '100%' }} value={form.pbMax} onChange={(value) => patch({ pbMax: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PS_TTM ≥</div>
          <InputNumber style={{ width: '100%' }} value={form.psMin} onChange={(value) => patch({ psMin: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PS_TTM ≤</div>
          <InputNumber style={{ width: '100%' }} value={form.psMax} onChange={(value) => patch({ psMax: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? 'ROE ≥' : 'ROE ≥'} · {tf('screen.unitDecimal')}</div>
          <InputNumber style={{ width: '100%' }} step={0.02} value={form.roeMin} onChange={(value) => patch({ roeMin: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '净利同比 ≥' : 'NP YoY ≥'} · {tf('screen.unitDecimal')}</div>
          <InputNumber style={{ width: '100%' }} step={0.05} value={form.yoyMin} onChange={(value) => patch({ yoyMin: value })} disabled={busy} />
        </Col>
      </Row>
      <Row gutter={[12, 12]} style={{ marginTop: 10 }}>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '资产负债率 ≤' : 'Debt ≤'} · {tf('screen.unitDecimal')}</div>
          <InputNumber style={{ width: '100%' }} step={0.05} value={form.debtMax} onChange={(value) => patch({ debtMax: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>CFO/NP ≥ · {tf('screen.unitDecimal')}</div>
          <InputNumber style={{ width: '100%' }} step={0.1} value={form.cfoMin} onChange={(value) => patch({ cfoMin: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '20日动量 ≥' : '20D Ret ≥'} · {tf('screen.unitDecimal')}</div>
          <InputNumber style={{ width: '100%' }} step={0.02} value={form.ret20Min} onChange={(value) => patch({ ret20Min: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '20日动量 ≤' : '20D Ret ≤'}</div>
          <InputNumber style={{ width: '100%' }} step={0.02} value={form.ret20Max} onChange={(value) => patch({ ret20Max: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '成交额 ≥' : 'Turnover ≥'} · {tf('screen.unitCny')}</div>
          <InputNumber style={{ width: '100%' }} step={10000000} value={form.minTurnover} onChange={(value) => patch({ minTurnover: value })} disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{tf('screen.coverage')}</div>
          <InputNumber
            style={{ width: '100%' }}
            min={0}
            max={100}
            step={1}
            value={form.coveragePct}
            onChange={(value) => patch({ coveragePct: value ?? 100 })}
            addonAfter="%"
            aria-label={tf('screen.coverage')}
            disabled={busy}
          />
        </Col>
      </Row>
      <p className="qa-dim formal-note">{tf('screen.coverageHint')}</p>
      {form.coveragePct < 100 && (
        <Alert type="warning" showIcon message={tf('screen.coverageWarn')} style={{ marginBottom: 8 }} data-testid="screen-coverage-warn" />
      )}

      <div style={{ marginTop: 14, padding: 12, borderRadius: 8, border: '1px solid var(--qa-border, #e5e7eb)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
            <strong style={{ fontSize: 13 }}>{professional ? tf('screen.advanced') : (zh ? '多因子综合评分权重' : 'Multi-Factor Composite Weights')}</strong>
            <Space wrap>
              <Select
                size="small"
                value={form.standardize}
                onChange={(value) => patch({ standardize: value })}
                disabled={busy}
                style={{ width: 125 }}
                options={[
                  { value: 'rank', label: zh ? 'Rank 分位 [0,1]' : 'Rank Pct [0,1]' },
                  { value: 'zscore', label: 'Z-Score' },
                ]}
              />
              <Select
                size="small"
                value={form.winsorize}
                onChange={(value) => patch({ winsorize: value })}
                disabled={busy}
                style={{ width: 130 }}
                options={[
                  { value: 'mad', label: zh ? 'MAD 去极值' : 'MAD Winsorize' },
                  { value: 'percentile', label: zh ? '分位缩尾 2.5%' : 'Pct 2.5% Clip' },
                  { value: 'none', label: zh ? '不去极值' : 'No Clip' },
                ]}
              />
              <InputNumber size="small" min={1} max={50} value={form.maxPerIndustry} onChange={(value) => patch({ maxPerIndustry: value })} placeholder="∞" addonBefore={zh ? '单行业≤' : 'Ind≤'} style={{ width: 125 }} disabled={busy} />
              <InputNumber size="small" min={1} max={500} value={form.topN} onChange={(value) => patch({ topN: value ?? 30 })} addonBefore="Top N" style={{ width: 120 }} disabled={busy} />
              <Button size="small" icon={<PlusOutlined />} onClick={addFactor} disabled={busy || form.weights.length >= FACTOR_OPTIONS.length}>
                {zh ? '添加因子' : 'Add Factor'}
              </Button>
            </Space>
          </div>
          {professional && (
            <Row gutter={[12, 12]} style={{ marginBottom: 10 }}>
              <Col xs={12} md={4}>
                <div className="qa-small qa-dim">RSI(14) ≥</div>
                <InputNumber style={{ width: '100%' }} value={form.rsiMin} onChange={(value) => patch({ rsiMin: value })} disabled={busy} />
              </Col>
              <Col xs={12} md={4}>
                <div className="qa-small qa-dim">RSI(14) ≤</div>
                <InputNumber style={{ width: '100%' }} value={form.rsiMax} onChange={(value) => patch({ rsiMax: value })} disabled={busy} />
              </Col>
              <Col xs={12} md={4}>
                <div className="qa-small qa-dim">{zh ? '5日波动率 ≤' : '5D Vol ≤'}</div>
                <InputNumber style={{ width: '100%' }} step={0.005} value={form.maxVol5} onChange={(value) => patch({ maxVol5: value })} disabled={busy} />
              </Col>
              <Col xs={12} md={4}>
                <div className="qa-small qa-dim">{zh ? '5日量比 ≥' : '5D Vol Ratio ≥'}</div>
                <InputNumber style={{ width: '100%' }} step={0.1} value={form.volRatioMin} onChange={(value) => patch({ volRatioMin: value })} disabled={busy} />
              </Col>
            </Row>
          )}
          {!professional && (
            <Row gutter={[12, 12]} style={{ marginBottom: 10 }}>
              <Col xs={12} md={4}>
                <div className="qa-small qa-dim">RSI(14) ≤</div>
                <InputNumber style={{ width: '100%' }} value={form.rsiMax} onChange={(value) => patch({ rsiMax: value })} disabled={busy} />
              </Col>
            </Row>
          )}
          <Space direction="vertical" style={{ width: '100%' }} size={8}>
            {form.weights.map((row) => (
              <div key={row.id} style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                <Select
                  style={{ minWidth: 260, flex: 1 }}
                  value={row.factor}
                  disabled={busy}
                  onChange={(value) => patch({ weights: form.weights.map((item) => (item.id === row.id ? { ...item, factor: value } : item)) })}
                  options={FACTOR_OPTIONS.map((item) => ({
                    value: item.value,
                    label: zh ? item.zh : item.en,
                    disabled: usedFactors.has(item.value) && item.value !== row.factor,
                  }))}
                />
                <Tooltip title={zh ? '正数表示越大越好，负数表示越小越好（如低PE）' : 'Positive = higher better; negative = lower better'}>
                  <InputNumber
                    step={0.05}
                    min={-5}
                    max={5}
                    value={row.weight}
                    disabled={busy}
                    addonBefore={zh ? '权重' : 'Weight'}
                    style={{ width: 150 }}
                    onChange={(value) => patch({ weights: form.weights.map((item) => (item.id === row.id ? { ...item, weight: value ?? 0 } : item)) })}
                  />
                </Tooltip>
                <Button size="small" danger type="text" icon={<DeleteOutlined />} disabled={busy || form.weights.length <= 1} onClick={() => patch({ weights: form.weights.filter((item) => item.id !== row.id) })} />
              </div>
            ))}
          </Space>
          {dups.length > 0 && <Alert type="error" showIcon message={tf('screen.duplicateFactor')} style={{ marginTop: 8 }} />}
        </div>

      <div className="formal-toolbar" style={{ marginTop: 12, justifyContent: 'space-between' }}>
        <Space size={16} wrap>
          <Space size={6}>
            <Switch size="small" checked={form.excludeSt} onChange={(value) => patch({ excludeSt: value })} disabled={busy} />
            <span className="qa-small">{zh ? '排除 ST / *ST' : 'Exclude ST'}</span>
          </Space>
          <Space size={6}>
            <Switch size="small" checked={form.excludeSuspended} onChange={(value) => patch({ excludeSuspended: value })} disabled={busy} />
            <span className="qa-small">{zh ? '排除停牌股' : 'Exclude Suspended'}</span>
          </Space>
          <Space size={6}>
            <Switch size="small" checked={form.requirePositiveVal} onChange={(value) => patch({ requirePositiveVal: value })} disabled={busy} />
            <Tooltip title={tf('screen.positiveValuationHint')}>
              <span className="qa-small">{tf('screen.positiveValuation')}</span>
            </Tooltip>
          </Space>
          <Space size={6}>
            <Switch size="small" checked={form.industryNeutral} onChange={(value) => patch({ industryNeutral: value })} disabled={busy} />
            <span className="qa-small">{zh ? '行业中性化' : 'Industry Neutral'}</span>
          </Space>
        </Space>
        <Space>
          <Button
            disabled={busy}
            onClick={() =>
              setForm((old) => ({
                ...DEFAULT_FORM,
                source: old.source,
                pitDatasetId: old.pitDatasetId,
                asOf: old.asOf,
                weights: DEFAULT_FORM.weights.map((row) => ({ ...row })),
              }))
            }
          >
            {tf('screen.reset')}
          </Button>
          <Button icon={<EyeOutlined />} loading={previewBusy} disabled={busy} onClick={() => void runPreview()}>
            {tf('screen.preview')}
          </Button>
          <Button type="primary" icon={<ThunderboltOutlined />} loading={busy} onClick={() => void submit()}>
            {tf('screen.run')}
          </Button>
        </Space>
      </div>

      {previewData && (
        <Alert
          type="info"
          showIcon
          style={{ marginTop: 10 }}
          data-testid="screen-preview-funnel"
          message={
            <Space wrap size={6}>
              <span>
                {tf('screen.funnel')}（{previewData.as_of}）：{tf('screen.funnelScanned')} {previewData.total_scanned} → {tf('screen.funnelMatched')} {previewData.matched_count} → {tf('screen.funnelEligible')} {previewData.eligible_count ?? tf('screen.notRecorded')} → {tf('screen.funnelSelected')} {previewData.total}
              </span>
              {previewData.industry_distribution.slice(0, 6).map((item) => (
                <Tag key={item.industry} color="geekblue">{item.industry} {item.count}</Tag>
              ))}
            </Space>
          }
          description={
            <div>
              {previewData.matched_count === 0 && <div>{tf('screen.funnelZeroMatched')}</div>}
              {previewData.matched_count > 0 && (previewData.eligible_count ?? 0) === 0 && <div>{tf('screen.funnelZeroEligible')}</div>}
              {(previewData.eligible_count ?? 0) > 0 && previewData.total === 0 && <div>{tf('screen.funnelZeroSelected')}</div>}
              {previewData.data_provenance?.note && <div className="qa-small qa-dim">{tf('screen.notFrozen')}</div>}
              {previewData.top_preview.length > 0 && (
                <span className="qa-small qa-dim">
                  {zh ? 'Top 5 预览：' : 'Top 5: '}
                  {previewData.top_preview
                    .map((item) => {
                      const missing = item.missing_factors?.length ? ` ${tf('screen.coverageMissing')}:${item.missing_factors.join(',')}` : ''
                      return `${item.instrument_id}${item.name ? `(${item.name})` : ''} [${item.composite_score?.toFixed(3) ?? '—'}]${missing}`
                    })
                    .join(' · ')}
                </span>
              )}
            </div>
          }
        />
      )}

      {previewError && <Alert type="error" showIcon message={`${tf('screen.previewError')}：${previewError}`} style={{ marginTop: 10 }} />}
      {submitError && <Alert type="error" showIcon message={`${tf('screen.submitError')}：${submitError}`} style={{ marginTop: 10 }} />}
      {successId && (
        <Alert
          type="success"
          showIcon
          style={{ marginTop: 10 }}
          message={
            <span>
              {zh ? `多因子选股任务已提交：${successId}` : `Cross-section screen submitted: ${successId}`}{' '}
              <Link to={`/screening/runs/${successId}`}>{zh ? '查看结果' : 'View result'}</Link>
            </span>
          }
        />
      )}
    </Panel>
  )
}

import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Col, Input, InputNumber, Row, Select, Space, Switch, Tag, Tooltip } from 'antd'
import { PlusOutlined, DeleteOutlined, ThunderboltOutlined, EyeOutlined } from '@ant-design/icons'
import { useFormal } from '../../context'
import { Panel, useLoad } from '../../kit'
import i18n from '../../i18n'
import { errorLabel } from '../shared'
import { useTranslation } from 'react-i18next'

type PitDatasetOption = { id: string; version: string; instrument_count: number; start_date: string; end_date: string }
type FactorWeightRow = { id: string; factor: string; weight: number }
type ScreenMeta = { engine: string; as_of: string; total_scanned: number; industries: string[] }
type ScreenPreview = {
  as_of: string
  total_scanned: number
  matched_count: number
  total: number
  industry_distribution: { industry: string; count: number }[]
  top_preview: { instrument_id: string; name: string; industry: string; composite_score: number | null }[]
}

const FACTOR_OPTIONS = [
  { value: 'return_20', zh: '20日动量 (return_20)', en: '20D Momentum (return_20)' },
  { value: 'return_5', zh: '5日动量 (return_5)', en: '5D Momentum (return_5)' },
  { value: 'pe_ttm', zh: '市盈率 PE_TTM (低优填负权重)', en: 'PE_TTM (negative = lower better)' },
  { value: 'pb_mrq', zh: '市净率 PB_MRQ (低优填负权重)', en: 'PB_MRQ (negative = lower better)' },
  { value: 'ps_ttm', zh: '市销率 PS_TTM', en: 'PS_TTM' },
  { value: 'roe', zh: '净资产收益率 ROE (PIT季报)', en: 'ROE (PIT Quarterly)' },
  { value: 'net_profit_yoy', zh: '净利润同比 (PIT季报)', en: 'Net Profit YoY (PIT)' },
  { value: 'debt_to_assets', zh: '资产负债率 (低优填负权重)', en: 'Debt/Assets (negative = lower better)' },
  { value: 'cfo_to_np', zh: '经营现金流/净利润 (盈利质量)', en: 'CFO/Net Profit' },
  { value: 'np_margin', zh: '销售净利率 (np_margin)', en: 'Net Profit Margin' },
  { value: 'gp_margin', zh: '毛利率 (gp_margin)', en: 'Gross Margin' },
  { value: 'volume_ratio_5', zh: '5日量比 (volume_ratio_5)', en: '5D Volume Ratio' },
  { value: 'ma_ratio_5_20', zh: '均线偏离 MA5/MA20', en: 'MA5/MA20 Ratio' },
  { value: 'volatility_5', zh: '5日波动率 (低波填负权重)', en: '5D Volatility (negative = low vol)' },
  { value: 'rsi_14', zh: 'RSI(14)', en: 'RSI(14)' },
  { value: 'turnover', zh: '成交额 (turnover)', en: 'Turnover' },
]

const PRESETS: Record<string, { zh: string; en: string; weights: { factor: string; weight: number }[] }> = {
  value_mom: {
    zh: '价值动量',
    en: 'Value + Momentum',
    weights: [
      { factor: 'pe_ttm', weight: -0.45 },
      { factor: 'pb_mrq', weight: -0.25 },
      { factor: 'return_20', weight: 0.3 },
    ],
  },
  growth_quality: {
    zh: '质量价值 (低PE+高ROE)',
    en: 'Quality Value (PE + ROE)',
    weights: [
      { factor: 'pe_ttm', weight: -0.35 },
      { factor: 'roe', weight: 0.35 },
      { factor: 'net_profit_yoy', weight: 0.2 },
      { factor: 'debt_to_assets', weight: -0.1 },
    ],
  },
  mean_reversion: {
    zh: '超卖反转',
    en: 'Oversold Reversal',
    weights: [
      { factor: 'rsi_14', weight: -0.6 },
      { factor: 'volume_ratio_5', weight: 0.4 },
    ],
  },
}

export function CrossSectionScreenPanel({ onSubmitted }: { onSubmitted: () => void }) {
  const { api, onExpired, can } = useFormal()
  const { t } = useTranslation()
  const zh = i18n.language !== 'en'
  const pitDatasets = useLoad<{ items: PitDatasetOption[] }>(can('pit.manage') ? 'pit-datasets' : null)
  const screenMeta = useLoad<ScreenMeta>('screens/meta')

  const [source, setSource] = useState<'pit_lake' | 'pit_dataset'>('pit_lake')
  const [pitDatasetId, setPitDatasetId] = useState('')
  const [asOf, setAsOf] = useState('')
  const [exchanges, setExchanges] = useState<string[]>([])
  const [industries, setIndustries] = useState<string[]>([])
  const [excludeSt, setExcludeSt] = useState(true)
  const [excludeSuspended, setExcludeSuspended] = useState(true)
  const [requirePositiveVal, setRequirePositiveVal] = useState(true)

  const [peMin, setPeMin] = useState<number | null>(0)
  const [peMax, setPeMax] = useState<number | null>(40)
  const [pbMax, setPbMax] = useState<number | null>(null)
  const [psMax, setPsMax] = useState<number | null>(null)
  const [roeMin, setRoeMin] = useState<number | null>(null)
  const [yoyMin, setYoyMin] = useState<number | null>(null)
  const [debtMax, setDebtMax] = useState<number | null>(null)
  const [cfoMin, setCfoMin] = useState<number | null>(null)
  const [ret20Min, setRet20Min] = useState<number | null>(null)
  const [ret20Max, setRet20Max] = useState<number | null>(null)
  const [maxVol5, setMaxVol5] = useState<number | null>(null)
  const [volRatioMin, setVolRatioMin] = useState<number | null>(null)
  const [minTurnover, setMinTurnover] = useState<number | null>(null)
  const [rsiMax, setRsiMax] = useState<number | null>(null)

  const [standardize, setStandardize] = useState<'rank' | 'zscore'>('rank')
  const [winsorize, setWinsorize] = useState<'mad' | 'percentile' | 'none'>('mad')
  const [industryNeutral, setIndustryNeutral] = useState(false)
  const [maxPerIndustry, setMaxPerIndustry] = useState<number | null>(null)
  const [topN, setTopN] = useState<number>(30)
  const [weights, setWeights] = useState<FactorWeightRow[]>([
    { id: 'w1', factor: 'pe_ttm', weight: -0.45 },
    { id: 'w2', factor: 'pb_mrq', weight: -0.25 },
    { id: 'w3', factor: 'return_20', weight: 0.3 },
  ])

  const [busy, setBusy] = useState(false)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [previewData, setPreviewData] = useState<ScreenPreview | null>(null)
  const [actionError, setActionError] = useState('')
  const [successId, setSuccessId] = useState('')
  const submitKey = useRef(crypto.randomUUID())

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
    setPreviewData(null)
  }, [
    source, pitDatasetId, asOf, exchanges.join(','), industries.join(','),
    excludeSt, excludeSuspended, requirePositiveVal,
    peMin, peMax, pbMax, psMax, roeMin, yoyMin, debtMax, cfoMin,
    ret20Min, ret20Max, maxVol5, volRatioMin, minTurnover, rsiMax,
    standardize, winsorize, industryNeutral, maxPerIndustry, topN, JSON.stringify(weights),
  ])

  function applyPreset(key: string) {
    const preset = PRESETS[key]
    if (!preset) return
    setWeights(preset.weights.map((w, i) => ({ id: `${key}-${i}`, factor: w.factor, weight: w.weight })))
  }

  function addFactor() {
    const used = new Set(weights.map((w) => w.factor))
    const next = FACTOR_OPTIONS.find((f) => !used.has(f.value))
    if (!next) return
    setWeights((old) => [...old, { id: crypto.randomUUID(), factor: next.value, weight: 0.2 }])
  }

  function buildPayload(): Record<string, unknown> | null {
    if (source === 'pit_dataset' && !pitDatasetId) {
      setActionError(zh ? '请选择一个 PIT 数据集' : 'Please select a PIT dataset')
      return null
    }
    const weightMap: Record<string, number> = {}
    for (const row of weights) {
      if (row.factor && Number.isFinite(row.weight)) weightMap[row.factor] = row.weight
    }
    if (Object.keys(weightMap).length === 0) {
      setActionError(zh ? '请至少配置一个评分因子' : 'Please configure at least one scoring factor')
      return null
    }
    const payload: Record<string, unknown> = {
      mode: 'cross_section',
      source,
      exclude_st: excludeSt,
      exclude_suspended: excludeSuspended,
      require_positive_valuation: requirePositiveVal,
      standardize,
      winsorize,
      industry_neutral: industryNeutral,
      top_n: topN,
      factor_weights: weightMap,
    }
    if (maxPerIndustry !== null) payload.max_per_industry = maxPerIndustry
    if (source === 'pit_dataset') payload.pit_dataset_id = pitDatasetId
    if (asOf.trim()) payload.as_of = asOf.trim()
    if (exchanges.length > 0) payload.exchanges = exchanges
    if (industries.length > 0) payload.industries = industries
    if (peMin !== null) payload.pe_ttm_min = peMin
    if (peMax !== null) payload.pe_ttm_max = peMax
    if (pbMax !== null) payload.pb_mrq_max = pbMax
    if (psMax !== null) payload.ps_ttm_max = psMax
    if (roeMin !== null) payload.roe_min = roeMin
    if (yoyMin !== null) payload.net_profit_yoy_min = yoyMin
    if (debtMax !== null) payload.debt_to_assets_max = debtMax
    if (cfoMin !== null) payload.cfo_to_np_min = cfoMin
    if (ret20Min !== null) payload.min_return_20 = ret20Min
    if (ret20Max !== null) payload.max_return_20 = ret20Max
    if (maxVol5 !== null) payload.max_volatility_5 = maxVol5
    if (volRatioMin !== null) payload.min_volume_ratio_5 = volRatioMin
    if (minTurnover !== null) payload.min_turnover = minTurnover
    if (rsiMax !== null) payload.rsi_14_max = rsiMax
    return payload
  }

  async function runPreview() {
    const payload = buildPayload()
    if (!payload) return
    setPreviewBusy(true)
    setActionError('')
    try {
      const res = await api<ScreenPreview>('screens/preview', payload, undefined, 'POST')
      setPreviewData(res)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('screenError')))
    } finally {
      setPreviewBusy(false)
    }
  }

  async function submit() {
    const payload = buildPayload()
    if (!payload) return
    setBusy(true)
    setActionError('')
    setSuccessId('')
    try {
      const res = await api<{ task_id: string }>('screens', payload, submitKey.current)
      submitKey.current = crypto.randomUUID()
      setSuccessId(res.task_id)
      onSubmitted()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('screenError')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel
      title={zh ? '全市场多条件 · 多因子横截面选股' : 'Full-Market Multi-Factor Cross-Section Screen'}
      extra={
        <Space size={6}>
          {screenMeta.data?.as_of && <Tag>{zh ? `湖最新 ${screenMeta.data.as_of}` : `Lake ${screenMeta.data.as_of}`}</Tag>}
          <Tag color="blue">DuckDB + Polars · PIT</Tag>
        </Space>
      }
      testId="cross-section-screen-panel"
    >
      <p className="qa-dim formal-note">
        {zh
          ? '基于本地 PIT 列式数据湖或冻结 PIT 数据集执行严格历史时点横截面筛选，支持 MAD 去极值、行业中性化、单行业上限与提交前命中数预览。'
          : 'Point-in-time cross-sectional screening over the local DuckDB+Polars PIT lake with winsorization, industry neutralization, caps, and dry-run preview.'}
      </p>

      <Row gutter={[12, 12]}>
        <Col xs={24} md={5}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '数据来源' : 'Data Source'}</div>
          <Select
            style={{ width: '100%' }}
            value={source}
            onChange={(v) => setSource(v)}
            disabled={busy}
            options={[
              { value: 'pit_lake', label: zh ? '本地 PIT 列式数据湖' : 'Local PIT Columnar Lake' },
              { value: 'pit_dataset', label: zh ? '指定 PIT 数据集' : 'Frozen PIT Dataset' },
            ]}
          />
        </Col>
        {source === 'pit_dataset' && (
          <Col xs={24} md={7}>
            <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '选择 PIT 数据集' : 'PIT Dataset'}</div>
            <Select
              style={{ width: '100%' }}
              placeholder={zh ? '选择已准备的 PIT 数据集' : 'Select prepared PIT dataset'}
              value={pitDatasetId || undefined}
              onChange={setPitDatasetId}
              disabled={busy}
              options={(pitDatasets.data?.items ?? []).map((d) => ({
                value: d.id,
                label: `${d.start_date}~${d.end_date} (${d.instrument_count} ${zh ? '只' : 'stocks'}) · ${d.id.slice(0, 8)}`,
              }))}
            />
          </Col>
        )}
        <Col xs={24} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '时点日期 (留空最新)' : 'As-of Date'}</div>
          <Input placeholder="YYYY-MM-DD" value={asOf} onChange={(e) => setAsOf(e.target.value)} disabled={busy} />
        </Col>
        <Col xs={24} md={5}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '交易所范围' : 'Exchanges'}</div>
          <Select
            mode="multiple"
            style={{ width: '100%' }}
            placeholder={zh ? '全部市场 (SH/SZ/BJ)' : 'All (SH/SZ/BJ)'}
            value={exchanges}
            onChange={setExchanges}
            disabled={busy}
            options={[
              { value: 'SH', label: zh ? '上交所 (SH)' : 'SSE (SH)' },
              { value: 'SZ', label: zh ? '深交所 (SZ)' : 'SZSE (SZ)' },
              { value: 'BJ', label: zh ? '北交所 (BJ)' : 'BSE (BJ)' },
            ]}
          />
        </Col>
        <Col xs={24} md={source === 'pit_dataset' ? 24 : 10}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '行业筛选 (留空全行业)' : 'Industries (optional)'}</div>
          <Select
            mode="multiple"
            allowClear
            showSearch
            style={{ width: '100%' }}
            placeholder={zh ? '选择申万行业（支持多选搜索）' : 'Select industries'}
            value={industries}
            onChange={setIndustries}
            disabled={busy}
            options={(screenMeta.data?.industries ?? []).map((ind) => ({ value: ind, label: ind }))}
          />
        </Col>
      </Row>

      <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PE_TTM ≥</div>
          <InputNumber style={{ width: '100%' }} value={peMin} onChange={setPeMin} placeholder="0" disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PE_TTM ≤</div>
          <InputNumber style={{ width: '100%' }} value={peMax} onChange={setPeMax} placeholder="40" disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PB_MRQ ≤</div>
          <InputNumber style={{ width: '100%' }} value={pbMax} onChange={setPbMax} placeholder="5.0" disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>PS_TTM ≤</div>
          <InputNumber style={{ width: '100%' }} value={psMax} onChange={setPsMax} placeholder="10.0" disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? 'ROE ≥ (PIT)' : 'ROE ≥ (PIT)'}</div>
          <InputNumber style={{ width: '100%' }} step={0.02} value={roeMin} onChange={setRoeMin} placeholder="0.10" disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '净利同比 ≥' : 'NP YoY ≥'}</div>
          <InputNumber style={{ width: '100%' }} step={0.05} value={yoyMin} onChange={setYoyMin} placeholder="0.10" disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '资产负债率 ≤' : 'Debt ≤'}</div>
          <InputNumber style={{ width: '100%' }} step={0.05} value={debtMax} onChange={setDebtMax} placeholder="0.60" disabled={busy} />
        </Col>
        <Col xs={12} md={3}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>CFO/NP ≥</div>
          <InputNumber style={{ width: '100%' }} step={0.1} value={cfoMin} onChange={setCfoMin} placeholder="0.80" disabled={busy} />
        </Col>
      </Row>

      <Row gutter={[12, 12]} style={{ marginTop: 10 }}>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '20日动量 ≥' : '20D Ret ≥'}</div>
          <InputNumber style={{ width: '100%' }} step={0.02} value={ret20Min} onChange={setRet20Min} placeholder="-0.10" disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '20日动量 ≤ (防追高)' : '20D Ret ≤'}</div>
          <InputNumber style={{ width: '100%' }} step={0.02} value={ret20Max} onChange={setRet20Max} placeholder="0.25" disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '5日波动率 ≤' : '5D Vol ≤'}</div>
          <InputNumber style={{ width: '100%' }} step={0.005} value={maxVol5} onChange={setMaxVol5} placeholder="0.05" disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '5日量比 ≥' : '5D Vol Ratio ≥'}</div>
          <InputNumber style={{ width: '100%' }} step={0.1} value={volRatioMin} onChange={setVolRatioMin} placeholder="1.0" disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>{zh ? '成交额 ≥ (元)' : 'Turnover ≥ (CNY)'}</div>
          <InputNumber style={{ width: '100%' }} step={10000000} value={minTurnover} onChange={setMinTurnover} placeholder="50000000" disabled={busy} />
        </Col>
        <Col xs={12} md={4}>
          <div className="qa-small qa-dim" style={{ marginBottom: 4 }}>RSI(14) ≤</div>
          <InputNumber style={{ width: '100%' }} step={5} value={rsiMax} onChange={setRsiMax} placeholder="75" disabled={busy} />
        </Col>
      </Row>

      <div style={{ marginTop: 14, padding: 12, borderRadius: 8, border: '1px solid var(--qa-border, #e5e7eb)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
          <Space wrap>
            <strong style={{ fontSize: 13 }}>{zh ? '多因子综合评分权重' : 'Multi-Factor Composite Weights'}</strong>
            {Object.entries(PRESETS).map(([k, p]) => (
              <Button key={k} size="small" onClick={() => applyPreset(k)} disabled={busy}>
                {zh ? p.zh : p.en}
              </Button>
            ))}
          </Space>
          <Space wrap>
            <Select
              size="small"
              value={standardize}
              onChange={(v) => setStandardize(v)}
              disabled={busy}
              style={{ width: 125 }}
              options={[
                { value: 'rank', label: zh ? 'Rank 分位 [0,1]' : 'Rank Pct [0,1]' },
                { value: 'zscore', label: 'Z-Score' },
              ]}
            />
            <Select
              size="small"
              value={winsorize}
              onChange={(v) => setWinsorize(v)}
              disabled={busy}
              style={{ width: 130 }}
              options={[
                { value: 'mad', label: zh ? 'MAD 去极值' : 'MAD Winsorize' },
                { value: 'percentile', label: zh ? '分位缩尾 2.5%' : 'Pct 2.5% Clip' },
                { value: 'none', label: zh ? '不去极值' : 'No Clip' },
              ]}
            />
            <InputNumber
              size="small"
              min={1}
              max={50}
              value={maxPerIndustry}
              onChange={setMaxPerIndustry}
              placeholder="∞"
              addonBefore={zh ? '单行业≤' : 'Ind≤'}
              style={{ width: 125 }}
              disabled={busy}
            />
            <InputNumber size="small" min={1} max={500} value={topN} onChange={(v) => setTopN(v ?? 30)} addonBefore="Top N" style={{ width: 120 }} disabled={busy} />
            <Button size="small" icon={<PlusOutlined />} onClick={addFactor} disabled={busy || weights.length >= FACTOR_OPTIONS.length}>
              {zh ? '添加因子' : 'Add Factor'}
            </Button>
          </Space>
        </div>

        <Space direction="vertical" style={{ width: '100%' }} size={8}>
          {weights.map((row) => (
            <div key={row.id} style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
              <Select
                style={{ minWidth: 260, flex: 1 }}
                value={row.factor}
                disabled={busy}
                onChange={(val) => setWeights((old) => old.map((r) => (r.id === row.id ? { ...r, factor: val } : r)))}
                options={FACTOR_OPTIONS.map((f) => ({ value: f.value, label: zh ? f.zh : f.en }))}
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
                  onChange={(val) => setWeights((old) => old.map((r) => (r.id === row.id ? { ...r, weight: val ?? 0 } : r)))}
                />
              </Tooltip>
              <Button
                size="small"
                danger
                type="text"
                icon={<DeleteOutlined />}
                disabled={busy || weights.length <= 1}
                onClick={() => setWeights((old) => old.filter((r) => r.id !== row.id))}
              />
            </div>
          ))}
        </Space>
      </div>

      <div className="formal-toolbar" style={{ marginTop: 12, justifyContent: 'space-between' }}>
        <Space size={16} wrap>
          <Space size={6}>
            <Switch size="small" checked={excludeSt} onChange={setExcludeSt} disabled={busy} />
            <span className="qa-small">{zh ? '排除 ST / *ST' : 'Exclude ST'}</span>
          </Space>
          <Space size={6}>
            <Switch size="small" checked={excludeSuspended} onChange={setExcludeSuspended} disabled={busy} />
            <span className="qa-small">{zh ? '排除停牌股' : 'Exclude Suspended'}</span>
          </Space>
          <Space size={6}>
            <Switch size="small" checked={requirePositiveVal} onChange={setRequirePositiveVal} disabled={busy} />
            <span className="qa-small">{zh ? '剔除负 PE/PB' : 'Positive PE/PB'}</span>
          </Space>
          <Space size={6}>
            <Switch size="small" checked={industryNeutral} onChange={setIndustryNeutral} disabled={busy} />
            <span className="qa-small">{zh ? '行业中性化' : 'Industry Neutral'}</span>
          </Space>
        </Space>
        <Space>
          <Button icon={<EyeOutlined />} loading={previewBusy} disabled={busy} onClick={() => void runPreview()}>
            {zh ? '预览命中数' : 'Preview'}
          </Button>
          <Button type="primary" icon={<ThunderboltOutlined />} loading={busy} onClick={() => void submit()}>
            {zh ? '运行全市场多因子选股' : 'Run Multi-Factor Screen'}
          </Button>
        </Space>
      </div>

      {previewData && (
        <Alert
          type="info"
          showIcon
          style={{ marginTop: 10 }}
          message={
            <Space wrap size={6}>
              <span>
                {zh
                  ? `预览（截至 ${previewData.as_of}）：扫描 ${previewData.total_scanned} 只 → 命中 ${previewData.matched_count} 只 → 入选 ${previewData.total} 只`
                  : `Preview (${previewData.as_of}): scanned ${previewData.total_scanned} → matched ${previewData.matched_count} → top ${previewData.total}`}
              </span>
              {previewData.industry_distribution.slice(0, 6).map((item) => (
                <Tag key={item.industry} color="geekblue">{item.industry} {item.count}</Tag>
              ))}
            </Space>
          }
          description={
            previewData.top_preview.length > 0 ? (
              <span className="qa-small qa-dim">
                {zh ? 'Top 5 预览：' : 'Top 5: '}
                {previewData.top_preview
                  .map((x) => `${x.instrument_id}${x.name ? `(${x.name})` : ''} [${x.composite_score?.toFixed(3) ?? '—'}]`)
                  .join(' · ')}
              </span>
            ) : undefined
          }
        />
      )}

      {actionError && <Alert type="error" showIcon message={actionError} style={{ marginTop: 10 }} />}
      {successId && (
        <Alert
          type="success"
          showIcon
          style={{ marginTop: 10 }}
          message={zh ? `多因子选股任务已提交：${successId}` : `Cross-section screen submitted: ${successId}`}
        />
      )}
    </Panel>
  )
}

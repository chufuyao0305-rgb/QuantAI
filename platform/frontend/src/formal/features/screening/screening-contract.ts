export type FactorWeightRow = { id: string; factor: string; weight: number }

export type ScreenFormState = {
  source: 'pit_lake' | 'pit_dataset'
  pitDatasetId: string
  asOf: string
  exchanges: string[]
  industries: string[]
  excludeSt: boolean
  excludeSuspended: boolean
  requirePositiveVal: boolean
  peMin: number | null
  peMax: number | null
  pbMin: number | null
  pbMax: number | null
  psMin: number | null
  psMax: number | null
  roeMin: number | null
  yoyMin: number | null
  debtMax: number | null
  cfoMin: number | null
  ret20Min: number | null
  ret20Max: number | null
  maxVol5: number | null
  volRatioMin: number | null
  minTurnover: number | null
  rsiMin: number | null
  rsiMax: number | null
  standardize: 'rank' | 'zscore'
  winsorize: 'mad' | 'percentile' | 'none'
  industryNeutral: boolean
  maxPerIndustry: number | null
  topN: number
  coveragePct: number
  weights: FactorWeightRow[]
}

export type ScreenTemplate = {
  id: string
  version: number
  zh: string
  en: string
  apply: Partial<Omit<ScreenFormState, 'weights'>> & { weights: { factor: string; weight: number }[] }
}

export const FACTOR_OPTIONS = [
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

export const DEFAULT_FORM: ScreenFormState = {
  source: 'pit_lake',
  pitDatasetId: '',
  asOf: '',
  exchanges: [],
  industries: [],
  excludeSt: true,
  excludeSuspended: true,
  requirePositiveVal: true,
  peMin: 0,
  peMax: 40,
  pbMin: null,
  pbMax: null,
  psMin: null,
  psMax: null,
  roeMin: null,
  yoyMin: null,
  debtMax: null,
  cfoMin: null,
  ret20Min: null,
  ret20Max: null,
  maxVol5: null,
  volRatioMin: null,
  minTurnover: null,
  rsiMin: null,
  rsiMax: null,
  standardize: 'rank',
  winsorize: 'mad',
  industryNeutral: false,
  maxPerIndustry: null,
  topN: 30,
  coveragePct: 100,
  weights: [
    { id: 'w1', factor: 'pe_ttm', weight: -0.45 },
    { id: 'w2', factor: 'pb_mrq', weight: -0.25 },
    { id: 'w3', factor: 'return_20', weight: 0.3 },
  ],
}

export const TEMPLATES: Record<string, ScreenTemplate> = {
  value_mom: {
    id: 'value_mom',
    version: 1,
    zh: '价值动量',
    en: 'Value + Momentum',
    apply: {
      excludeSt: true,
      excludeSuspended: true,
      requirePositiveVal: true,
      peMin: 0,
      peMax: 40,
      pbMin: null,
      pbMax: null,
      psMin: null,
      psMax: null,
      roeMin: null,
      yoyMin: null,
      debtMax: null,
      cfoMin: null,
      ret20Min: null,
      ret20Max: null,
      maxVol5: null,
      volRatioMin: null,
      minTurnover: null,
      rsiMin: null,
      rsiMax: null,
      standardize: 'rank',
      winsorize: 'mad',
      industryNeutral: false,
      maxPerIndustry: null,
      topN: 30,
      coveragePct: 100,
      weights: [
        { factor: 'pe_ttm', weight: -0.45 },
        { factor: 'pb_mrq', weight: -0.25 },
        { factor: 'return_20', weight: 0.3 },
      ],
    },
  },
  growth_quality: {
    id: 'growth_quality',
    version: 1,
    zh: '质量价值',
    en: 'Quality Value',
    apply: {
      excludeSt: true,
      excludeSuspended: true,
      requirePositiveVal: true,
      peMin: 0,
      peMax: 40,
      pbMin: null,
      pbMax: null,
      psMin: null,
      psMax: null,
      roeMin: 0.1,
      yoyMin: null,
      debtMax: 0.6,
      cfoMin: null,
      ret20Min: null,
      ret20Max: null,
      maxVol5: null,
      volRatioMin: null,
      minTurnover: null,
      rsiMin: null,
      rsiMax: null,
      standardize: 'rank',
      winsorize: 'mad',
      industryNeutral: false,
      maxPerIndustry: null,
      topN: 30,
      coveragePct: 100,
      weights: [
        { factor: 'pe_ttm', weight: -0.35 },
        { factor: 'roe', weight: 0.35 },
        { factor: 'net_profit_yoy', weight: 0.2 },
        { factor: 'debt_to_assets', weight: -0.1 },
      ],
    },
  },
  mean_reversion: {
    id: 'mean_reversion',
    version: 1,
    zh: '超卖反转',
    en: 'Oversold Reversal',
    apply: {
      excludeSt: true,
      excludeSuspended: true,
      requirePositiveVal: true,
      peMin: null,
      peMax: null,
      pbMin: null,
      pbMax: null,
      psMin: null,
      psMax: null,
      roeMin: null,
      yoyMin: null,
      debtMax: null,
      cfoMin: null,
      ret20Min: null,
      ret20Max: null,
      maxVol5: null,
      volRatioMin: null,
      minTurnover: null,
      rsiMin: null,
      rsiMax: 30,
      standardize: 'rank',
      winsorize: 'mad',
      industryNeutral: false,
      maxPerIndustry: null,
      topN: 30,
      coveragePct: 100,
      weights: [
        { factor: 'rsi_14', weight: -0.6 },
        { factor: 'volume_ratio_5', weight: 0.4 },
      ],
    },
  },
}

export function duplicateFactors(rows: FactorWeightRow[]): string[] {
  const seen = new Set<string>()
  const dups: string[] = []
  for (const row of rows) {
    if (!row.factor) continue
    if (seen.has(row.factor)) dups.push(row.factor)
    else seen.add(row.factor)
  }
  return dups
}

export function validateWeightRows(rows: FactorWeightRow[]): string | null {
  if (!rows.length) return 'screen.weightsEmpty'
  if (duplicateFactors(rows).length) return 'screen.duplicateFactor'
  if (rows.some((row) => !row.factor || !Number.isFinite(row.weight))) return 'screen.weightsEmpty'
  if (rows.every((row) => row.weight === 0)) return 'screen.weightsAllZero'
  return null
}

export function invertedRanges(form: ScreenFormState): string[] {
  const pairs: [number | null, number | null, string][] = [
    [form.peMin, form.peMax, 'PE_TTM'],
    [form.pbMin, form.pbMax, 'PB_MRQ'],
    [form.psMin, form.psMax, 'PS_TTM'],
    [form.ret20Min, form.ret20Max, 'return_20'],
    [form.rsiMin, form.rsiMax, 'RSI(14)'],
  ]
  return pairs.filter(([low, high]) => low !== null && high !== null && low > high).map(([, , name]) => name)
}

export function validateForm(form: ScreenFormState): string | null {
  const weights = validateWeightRows(form.weights)
  if (weights) return weights
  if (invertedRanges(form).length) return 'screen.rangeInvalid'
  if (!Number.isFinite(form.coveragePct) || form.coveragePct < 0 || form.coveragePct > 100) return 'screen.coverageInvalid'
  if (form.source === 'pit_dataset' && !form.pitDatasetId) return 'PIT_DATASET_REQUIRED'
  return null
}

export function acceptPreview(requestSeq: number, currentSeq: number): boolean {
  return requestSeq === currentSeq
}

export function formFingerprint(form: ScreenFormState): string {
  return JSON.stringify({
    ...form,
    weights: form.weights.map((row) => [row.factor, row.weight]),
  })
}

function putNumber(payload: Record<string, unknown>, key: string, value: number | null) {
  if (value !== null && Number.isFinite(value)) payload[key] = value
}

export function buildScreenPayload(form: ScreenFormState): Record<string, unknown> {
  const weightMap: Record<string, number> = {}
  for (const row of form.weights) weightMap[row.factor] = row.weight
  const payload: Record<string, unknown> = {
    mode: 'cross_section',
    source: form.source,
    exclude_st: form.excludeSt,
    exclude_suspended: form.excludeSuspended,
    require_positive_valuation: form.requirePositiveVal,
    standardize: form.standardize,
    winsorize: form.winsorize,
    industry_neutral: form.industryNeutral,
    top_n: form.topN,
    factor_weights: weightMap,
    min_factor_coverage: Number((form.coveragePct / 100).toFixed(6)),
  }
  if (form.maxPerIndustry !== null) payload.max_per_industry = form.maxPerIndustry
  if (form.source === 'pit_dataset') payload.pit_dataset_id = form.pitDatasetId
  if (form.asOf.trim()) payload.as_of = form.asOf.trim()
  if (form.exchanges.length) payload.exchanges = form.exchanges
  if (form.industries.length) payload.industries = form.industries
  putNumber(payload, 'pe_ttm_min', form.peMin)
  putNumber(payload, 'pe_ttm_max', form.peMax)
  putNumber(payload, 'pb_mrq_min', form.pbMin)
  putNumber(payload, 'pb_mrq_max', form.pbMax)
  putNumber(payload, 'ps_ttm_min', form.psMin)
  putNumber(payload, 'ps_ttm_max', form.psMax)
  putNumber(payload, 'roe_min', form.roeMin)
  putNumber(payload, 'net_profit_yoy_min', form.yoyMin)
  putNumber(payload, 'debt_to_assets_max', form.debtMax)
  putNumber(payload, 'cfo_to_np_min', form.cfoMin)
  putNumber(payload, 'min_return_20', form.ret20Min)
  putNumber(payload, 'max_return_20', form.ret20Max)
  putNumber(payload, 'max_volatility_5', form.maxVol5)
  putNumber(payload, 'min_volume_ratio_5', form.volRatioMin)
  putNumber(payload, 'min_turnover', form.minTurnover)
  putNumber(payload, 'rsi_14_min', form.rsiMin)
  putNumber(payload, 'rsi_14_max', form.rsiMax)
  return payload
}

export function applyTemplate(form: ScreenFormState, template: ScreenTemplate): ScreenFormState {
  const next: ScreenFormState = {
    ...DEFAULT_FORM,
    source: form.source,
    pitDatasetId: form.pitDatasetId,
    asOf: form.asOf,
    exchanges: form.exchanges,
    industries: form.industries,
    ...template.apply,
    weights: template.apply.weights.map((row, index) => ({
      id: `${template.id}-${index}`,
      factor: row.factor,
      weight: row.weight,
    })),
  }
  return next
}

export function applyWeightsOnly(form: ScreenFormState, template: ScreenTemplate): ScreenFormState {
  return {
    ...form,
    weights: template.apply.weights.map((row, index) => ({
      id: `${template.id}-w-${index}`,
      factor: row.factor,
      weight: row.weight,
    })),
  }
}

export function rulesToForm(rules: Record<string, unknown> | null | undefined): ScreenFormState {
  const form = { ...DEFAULT_FORM, weights: DEFAULT_FORM.weights.map((row) => ({ ...row })) }
  if (!rules) return form
  form.source = rules.source === 'pit_dataset' ? 'pit_dataset' : 'pit_lake'
  form.pitDatasetId = typeof rules.pit_dataset_id === 'string' ? rules.pit_dataset_id : ''
  form.asOf = typeof rules.as_of === 'string' ? rules.as_of : ''
  form.exchanges = Array.isArray(rules.exchanges) ? (rules.exchanges as string[]) : []
  form.industries = Array.isArray(rules.industries) ? (rules.industries as string[]) : []
  form.excludeSt = rules.exclude_st !== false
  form.excludeSuspended = rules.exclude_suspended !== false
  form.requirePositiveVal = Boolean(rules.require_positive_valuation)
  const num = (key: string): number | null => {
    const value = rules[key]
    return typeof value === 'number' && Number.isFinite(value) ? value : null
  }
  form.peMin = num('pe_ttm_min')
  form.peMax = num('pe_ttm_max')
  form.pbMin = num('pb_mrq_min')
  form.pbMax = num('pb_mrq_max')
  form.psMin = num('ps_ttm_min')
  form.psMax = num('ps_ttm_max')
  form.roeMin = num('roe_min')
  form.yoyMin = num('net_profit_yoy_min')
  form.debtMax = num('debt_to_assets_max')
  form.cfoMin = num('cfo_to_np_min')
  form.ret20Min = num('min_return_20')
  form.ret20Max = num('max_return_20')
  form.maxVol5 = num('max_volatility_5')
  form.volRatioMin = num('min_volume_ratio_5')
  form.minTurnover = num('min_turnover')
  form.rsiMin = num('rsi_14_min')
  form.rsiMax = num('rsi_14_max')
  form.standardize = rules.standardize === 'zscore' ? 'zscore' : 'rank'
  form.winsorize = rules.winsorize === 'percentile' || rules.winsorize === 'none' ? rules.winsorize : 'mad'
  form.industryNeutral = Boolean(rules.industry_neutral)
  form.maxPerIndustry = typeof rules.max_per_industry === 'number' ? rules.max_per_industry : null
  form.topN = typeof rules.top_n === 'number' ? rules.top_n : 30
  form.coveragePct = typeof rules.min_factor_coverage === 'number' ? Math.round(rules.min_factor_coverage * 10000) / 100 : 100
  const weights = rules.factor_weights
  if (weights && typeof weights === 'object') {
    form.weights = Object.entries(weights as Record<string, number>).map(([factor, weight], index) => ({
      id: `reuse-${index}`,
      factor,
      weight: Number(weight),
    }))
  }
  return form
}

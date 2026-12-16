import type {
  AiAnalysis,
  AlertEvent,
  AlertRule,
  AuditEvent,
  Backtest,
  Backup,
  Budget,
  DataQualityCheck,
  DataSource,
  DataSync,
  Db,
  DictionaryEntry,
  Evidence,
  Experiment,
  Factor,
  FactorEvaluation,
  HealthComponent,
  Instrument,
  LedgerEntry,
  Member,
  ModelConfig,
  NewsItem,
  NewsTopic,
  PaperAccount,
  PaperFill,
  PaperOrder,
  Portfolio,
  PortfolioPosition,
  Prediction,
  QuantDataset,
  QuantModel,
  Quote,
  RebalancePlan,
  Report,
  Role,
  Schedule,
  Screen,
  ScreenCandidate,
  ScreenRun,
  Snapshot,
  Strategy,
  Task,
  TaskKind,
  TaskStatus,
  UsageRecord,
  WatchlistGroup,
  Workflow,
} from '@/mock/types'
import { buildMetrics, generateBacktestOrders, hashString, mulberry32, round } from '@/mock/series'

const BASE = Date.parse('2026-12-12T15:30:00+08:00')
const iso = (minutesAgo: number): string => new Date(BASE - minutesAgo * 60_000).toISOString()
const dateOnly = (daysAgo: number): string => new Date(BASE - daysAgo * 86_400_000).toISOString().slice(0, 10)

interface InstrumentRow {
  symbol: string
  nameZh: string
  nameEn: string
  market: 'CN' | 'HK' | 'US'
  exchange: string
  industry: string
  industryEn: string
  base: number
  board: string
  status?: Instrument['status']
}

/** 演示用虚拟发行人：代码形态真实、名称与行情数值均为虚构，不与真实发行人数据对应 */
const INSTRUMENT_ROWS: InstrumentRow[] = [
  { symbol: '600418', nameZh: '华辰精工', nameEn: 'Huachen Precision', market: 'CN', exchange: 'SSE', industry: '工业自动化', industryEn: 'Industrial Automation', base: 38.5, board: '主板' },
  { symbol: '600519', nameZh: '云岭酒业', nameEn: 'Yunling Spirits', market: 'CN', exchange: 'SSE', industry: '食品饮料', industryEn: 'Food & Beverage', base: 1620, board: '主板' },
  { symbol: '600036', nameZh: '中盛银行', nameEn: 'Zhongsheng Bank', market: 'CN', exchange: 'SSE', industry: '银行', industryEn: 'Banking', base: 34.2, board: '主板' },
  { symbol: '601318', nameZh: '恒安保险', nameEn: 'Hengan Insurance', market: 'CN', exchange: 'SSE', industry: '保险', industryEn: 'Insurance', base: 48.6, board: '主板' },
  { symbol: '600030', nameZh: '华泰证券', nameEn: 'Huatai Securities', market: 'CN', exchange: 'SSE', industry: '券商', industryEn: 'Brokerage', base: 24.1, board: '主板' },
  { symbol: '601012', nameZh: '辰光新能', nameEn: 'Chenguang Solar', market: 'CN', exchange: 'SSE', industry: '电力设备', industryEn: 'Power Equipment', base: 21.8, board: '主板' },
  { symbol: '600276', nameZh: '瑞康医药', nameEn: 'Ruikang Pharma', market: 'CN', exchange: 'SSE', industry: '医药', industryEn: 'Pharmaceuticals', base: 46.3, board: '主板' },
  { symbol: '600887', nameZh: '北辰乳业', nameEn: 'Beichen Dairy', market: 'CN', exchange: 'SSE', industry: '食品饮料', industryEn: 'Food & Beverage', base: 28.9, board: '主板' },
  { symbol: '601899', nameZh: '紫金资源', nameEn: 'Zijin Resources', market: 'CN', exchange: 'SSE', industry: '有色', industryEn: 'Non-ferrous Metals', base: 17.4, board: '主板' },
  { symbol: '600089', nameZh: '特变电工', nameEn: 'Tebian Electric', market: 'CN', exchange: 'SSE', industry: '电力设备', industryEn: 'Power Equipment', base: 15.2, board: '主板' },
  { symbol: '000938', nameZh: '紫光数字', nameEn: 'Ziguang Digital', market: 'CN', exchange: 'SZSE', industry: '云计算', industryEn: 'Cloud Computing', base: 22.7, board: '主板' },
  { symbol: '000063', nameZh: '中兴通讯', nameEn: 'Zhongxing Telecom', market: 'CN', exchange: 'SZSE', industry: '通信设备', industryEn: 'Telecom Equipment', base: 31.5, board: '主板' },
  { symbol: '000002', nameZh: '万城地产', nameEn: 'Wancheng Estate', market: 'CN', exchange: 'SZSE', industry: '房地产', industryEn: 'Real Estate', base: 9.6, board: '主板' },
  { symbol: '000858', nameZh: '五谷春', nameEn: 'Wugu Chun', market: 'CN', exchange: 'SZSE', industry: '食品饮料', industryEn: 'Food & Beverage', base: 132.4, board: '主板' },
  { symbol: '002415', nameZh: '海康智联', nameEn: 'Hikvision Link', market: 'CN', exchange: 'SZSE', industry: '消费电子', industryEn: 'Consumer Electronics', base: 29.8, board: '主板' },
  { symbol: '002594', nameZh: '比迪汽车', nameEn: 'Bidi Auto', market: 'CN', exchange: 'SZSE', industry: '汽车零部件', industryEn: 'Auto Parts', base: 218.6, board: '主板' },
  { symbol: '002230', nameZh: '科大讯飞', nameEn: 'Iflytek', market: 'CN', exchange: 'SZSE', industry: '软件服务', industryEn: 'Software', base: 48.9, board: '主板' },
  { symbol: '300750', nameZh: '宁新能源', nameEn: 'Ning New Energy', market: 'CN', exchange: 'SZSE', industry: '电池', industryEn: 'Battery', base: 176.2, board: '创业板' },
  { symbol: '300059', nameZh: '东方财富', nameEn: 'East Money', market: 'CN', exchange: 'SZSE', industry: '券商', industryEn: 'Brokerage', base: 18.7, board: '创业板' },
  { symbol: '300124', nameZh: '汇川技术', nameEn: 'Huichuan Tech', market: 'CN', exchange: 'SZSE', industry: '工业自动化', industryEn: 'Industrial Automation', base: 61.3, board: '创业板' },
  { symbol: '300760', nameZh: '迈瑞医疗', nameEn: 'Mindray Medical', market: 'CN', exchange: 'SZSE', industry: '医疗器械', industryEn: 'Medical Devices', base: 258.4, board: '创业板' },
  { symbol: '688981', nameZh: '中芯集成', nameEn: 'SMIC Integration', market: 'CN', exchange: 'SSE', industry: '半导体', industryEn: 'Semiconductors', base: 52.7, board: '科创板' },
  { symbol: '688111', nameZh: '金山办公', nameEn: 'Kingsoft Office', market: 'CN', exchange: 'SSE', industry: '软件服务', industryEn: 'Software', base: 286.1, board: '科创板' },
  { symbol: '688036', nameZh: '传音控股', nameEn: 'Transsion', market: 'CN', exchange: 'SSE', industry: '消费电子', industryEn: 'Consumer Electronics', base: 118.4, board: '科创板' },
  { symbol: '601668', nameZh: '中建集团', nameEn: 'CSCEC Group', market: 'CN', exchange: 'SSE', industry: '建筑', industryEn: 'Construction', base: 5.7, board: '主板' },
  { symbol: '601088', nameZh: '神华能源', nameEn: 'Shenhua Energy', market: 'CN', exchange: 'SSE', industry: '煤炭', industryEn: 'Coal', base: 39.2, board: '主板' },
  { symbol: '600900', nameZh: '长江电力', nameEn: 'Yangtze Power', market: 'CN', exchange: 'SSE', industry: '电力设备', industryEn: 'Power Equipment', base: 27.6, board: '主板' },
  { symbol: '603288', nameZh: '海天味业', nameEn: 'Haitian Flavoring', market: 'CN', exchange: 'SSE', industry: '食品饮料', industryEn: 'Food & Beverage', base: 78.3, board: '主板' },
  { symbol: '600585', nameZh: '海螺水泥', nameEn: 'Conch Cement', market: 'CN', exchange: 'SSE', industry: '建材', industryEn: 'Building Materials', base: 26.8, board: '主板' },
  { symbol: '002714', nameZh: '牧原食品', nameEn: 'Muyuan Foods', market: 'CN', exchange: 'SZSE', industry: '农业', industryEn: 'Agriculture', base: 44.1, board: '主板' },
  { symbol: '600703', nameZh: '三安光电', nameEn: 'Sanan Optoelectronics', market: 'CN', exchange: 'SSE', industry: '半导体', industryEn: 'Semiconductors', base: 16.9, board: '主板', status: 'st' },
  { symbol: '601127', nameZh: '赛力汽车', nameEn: 'Seres Auto', market: 'CN', exchange: 'SSE', industry: '汽车零部件', industryEn: 'Auto Parts', base: 96.2, board: '主板' },
  { symbol: '0700', nameZh: '恒宇科技', nameEn: 'Hengyu Tech', market: 'HK', exchange: 'HKEX', industry: '软件服务', industryEn: 'Software', base: 402.6, board: '主板' },
  { symbol: '9988', nameZh: '云海商务', nameEn: 'Yunhai Commerce', market: 'HK', exchange: 'HKEX', industry: '云计算', industryEn: 'Cloud Computing', base: 118.9, board: '主板' },
  { symbol: '3690', nameZh: '聚食科技', nameEn: 'Jushi Local', market: 'HK', exchange: 'HKEX', industry: '消费电子', industryEn: 'Consumer Electronics', base: 132.5, board: '主板' },
  { symbol: 'NVDA', nameZh: '英伟达演示', nameEn: 'NVDA Demo', market: 'US', exchange: 'NASDAQ', industry: '半导体', industryEn: 'Semiconductors', base: 178.4, board: '主板' },
  { symbol: 'AAPL', nameZh: '苹果演示', nameEn: 'AAPL Demo', market: 'US', exchange: 'NASDAQ', industry: '消费电子', industryEn: 'Consumer Electronics', base: 246.8, board: '主板' },
  { symbol: 'MSFT', nameZh: '微软演示', nameEn: 'MSFT Demo', market: 'US', exchange: 'NASDAQ', industry: '软件服务', industryEn: 'Software', base: 512.3, board: '主板' },
]

function buildInstruments(): Instrument[] {
  return INSTRUMENT_ROWS.map((r) => ({
    id: `${r.market}:${r.symbol}`,
    symbol: r.symbol,
    nameZh: r.nameZh,
    nameEn: r.nameEn,
    market: r.market,
    exchange: r.exchange,
    currency: r.market === 'CN' ? 'CNY' : r.market === 'HK' ? 'HKD' : 'USD',
    industry: r.industryEn,
    industryZh: r.industry,
    board: r.board,
    listedAt: `20${10 + (hashString(r.symbol) % 14)}-0${1 + (hashString(r.nameZh) % 9)}-1${hashString(r.symbol) % 9}`,
    status: r.status ?? 'listed',
    lotSize: r.market === 'CN' ? (r.symbol.startsWith('688') ? 200 : 100) : r.market === 'HK' ? 100 : 1,
    isDemo: true,
  }))
}

function buildQuote(ins: Instrument, row: InstrumentRow): Quote {
  const rand = mulberry32(hashString(`quote:${ins.id}`))
  const pct = round((rand() - 0.46) * 9.2, 2)
  const prevClose = round(row.base, 2)
  const price = round(prevClose * (1 + pct / 100), 2)
  const volume = Math.round(2e5 + rand() * 4.2e7)
  return {
    instrumentId: ins.id,
    price,
    prevClose,
    change: round(price - prevClose, 2),
    changePct: pct,
    open: round(prevClose * (1 + (rand() - 0.5) * 0.012), 2),
    high: round(Math.max(price, prevClose) * (1 + rand() * 0.014), 2),
    low: round(Math.min(price, prevClose) * (1 - rand() * 0.014), 2),
    volume,
    amount: round(volume * price, 0),
    turnoverRate: round(0.4 + rand() * 6.5, 2),
    pe: round(6 + rand() * 52, 2),
    pb: round(0.6 + rand() * 7.5, 2),
    marketCap: round(price * (2e8 + rand() * 4.6e9), 0),
    source: ins.market === 'CN' ? 'AKShare 演示适配器' : 'OpenBB 演示适配器',
    delaySec: ins.market === 'CN' ? 180 : 900,
    asOf: iso(12 + Math.round(rand() * 6)),
  }
}

function candidate(id: string, score: number, label: ScreenCandidate['aiLabel'], zh: string, en: string): ScreenCandidate {
  return {
    instrumentId: id,
    quantScore: score,
    aiLabel: label,
    reasonZh: zh,
    reasonEn: en,
    evidenceRefs: [`quote:${id}`, `fundamental:${id}`],
  }
}

const SEED_TASKS: Task[] = []
let taskSeq = 0

function makeTask(
  kind: TaskKind,
  titleZh: string,
  titleEn: string,
  status: TaskStatus,
  relatedId: string,
  opts: Partial<Task> = {},
): Task {
  taskSeq += 1
  const id = `tsk-${String(taskSeq).padStart(3, '0')}`
  const progress = status === 'succeeded' ? 100 : status === 'failed' ? Math.round(35 + (taskSeq % 3) * 15) : opts.progress ?? 0
  const t: Task = {
    id,
    kind,
    titleZh,
    titleEn,
    status,
    progress,
    createdAt: iso(120 + taskSeq * 7),
    startedAt: status === 'queued' ? undefined : iso(110 + taskSeq * 7),
    finishedAt: status === 'succeeded' || status === 'failed' || status === 'cancelled' ? iso(60 + taskSeq * 3) : undefined,
    owner: 'u-admin',
    priority: 'normal',
    budgetUsd: 0.8,
    costUsd: status === 'succeeded' ? 0.42 : 0,
    relatedId,
    cancellable: status === 'running' || status === 'queued',
    events: [
      { seq: 1, at: iso(110 + taskSeq * 7), level: 'info', messageZh: '任务已入队', messageEn: 'Task queued' },
      ...(status === 'failed'
        ? [{ seq: 2, at: iso(70 + taskSeq * 3), level: 'error' as const, messageZh: '执行失败：上游数据快照不完整', messageEn: 'Failed: incomplete upstream snapshot' }]
        : []),
    ],
    logs: [`[${iso(110 + taskSeq * 7)}] start ${kind}`, `[${iso(100 + taskSeq * 7)}] mock worker attached`],
    ...opts,
  }
  SEED_TASKS.push(t)
  return t
}

export function buildSeedDb(): Db {
  taskSeq = 0
  SEED_TASKS.length = 0

  const instruments = buildInstruments()
  const quotes = instruments.map((ins, i) => buildQuote(ins, INSTRUMENT_ROWS[i]))

  const roles: Role[] = [
    { id: 'role-admin', nameZh: '管理员', nameEn: 'Administrator', permissions: ['*'], readOnly: false },
    { id: 'role-researcher', nameZh: '研究员', nameEn: 'Researcher', permissions: ['read', 'run', 'export'], readOnly: false },
    { id: 'role-readonly', nameZh: '只读访客', nameEn: 'Read-only guest', permissions: ['read'], readOnly: true },
  ]

  const members: Member[] = [
    { id: 'u-admin', name: '陈架构', email: 'admin@quantai.demo', roleId: 'role-admin', workspace: '演示 workspace', status: 'active', lastActiveAt: iso(8) },
    { id: 'u-research', name: '李研究', email: 'research@quantai.demo', roleId: 'role-researcher', workspace: '演示 workspace', status: 'active', lastActiveAt: iso(42) },
    { id: 'u-quant', name: '王因子', email: 'quant@quantai.demo', roleId: 'role-researcher', workspace: '演示 workspace', status: 'active', lastActiveAt: iso(180) },
    { id: 'u-reader', name: '赵观察', email: 'guest@quantai.demo', roleId: 'role-readonly', workspace: '演示 workspace', status: 'active', lastActiveAt: iso(600) },
    { id: 'u-invite', name: '孙待入', email: 'pending@quantai.demo', roleId: 'role-researcher', workspace: '演示 workspace', status: 'invited', lastActiveAt: iso(2880) },
  ]

  const watchlistGroups: WatchlistGroup[] = [
    { id: 'wl-core', name: '核心观察池', instrumentIds: ['CN:600519', 'CN:600036', 'CN:300750', 'CN:002415'], note: '长期跟踪，周度复盘', createdAt: iso(9000) },
    { id: 'wl-quant', name: '量化候选', instrumentIds: ['CN:600418', 'CN:688981', 'CN:300124'], note: '来自因子筛选 v3', createdAt: iso(4000) },
    { id: 'wl-watch', name: '事件驱动', instrumentIds: ['CN:600703', 'CN:002594'], note: 'ST 与停牌风险观察', createdAt: iso(1200) },
  ]

  const screens: Screen[] = [
    {
      id: 'scr-1',
      name: '低估值 + 高 ROE（月频）',
      mode: 'rule',
      universe: '沪深主板 + 创业板',
      conditions: [
        { id: 'c1', field: 'pe', op: 'lt', value: 30, missingPolicy: 'exclude' },
        { id: 'c2', field: 'roe', op: 'gte', value: 12, missingPolicy: 'exclude' },
        { id: 'c3', field: 'marketCap', op: 'gte', value: 2e10, missingPolicy: 'warn' },
      ],
      asOf: dateOnly(5),
      version: 3,
      createdAt: iso(20000),
      lastRunId: 'run-1',
    },
    {
      id: 'scr-2',
      name: '动量突破（20 日）',
      mode: 'rule',
      universe: 'A 股全市场（剔除 ST、停牌）',
      conditions: [
        { id: 'c1', field: 'momentum20', op: 'gte', value: 8, missingPolicy: 'exclude' },
        { id: 'c2', field: 'turnoverRate', op: 'between', value: [1, 8], missingPolicy: 'warn' },
      ],
      asOf: dateOnly(3),
      version: 1,
      createdAt: iso(15000),
      lastRunId: 'run-3',
    },
    {
      id: 'scr-3',
      name: 'AI + 量化联合选股（周频）',
      mode: 'joint',
      universe: '沪深 300 + 中证 500',
      conditions: [{ id: 'c1', field: 'quantSignal', op: 'gte', value: 60, missingPolicy: 'exclude' }],
      asOf: dateOnly(2),
      version: 2,
      createdAt: iso(9000),
      lastRunId: 'run-2',
      quantSignal: 'pred-1',
      workflowId: 'wf-1',
      candidateLimit: 5,
    },
  ]

  const runs: ScreenRun[] = [
    {
      id: 'run-1',
      screenId: 'scr-1',
      screenName: '低估值 + 高 ROE（月频）',
      screenVersion: 3,
      mode: 'rule',
      status: 'succeeded',
      asOf: dateOnly(5),
      createdAt: iso(900),
      finishedAt: iso(894),
      taskId: makeTask('screen-run', '条件选股运行：低估值 + 高 ROE', 'Screen run: low PE + high ROE', 'succeeded', 'run-1', { budgetUsd: 0.01, costUsd: 0 }).id,
      candidates: [
        candidate('CN:600036', 88.4, 'neutral', 'PE 5.8、ROE 15.2%，估值分位低；净息差承压为风险项。', 'PE 5.8, ROE 15.2%, cheap on valuation; NIM pressure is the risk.'),
        candidate('CN:601318', 82.1, 'positive', 'PE 7.4、ROE 13.8%，负债端改善；关注利率假设敏感性。', 'PE 7.4, ROE 13.8%, improving liabilities; watch rate assumptions.'),
        candidate('CN:600900', 76.5, 'neutral', '现金流稳定，股息率高；来水波动影响业绩弹性。', 'Stable cash flow, high dividend; inflow volatility caps upside.'),
      ],
      excluded: [
        candidate('CN:600703', 41.2, 'negative', 'ST 状态，PE 为负，触发缺失与风险规则。', 'ST status, negative PE, hit missing/risk rule.'),
        candidate('CN:000002', 52.3, 'negative', 'ROE 低于阈值 6.1%，不满足盈利质量条件。', 'ROE 6.1% below threshold, fails quality rule.'),
      ],
      unevaluated: [candidate('CN:601127', 0, 'unevaluated', '数据截止 2026-11-28，缺少当期 ROE，按策略排除。', 'Missing ROE as of 2026-11-28, excluded by policy.')],
      frozenConditions: screens[0].conditions,
      dataSnapshot: 'snap-1',
    },
    {
      id: 'run-2',
      screenId: 'scr-3',
      screenName: 'AI + 量化联合选股（周频）',
      screenVersion: 2,
      mode: 'joint',
      status: 'succeeded',
      asOf: dateOnly(2),
      createdAt: iso(600),
      finishedAt: iso(520),
      taskId: makeTask('screen-run', '联合选股运行：AI + 量化', 'Joint screen run: AI + quant', 'succeeded', 'run-2', { budgetUsd: 3, costUsd: 1.86 }).id,
      candidates: [
        candidate('CN:300750', 94.2, 'positive', '因子分数前 3%，AI 证据显示海外订单与产能爬坡；估值消化需时间。', 'Top 3% factor score; AI evidence on overseas orders and ramp-up; valuation needs time.'),
        candidate('CN:688981', 91.5, 'positive', '景气度回升，资本开支指引上调；地缘与设备交付为风险。', 'Cycle recovery, capex guidance raised; geopolitics and tool delivery are risks.'),
        candidate('CN:600418', 88.7, 'neutral', '订单增速稳定，毛利率环比持平；下游资本开支不确定。', 'Steady order growth, flat GM; downstream capex uncertain.'),
        candidate('CN:002415', 84.3, 'neutral', '估值处于中枢，AI 标签中性；政府端需求恢复偏慢。', 'Valuation mid-range, neutral AI label; government demand recovering slowly.'),
        candidate('CN:300124', 80.1, 'positive', '工控需求回暖，海外收入占比提升。', 'Industrial control demand recovering, overseas mix rising.'),
      ],
      excluded: [candidate('CN:000002', 33.5, 'negative', '因子分数后 10%，AI 标签负面且证据一致。', 'Bottom 10% factor score, negative AI label with consistent evidence.')],
      unevaluated: [candidate('CN:600703', 0, 'unevaluated', 'ST 且流动性不足，未进入 AI 评估。', 'ST and illiquid, skipped by AI stage.')],
      frozenConditions: screens[2].conditions,
      dataSnapshot: 'snap-1',
    },
    {
      id: 'run-3',
      screenId: 'scr-2',
      screenName: '动量突破（20 日）',
      screenVersion: 1,
      mode: 'rule',
      status: 'failed',
      asOf: dateOnly(3),
      createdAt: iso(300),
      taskId: makeTask('screen-run', '条件选股运行：动量突破', 'Screen run: momentum breakout', 'failed', 'run-3', { budgetUsd: 0.01, failureCode: 'DATA_SNAPSHOT_GAP' }).id,
      candidates: [],
      excluded: [],
      unevaluated: [],
      frozenConditions: screens[1].conditions,
      dataSnapshot: 'snap-2',
    },
  ]

  const evidenceFor = (id: string): Evidence[] => [
    {
      id: `ev-quote-${id}`,
      kind: 'quote',
      ref: `GET /api/v1/instruments/${id}/bars`,
      labelZh: '近 60 日收盘价与成交量',
      labelEn: '60-day close and volume',
      value: '区间涨幅 +12.4%，量能放大 1.6 倍',
      asOf: dateOnly(0),
      source: 'AKShare 演示适配器',
    },
    {
      id: `ev-fund-${id}`,
      kind: 'fundamental',
      ref: `GET /api/v1/instruments/${id}/fundamentals`,
      labelZh: '2026Q3 财报（披露 2026-10-28）',
      labelEn: '2026Q3 report (disclosed 2026-10-28)',
      value: '营收 +18.2%，净利率 21.4%，ROE 16.8%',
      asOf: dateOnly(0),
      source: '演示财务快照 snap-1',
    },
    {
      id: `ev-factor-${id}`,
      kind: 'factor',
      ref: 'GET /api/v1/predictions/pred-1',
      labelZh: '模型 pred-1 截面分数',
      labelEn: 'Model pred-1 cross-section score',
      value: '分位 96%，行业中性后仍居前 5%',
      asOf: dateOnly(2),
      source: 'Qlib 演示模型 mdl-1',
    },
  ]

  const analyses: AiAnalysis[] = [
    {
      id: 'ana-1',
      instrumentIds: ['CN:300750'],
      workflowId: 'wf-1',
      modelConfigId: 'mc-1',
      asOf: dateOnly(2),
      language: 'zh-CN',
      status: 'succeeded',
      taskId: makeTask('ai-analysis', 'AI 分析：宁新能源 300750', 'AI analysis: Ning New Energy 300750', 'succeeded', 'ana-1', { budgetUsd: 3, costUsd: 1.42 }).id,
      createdAt: iso(700),
      finishedAt: iso(660),
      budgetUsd: 3,
      costUsd: 1.42,
      tokens: 186_400,
      steps: [
        { key: 'plan', nameZh: '任务规划', nameEn: 'Planning', status: 'done', tokens: 12000, costUsd: 0.05, startedAt: iso(700), finishedAt: iso(698), outputZh: '拆分基本面、量价、风险三段分析', outputEn: 'Split into fundamentals, price action, risk' },
        { key: 'data', nameZh: '数据取证', nameEn: 'Evidence', status: 'done', tokens: 4200, costUsd: 0.01, startedAt: iso(698), finishedAt: iso(695), outputZh: '引用 6 条结构化证据，缺失 1 项行业数据', outputEn: 'Cited 6 structured evidence items, 1 industry gap' },
        { key: 'bull', nameZh: '多头论证', nameEn: 'Bull case', status: 'done', tokens: 48000, costUsd: 0.36, startedAt: iso(694), finishedAt: iso(685) },
        { key: 'bear', nameZh: '空头论证', nameEn: 'Bear case', status: 'done', tokens: 51000, costUsd: 0.39, startedAt: iso(684), finishedAt: iso(675) },
        { key: 'risk', nameZh: '风险评估', nameEn: 'Risk review', status: 'done', tokens: 39000, costUsd: 0.32, startedAt: iso(674), finishedAt: iso(668) },
        { key: 'verify', nameZh: '数值与引用校验', nameEn: 'Numeric & citation check', status: 'done', tokens: 22000, costUsd: 0.21, startedAt: iso(667), finishedAt: iso(662) },
        { key: 'compose', nameZh: '报告撰写', nameEn: 'Report composing', status: 'done', tokens: 10200, costUsd: 0.08, startedAt: iso(661), finishedAt: iso(660) },
      ],
      evidence: evidenceFor('CN:300750'),
      reportId: 'rep-1',
      note: '数值全部来自结构化证据，AI 仅做解释与推理',
    },
    {
      id: 'ana-2',
      instrumentIds: ['CN:600703'],
      workflowId: 'wf-1',
      modelConfigId: 'mc-2',
      asOf: dateOnly(6),
      language: 'zh-CN',
      status: 'failed',
      taskId: makeTask('ai-analysis', 'AI 分析：三安光电 600703', 'AI analysis: Sanan 600703', 'failed', 'ana-2', { budgetUsd: 2, failureCode: 'EVIDENCE_INSUFFICIENT' }).id,
      createdAt: iso(1500),
      finishedAt: iso(1440),
      budgetUsd: 2,
      costUsd: 0.24,
      tokens: 32_100,
      steps: [
        { key: 'plan', nameZh: '任务规划', nameEn: 'Planning', status: 'done', tokens: 9000, costUsd: 0.04 },
        { key: 'data', nameZh: '数据取证', nameEn: 'Evidence', status: 'failed', tokens: 23100, costUsd: 0.2, outputZh: '停牌期间无有效行情，财务缺失 3 季', outputEn: 'Suspended: no valid quotes, 3 quarters missing' },
      ],
      evidence: [],
      failureCode: 'EVIDENCE_INSUFFICIENT',
      failureZh: '证据不足：停牌与财务缺失导致无法给出可追溯结论，未生成报告。',
      failureEn: 'Insufficient evidence due to suspension and missing filings; no report generated.',
    },
    {
      id: 'ana-3',
      instrumentIds: ['CN:600036', 'CN:601318'],
      workflowId: 'wf-2',
      modelConfigId: 'mc-1',
      asOf: dateOnly(4),
      language: 'en-US',
      status: 'cancelled',
      taskId: makeTask('ai-analysis', 'AI 分析：银行保险批量', 'AI analysis: banks batch', 'cancelled', 'ana-3', { budgetUsd: 4, costUsd: 0.31 }).id,
      createdAt: iso(2200),
      finishedAt: iso(2160),
      budgetUsd: 4,
      costUsd: 0.31,
      tokens: 41_800,
      steps: [
        { key: 'plan', nameZh: '任务规划', nameEn: 'Planning', status: 'done', tokens: 9800, costUsd: 0.04 },
        { key: 'data', nameZh: '数据取证', nameEn: 'Evidence', status: 'done', tokens: 32000, costUsd: 0.27 },
        { key: 'compare', nameZh: '横向对比', nameEn: 'Comparison', status: 'pending', tokens: 0, costUsd: 0 },
      ],
      evidence: evidenceFor('CN:600036'),
      note: '用户取消：预算调整后重新发起',
    },
  ]

  const reports: Report[] = [
    {
      id: 'rep-1',
      titleZh: '宁新能源（300750）AI 投研报告',
      titleEn: 'Ning New Energy (300750) AI research report',
      type: 'ai',
      instrumentIds: ['CN:300750'],
      asOf: dateOnly(2),
      createdAt: iso(660),
      runId: 'ana-1',
      workflowVersion: 'wf-1 v3',
      modelVersion: 'mc-1 / demo-large-1',
      status: 'published',
      facts: [
        { id: 'f1', textZh: '2026Q3 营收同比 +18.2%，净利率 21.4%，ROE 16.8%（证据 ev-fund-CN:300750）。', textEn: '2026Q3 revenue +18.2% YoY, net margin 21.4%, ROE 16.8% (ev-fund-CN:300750).', evidenceIds: ['ev-fund-CN:300750'] },
        { id: 'f2', textZh: '近 60 日区间涨幅 +12.4%，成交量放大 1.6 倍（证据 ev-quote-CN:300750）。', textEn: '60-day gain +12.4% with 1.6x volume (ev-quote-CN:300750).', evidenceIds: ['ev-quote-CN:300750'] },
        { id: 'f3', textZh: '模型 pred-1 截面分位 96%，行业中性后仍居前 5%（证据 ev-factor-CN:300750）。', textEn: 'Model pred-1 percentile 96%, top 5% after industry neutralization.', evidenceIds: ['ev-factor-CN:300750'] },
      ],
      inferences: [
        { id: 'i1', textZh: '若海外订单按期交付，2027 年产能利用率有望维持高位，毛利率存在 1—2pct 修复空间（推断，非承诺）。', textEn: 'If overseas orders deliver on schedule, 2027 utilization may stay high with 1-2pct GM recovery (inference).', evidenceIds: ['ev-fund-CN:300750'] },
        { id: 'i2', textZh: '量价与因子同向，短期动量可能延续，但不构成收益概率判断。', textEn: 'Price and factor agree; momentum may persist near term, not a return probability.', evidenceIds: ['ev-quote-CN:300750', 'ev-factor-CN:300750'] },
      ],
      risks: [
        { id: 'r1', textZh: '行业价格战导致单位盈利下滑；海外贸易政策变化影响交付节奏。', textEn: 'Price war eroding unit profit; trade policy shifts may delay delivery.', evidenceIds: [] },
        { id: 'r2', textZh: '当前估值对 2027 年一致预期依赖度高，预期下修会放大回撤。', textEn: 'Valuation relies on 2027 consensus; downgrades would amplify drawdown.', evidenceIds: [] },
      ],
      gaps: [
        { id: 'g1', textZh: '缺失：分区域收入拆分（供应商未提供），影响海外暴露判断。', textEn: 'Missing: regional revenue split, limiting overseas exposure assessment.', evidenceIds: [] },
        { id: 'g2', textZh: '数据截止 2026-12-10，不含 12-11 之后信息。', textEn: 'Data as of 2026-12-10; excludes later information.', evidenceIds: [] },
      ],
      evidence: evidenceFor('CN:300750'),
    },
    {
      id: 'rep-2',
      titleZh: 'AI + 量化联合选股周报（2026-12 第 2 周）',
      titleEn: 'AI + quant joint screening weekly (Dec 2026, W2)',
      type: 'screen',
      instrumentIds: ['CN:300750', 'CN:688981', 'CN:600418'],
      asOf: dateOnly(2),
      createdAt: iso(510),
      runId: 'ana-1',
      status: 'published',
      facts: [{ id: 'f1', textZh: '联合筛选命中 5 只候选，量化分数区间 80.1—94.2。', textEn: '5 candidates, quant score range 80.1-94.2.', evidenceIds: ['ev-factor-CN:300750'] }],
      inferences: [{ id: 'i1', textZh: '候选集中在新能源与半导体设备，行业暴露偏高，需要约束。', textEn: 'Candidates cluster in new energy and semi equipment; industry exposure is high.', evidenceIds: [] }],
      risks: [{ id: 'r1', textZh: '联合筛选依赖单一模型版本，模型漂移会改变排序。', textEn: 'Screening relies on a single model version; drift changes ranks.', evidenceIds: [] }],
      gaps: [{ id: 'g1', textZh: '缺失：候选的卖方一致预期数据。', textEn: 'Missing: sell-side consensus for candidates.', evidenceIds: [] }],
      evidence: evidenceFor('CN:688981'),
    },
    {
      id: 'rep-3',
      titleZh: '因子组合回测复盘（2026-11）',
      titleEn: 'Factor portfolio backtest review (Nov 2026)',
      type: 'backtest',
      instrumentIds: ['CN:600036', 'CN:600418'],
      asOf: dateOnly(12),
      createdAt: iso(1400),
      runId: 'ana-1',
      status: 'draft',
      facts: [{ id: 'f1', textZh: 'strict 回测年化 14.8%，最大回撤 -11.2%，夏普 1.18。', textEn: 'Strict backtest: 14.8% annual, -11.2% max DD, Sharpe 1.18.', evidenceIds: [] }],
      inferences: [{ id: 'i1', textZh: '收益主要来自行业配置而非选股，需做行业中性化验证。', textEn: 'Returns mostly from industry allocation; industry-neutral test required.', evidenceIds: [] }],
      risks: [{ id: 'r1', textZh: '样本外区间仅 6 个月，统计显著性不足。', textEn: 'Out-of-sample window only 6 months; weak significance.', evidenceIds: [] }],
      gaps: [{ id: 'g1', textZh: '缺失：历史成分股与退市样本，存在幸存者偏差风险。', textEn: 'Missing historical constituents and delisted names: survivorship risk.', evidenceIds: [] }],
      evidence: [],
    },
  ]

  const datasets: QuantDataset[] = [
    { id: 'ds-1', name: 'A 股日频核心集（2022—2026）', snapshotId: 'snap-1', universe: '沪深 300 + 中证 500', fields: ['open', 'high', 'low', 'close', 'volume', 'amount', 'pe', 'pb', 'roe'], start: '2022-01-04', end: '2026-12-10', asOf: dateOnly(2), quality: 96.4, rows: 1_284_000, createdAt: iso(30000), noteZh: '含前复权价格，财务按披露日对齐', noteEn: 'Forward-adjusted prices; fundamentals aligned by disclosure date' },
    { id: 'ds-2', name: 'A 股全市场日频（2024—2026）', snapshotId: 'snap-2', universe: 'A 股全市场（剔除 ST）', fields: ['open', 'close', 'volume', 'momentum20', 'turnoverRate'], start: '2024-01-02', end: '2026-12-10', asOf: dateOnly(3), quality: 88.1, rows: 2_940_000, createdAt: iso(21000), noteZh: '含停牌标记；历史成分不完整', noteEn: 'Suspension flags included; historical constituents incomplete' },
    { id: 'ds-3', name: '港股通样本集（2025—2026）', snapshotId: 'snap-3', universe: '港股通标的（演示子集）', fields: ['close', 'volume', 'amount'], start: '2025-01-02', end: '2026-11-28', asOf: dateOnly(15), quality: 91.7, rows: 186_000, createdAt: iso(12000), noteZh: '仅行情，无财务字段', noteEn: 'Prices only, no fundamentals' },
  ]

  const factors: Factor[] = [
    { id: 'fac-1', name: '20 日动量', expression: 'ts_mean(close / delay(close, 20) - 1, 5)', frequency: 'daily', datasetId: 'ds-1', missingRate: 0.6, coverage: 0.98, ic: 0.041, icir: 0.52, turnover: 0.42, industryNeutral: false, version: 3, createdAt: iso(18000), evaluationId: 'fe-1' },
    { id: 'fac-2', name: 'ROE 稳定性', expression: 'ts_std(roe, 8) * -1', frequency: 'daily', datasetId: 'ds-1', missingRate: 3.2, coverage: 0.91, ic: 0.055, icir: 0.68, turnover: 0.18, industryNeutral: true, version: 2, createdAt: iso(15000), evaluationId: 'fe-2' },
    { id: 'fac-3', name: '估值分位（PE）', expression: 'rank(pe) * -1', frequency: 'daily', datasetId: 'ds-1', missingRate: 4.8, coverage: 0.88, ic: 0.032, icir: 0.38, turnover: 0.22, industryNeutral: true, version: 1, createdAt: iso(12000), evaluationId: 'fe-3' },
    { id: 'fac-4', name: '换手率冲击', expression: 'ts_zscore(turnoverRate, 20)', frequency: 'daily', datasetId: 'ds-2', missingRate: 6.1, coverage: 0.84, ic: -0.028, icir: -0.31, turnover: 0.66, industryNeutral: false, version: 1, createdAt: iso(9000) },
    { id: 'fac-5', name: '量价背离', expression: 'corr(close, volume, 10) * -1', frequency: 'daily', datasetId: 'ds-2', missingRate: 5.4, coverage: 0.86, ic: -0.019, icir: -0.24, turnover: 0.51, industryNeutral: false, version: 1, createdAt: iso(7000) },
    { id: 'fac-6', name: '盈利修正（演示）', expression: 'ts_delta(eps_consensus, 60)', frequency: 'weekly', datasetId: 'ds-1', missingRate: 12.4, coverage: 0.72, ic: 0.061, icir: 0.44, turnover: 0.12, industryNeutral: true, version: 1, createdAt: iso(5000) },
  ]

  const factorEvaluations: FactorEvaluation[] = [
    { id: 'fe-1', factorId: 'fac-1', status: 'succeeded', taskId: '', ic: 0.041, icir: 0.52, quantileReturns: [-0.4, -0.12, 0.02, 0.18, 0.24, 0.31, 0.44, 0.58, 0.72, 0.96], topDecileExcess: 1.36, sampleStart: '2022-01-04', sampleEnd: '2026-12-10', createdAt: iso(17000), finishedAt: iso(16940) },
    { id: 'fe-2', factorId: 'fac-2', status: 'succeeded', taskId: '', ic: 0.055, icir: 0.68, quantileReturns: [-0.32, -0.06, 0.08, 0.16, 0.28, 0.35, 0.49, 0.62, 0.78, 1.12], topDecileExcess: 1.44, sampleStart: '2022-01-04', sampleEnd: '2026-12-10', createdAt: iso(14000), finishedAt: iso(13920) },
    { id: 'fe-3', factorId: 'fac-3', status: 'failed', taskId: '', ic: 0, icir: 0, quantileReturns: [], topDecileExcess: 0, sampleStart: '2022-01-04', sampleEnd: '2026-12-10', createdAt: iso(11000) },
  ]

  const experiments: Experiment[] = [
    { id: 'exp-1', name: 'LightGBM 基线（20 日收益）', datasetId: 'ds-1', model: 'LightGBM', label: 'forward_return_20d', trainStart: '2022-01-04', trainEnd: '2024-12-31', validStart: '2025-01-02', validEnd: '2025-12-31', testStart: '2026-01-05', testEnd: '2026-12-10', purgeDays: 5, seed: 42, status: 'succeeded', taskId: '', createdAt: iso(8000), metrics: { ic: 0.048, rankIc: 0.052, rmse: 0.034, sharpe: 1.42 }, artifacts: 'qlib://exp-1/model.pkl' },
    { id: 'exp-2', name: 'Alpha158 + GBDT 调参', datasetId: 'ds-1', model: 'Alpha158+GBDT', label: 'forward_return_10d', trainStart: '2022-01-04', trainEnd: '2025-06-30', validStart: '2025-07-01', validEnd: '2026-03-31', testStart: '2026-04-01', testEnd: '2026-12-10', purgeDays: 5, seed: 7, status: 'succeeded', taskId: '', createdAt: iso(6000), metrics: { ic: 0.061, rankIc: 0.066, rmse: 0.031, sharpe: 1.68 }, artifacts: 'qlib://exp-2/model.pkl' },
    { id: 'exp-3', name: 'LSTM 探索（样本不足）', datasetId: 'ds-2', model: 'LSTM', label: 'forward_return_5d', trainStart: '2024-01-02', trainEnd: '2026-06-30', validStart: '2026-07-01', validEnd: '2026-09-30', testStart: '2026-10-01', testEnd: '2026-12-10', purgeDays: 3, seed: 11, status: 'failed', taskId: '', createdAt: iso(4000) },
  ]

  const models: QuantModel[] = [
    { id: 'mdl-1', name: 'GBDT-A股-20d', experimentId: 'exp-1', version: 'v1.2.0', trainedAt: '2026-12-09T18:20:00+08:00', trainWindow: '2022-01-04 → 2024-12-31', testMetrics: { ic: 0.048, rankIc: 0.052, sharpe: 1.42 }, status: 'ready', datasetId: 'ds-1' },
    { id: 'mdl-2', name: 'Alpha158-GBDT-10d', experimentId: 'exp-2', version: 'v2.0.1', trainedAt: '2026-12-10T09:05:00+08:00', trainWindow: '2022-01-04 → 2025-06-30', testMetrics: { ic: 0.061, rankIc: 0.066, sharpe: 1.68 }, status: 'ready', datasetId: 'ds-1' },
  ]

  const predictions: Prediction[] = [
    {
      id: 'pred-1',
      modelId: 'mdl-2',
      datasetId: 'ds-1',
      asOf: dateOnly(2),
      status: 'succeeded',
      taskId: '',
      createdAt: iso(3000),
      finishedAt: iso(2980),
      signals: [
        { instrumentId: 'CN:300750', score: 97.2, rank: 1, quantile: 100 },
        { instrumentId: 'CN:688981', score: 94.8, rank: 2, quantile: 99 },
        { instrumentId: 'CN:600418', score: 92.1, rank: 3, quantile: 98 },
        { instrumentId: 'CN:300124', score: 89.6, rank: 4, quantile: 97 },
        { instrumentId: 'CN:002415', score: 86.3, rank: 5, quantile: 95 },
        { instrumentId: 'CN:600276', score: 81.7, rank: 8, quantile: 92 },
        { instrumentId: 'CN:601012', score: 78.4, rank: 11, quantile: 89 },
        { instrumentId: 'CN:600036', score: 64.2, rank: 42, quantile: 72 },
        { instrumentId: 'CN:600703', score: 22.8, rank: 168, quantile: 12 },
      ],
    },
  ]

  const strategies: Strategy[] = [
    {
      id: 'stg-1',
      name: '多因子月度调仓（低估值 + 稳定 ROE）',
      template: 'factor-long',
      signalSource: 'fac-2 + fac-3',
      universe: '沪深 300',
      riskConstraints: { maxPositionPct: 6, maxIndustryPct: 22, maxDrawdownPct: 18 },
      versions: [
        { version: 1, createdAt: iso(26000), noteZh: '初版：双因子等权', noteEn: 'Initial: equal-weight two factors', published: true, params: { topN: 30, rebalance: 'monthly', weight: 'equal' }, changedBy: 'u-admin' },
        { version: 2, createdAt: iso(9000), noteZh: '加入行业中性约束', noteEn: 'Added industry-neutral constraint', published: true, params: { topN: 30, rebalance: 'monthly', weight: 'equal', industryNeutral: 'on' }, changedBy: 'u-quant' },
        { version: 3, createdAt: iso(1200), noteZh: '回撤阈值收紧到 18%', noteEn: 'Tightened drawdown limit to 18%', published: false, params: { topN: 30, rebalance: 'monthly', weight: 'equal', industryNeutral: 'on', maxDrawdown: 18 }, changedBy: 'u-admin' },
      ],
      status: 'active',
      lastBacktestId: 'bt-1',
      createdAt: iso(26000),
      updatedAt: iso(1200),
    },
    {
      id: 'stg-2',
      name: 'AI 联合选股周度组合',
      template: 'ai-screen',
      signalSource: 'run-2 + mdl-2',
      universe: '中证 800',
      riskConstraints: { maxPositionPct: 8, maxIndustryPct: 25, maxDrawdownPct: 20 },
      versions: [
        { version: 1, createdAt: iso(10000), noteZh: '联合信号等权，周度调仓', noteEn: 'Equal-weight joint signal, weekly', published: true, params: { topN: 10, rebalance: 'weekly', weight: 'score' }, changedBy: 'u-research' },
      ],
      status: 'active',
      lastBacktestId: 'bt-2',
      createdAt: iso(10000),
      updatedAt: iso(10000),
    },
    {
      id: 'stg-3',
      name: '动量突破（草稿）',
      template: 'momentum',
      signalSource: 'fac-1',
      universe: 'A 股全市场',
      riskConstraints: { maxPositionPct: 5, maxIndustryPct: 30, maxDrawdownPct: 25 },
      versions: [
        { version: 1, createdAt: iso(4000), noteZh: '草稿：待补停牌与涨跌停规则', noteEn: 'Draft: suspension and limit rules pending', published: false, params: { topN: 20, rebalance: 'weekly', weight: 'equal' }, changedBy: 'u-quant' },
      ],
      status: 'draft',
      createdAt: iso(4000),
      updatedAt: iso(4000),
    },
  ]

  const btSeed: Array<Omit<Backtest, 'metrics' | 'orders'> & { limitationKey: 'strict' | 'exploratory' }> = [
    { id: 'bt-1', name: '多因子月度调仓 · v2', strategyId: 'stg-1', strategyVersion: 2, datasetId: 'ds-1', universe: '沪深 300', start: '2023-01-03', end: '2026-11-28', benchmark: '000300.SH', initialCash: 1_000_000, feeBps: 2.5, slippageBps: 5, mode: 'strict', status: 'succeeded', taskId: '', createdAt: iso(1600), finishedAt: iso(1560), seed: 21, limitationsZh: ['历史成分股按月末快照对齐'], limitationsEn: ['Historical constituents aligned to month-end snapshot'], limitationKey: 'strict' },
    { id: 'bt-2', name: 'AI 联合选股周度 · v1', strategyId: 'stg-2', strategyVersion: 1, datasetId: 'ds-1', universe: '中证 800', start: '2024-01-02', end: '2026-11-28', benchmark: '000905.SH', initialCash: 1_000_000, feeBps: 2.5, slippageBps: 8, mode: 'exploratory', status: 'succeeded', taskId: '', createdAt: iso(1300), finishedAt: iso(1240), seed: 33, limitationsZh: ['探索模式：AI 标签为当期生成，存在前视风险', '历史成分股不完整'], limitationsEn: ['Exploratory: AI labels generated at run time, look-ahead risk', 'Historical constituents incomplete'], limitationKey: 'exploratory' },
    { id: 'bt-3', name: '多因子月度调仓 · v2（含成本敏感性）', strategyId: 'stg-1', strategyVersion: 2, datasetId: 'ds-1', universe: '沪深 300', start: '2023-01-03', end: '2026-11-28', benchmark: '000300.SH', initialCash: 1_000_000, feeBps: 5, slippageBps: 10, mode: 'strict', status: 'succeeded', taskId: '', createdAt: iso(900), finishedAt: iso(860), seed: 44, limitationsZh: ['成本假设加倍，用于敏感性对比'], limitationsEn: ['Doubled cost assumptions for sensitivity'], limitationKey: 'strict' },
    { id: 'bt-4', name: '动量突破 · 草稿探索', strategyId: 'stg-3', strategyVersion: 1, datasetId: 'ds-2', universe: 'A 股全市场', start: '2025-01-02', end: '2026-11-28', benchmark: '000300.SH', initialCash: 1_000_000, feeBps: 2.5, slippageBps: 5, mode: 'exploratory', status: 'failed', taskId: '', createdAt: iso(700), seed: 55, limitationsZh: ['缺失停牌与涨跌停规则'], limitationsEn: ['Suspension and limit rules missing'], limitationKey: 'exploratory' },
  ]

  const backtests: Backtest[] = btSeed.map((b) => {
    const metrics = buildMetrics(b.id)
    const task = makeTask('backtest', `回测：${b.name}`, `Backtest: ${b.name}`, b.status === 'succeeded' ? 'succeeded' : 'failed', b.id, { budgetUsd: 1.2, costUsd: b.status === 'succeeded' ? 0.9 : 0.2, failureCode: b.status === 'failed' ? 'STRICT_RULES_MISSING' : undefined })
    return {
      ...b,
      taskId: task.id,
      metrics: b.status === 'succeeded' ? metrics : undefined,
      orders: b.status === 'succeeded' ? generateBacktestOrders(b.id, ['CN:600036', 'CN:600418', 'CN:300750', 'CN:600276'], metrics) : [],
    }
  })

  const positions = (rows: Array<[string, number, number]>): PortfolioPosition[] => {
    const total = rows.reduce((sum, [, qty, price]) => sum + qty * price, 0)
    return rows.map(([instrumentId, qty, price]) => ({
      instrumentId,
      qty,
      avgCost: round(price * 0.94, 2),
      marketValue: round(qty * price, 2),
      weight: round((qty * price) / total * 100, 2),
      market: instrumentId.startsWith('CN') ? 'CN' : instrumentId.startsWith('HK') ? 'HK' : 'US',
    }))
  }

  const portfolios: Portfolio[] = [
    {
      id: 'pf-1',
      name: '稳健多因子组合',
      baseCurrency: 'CNY',
      targets: [
        { instrumentId: 'CN:600036', weight: 20 },
        { instrumentId: 'CN:600900', weight: 20 },
        { instrumentId: 'CN:600276', weight: 15 },
        { instrumentId: 'CN:300750', weight: 15 },
        { instrumentId: 'CN:601318', weight: 10 },
      ],
      positions: positions([
        ['CN:600036', 8000, 34.2],
        ['CN:600900', 12000, 27.6],
        ['CN:600276', 4200, 46.3],
        ['CN:300750', 1200, 176.2],
        ['CN:601318', 3000, 48.6],
      ]),
      cash: 128_400,
      nav: 1_248_600,
      createdAt: iso(20000),
      updatedAt: iso(600),
      benchmark: '000300.SH',
      riskLevel: 'low',
    },
    {
      id: 'pf-2',
      name: 'AI 主题进取组合',
      baseCurrency: 'CNY',
      targets: [
        { instrumentId: 'CN:688981', weight: 25 },
        { instrumentId: 'CN:300124', weight: 25 },
        { instrumentId: 'CN:002415', weight: 25 },
        { instrumentId: 'CN:600418', weight: 25 },
      ],
      positions: positions([
        ['CN:688981', 6000, 52.7],
        ['CN:300124', 3600, 61.3],
        ['CN:002415', 7200, 29.8],
        ['CN:600418', 4800, 38.5],
      ]),
      cash: 42_800,
      nav: 1_086_200,
      createdAt: iso(9000),
      updatedAt: iso(240),
      benchmark: '000905.SH',
      riskLevel: 'high',
    },
  ]

  const rebalancePlans: RebalancePlan[] = [
    {
      id: 'rb-1',
      portfolioId: 'pf-1',
      createdAt: iso(120),
      actions: [
        { instrumentId: 'CN:600036', side: 'sell', currentWeight: 21.9, targetWeight: 20, deltaValue: -23_700, qty: -700 },
        { instrumentId: 'CN:600900', side: 'hold', currentWeight: 26.5, targetWeight: 20, deltaValue: -81_200, qty: 0, blocked: true, blockedZh: 'T+1 可卖量不足，需次日再平衡', blockedEn: 'Insufficient T+1 sellable qty; retry next session' },
        { instrumentId: 'CN:600276', side: 'buy', currentWeight: 15.6, targetWeight: 15, deltaValue: -7_500, qty: 0 },
        { instrumentId: 'CN:300750', side: 'buy', currentWeight: 16.9, targetWeight: 15, deltaValue: -23_700, qty: 0 },
        { instrumentId: 'CN:601318', side: 'buy', currentWeight: 11.7, targetWeight: 10, deltaValue: -21_200, qty: 0 },
      ],
      turnoverPct: 4.2,
      cashAfter: 104_700,
      status: 'draft',
    },
  ]

  const paperAccounts: PaperAccount[] = [
    {
      id: 'pa-1',
      name: '演示虚拟账户 A',
      currency: 'CNY',
      initialCash: 1_000_000,
      cash: 612_400,
      frozenCash: 24_300,
      positions: [
        { instrumentId: 'CN:600036', qty: 6000, availableQty: 6000, avgCost: 32.1, settlementDate: dateOnly(-1) },
        { instrumentId: 'CN:300750', qty: 800, availableQty: 0, avgCost: 171.4, settlementDate: dateOnly(0) },
      ],
      createdAt: iso(20000),
      status: 'active',
    },
  ]

  const paperOrders: PaperOrder[] = [
    { id: 'po-1', accountId: 'pa-1', instrumentId: 'CN:300750', side: 'buy', qty: 800, orderType: 'limit', limitPrice: 172.5, validity: 'day', status: 'filled', filledQty: 800, avgFillPrice: 172.4, createdAt: iso(1400), updatedAt: iso(1395) },
    { id: 'po-2', accountId: 'pa-1', instrumentId: 'CN:600036', side: 'buy', qty: 6000, orderType: 'limit', limitPrice: 32.9, validity: 'day', status: 'filled', filledQty: 6000, avgFillPrice: 32.86, createdAt: iso(900), updatedAt: iso(895) },
    { id: 'po-3', accountId: 'pa-1', instrumentId: 'CN:600703', side: 'buy', qty: 500, orderType: 'market', validity: 'day', status: 'rejected', filledQty: 0, rejectCode: 'RISK_ST', rejectZh: 'ST 标的禁止买入（演示规则）', rejectEn: 'ST instruments blocked for buy (demo rule)', createdAt: iso(400), updatedAt: iso(400) },
    { id: 'po-4', accountId: 'pa-1', instrumentId: 'CN:002415', side: 'sell', qty: 2000, orderType: 'limit', limitPrice: 30.4, validity: 'day', status: 'submitted', filledQty: 0, createdAt: iso(20), updatedAt: iso(20) },
  ]

  const paperFills: PaperFill[] = [
    { id: 'fill-1', orderId: 'po-1', accountId: 'pa-1', instrumentId: 'CN:300750', side: 'buy', qty: 800, price: 172.4, fee: 34.48, filledAt: iso(1395) },
    { id: 'fill-2', orderId: 'po-2', accountId: 'pa-1', instrumentId: 'CN:600036', side: 'buy', qty: 6000, price: 32.86, fee: 49.29, filledAt: iso(895) },
  ]

  const ledger: LedgerEntry[] = [
    { id: 'led-1', accountId: 'pa-1', at: iso(20000), kind: 'cash', ref: 'init', amount: 1_000_000, balanceAfter: 1_000_000, noteZh: '初始虚拟资金', noteEn: 'Initial virtual cash' },
    { id: 'led-2', accountId: 'pa-1', at: iso(1395), kind: 'trade', ref: 'po-1', amount: -137_920, balanceAfter: 862_080, noteZh: '买入 300750 × 800', noteEn: 'Buy 300750 x800' },
    { id: 'led-3', accountId: 'pa-1', at: iso(1395), kind: 'fee', ref: 'po-1', amount: -34.48, balanceAfter: 862_045.52, noteZh: '佣金与过户费', noteEn: 'Commission and transfer fee' },
    { id: 'led-4', accountId: 'pa-1', at: iso(895), kind: 'trade', ref: 'po-2', amount: -197_160, balanceAfter: 664_885.52, noteZh: '买入 600036 × 6000', noteEn: 'Buy 600036 x6000' },
    { id: 'led-5', accountId: 'pa-1', at: iso(895), kind: 'fee', ref: 'po-2', amount: -49.29, balanceAfter: 664_836.23, noteZh: '佣金与过户费', noteEn: 'Commission and transfer fee' },
  ]

  const news: NewsItem[] = [
    { id: 'nw-1', titleZh: '宁新能源：海外储能订单同比增长 42%', titleEn: 'Ning New Energy: overseas storage orders +42% YoY', summaryZh: '公司披露海外储能订单情况，未给出全年指引。', summaryEn: 'Company disclosed overseas storage orders without full-year guidance.', source: '演示财经', publishedAt: iso(60), fetchedAt: iso(58), instrumentIds: ['CN:300750'], topics: ['tpc-1'], sentiment: 0.62, dupGroup: 'dg-1', url: 'https://example.invalid/news/nw-1', contentRestricted: false },
    { id: 'nw-2', titleZh: '半导体设备招标回暖，国产化率提升', titleEn: 'Semi equipment tenders recover; localization up', summaryZh: '多家晶圆厂启动新一轮设备招标。', summaryEn: 'Several fabs started a new round of tool tenders.', source: '演示产业观察', publishedAt: iso(180), fetchedAt: iso(178), instrumentIds: ['CN:688981', 'CN:600703'], topics: ['tpc-2'], sentiment: 0.48, dupGroup: 'dg-2', url: 'https://example.invalid/news/nw-2', contentRestricted: false },
    { id: 'nw-3', titleZh: '银行板块净息差压力延续', titleEn: 'Bank NIM pressure persists', summaryZh: '行业数据显示净息差环比继续收窄。', summaryEn: 'Industry data shows NIM narrowing further QoQ.', source: '演示财经', publishedAt: iso(300), fetchedAt: iso(296), instrumentIds: ['CN:600036'], topics: ['tpc-3'], sentiment: -0.35, dupGroup: 'dg-3', url: 'https://example.invalid/news/nw-3', contentRestricted: false },
    { id: 'nw-4', titleZh: '工业自动化订单回暖，龙头指引乐观', titleEn: 'Industrial automation orders improve', summaryZh: '龙头厂商上调全年订单指引。', summaryEn: 'Leading vendor raised full-year order guidance.', source: '演示产业观察', publishedAt: iso(420), fetchedAt: iso(415), instrumentIds: ['CN:300124', 'CN:600418'], topics: ['tpc-2'], sentiment: 0.41, dupGroup: 'dg-4', url: 'https://example.invalid/news/nw-4', contentRestricted: false },
    { id: 'nw-5', titleZh: '三安光电停牌核查，暂无复牌时间表', titleEn: 'Sanan suspended pending review, no resumption date', summaryZh: '公司公告停牌核查，未披露复牌安排。', summaryEn: 'Company announced suspension for review without resumption date.', source: '演示公告', publishedAt: iso(600), fetchedAt: iso(598), instrumentIds: ['CN:600703'], topics: ['tpc-4'], sentiment: -0.71, dupGroup: 'dg-5', url: 'https://example.invalid/news/nw-5', contentRestricted: true },
    { id: 'nw-6', titleZh: '白酒动销分化，节前备货偏谨慎', titleEn: 'Spirits sell-through diverges; cautious pre-holiday stocking', summaryZh: '渠道反馈节前备货意愿偏谨慎。', summaryEn: 'Channel checks show cautious pre-holiday stocking.', source: '演示消费研究', publishedAt: iso(720), fetchedAt: iso(718), instrumentIds: ['CN:600519', 'CN:000858', 'CN:603288'], topics: ['tpc-3'], sentiment: -0.12, dupGroup: 'dg-6', url: 'https://example.invalid/news/nw-6', contentRestricted: false },
    { id: 'nw-7', titleZh: '海外贸易政策变化影响新能源出口预期', titleEn: 'Trade policy shift affects new-energy export outlook', summaryZh: '政策细节尚未落地，市场预期分化。', summaryEn: 'Policy details pending; expectations diverge.', source: '演示宏观', publishedAt: iso(900), fetchedAt: iso(898), instrumentIds: ['CN:300750', 'CN:601012'], topics: ['tpc-1'], sentiment: -0.28, dupGroup: 'dg-7', url: 'https://example.invalid/news/nw-7', contentRestricted: false },
    { id: 'nw-8', titleZh: 'AI 算力资本开支指引上调', titleEn: 'AI capex guidance raised', summaryZh: '北美云厂商上调资本开支区间。', summaryEn: 'North American cloud vendors raised capex ranges.', source: '演示海外科技', publishedAt: iso(1100), fetchedAt: iso(1098), instrumentIds: ['US:NVDA', 'US:MSFT'], topics: ['tpc-2'], sentiment: 0.58, dupGroup: 'dg-8', url: 'https://example.invalid/news/nw-8', contentRestricted: false },
    { id: 'nw-9', titleZh: '港股互联网回购规模扩大', titleEn: 'HK internet buybacks expand', summaryZh: '多家公司披露回购进展。', summaryEn: 'Several companies disclosed buyback progress.', source: '演示港股观察', publishedAt: iso(1300), fetchedAt: iso(1298), instrumentIds: ['HK:0700', 'HK:9988'], topics: ['tpc-3'], sentiment: 0.33, dupGroup: 'dg-9', url: 'https://example.invalid/news/nw-9', contentRestricted: false },
    { id: 'nw-10', titleZh: '光伏排产环比回升，价格仍在低位', titleEn: 'Solar output recovers MoM; prices stay low', summaryZh: '排产回升但价格未明显改善。', summaryEn: 'Output up, prices still weak.', source: '演示产业观察', publishedAt: iso(1500), fetchedAt: iso(1495), instrumentIds: ['CN:601012', 'CN:600089'], topics: ['tpc-1'], sentiment: 0.05, dupGroup: 'dg-10', url: 'https://example.invalid/news/nw-10', contentRestricted: false },
    { id: 'nw-11', titleZh: '宁新能源：海外储能订单同比增长 42%（转载）', titleEn: 'Ning New Energy: overseas storage orders +42% (repost)', summaryZh: '同一事件转载，已归入重复组。', summaryEn: 'Repost of the same event, grouped as duplicate.', source: '演示转载源', publishedAt: iso(50), fetchedAt: iso(48), instrumentIds: ['CN:300750'], topics: ['tpc-1'], sentiment: 0.6, dupGroup: 'dg-1', url: 'https://example.invalid/news/nw-11', contentRestricted: false },
  ]

  const newsTopics: NewsTopic[] = [
    { id: 'tpc-1', nameZh: '新能源与储能', nameEn: 'New energy & storage', sentiment: 0.34, modelVersion: 'sentiment-demo v0.4', sampleSize: 42, coverage: 0.88, articleIds: ['nw-1', 'nw-7', 'nw-10', 'nw-11'], updatedAt: iso(45) },
    { id: 'tpc-2', nameZh: '半导体与算力', nameEn: 'Semiconductors & compute', sentiment: 0.51, modelVersion: 'sentiment-demo v0.4', sampleSize: 36, coverage: 0.81, articleIds: ['nw-2', 'nw-4', 'nw-8'], updatedAt: iso(170) },
    { id: 'tpc-3', nameZh: '金融与消费', nameEn: 'Financials & consumption', sentiment: -0.18, modelVersion: 'sentiment-demo v0.4', sampleSize: 28, coverage: 0.76, articleIds: ['nw-3', 'nw-6', 'nw-9'], updatedAt: iso(280) },
    { id: 'tpc-4', nameZh: '风险事件', nameEn: 'Risk events', sentiment: -0.66, modelVersion: 'sentiment-demo v0.4', sampleSize: 9, coverage: 0.93, articleIds: ['nw-5'], updatedAt: iso(590) },
  ]

  const alertRules: AlertRule[] = [
    { id: 'ar-1', name: '自选股 5% 波动', type: 'price', scope: 'wl-core 全部标的', threshold: '|涨跌| ≥ 5%', channels: ['inapp', 'wecom'], enabled: true, silentWindow: '22:00—08:00', lastTestedAt: iso(2000), lastTestResult: 'pass（模拟评估 4 只，命中 1 只）', createdAt: iso(15000) },
    { id: 'ar-2', name: '行情快照过期', type: 'quality', scope: '全部数据源', threshold: 'as_of 滞后 > 30 分钟', channels: ['inapp'], enabled: true, silentWindow: '无', lastTestedAt: iso(3000), lastTestResult: 'pass', createdAt: iso(14000) },
    { id: 'ar-3', name: '任务失败即告警', type: 'task', scope: 'AI 与回测任务', threshold: 'status = failed', channels: ['inapp', 'email'], enabled: true, silentWindow: '无', createdAt: iso(13000) },
    { id: 'ar-4', name: '组合回撤触线', type: 'risk', scope: 'pf-1', threshold: '回撤 ≥ 8%', channels: ['inapp'], enabled: false, silentWindow: '无', lastTestedAt: iso(4000), lastTestResult: 'pass（当前回撤 -3.4%）', createdAt: iso(8000) },
    { id: 'ar-5', name: '财报披露日提醒', type: 'calendar', scope: '持仓标的', threshold: '披露前 2 个交易日', channels: ['inapp'], enabled: true, silentWindow: '无', createdAt: iso(7000) },
  ]

  const alerts: AlertEvent[] = [
    { id: 'al-1', ruleId: 'ar-1', ruleName: '自选股 5% 波动', triggeredAt: iso(35), instrumentId: 'CN:300750', value: '+6.4%', threshold: '5%', messageZh: '宁新能源日内涨幅 6.4%，超过阈值', messageEn: 'Ning New Energy up 6.4%, above threshold', ack: false, notifyResult: '站内已送达，企业微信待确认' },
    { id: 'al-2', ruleId: 'ar-2', ruleName: '行情快照过期', triggeredAt: iso(75), value: '38 分钟', threshold: '30 分钟', messageZh: 'OpenBB 演示源快照滞后 38 分钟', messageEn: 'OpenBB demo feed stale by 38 minutes', ack: false, notifyResult: '站内已送达' },
    { id: 'al-3', ruleId: 'ar-3', ruleName: '任务失败即告警', triggeredAt: iso(300), value: 'failed', threshold: 'failed', messageZh: '联合筛选 run-3 因数据快照缺口失败', messageEn: 'Joint screen run-3 failed due to snapshot gap', ack: true, notifyResult: '站内已送达' },
    { id: 'al-4', ruleId: 'ar-4', ruleName: '组合回撤触线', triggeredAt: iso(2000), value: '-7.9%', threshold: '8%', messageZh: '稳健多因子组合回撤接近阈值（规则已停用）', messageEn: 'Balanced portfolio drawdown near limit (rule disabled)', ack: true, notifyResult: '未发送（规则停用）' },
  ]

  const dataSources: DataSource[] = [
    { id: 'dsr-1', name: 'AKShare 日线', type: 'market', provider: 'AKShare 演示适配器', status: 'connected', license: '演示授权（不得用于生产）', rateLimit: '120 次/分钟', lastSyncAt: iso(15), credentialRef: 'secret://demo/akshare', coverageZh: 'A 股日线 2022 起', coverageEn: 'A-share daily since 2022' },
    { id: 'dsr-2', name: 'OpenBB 行情聚合', type: 'market', provider: 'OpenBB 演示适配器', status: 'degraded', license: '演示授权', rateLimit: '60 次/分钟', lastSyncAt: iso(240), credentialRef: 'secret://demo/openbb', coverageZh: '港美股延迟行情', coverageEn: 'HK/US delayed quotes' },
    { id: 'dsr-3', name: '财务数据快照', type: 'fundamental', provider: '演示财务源', status: 'connected', license: '演示授权', rateLimit: '不适用（批处理）', lastSyncAt: iso(120), credentialRef: 'secret://demo/fund', coverageZh: 'A 股季频，2022Q1 起', coverageEn: 'A-share quarterly since 2022Q1' },
    { id: 'dsr-4', name: '资讯采集', type: 'news', provider: '演示资讯源', status: 'connected', license: '仅摘要展示，原文不外链留存', rateLimit: '200 条/小时', lastSyncAt: iso(8), credentialRef: 'secret://demo/news', coverageZh: '中文财经资讯摘要', coverageEn: 'Chinese financial news summaries' },
    { id: 'dsr-5', name: '交易日历', type: 'calendar', provider: '内置演示日历', status: 'connected', license: '内置', rateLimit: '不适用', lastSyncAt: iso(1440), credentialRef: 'none', coverageZh: 'A 股/港股/美股（周末规则）', coverageEn: 'CN/HK/US (weekend rule only)' },
  ]

  const dataSyncs: DataSync[] = [
    { id: 'sync-1', sourceId: 'dsr-1', table: 'daily_bars', range: '2026-11-01 → 2026-12-11', status: 'succeeded', rows: 128_400, gaps: 0, startedAt: iso(20), finishedAt: iso(15), taskId: '' },
    { id: 'sync-2', sourceId: 'dsr-3', table: 'fundamentals', range: '2026Q1 → 2026Q3', status: 'succeeded', rows: 9_860, gaps: 12, startedAt: iso(130), finishedAt: iso(120), taskId: '', noteZh: '12 只标的缺 Q3 披露，标记为缺失', noteEn: '12 names missing Q3 filings, flagged as gaps' },
    { id: 'sync-3', sourceId: 'dsr-2', table: 'hk_us_quotes', range: '2026-12-11', status: 'partial', rows: 4_200, gaps: 3, startedAt: iso(260), finishedAt: iso(240), taskId: '', noteZh: '3 只标的延迟超过阈值', noteEn: '3 names exceed delay threshold' },
    { id: 'sync-4', sourceId: 'dsr-4', table: 'news', range: '2026-12-12', status: 'running', rows: 0, gaps: 0, startedAt: iso(8), taskId: '', noteZh: '采集中', noteEn: 'Collecting' },
    { id: 'sync-5', sourceId: 'dsr-1', table: 'daily_bars', range: '2026-11-28 → 2026-11-30', status: 'failed', rows: 0, gaps: 0, startedAt: iso(1500), finishedAt: iso(1480), taskId: '', noteZh: '上游超时，未覆盖旧版本', noteEn: 'Upstream timeout; previous version preserved' },
  ]

  const dataQuality: DataQualityCheck[] = [
    { id: 'q-1', sourceId: 'dsr-1', metric: '缺失率', value: '0.4%', threshold: '< 1%', status: 'pass', checkedAt: iso(18) },
    { id: 'q-2', sourceId: 'dsr-1', metric: '重复记录', value: '0', threshold: '= 0', status: 'pass', checkedAt: iso(18) },
    { id: 'q-3', sourceId: 'dsr-2', metric: '行情延迟', value: '38 分钟', threshold: '< 30 分钟', status: 'fail', checkedAt: iso(20) },
    { id: 'q-4', sourceId: 'dsr-3', metric: '披露时点覆盖率', value: '96.2%', threshold: '> 95%', status: 'pass', checkedAt: iso(125) },
    { id: 'q-5', sourceId: 'dsr-3', metric: '财务缺字段率', value: '3.8%', threshold: '< 3%', status: 'warn', checkedAt: iso(125) },
  ]

  const snapshots: Snapshot[] = [
    { id: 'snap-1', name: 'snap-2026-12-10-daily', asOf: dateOnly(2), hash: 'sha256:9f2c…a71b', rows: 128_400, quality: 96.4, createdAt: iso(600), status: 'ready', createdAtBy: 'u-quant' },
    { id: 'snap-2', name: 'snap-2026-12-08-daily', asOf: dateOnly(4), hash: 'sha256:11e8…0c34', rows: 126_900, quality: 88.1, createdAt: iso(2600), status: 'ready', createdAtBy: 'u-quant' },
    { id: 'snap-3', name: 'snap-2026-11-28-hk', asOf: dateOnly(15), hash: 'sha256:7ab0…ee52', rows: 41_200, quality: 91.7, createdAt: iso(9000), status: 'ready', createdAtBy: 'u-admin' },
  ]

  const dictionary: DictionaryEntry[] = [
    { field: 'instrument_id', labelZh: '统一证券标识', labelEn: 'Instrument ID', unit: '—', type: 'string', source: '系统', noteZh: 'market:symbol；禁止用名称或六位代码关联' },
    { field: 'as_of', labelZh: '数据截止时点', labelEn: 'As-of timestamp', unit: 'ISO8601', type: 'datetime', source: '快照', noteZh: '所有研究固定同一时点，历史不回填' },
    { field: 'open/high/low/close', labelZh: '开高低收', labelEn: 'OHLC', unit: 'CNY', type: 'decimal(12,2)', source: 'AKShare 演示', noteZh: '默认前复权；原始价单列另存' },
    { field: 'volume', labelZh: '成交量', labelEn: 'Volume', unit: '股', type: 'bigint', source: 'AKShare 演示', noteZh: 'A 股按股，港股按股，美股按股' },
    { field: 'amount', labelZh: '成交额', labelEn: 'Turnover', unit: 'CNY', type: 'decimal(18,2)', source: 'AKShare 演示', noteZh: '由成交量与成交均价派生' },
    { field: 'pe', labelZh: '市盈率 TTM', labelEn: 'P/E (TTM)', unit: '倍', type: 'decimal(8,2)', source: '演示财务源', noteZh: '按披露日可得，历史时点不覆盖' },
    { field: 'roe', labelZh: '净资产收益率', labelEn: 'ROE', unit: '%', type: 'decimal(6,2)', source: '演示财务源', noteZh: '按报告期与披露日双时间轴' },
    { field: 'momentum20', labelZh: '20 日动量', labelEn: '20-day momentum', unit: '%', type: 'decimal(8,2)', source: '衍生计算', noteZh: 'close / delay(close,20) - 1' },
    { field: 'turnover_rate', labelZh: '换手率', labelEn: 'Turnover rate', unit: '%', type: 'decimal(6,2)', source: 'AKShare 演示', noteZh: '停牌日为缺失，不填 0' },
    { field: 'quant_score', labelZh: '量化分数', labelEn: 'Quant score', unit: '分', type: 'decimal(5,1)', source: '模型 pred-1', noteZh: '截面排序后映射，非收益概率' },
  ]

  // 为因子评价、实验、预测、数据同步补齐任务记录，保证任何运行都可回溯到任务中心
  factorEvaluations.forEach((fe) => {
    if (!fe.taskId) {
      fe.taskId = makeTask('factor-evaluation', `因子评价：${fe.factorId}`, `Factor evaluation: ${fe.factorId}`, fe.status === 'succeeded' ? 'succeeded' : 'failed', fe.id, { budgetUsd: 0.2, costUsd: 0.12 }).id
    }
  })
  experiments.forEach((exp) => {
    if (!exp.taskId) {
      exp.taskId = makeTask('quant-training', `模型训练：${exp.name}`, `Training: ${exp.name}`, exp.status === 'succeeded' ? 'succeeded' : 'failed', exp.id, { budgetUsd: 2.4, costUsd: 1.8, failureCode: exp.status === 'failed' ? 'SAMPLE_INSUFFICIENT' : undefined }).id
    }
  })
  predictions.forEach((pred) => {
    if (!pred.taskId) {
      pred.taskId = makeTask('prediction', '预测：GBDT-A股-20d 截面', 'Prediction: GBDT A-share 20d', 'succeeded', pred.id, { budgetUsd: 0.4, costUsd: 0.28 }).id
    }
  })
  dataSyncs.forEach((sync) => {
    if (!sync.taskId) {
      sync.taskId = makeTask('data-sync', `数据同步：${sync.table}`, `Data sync: ${sync.table}`, sync.status === 'running' ? 'running' : sync.status === 'failed' ? 'failed' : 'succeeded', sync.id, { budgetUsd: 0, costUsd: 0, progress: sync.status === 'running' ? 62 : 100 }).id
    }
  })

  const schedules: Schedule[] = [
    { id: 'sch-1', nameZh: 'A 股日线同步', nameEn: 'A-share daily sync', type: 'data-sync', timezone: 'Asia/Shanghai', calendar: 'SSE', cron: '30 17 * * 1-5', missedPolicy: 'skip', enabled: true, lastRunAt: iso(15), nextRunAt: '2026-12-14T17:30:00+08:00' },
    { id: 'sch-2', nameZh: '因子评价（周频）', nameEn: 'Factor evaluation (weekly)', type: 'factor-evaluation', timezone: 'Asia/Shanghai', calendar: 'SSE', cron: '0 8 * * 1', missedPolicy: 'run-once', enabled: true, lastRunAt: iso(6000), nextRunAt: '2026-12-14T08:00:00+08:00' },
    { id: 'sch-3', nameZh: '财务快照（月度）', nameEn: 'Fundamental snapshot (monthly)', type: 'data-sync', timezone: 'Asia/Shanghai', calendar: 'SSE', cron: '0 6 5 * *', missedPolicy: 'catch-up', enabled: false, lastRunAt: iso(20000), nextRunAt: '2027-01-05T06:00:00+08:00' },
  ]

  const modelConfigs: ModelConfig[] = [
    { id: 'mc-1', provider: '演示大模型服务', displayName: 'Demo Large 1', model: 'demo-large-1', baseUrl: 'https://llm.demo.invalid/v1', timeoutSec: 60, temperature: 0.2, maxTokens: 8192, contextWindow: 128000, budgetUsd: 80, credentialRef: 'secret://demo/llm-1', status: 'active', lastTestAt: iso(3000), lastTestResult: '未执行真实调用（原型阶段不调用付费 API）', allowlisted: true },
    { id: 'mc-2', provider: '演示大模型服务', displayName: 'Demo Fast 2', model: 'demo-fast-2', baseUrl: 'https://llm.demo.invalid/v1', timeoutSec: 30, temperature: 0.1, maxTokens: 4096, contextWindow: 64000, budgetUsd: 40, credentialRef: 'secret://demo/llm-2', status: 'active', lastTestAt: iso(5000), lastTestResult: '未执行真实调用（原型阶段不调用付费 API）', allowlisted: true },
    { id: 'mc-3', provider: '本地推理（未接通）', displayName: 'Local (offline)', model: 'local-demo', baseUrl: 'http://127.0.0.1:8080/v1', timeoutSec: 120, temperature: 0.3, maxTokens: 2048, contextWindow: 32768, budgetUsd: 0, credentialRef: 'none', status: 'disabled', allowlisted: false },
  ]

  const workflows: Workflow[] = [
    {
      id: 'wf-1',
      nameZh: 'AI 个股深度研究',
      nameEn: 'AI single-stock deep research',
      version: 3,
      published: true,
      descriptionZh: '规划 → 取证 → 多空论证 → 风险 → 数值校验 → 报告',
      descriptionEn: 'Plan → evidence → bull/bear → risk → numeric check → report',
      nodes: [
        { key: 'plan', nameZh: '任务规划', nameEn: 'Planning', capability: 'planner', tools: ['snapshot.read'], estCostUsd: 0.05 },
        { key: 'data', nameZh: '数据取证', nameEn: 'Evidence', capability: 'retriever', tools: ['quote.read', 'fundamental.read', 'news.read', 'factor.read'], estCostUsd: 0.02 },
        { key: 'bull', nameZh: '多头论证', nameEn: 'Bull case', capability: 'reasoner', tools: ['evidence.read'], estCostUsd: 0.36 },
        { key: 'bear', nameZh: '空头论证', nameEn: 'Bear case', capability: 'reasoner', tools: ['evidence.read'], estCostUsd: 0.39 },
        { key: 'risk', nameZh: '风险评估', nameEn: 'Risk review', capability: 'reasoner', tools: ['evidence.read', 'rules.read'], estCostUsd: 0.32 },
        { key: 'verify', nameZh: '数值与引用校验', nameEn: 'Numeric & citation check', capability: 'verifier', tools: ['evidence.read'], estCostUsd: 0.21 },
        { key: 'compose', nameZh: '报告撰写', nameEn: 'Compose', capability: 'writer', tools: ['report.write'], estCostUsd: 0.08 },
      ],
      costLimitUsd: 3,
      createdBy: 'u-admin',
      createdAt: iso(12000),
    },
    {
      id: 'wf-2',
      nameZh: '批量横向对比',
      nameEn: 'Batch comparison',
      version: 2,
      published: true,
      descriptionZh: '多标的同口径取证与横向对比，不输出收益概率',
      descriptionEn: 'Same-basis evidence and comparison across names; no return probability',
      nodes: [
        { key: 'plan', nameZh: '任务规划', nameEn: 'Planning', capability: 'planner', tools: ['snapshot.read'], estCostUsd: 0.05 },
        { key: 'data', nameZh: '数据取证', nameEn: 'Evidence', capability: 'retriever', tools: ['quote.read', 'fundamental.read'], estCostUsd: 0.03 },
        { key: 'compare', nameZh: '横向对比', nameEn: 'Comparison', capability: 'reasoner', tools: ['evidence.read'], estCostUsd: 0.42 },
        { key: 'compose', nameZh: '结论汇总', nameEn: 'Summary', capability: 'writer', tools: ['report.write'], estCostUsd: 0.1 },
      ],
      costLimitUsd: 4,
      createdBy: 'u-admin',
      createdAt: iso(9000),
    },
    {
      id: 'wf-3',
      nameZh: '事件驱动快评',
      nameEn: 'Event-driven quick take',
      version: 1,
      published: false,
      descriptionZh: '草稿：需补齐证据冻结与引用校验节点',
      descriptionEn: 'Draft: evidence freezing and citation check pending',
      nodes: [
        { key: 'data', nameZh: '数据取证', nameEn: 'Evidence', capability: 'retriever', tools: ['news.read'], estCostUsd: 0.02 },
        { key: 'compose', nameZh: '快评撰写', nameEn: 'Quick take', capability: 'writer', tools: ['report.write'], estCostUsd: 0.06 },
      ],
      costLimitUsd: 1,
      createdBy: 'u-research',
      createdAt: iso(3000),
    },
  ]

  const usage: UsageRecord[] = [
    { id: 'u-1', at: iso(660), modelConfigId: 'mc-1', model: 'demo-large-1', taskId: analyses[0].taskId ?? '', userId: 'u-research', tokens: 186_400, costUsd: 1.42, billed: false },
    { id: 'u-2', at: iso(1440), modelConfigId: 'mc-2', model: 'demo-fast-2', taskId: analyses[1].taskId ?? '', userId: 'u-research', tokens: 32_100, costUsd: 0.24, billed: false },
    { id: 'u-3', at: iso(2160), modelConfigId: 'mc-1', model: 'demo-large-1', taskId: analyses[2].taskId ?? '', userId: 'u-admin', tokens: 41_800, costUsd: 0.31, billed: false },
    { id: 'u-4', at: iso(520), modelConfigId: 'mc-1', model: 'demo-large-1', taskId: runs[1].taskId ?? '', userId: 'u-quant', tokens: 92_400, costUsd: 0.86, billed: false },
    { id: 'u-5', at: iso(525), modelConfigId: 'mc-2', model: 'demo-fast-2', taskId: runs[1].taskId ?? '', userId: 'u-quant', tokens: 210_000, costUsd: 1.0, billed: false },
    { id: 'u-6', at: iso(2980), modelConfigId: 'mc-2', model: 'demo-fast-2', taskId: predictions[0].taskId ?? '', userId: 'u-quant', tokens: 0, costUsd: 0, billed: false },
    { id: 'u-7', at: iso(8000), modelConfigId: 'mc-1', model: 'demo-large-1', taskId: experiments[0].taskId ?? '', userId: 'u-quant', tokens: 0, costUsd: 0, billed: false },
    { id: 'u-8', at: iso(6000), modelConfigId: 'mc-1', model: 'demo-large-1', taskId: experiments[1].taskId ?? '', userId: 'u-quant', tokens: 0, costUsd: 0, billed: false },
  ]

  const budgets: Budget[] = [
    { id: 'bg-1', scope: 'global', target: '演示 workspace', monthlyLimitUsd: 200, usedUsd: 24.6, reservedUsd: 6.2, concurrencyLimit: 4, blockOnExceed: true },
    { id: 'bg-2', scope: 'model', target: 'mc-1 / demo-large-1', monthlyLimitUsd: 80, usedUsd: 14.2, reservedUsd: 3.4, concurrencyLimit: 2, blockOnExceed: true },
    { id: 'bg-3', scope: 'user', target: 'u-research', monthlyLimitUsd: 40, usedUsd: 8.4, reservedUsd: 2.1, concurrencyLimit: 2, blockOnExceed: false },
  ]

  const audit: AuditEvent[] = [
    { id: 'aud-1', at: iso(20), actor: 'u-admin', action: 'data-source.test', target: 'dsr-1', result: 'success', detailZh: '连通性测试通过（模拟），未拉取真实数据' },
    { id: 'aud-2', at: iso(200), actor: 'u-admin', action: 'model-config.update', target: 'mc-2', result: 'success', detailZh: 'maxTokens 4096 → 4096（无变更重存）' },
    { id: 'aud-3', at: iso(520), actor: 'u-quant', action: 'screen.run', target: 'run-2', result: 'success', detailZh: '联合选股运行成功，预算 3.0 USD' },
    { id: 'aud-4', at: iso(700), actor: 'u-reader', action: 'backtest.create', target: 'bt-4', result: 'denied', detailZh: '只读角色禁止创建回测' },
    { id: 'aud-5', at: iso(1400), actor: 'u-admin', action: 'report.export', target: 'rep-1', result: 'success', detailZh: '导出 Markdown 摘要（受控 artifact）' },
    { id: 'aud-6', at: iso(3000), actor: 'u-admin', action: 'member.role-change', target: 'u-quant', result: 'success', detailZh: '研究员 → 研究员（无变更）' },
  ]

  const backups: Backup[] = [
    { id: 'bk-1', createdAt: iso(1500), size: '186 MB', status: 'ready', checksum: 'sha256:3c9f…b204', scope: '元数据 + 快照索引' },
    { id: 'bk-2', createdAt: iso(5000), size: '182 MB', status: 'ready', checksum: 'sha256:a8d1…77fe', scope: '元数据 + 快照索引' },
  ]

  const health: HealthComponent[] = [
    { id: 'hc-1', name: 'API 网关（原型）', status: 'ok', latencyMs: 8, detail: '浏览器内 Mock 层，无网络请求' },
    { id: 'hc-2', name: '任务队列（模拟）', status: 'ok', latencyMs: 120, detail: '前端定时器模拟 Worker 进度' },
    { id: 'hc-3', name: 'PostgreSQL（规划）', status: 'degraded', latencyMs: 0, detail: '原型阶段未连接，显示为规划组件' },
    { id: 'hc-4', name: 'DuckDB / Parquet（规划）', status: 'degraded', latencyMs: 0, detail: '原型阶段未连接' },
    { id: 'hc-5', name: '行情源 AKShare（演示）', status: 'ok', latencyMs: 180, detail: '演示适配器，数据为虚构值' },
    { id: 'hc-6', name: '行情源 OpenBB（演示）', status: 'degraded', latencyMs: 2400, detail: '演示延迟超阈值，触发质量告警' },
  ]

  return {
    version: 1,
    instruments,
    quotes,
    watchlistGroups,
    screens,
    screenRuns: runs,
    analyses,
    reports,
    datasets,
    factors,
    factorEvaluations,
    experiments,
    models,
    predictions,
    strategies,
    backtests,
    portfolios,
    rebalancePlans,
    paperAccounts,
    paperOrders,
    paperFills,
    ledger,
    news,
    newsTopics,
    alertRules,
    alerts,
    dataSources,
    dataSyncs,
    dataQuality,
    snapshots,
    dictionary,
    tasks: SEED_TASKS,
    schedules,
    modelConfigs,
    workflows,
    usage,
    budgets,
    members,
    roles,
    audit,
    backups,
    health,
  }
}

/**
 * 原型领域模型。字段命名与 docs/07、docs/08 对齐，便于后续 M1 复用为接口校验样本。
 * 所有数据均为演示数据（isDemo），不代表真实行情或真实回测结果。
 */

export type Market = 'CN' | 'HK' | 'US'
export type RiskLevel = 'low' | 'mid' | 'high'
export type TaskStatus =
  | 'queued'
  | 'running'
  | 'cancelling'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'partial'
export type ThemeMode = 'dark' | 'light'
export type ColorConvention = 'cn' | 'intl'
export type Locale = 'zh-CN' | 'en-US'

export interface Bilingual {
  zh: string
  en: string
}

/** 统一证券标识：market:symbol，禁止仅用名称或六位代码关联 */
export interface Instrument {
  id: string
  symbol: string
  nameZh: string
  nameEn: string
  market: Market
  exchange: string
  currency: 'CNY' | 'HKD' | 'USD'
  industry: string
  industryZh: string
  board: string
  listedAt: string
  status: 'listed' | 'suspended' | 'st' | 'delisted'
  lotSize: number
  isDemo: true
}

export interface Quote {
  instrumentId: string
  price: number
  prevClose: number
  change: number
  changePct: number
  open: number
  high: number
  low: number
  volume: number
  amount: number
  turnoverRate: number
  pe: number
  pb: number
  marketCap: number
  source: string
  delaySec: number
  asOf: string
}

export interface Bar {
  date: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  amount: number
}

export interface FundamentalRow {
  period: string
  disclosedAt: string
  availableAt: string
  revenue: number
  netProfit: number
  grossMargin: number
  roe: number
  eps: number
  debtRatio: number
  revision: string
  unit: string
}

export interface WatchlistGroup {
  id: string
  name: string
  instrumentIds: string[]
  note: string
  createdAt: string
}

export interface ScreenerCondition {
  id: string
  field: string
  op: 'gt' | 'gte' | 'lt' | 'lte' | 'between' | 'eq' | 'in'
  value: number | string | [number, number]
  missingPolicy: 'exclude' | 'keep' | 'warn'
}

export interface Screen {
  id: string
  name: string
  mode: 'rule' | 'joint'
  universe: string
  conditions: ScreenerCondition[]
  asOf: string
  version: number
  createdAt: string
  lastRunId?: string
  quantSignal?: string
  workflowId?: string
  candidateLimit?: number
}

export interface ScreenCandidate {
  instrumentId: string
  quantScore: number
  aiLabel: 'positive' | 'neutral' | 'negative' | 'unevaluated'
  reasonZh: string
  reasonEn: string
  evidenceRefs: string[]
}

export interface ScreenRun {
  quantSignal?: string
  candidateLimit?: number
  id: string
  screenId: string
  screenName: string
  screenVersion: number
  mode: 'rule' | 'joint'
  status: RunStatus
  asOf: string
  createdAt: string
  finishedAt?: string
  taskId?: string
  candidates: ScreenCandidate[]
  excluded: ScreenCandidate[]
  unevaluated: ScreenCandidate[]
  frozenConditions: ScreenerCondition[]
  dataSnapshot: string
}

export interface AgentStep {
  key: string
  nameZh: string
  nameEn: string
  status: 'pending' | 'running' | 'done' | 'failed'
  startedAt?: string
  finishedAt?: string
  tokens: number
  costUsd: number
  outputZh?: string
  outputEn?: string
}

export interface Evidence {
  id: string
  kind: 'quote' | 'fundamental' | 'news' | 'factor' | 'backtest'
  ref: string
  labelZh: string
  labelEn: string
  value: string
  asOf: string
  source: string
}

export interface AiAnalysis {
  workflowVersion?: number
  id: string
  instrumentIds: string[]
  workflowId: string
  modelConfigId: string
  asOf: string
  language: Locale
  status: RunStatus
  taskId: string
  createdAt: string
  finishedAt?: string
  budgetUsd: number
  costUsd: number
  tokens: number
  steps: AgentStep[]
  evidence: Evidence[]
  reportId?: string
  failureCode?: string
  failureZh?: string
  failureEn?: string
  note?: string
}

export interface ReportClaim {
  id: string
  textZh: string
  textEn: string
  evidenceIds: string[]
}

export interface Report {
  id: string
  titleZh: string
  titleEn: string
  type: 'ai' | 'quant' | 'backtest' | 'screen' | 'custom'
  instrumentIds: string[]
  asOf: string
  createdAt: string
  runId?: string
  workflowVersion?: string
  modelVersion?: string
  status: 'draft' | 'published'
  facts: ReportClaim[]
  inferences: ReportClaim[]
  risks: ReportClaim[]
  gaps: ReportClaim[]
  evidence: Evidence[]
  exportArtifact?: string
}

export interface QuantDataset {
  id: string
  name: string
  snapshotId: string
  universe: string
  fields: string[]
  start: string
  end: string
  asOf: string
  quality: number
  rows: number
  createdAt: string
  noteZh: string
  noteEn: string
}

export interface Factor {
  id: string
  name: string
  expression: string
  frequency: 'daily' | 'weekly'
  datasetId: string
  missingRate: number
  coverage: number
  ic: number
  icir: number
  turnover: number
  industryNeutral: boolean
  version: number
  createdAt: string
  evaluationId?: string
}

export interface FactorEvaluation {
  id: string
  factorId: string
  status: RunStatus
  taskId: string
  ic: number
  icir: number
  quantileReturns: number[]
  topDecileExcess: number
  sampleStart: string
  sampleEnd: string
  createdAt: string
  finishedAt?: string
}

export interface Experiment {
  id: string
  name: string
  datasetId: string
  model: string
  label: string
  trainStart: string
  trainEnd: string
  validStart: string
  validEnd: string
  testStart: string
  testEnd: string
  purgeDays: number
  seed: number
  status: RunStatus
  taskId: string
  createdAt: string
  metrics?: { ic: number; rankIc: number; rmse: number; sharpe: number }
  artifacts?: string
}

export interface QuantModel {
  id: string
  name: string
  experimentId: string
  version: string
  trainedAt: string
  trainWindow: string
  testMetrics: { ic: number; rankIc: number; sharpe: number }
  status: 'ready' | 'stale' | 'archived'
  datasetId: string
}

export interface PredictionSignal {
  instrumentId: string
  score: number
  rank: number
  quantile: number
}

export interface Prediction {
  id: string
  modelId: string
  datasetId: string
  asOf: string
  status: RunStatus
  taskId: string
  createdAt: string
  signals: PredictionSignal[]
  finishedAt?: string
}

export interface StrategyVersion {
  version: number
  createdAt: string
  noteZh: string
  noteEn: string
  published: boolean
  params: Record<string, number | string>
  changedBy: string
}

export interface Strategy {
  id: string
  name: string
  template: 'factor-long' | 'ai-screen' | 'rebalance' | 'momentum' | 'custom'
  signalSource: string
  universe: string
  riskConstraints: { maxPositionPct: number; maxIndustryPct: number; maxDrawdownPct: number }
  versions: StrategyVersion[]
  status: 'draft' | 'active' | 'archived'
  lastBacktestId?: string
  createdAt: string
  updatedAt: string
}

export interface BacktestOrder {
  id: string
  date: string
  instrumentId: string
  side: 'buy' | 'sell'
  qty: number
  price: number
  amount: number
  fee: number
  slippage: number
  status: 'filled' | 'partial' | 'rejected'
  rejectReason?: string
}

export interface BacktestMetrics {
  annualReturn: number
  benchmarkReturn: number
  maxDrawdown: number
  sharpe: number
  calmar: number
  winRate: number
  turnover: number
  trades: number
  alpha: number
  beta: number
  volatility: number
}

export interface Backtest {
  id: string
  name: string
  strategyId: string
  strategyVersion: number
  datasetId: string
  universe: string
  start: string
  end: string
  benchmark: string
  initialCash: number
  feeBps: number
  slippageBps: number
  mode: 'strict' | 'exploratory'
  status: RunStatus
  taskId: string
  createdAt: string
  finishedAt?: string
  metrics?: BacktestMetrics
  orders: BacktestOrder[]
  seed: number
  limitationsZh: string[]
  limitationsEn: string[]
  reproducedFrom?: string
}

export interface PortfolioTarget {
  instrumentId: string
  weight: number
}

export interface PortfolioPosition {
  instrumentId: string
  qty: number
  avgCost: number
  marketValue: number
  weight: number
  market: Market
}

export interface Portfolio {
  id: string
  name: string
  baseCurrency: 'CNY'
  targets: PortfolioTarget[]
  positions: PortfolioPosition[]
  cash: number
  nav: number
  createdAt: string
  updatedAt: string
  benchmark: string
  riskLevel: RiskLevel
}

export interface RebalanceAction {
  instrumentId: string
  side: 'buy' | 'sell' | 'hold'
  currentWeight: number
  targetWeight: number
  deltaValue: number
  qty: number
  blocked?: boolean
  blockedZh?: string
  blockedEn?: string
}

export interface RebalancePlan {
  id: string
  portfolioId: string
  createdAt: string
  actions: RebalanceAction[]
  turnoverPct: number
  cashAfter: number
  status: 'draft' | 'submitted'
}

export interface PaperAccount {
  id: string
  name: string
  currency: 'CNY'
  initialCash: number
  cash: number
  frozenCash: number
  positions: { instrumentId: string; qty: number; availableQty: number; avgCost: number; settlementDate: string }[]
  createdAt: string
  status: 'active' | 'closed'
}

export interface PaperOrder {
  id: string
  accountId: string
  instrumentId: string
  side: 'buy' | 'sell'
  qty: number
  orderType: 'limit' | 'market'
  limitPrice?: number
  validity: 'day' | 'ioc'
  status: 'submitted' | 'partially_filled' | 'filled' | 'cancelled' | 'rejected'
  rejectCode?: string
  rejectZh?: string
  rejectEn?: string
  filledQty: number
  avgFillPrice?: number
  createdAt: string
  updatedAt: string
}

export interface PaperFill {
  id: string
  orderId: string
  accountId: string
  instrumentId: string
  side: 'buy' | 'sell'
  qty: number
  price: number
  fee: number
  filledAt: string
}

export interface LedgerEntry {
  id: string
  accountId: string
  at: string
  kind: 'trade' | 'fee' | 'cash' | 'dividend'
  ref: string
  amount: number
  balanceAfter: number
  noteZh: string
  noteEn: string
}

export interface NewsItem {
  id: string
  titleZh: string
  titleEn: string
  summaryZh: string
  summaryEn: string
  source: string
  publishedAt: string
  fetchedAt: string
  instrumentIds: string[]
  topics: string[]
  sentiment: number
  dupGroup: string
  url: string
  contentRestricted: boolean
}

export interface NewsTopic {
  id: string
  nameZh: string
  nameEn: string
  sentiment: number
  modelVersion: string
  sampleSize: number
  coverage: number
  articleIds: string[]
  updatedAt: string
}

export interface AlertRule {
  id: string
  name: string
  type: 'price' | 'quality' | 'task' | 'risk' | 'calendar'
  scope: string
  threshold: string
  channels: ('inapp' | 'email' | 'wecom')[]
  enabled: boolean
  silentWindow: string
  lastTestedAt?: string
  lastTestResult?: string
  createdAt: string
}

export interface AlertEvent {
  id: string
  ruleId: string
  ruleName: string
  triggeredAt: string
  instrumentId?: string
  value: string
  threshold: string
  messageZh: string
  messageEn: string
  ack: boolean
  notifyResult: string
}

export interface DataSource {
  id: string
  name: string
  type: 'market' | 'fundamental' | 'news' | 'calendar'
  provider: string
  status: 'connected' | 'degraded' | 'disabled'
  license: string
  rateLimit: string
  lastSyncAt?: string
  credentialRef: string
  coverageZh: string
  coverageEn: string
}

export interface DataSync {
  id: string
  sourceId: string
  table: string
  range: string
  status: RunStatus
  rows: number
  gaps: number
  startedAt: string
  finishedAt?: string
  taskId: string
  noteZh?: string
  noteEn?: string
}

export interface DataQualityCheck {
  id: string
  sourceId: string
  metric: string
  value: string
  threshold: string
  status: 'pass' | 'warn' | 'fail'
  checkedAt: string
}

export interface Snapshot {
  id: string
  name: string
  asOf: string
  hash: string
  rows: number
  quality: number
  createdAt: string
  status: 'ready' | 'building'
  createdAtBy: string
}

export interface DictionaryEntry {
  field: string
  labelZh: string
  labelEn: string
  unit: string
  type: string
  source: string
  noteZh: string
}

export type TaskKind =
  | 'ai-analysis'
  | 'screen-run'
  | 'factor-evaluation'
  | 'quant-training'
  | 'prediction'
  | 'backtest'
  | 'data-sync'
  | 'export'
  | 'paper-order'
  | 'backup'
  | 'alert-test'

export interface TaskEvent {
  seq: number
  at: string
  level: 'info' | 'warn' | 'error'
  messageZh: string
  messageEn: string
}

export interface Task {
  id: string
  kind: TaskKind
  titleZh: string
  titleEn: string
  status: TaskStatus
  progress: number
  createdAt: string
  startedAt?: string
  finishedAt?: string
  owner: string
  priority: 'low' | 'normal' | 'high'
  budgetUsd: number
  costUsd: number
  relatedId?: string
  parentId?: string
  cancellable: boolean
  events: TaskEvent[]
  logs: string[]
  failureCode?: string
}

export interface Schedule {
  id: string
  nameZh: string
  nameEn: string
  type: string
  timezone: string
  calendar: string
  cron: string
  missedPolicy: 'skip' | 'run-once' | 'catch-up'
  enabled: boolean
  lastRunAt?: string
  nextRunAt: string
}

export interface ModelConfig {
  id: string
  provider: string
  displayName: string
  model: string
  baseUrl: string
  timeoutSec: number
  temperature: number
  maxTokens: number
  contextWindow: number
  budgetUsd: number
  credentialRef: string
  status: 'active' | 'disabled'
  lastTestAt?: string
  lastTestResult?: string
  allowlisted: boolean
}

export interface WorkflowNode {
  key: string
  nameZh: string
  nameEn: string
  capability: string
  tools: string[]
  estCostUsd: number
}

export interface Workflow {
  id: string
  nameZh: string
  nameEn: string
  version: number
  published: boolean
  descriptionZh: string
  descriptionEn: string
  nodes: WorkflowNode[]
  costLimitUsd: number
  createdBy: string
  createdAt: string
}

export interface UsageRecord {
  id: string
  at: string
  modelConfigId: string
  model: string
  taskId: string
  userId: string
  tokens: number
  costUsd: number
  billed: boolean
}

export interface Budget {
  id: string
  scope: 'global' | 'model' | 'user'
  target: string
  monthlyLimitUsd: number
  usedUsd: number
  reservedUsd: number
  concurrencyLimit: number
  blockOnExceed: boolean
}

export interface Member {
  id: string
  name: string
  email: string
  roleId: string
  workspace: string
  status: 'active' | 'invited' | 'disabled'
  lastActiveAt: string
}

export interface Role {
  id: string
  nameZh: string
  nameEn: string
  permissions: string[]
  readOnly: boolean
}

export interface AuditEvent {
  id: string
  at: string
  actor: string
  action: string
  target: string
  result: 'success' | 'denied' | 'failed'
  detailZh: string
}

export interface Backup {
  id: string
  createdAt: string
  size: string
  status: 'ready' | 'running' | 'failed'
  checksum: string
  scope: string
}

export interface HealthComponent {
  id: string
  name: string
  status: 'ok' | 'degraded' | 'down'
  latencyMs: number
  detail: string
}

export interface Preferences {
  theme: ThemeMode
  locale: Locale
  colorConvention: ColorConvention
  timezone: string
  defaultMarket: Market
  defaultDateRange: '1m' | '3m' | '6m' | '1y'
  density: 'comfortable' | 'compact'
}

export interface Db {
  version: number
  instruments: Instrument[]
  quotes: Quote[]
  watchlistGroups: WatchlistGroup[]
  screens: Screen[]
  screenRuns: ScreenRun[]
  analyses: AiAnalysis[]
  reports: Report[]
  datasets: QuantDataset[]
  factors: Factor[]
  factorEvaluations: FactorEvaluation[]
  experiments: Experiment[]
  models: QuantModel[]
  predictions: Prediction[]
  strategies: Strategy[]
  backtests: Backtest[]
  portfolios: Portfolio[]
  rebalancePlans: RebalancePlan[]
  paperAccounts: PaperAccount[]
  paperOrders: PaperOrder[]
  paperFills: PaperFill[]
  ledger: LedgerEntry[]
  news: NewsItem[]
  newsTopics: NewsTopic[]
  alertRules: AlertRule[]
  alerts: AlertEvent[]
  dataSources: DataSource[]
  dataSyncs: DataSync[]
  dataQuality: DataQualityCheck[]
  snapshots: Snapshot[]
  dictionary: DictionaryEntry[]
  tasks: Task[]
  schedules: Schedule[]
  modelConfigs: ModelConfig[]
  workflows: Workflow[]
  usage: UsageRecord[]
  budgets: Budget[]
  members: Member[]
  roles: Role[]
  audit: AuditEvent[]
  backups: Backup[]
  health: HealthComponent[]
}

export interface AppState {
  db: Db
  prefs: Preferences
  currentUserId: string
  simulateFailure: boolean
  firstRunAt: string
}

export const TRADING_CALENDAR_2026 = [
  '2026-01-05',
  '2026-02-02',
  '2026-03-02',
  '2026-04-01',
  '2026-05-06',
  '2026-06-01',
  '2026-07-01',
  '2026-08-03',
  '2026-09-01',
  '2026-10-09',
  '2026-11-02',
  '2026-12-01',
]

/**
 * 统一 Mock API。所有页面只通过此层读写，禁止页面内直接持有硬编码业务数据。
 * 每个调用都模拟延迟与失败注入，用于覆盖加载/错误/成功状态。
 */
import { getState } from '@/store/app'
import { createTask, fillOrder } from '@/mock/engine'
import type {
  AiAnalysis,
  AlertRule,
  Backtest,
  DataSource,
  Db,
  Experiment,
  Factor,
  ModelConfig,
  PortfolioTarget,
  QuantDataset,
  Screen,
  ScreenRun,
  Strategy,
  Task,
} from '@/mock/types'
import { buildMetrics, generateBacktestOrders, hashString, round } from '@/mock/series'

export class ApiError extends Error {
  code: string
  messageKey: string
  requestId: string
  constructor(code: string, messageKey: string, requestId = `req-${Math.random().toString(36).slice(2, 8)}`) {
    super(messageKey)
    this.name = 'ApiError'
    this.code = code
    this.messageKey = messageKey
    this.requestId = requestId
  }
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

async function simulateLatency(min = 90, max = 280): Promise<void> {
  await sleep(min + Math.random() * (max - min))
}

function failIfRequested(): void {
  if (getState().consumeFailure()) {
    throw new ApiError('SIMULATED_FAILURE', 'error.simulated')
  }
}

/** 只读查询：不写库 */
export async function query<T>(fn: (db: Db) => T, signal?: AbortSignal): Promise<T> {
  await simulateLatency()
  // Discard unmounted reads before consuming the one-shot demo failure.
  if (signal?.aborted) throw new DOMException('Query aborted', 'AbortError')
  failIfRequested()
  return fn(getState().db)
}

/** 写操作：结构化克隆后提交，保证跨页面一致与持久化 */
export async function command<T>(fn: (db: Db) => T, options: { requireRun?: boolean } = {}): Promise<T> {
  await simulateLatency(140, 380)
  failIfRequested()
  if (options.requireRun) assertCanRun()
  let result!: T
  getState().mutate((db) => {
    result = fn(db)
  })
  return result
}

export function assertCanRun(): void {
  const state = getState()
  const member = state.db.members.find((m) => m.id === state.currentUserId)
  const role = state.db.roles.find((r) => r.id === member?.roleId)
  if (!role || role.readOnly) {
    throw new ApiError('FORBIDDEN_READONLY', 'error.readOnly')
  }
}

function nextId(prefix: string, existing: string[]): string {
  let n = existing.length + 1
  while (existing.includes(`${prefix}-${n}`)) n += 1
  return `${prefix}-${n}`
}

/* ---------------------------------- 自选股 --------------------------------- */

export async function createWatchlistGroup(name: string): Promise<string> {
  return command((db) => {
    const id = nextId('wl', db.watchlistGroups.map((g) => g.id))
    db.watchlistGroups.push({
      id,
      name,
      instrumentIds: [],
      note: '',
      createdAt: new Date().toISOString(),
    })
    return id
  }, { requireRun: true })
}

export async function renameWatchlistGroup(id: string, name: string): Promise<void> {
  return command((db) => {
    const group = db.watchlistGroups.find((g) => g.id === id)
    if (group) group.name = name
  }, { requireRun: true })
}

export async function deleteWatchlistGroup(id: string): Promise<void> {
  return command((db) => {
    db.watchlistGroups = db.watchlistGroups.filter((g) => g.id !== id)
  }, { requireRun: true })
}

export async function addToWatchlist(instrumentId: string, groupId?: string): Promise<{ groupId: string; duplicated: boolean }> {
  return command((db) => {
    const group = groupId ? db.watchlistGroups.find((g) => g.id === groupId) : db.watchlistGroups[0]
    if (!group) throw new ApiError('WATCHLIST_MISSING', 'error.watchlistMissing')
    if (group.instrumentIds.includes(instrumentId)) return { groupId: group.id, duplicated: true }
    group.instrumentIds.push(instrumentId)
    return { groupId: group.id, duplicated: false }
  }, { requireRun: true })
}

export async function addManyToWatchlist(instrumentIds: string[], groupId?: string, groupName?: string): Promise<string> {
  return command((db) => {
    let group = groupId ? db.watchlistGroups.find((g) => g.id === groupId) : undefined
    if (!group && groupName) {
      const id = nextId('wl', db.watchlistGroups.map((g) => g.id))
      group = { id, name: groupName, instrumentIds: [], note: '来自选股结果的候选池', createdAt: new Date().toISOString() }
      db.watchlistGroups.push(group)
    }
    group = group ?? db.watchlistGroups[0]
    instrumentIds.forEach((id) => {
      if (!group!.instrumentIds.includes(id)) group!.instrumentIds.push(id)
    })
    return group.id
  }, { requireRun: true })
}

export async function removeFromWatchlist(instrumentId: string, groupId: string): Promise<void> {
  return command((db) => {
    const group = db.watchlistGroups.find((g) => g.id === groupId)
    if (group) group.instrumentIds = group.instrumentIds.filter((id) => id !== instrumentId)
  }, { requireRun: true })
}

/* --------------------------------- 智能选股 -------------------------------- */

export interface ScreenInput {
  name: string
  mode: 'rule' | 'joint'
  universe: string
  conditions: Screen['conditions']
  asOf: string
  quantSignal?: string
  workflowId?: string
  candidateLimit?: number
}

export async function createScreen(input: ScreenInput): Promise<string> {
  return command((db) => {
    const id = nextId('scr', db.screens.map((s) => s.id))
    db.screens.unshift({
      id,
      name: input.name,
      mode: input.mode,
      universe: input.universe,
      conditions: input.conditions,
      asOf: input.asOf,
      version: 1,
      createdAt: new Date().toISOString(),
      quantSignal: input.quantSignal,
      workflowId: input.workflowId,

      candidateLimit: input.candidateLimit,
    })
    return id
  }, { requireRun: true })
}

export async function updateScreen(id: string, input: Partial<ScreenInput>): Promise<number> {
  return command((db) => {
    const screen = db.screens.find((s) => s.id === id)
    if (!screen) throw new ApiError('SCREEN_MISSING', 'error.screenMissing')
    Object.assign(screen, input)
    screen.version += 1
    return screen.version
  }, { requireRun: true })
}

export async function runScreen(screenId: string): Promise<{ runId: string; taskId: string }> {
  return command((db) => {
    const screen = db.screens.find((s) => s.id === screenId)
    if (!screen) throw new ApiError('SCREEN_MISSING', 'error.screenMissing')
    const runId = nextId('run', db.screenRuns.map((r) => r.id))
    const task = createTask(
      db,
      'screen-run',
      `选股运行：${screen.name} v${screen.version}`,
      `Screen run: ${screen.name} v${screen.version}`,
      runId,
      screen.mode === 'joint' ? 3 : 0.01,
    )
    const run: ScreenRun = {
      id: runId,
      screenId: screen.id,
      screenName: screen.name,
      screenVersion: screen.version,
      quantSignal: screen.quantSignal,
      candidateLimit: screen.candidateLimit,
      mode: screen.mode,
      status: 'queued',
      asOf: screen.asOf,
      createdAt: new Date().toISOString(),
      taskId: task.id,
      candidates: [],
      excluded: [],
      unevaluated: [],
      frozenConditions: structuredClone(screen.conditions),
      dataSnapshot: 'snap-1',
    }
    db.screenRuns.unshift(run)
    screen.lastRunId = runId
    return { runId, taskId: task.id }
  }, { requireRun: true })
}

/** 从选股结果生成新版本的条件集（保留原排序，不改已完成结果） */
export async function createScreenFromRun(runId: string): Promise<string> {
  return command((db) => {
    const run = db.screenRuns.find((r) => r.id === runId)
    if (!run) throw new ApiError('RUN_MISSING', 'error.runMissing')
    const id = nextId('scr', db.screens.map((s) => s.id))
    db.screens.unshift({
      id,
      name: `${run.screenName}（由结果派生）`,
      mode: 'rule',
      universe: '自定义候选池',
      conditions: [
        ...run.frozenConditions,
        { id: 'pool', field: 'instruments', op: 'in', value: run.candidates.map((c) => c.instrumentId).join(','), missingPolicy: 'exclude' },
      ],
      asOf: run.asOf,
      version: 1,
      createdAt: new Date().toISOString(),
    })
    return id
  }, { requireRun: true })
}

/* -------------------------------- AI 投研 --------------------------------- */

export interface AnalysisInput {
  instrumentIds: string[]
  workflowId: string
  modelConfigId: string
  asOf: string
  language: 'zh-CN' | 'en-US'
  budgetUsd: number
}

export interface PrecheckResult {
  blocking: { code: string; messageKey: string; detailZh: string; detailEn: string }[]
  warnings: { code: string; messageKey: string; detailZh: string; detailEn: string }[]
  estimateUsd: number
  estimatedTokens: number
  snapshot: string
  budgetRemainingUsd: number
  basisZh: string
  basisEn: string
}

export async function precheckAnalysis(input: AnalysisInput): Promise<PrecheckResult> {
  return query((db) => {
    const blocking: PrecheckResult['blocking'] = []
    const warnings: PrecheckResult['warnings'] = []
    const workflow = db.workflows.find((w) => w.id === input.workflowId)
    const model = db.modelConfigs.find((m) => m.id === input.modelConfigId)
    if (!workflow || !workflow.published) blocking.push({ code: 'WORKFLOW_UNPUBLISHED', messageKey: 'precheck.workflowUnpublished', detailZh: '所选工作流未发布，不能执行', detailEn: 'Selected workflow is not published' })
    if (!model || model.status !== 'active') blocking.push({ code: 'MODEL_DISABLED', messageKey: 'precheck.modelDisabled', detailZh: '所选模型配置已停用', detailEn: 'Selected model config is disabled' })
    if (!input.instrumentIds.length) blocking.push({ code: 'NO_INSTRUMENT', messageKey: 'precheck.noInstrument', detailZh: '至少选择 1 只标的', detailEn: 'Select at least one instrument' })
    const suspended = input.instrumentIds.filter((id) => db.instruments.find((i) => i.id === id)?.status === 'suspended')
    if (suspended.length) blocking.push({ code: 'SUSPENDED', messageKey: 'precheck.suspended', detailZh: `停牌标的无有效行情：${suspended.join('、')}`, detailEn: `Suspended instruments lack valid quotes: ${suspended.join(', ')}` })
    const st = input.instrumentIds.filter((id) => db.instruments.find((i) => i.id === id)?.status === 'st')
    if (st.length) warnings.push({ code: 'ST_RISK', messageKey: 'precheck.stRisk', detailZh: `含 ST 标的，AI 将只输出风险与缺失说明：${st.join('、')}`, detailEn: `Includes ST names; AI will only report risk and gaps: ${st.join(', ')}` })
    const budget = db.budgets.find((b) => b.scope === 'global')
    const remaining = (budget?.monthlyLimitUsd ?? 0) - (budget?.usedUsd ?? 0) - (budget?.reservedUsd ?? 0)
    if (input.budgetUsd > remaining) blocking.push({ code: 'BUDGET_EXCEEDED', messageKey: 'precheck.budgetExceeded', detailZh: `预算上限超过可用余额 ${remaining.toFixed(2)} USD`, detailEn: `Budget exceeds remaining ${remaining.toFixed(2)} USD` })
    const estPerInstrument = (workflow?.costLimitUsd ?? 2) * 0.6
    const estimateUsd = round(estPerInstrument * input.instrumentIds.length, 2)
    return {
      blocking,
      warnings,
      estimateUsd,
      estimatedTokens: Math.round(estimateUsd * 120_000),
      snapshot: 'snap-1',
      budgetRemainingUsd: round(remaining, 2),
      basisZh: `按工作流 ${workflow?.nameZh ?? '-'} v${workflow?.version ?? '-'} 的节点成本上限估算，非结算账单`,
      basisEn: `Estimated from workflow ${workflow?.nameEn ?? '-'} v${workflow?.version ?? '-'} node caps; not a bill`,
    }
  })
}

export async function createAnalysis(input: AnalysisInput): Promise<{ analysisId: string; taskId: string }> {
  return command((db) => {
    if (!input.instrumentIds.length) throw new ApiError('NO_INSTRUMENT', 'precheck.noInstrument')
    const workflow = db.workflows.find((w) => w.id === input.workflowId)
    const analysisId = nextId('ana', db.analyses.map((a) => a.id))
    const task = createTask(
      db,
      'ai-analysis',
      `AI 分析：${input.instrumentIds.join('、')}`,
      `AI analysis: ${input.instrumentIds.join(', ')}`,
      analysisId,
      input.budgetUsd,
    )
    const ana: AiAnalysis = {
      id: analysisId,
      instrumentIds: input.instrumentIds,
      workflowId: input.workflowId,
      workflowVersion: workflow?.version,
      modelConfigId: input.modelConfigId,
      asOf: input.asOf,
      language: input.language,
      status: 'queued',
      taskId: task.id,
      createdAt: new Date().toISOString(),
      budgetUsd: input.budgetUsd,
      costUsd: 0,
      tokens: 0,
      steps: (workflow?.nodes ?? []).map((n) => ({
        key: n.key,
        nameZh: n.nameZh,
        nameEn: n.nameEn,
        status: 'pending' as const,
        tokens: 0,
        costUsd: 0,
      })),
      evidence: [],
    }
    db.analyses.unshift(ana)
    return { analysisId, taskId: task.id }
  }, { requireRun: true })
}

export async function cancelAnalysis(analysisId: string): Promise<void> {
  return command((db) => {
    const ana = db.analyses.find((a) => a.id === analysisId)
    if (!ana) throw new ApiError('ANALYSIS_MISSING', 'error.analysisMissing')
    const task = db.tasks.find((t) => t.id === ana.taskId)
    if (task && (task.status === 'running' || task.status === 'queued')) {
      task.status = 'cancelling'
      task.events.push({
        seq: (task.events[task.events.length - 1]?.seq ?? 0) + 1,
        at: new Date().toISOString(),
        level: 'warn',
        messageZh: '已提交取消请求，等待终态',
        messageEn: 'Cancellation requested; waiting for terminal state',
      })
    }
  }, { requireRun: true })
}

export async function retryAnalysis(analysisId: string): Promise<{ analysisId: string; taskId: string }> {
  return command((db) => {
    const old = db.analyses.find((a) => a.id === analysisId)
    if (!old) throw new ApiError('ANALYSIS_MISSING', 'error.analysisMissing')
    const newId = nextId('ana', db.analyses.map((a) => a.id))
    const task = createTask(db, 'ai-analysis', `AI 分析重试：${old.instrumentIds.join('、')}`, `AI analysis retry: ${old.instrumentIds.join(', ')}`, newId, old.budgetUsd)
    db.analyses.unshift({
      ...structuredClone(old),
      id: newId,
      status: 'queued',
      taskId: task.id,
      createdAt: new Date().toISOString(),
      finishedAt: undefined,
      costUsd: 0,
      tokens: 0,
      reportId: undefined,
      failureCode: undefined,
      failureZh: undefined,
      failureEn: undefined,
      steps: old.steps.map((s) => ({ ...s, status: 'pending', startedAt: undefined, finishedAt: undefined, tokens: 0, costUsd: 0 })),
      evidence: [],
    })
    return { analysisId: newId, taskId: task.id }
  }, { requireRun: true })
}

/* --------------------------------- 报告 ---------------------------------- */

export async function exportReport(reportId: string): Promise<{ taskId: string }> {
  return command((db) => {
    const report = db.reports.find((r) => r.id === reportId)
    if (!report) throw new ApiError('REPORT_MISSING', 'error.reportMissing')
    const task = createTask(db, 'export', `导出报告：${report.titleZh}`, `Export report: ${report.titleEn}`, report.id, 0)
    db.audit.unshift({
      id: nextId('aud', db.audit.map((a) => a.id)),
      at: new Date().toISOString(),
      actor: 'u-admin',
      action: 'report.export',
      target: report.id,
      result: 'success',
      detailZh: '创建受控导出任务',
    })
    return { taskId: task.id }
  }, { requireRun: true })
}

export async function saveReportDraft(reportId: string, patch: { status?: 'draft' | 'published' }): Promise<void> {
  return command((db) => {
    const report = db.reports.find((r) => r.id === reportId)
    if (!report) throw new ApiError('REPORT_MISSING', 'error.reportMissing')
    if (patch.status) report.status = patch.status
  }, { requireRun: true })
}

/* --------------------------------- 量化 ---------------------------------- */

export async function createDataset(input: { name: string; snapshotId: string; universe: string; start: string; end: string }): Promise<string> {
  return command((db) => {
    const id = nextId('ds', db.datasets.map((d) => d.id))
    const snapshot = db.snapshots.find((s) => s.id === input.snapshotId)
    const dataset: QuantDataset = {
      id,
      name: input.name,
      snapshotId: input.snapshotId,
      universe: input.universe,
      fields: ['open', 'high', 'low', 'close', 'volume', 'amount'],
      start: input.start,
      end: input.end,
      asOf: snapshot?.asOf ?? input.end,
      quality: snapshot?.quality ?? 90,
      rows: snapshot?.rows ?? 100_000,
      createdAt: new Date().toISOString(),
      noteZh: '由数据中心快照生成，版本不可变',
      noteEn: 'Created from data snapshot; version immutable',
    }
    db.datasets.unshift(dataset)
    return id
  }, { requireRun: true })
}

export async function createFactor(input: { name: string; expression: string; datasetId: string; frequency: 'daily' | 'weekly'; industryNeutral: boolean }): Promise<string> {
  return command((db) => {
    const id = nextId('fac', db.factors.map((f) => f.id))
    const factor: Factor = {
      id,
      name: input.name,
      expression: input.expression,
      frequency: input.frequency,
      datasetId: input.datasetId,
      missingRate: 0,
      coverage: 0,
      ic: 0,
      icir: 0,
      turnover: 0,
      industryNeutral: input.industryNeutral,
      version: 1,
      createdAt: new Date().toISOString(),
    }
    db.factors.unshift(factor)
    return id
  }, { requireRun: true })
}

export async function evaluateFactor(factorId: string): Promise<{ evaluationId: string; taskId: string }> {
  return command((db) => {
    const factor = db.factors.find((f) => f.id === factorId)
    if (!factor) throw new ApiError('FACTOR_MISSING', 'error.factorMissing')
    const evaluationId = nextId('fe', db.factorEvaluations.map((f) => f.id))
    const task = createTask(db, 'factor-evaluation', `因子评价：${factor.name}`, `Factor evaluation: ${factor.name}`, evaluationId, 0.2)
    db.factorEvaluations.unshift({
      id: evaluationId,
      factorId,
      status: 'queued',
      taskId: task.id,
      ic: 0,
      icir: 0,
      quantileReturns: [],
      topDecileExcess: 0,
      sampleStart: '2022-01-04',
      sampleEnd: '2026-12-10',
      createdAt: new Date().toISOString(),
    })
    return { evaluationId, taskId: task.id }
  }, { requireRun: true })
}

export async function trainExperiment(input: {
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
}): Promise<{ experimentId: string; taskId: string }> {
  return command((db) => {
    if (input.trainEnd >= input.testStart) throw new ApiError('SPLIT_OVERLAP', 'error.splitOverlap')
    const id = nextId('exp', db.experiments.map((e) => e.id))
    const task = createTask(db, 'quant-training', `模型训练：${input.name}`, `Training: ${input.name}`, id, 2.4)
    const exp: Experiment = { ...input, id, status: 'queued', taskId: task.id, createdAt: new Date().toISOString() }
    db.experiments.unshift(exp)
    return { experimentId: id, taskId: task.id }
  }, { requireRun: true })
}

export async function createPrediction(modelId: string, datasetId: string): Promise<{ predictionId: string; taskId: string }> {
  return command((db) => {
    const id = nextId('pred', db.predictions.map((p) => p.id))
    const task = createTask(db, 'prediction', '预测：模型截面分数', 'Prediction: model cross-section', id, 0.4)
    db.predictions.unshift({
      id,
      modelId,
      datasetId,
      asOf: new Date().toISOString().slice(0, 10),
      status: 'queued',
      taskId: task.id,
      createdAt: new Date().toISOString(),
      signals: [],
    })
    return { predictionId: id, taskId: task.id }
  }, { requireRun: true })
}

/* --------------------------------- 策略 ---------------------------------- */

export async function createStrategy(input: {
  name: string
  template: Strategy['template']
  universe: string
  signalSource: string
  maxPositionPct: number
  maxIndustryPct: number
  maxDrawdownPct: number
  params: Record<string, string | number>
  note: string
}): Promise<string> {
  return command((db) => {
    const id = nextId('stg', db.strategies.map((s) => s.id))
    const now = new Date().toISOString()
    db.strategies.unshift({
      id,
      name: input.name,
      template: input.template,
      signalSource: input.signalSource,
      universe: input.universe,
      riskConstraints: { maxPositionPct: input.maxPositionPct, maxIndustryPct: input.maxIndustryPct, maxDrawdownPct: input.maxDrawdownPct },
      versions: [{ version: 1, createdAt: now, noteZh: input.note, noteEn: input.note, published: false, params: input.params, changedBy: 'u-admin' }],
      status: 'draft',
      createdAt: now,
      updatedAt: now,
    })
    return id
  }, { requireRun: true })
}

export async function addStrategyVersion(id: string, input: { note: string; params: Record<string, string | number>; publish: boolean }): Promise<number> {
  return command((db) => {
    const strategy = db.strategies.find((s) => s.id === id)
    if (!strategy) throw new ApiError('STRATEGY_MISSING', 'error.strategyMissing')
    const version = Math.max(...strategy.versions.map((v) => v.version)) + 1
    strategy.versions.push({
      version,
      createdAt: new Date().toISOString(),
      noteZh: input.note,
      noteEn: input.note,
      published: input.publish,
      params: input.params,
      changedBy: 'u-admin',
    })
    strategy.updatedAt = new Date().toISOString()
    if (input.publish) strategy.status = 'active'
    return version
  }, { requireRun: true })
}

export async function publishStrategyVersion(id: string, version: number): Promise<void> {
  return command((db) => {
    const strategy = db.strategies.find((s) => s.id === id)
    if (!strategy) throw new ApiError('STRATEGY_MISSING', 'error.strategyMissing')
    const v = strategy.versions.find((x) => x.version === version)
    if (!v) throw new ApiError('VERSION_MISSING', 'error.versionMissing')
    v.published = true
    strategy.status = 'active'
    strategy.updatedAt = new Date().toISOString()
  }, { requireRun: true })
}

export async function duplicateStrategy(id: string): Promise<string> {
  return command((db) => {
    const source = db.strategies.find((s) => s.id === id)
    if (!source) throw new ApiError('STRATEGY_MISSING', 'error.strategyMissing')
    const newId = nextId('stg', db.strategies.map((s) => s.id))
    const now = new Date().toISOString()
    db.strategies.unshift({
      ...structuredClone(source),
      id: newId,
      name: `${source.name}（副本）`,
      status: 'draft',
      lastBacktestId: undefined,
      createdAt: now,
      updatedAt: now,
      versions: source.versions.map((v) => ({ ...v, published: false })),
    })
    return newId
  }, { requireRun: true })
}

export async function archiveStrategy(id: string): Promise<void> {
  return command((db) => {
    const strategy = db.strategies.find((s) => s.id === id)
    if (strategy) strategy.status = 'archived'
  }, { requireRun: true })
}

/* --------------------------------- 回测 ---------------------------------- */

export interface BacktestInput {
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
}

export interface BacktestPrecheck {
  blocking: { code: string; detailZh: string; detailEn: string }[]
  warnings: { code: string; detailZh: string; detailEn: string }[]
  snapshotQuality: number
  strictAllowed: boolean
  estimateSec: number
}

export async function precheckBacktest(input: BacktestInput): Promise<BacktestPrecheck> {
  return query((db) => {
    const blocking: BacktestPrecheck['blocking'] = []
    const warnings: BacktestPrecheck['warnings'] = []
    const dataset = db.datasets.find((d) => d.id === input.datasetId)
    const strictAllowed = (dataset?.quality ?? 0) >= 90
    if (input.mode === 'strict' && !strictAllowed) {
      blocking.push({
        code: 'STRICT_DATA_MISSING',
        detailZh: `数据集质量 ${dataset?.quality ?? 0} 低于 strict 要求（≥90），缺失历史成分股与退市样本`,
        detailEn: `Dataset quality ${dataset?.quality ?? 0} below strict threshold (>=90); historical constituents and delisted names missing`,
      })
    }
    if (input.mode === 'exploratory') {
      warnings.push({ code: 'EXPLORATORY', detailZh: '探索模式：结果不可用于业绩声明，存在前视偏差风险', detailEn: 'Exploratory mode: results cannot be presented as performance; look-ahead risk' })
    }
    if (input.start >= input.end) blocking.push({ code: 'RANGE_INVALID', detailZh: '回测区间无效', detailEn: 'Invalid backtest range' })
    return { blocking, warnings, snapshotQuality: dataset?.quality ?? 0, strictAllowed, estimateSec: 40 + input.initialCash / 1_000_000 }
  })
}

export async function createBacktest(input: BacktestInput): Promise<{ backtestId: string; taskId: string }> {
  return command((db) => {
    const id = nextId('bt', db.backtests.map((b) => b.id))
    const dataset = db.datasets.find((d) => d.id === input.datasetId)
    const fail = input.mode === 'strict' && (dataset?.quality ?? 0) < 90
    const task = createTask(db, 'backtest', `回测：${input.name}`, `Backtest: ${input.name}`, id, 1.2, fail ? { failureCode: 'STRICT_RULES_MISSING' } : {})
    const bt: Backtest = {
      ...input,
      id,
      status: 'queued',
      taskId: task.id,
      createdAt: new Date().toISOString(),
      orders: [],
      seed: hashString(id) % 1000,
      limitationsZh:
        input.mode === 'strict'
          ? ['历史成分股按月末快照对齐', '财务按披露日可得']
          : ['探索模式：不可用于对外业绩声明', '历史成分不完整，含前视风险'],
      limitationsEn:
        input.mode === 'strict'
          ? ['Constituents aligned to month-end snapshot', 'Fundamentals as-of disclosure']
          : ['Exploratory: not for external performance claims', 'Incomplete constituents; look-ahead risk'],
    }
    db.backtests.unshift(bt)
    return { backtestId: id, taskId: task.id }
  }, { requireRun: true })
}

export async function reproduceBacktest(id: string): Promise<{ backtestId: string; taskId: string }> {
  return command((db) => {
    const source = db.backtests.find((b) => b.id === id)
    if (!source) throw new ApiError('BACKTEST_MISSING', 'error.backtestMissing')
    const newId = nextId('bt', db.backtests.map((b) => b.id))
    const task = createTask(db, 'backtest', `复现：${source.name}`, `Reproduce: ${source.name}`, newId, 1.2)
    db.backtests.unshift({
      ...structuredClone(source),
      id: newId,
      name: `${source.name}（复现）`,
      status: 'queued',
      taskId: task.id,
      createdAt: new Date().toISOString(),
      finishedAt: undefined,
      metrics: undefined,
      orders: [],
      reproducedFrom: source.id,
    })
    return { backtestId: newId, taskId: task.id }
  }, { requireRun: true })
}

/** 供对比页使用：同口径校验 + 指标集合，不写库 */
export function compareBacktests(db: Db, ids: string[]) {
  const items = db.backtests.filter((b) => ids.includes(b.id))
  const comparable = items.every(
    (b) => b.start === items[0]?.start && b.end === items[0]?.end && b.benchmark === items[0]?.benchmark,
  )
  return { items, comparable }
}

/* -------------------------------- 投资组合 -------------------------------- */

export async function createPortfolio(input: { name: string; benchmark: string; riskLevel: 'low' | 'mid' | 'high'; targets: PortfolioTarget[] }): Promise<string> {
  return command((db) => {
    const id = nextId('pf', db.portfolios.map((p) => p.id))
    const now = new Date().toISOString()
    db.portfolios.unshift({
      id,
      name: input.name,
      baseCurrency: 'CNY',
      targets: input.targets,
      positions: [],
      cash: 1_000_000,
      nav: 1_000_000,
      createdAt: now,
      updatedAt: now,
      benchmark: input.benchmark,
      riskLevel: input.riskLevel,
    })
    return id
  }, { requireRun: true })
}

export async function updatePortfolioTargets(id: string, targets: PortfolioTarget[]): Promise<void> {
  return command((db) => {
    const portfolio = db.portfolios.find((p) => p.id === id)
    if (!portfolio) throw new ApiError('PORTFOLIO_MISSING', 'error.portfolioMissing')
    const total = targets.reduce((sum, t) => sum + t.weight, 0)
    if (Math.abs(total - 100) > 0.01) throw new ApiError('WEIGHT_SUM', 'error.weightSum')
    portfolio.targets = targets
    portfolio.updatedAt = new Date().toISOString()
  }, { requireRun: true })
}

export async function createRebalancePlan(id: string): Promise<string> {
  return command((db) => {
    const portfolio = db.portfolios.find((p) => p.id === id)
    if (!portfolio) throw new ApiError('PORTFOLIO_MISSING', 'error.portfolioMissing')
    const nav = portfolio.nav
    const planId = nextId('rb', db.rebalancePlans.map((p) => p.id))
    const actions = portfolio.targets.map((target) => {
      const pos = portfolio.positions.find((p) => p.instrumentId === target.instrumentId)
      const currentWeight = pos?.weight ?? 0
      const deltaValue = round((target.weight - currentWeight) / 100 * nav, 2)
      const quote = db.quotes.find((q) => q.instrumentId === target.instrumentId)
      const price = quote?.price ?? 10
      const instrument = db.instruments.find((i) => i.id === target.instrumentId)
      const lot = instrument?.lotSize ?? 100
      const rawQty = Math.round(Math.abs(deltaValue) / price / lot) * lot
      const sellable = pos?.qty ?? 0
      const blocked = deltaValue < 0 && rawQty > sellable
      return {
        instrumentId: target.instrumentId,
        side: (deltaValue > 0 ? 'buy' : deltaValue < 0 ? 'sell' : 'hold') as 'buy' | 'sell' | 'hold',
        currentWeight,
        targetWeight: target.weight,
        deltaValue,
        qty: deltaValue > 0 ? rawQty : -Math.min(rawQty, sellable),
        blocked,
        blockedZh: blocked ? '可卖量不足（T+1 约束），该标的暂缓' : undefined,
        blockedEn: blocked ? 'Insufficient sellable qty (T+1); deferred' : undefined,
      }
    })
    const turnoverPct = round(actions.reduce((sum, a) => sum + Math.abs(a.deltaValue), 0) / nav * 100, 2)
    db.rebalancePlans.unshift({
      id: planId,
      portfolioId: id,
      createdAt: new Date().toISOString(),
      actions,
      turnoverPct,
      cashAfter: round(portfolio.cash - actions.filter((a) => a.side === 'buy' && !a.blocked).reduce((s, a) => s + a.deltaValue, 0), 2),
      status: 'draft',
    })
    return planId
  }, { requireRun: true })
}

export async function submitRebalancePlan(_portfolioId: string, planId: string, toPaperOrders: boolean): Promise<{ orders: number }> {
  return command((db) => {
    const plan = db.rebalancePlans.find((p) => p.id === planId)
    if (!plan) throw new ApiError('PLAN_MISSING', 'error.planMissing')
    plan.status = 'submitted'
    if (!toPaperOrders) return { orders: 0 }
    const account = db.paperAccounts[0]
    if (!account) throw new ApiError('ACCOUNT_MISSING', 'error.accountMissing')
    let count = 0
    plan.actions
      .filter((a) => a.side !== 'hold' && !a.blocked && a.qty !== 0)
      .forEach((action) => {
        const id = nextId('po', db.paperOrders.map((o) => o.id))
        const quote = db.quotes.find((q) => q.instrumentId === action.instrumentId)
        db.paperOrders.unshift({
          id,
          accountId: account.id,
          instrumentId: action.instrumentId,
          side: action.side === 'buy' ? 'buy' : 'sell',
          qty: Math.abs(action.qty),
          orderType: 'market',
          validity: 'day',
          status: 'submitted',
          filledQty: 0,
          createdAt: new Date().toISOString(),
          updatedAt: new Date().toISOString(),
        })
        const task = createTask(db, 'paper-order', `再平衡委托：${action.instrumentId}`, `Rebalance order: ${action.instrumentId}`, id, 0)
        if (quote) fillOrder(db, account, db.paperOrders[0], quote.price)
        void task
        count += 1
      })
    return { orders: count }
  }, { requireRun: true })
}

/* -------------------------------- 模拟交易 -------------------------------- */

export async function createPaperAccount(name: string, initialCash: number): Promise<string> {
  return command((db) => {
    const id = nextId('pa', db.paperAccounts.map((a) => a.id))
    db.paperAccounts.push({
      id,
      name,
      currency: 'CNY',
      initialCash,
      cash: initialCash,
      frozenCash: 0,
      positions: [],
      createdAt: new Date().toISOString(),
      status: 'active',
    })
    db.ledger.unshift({
      id: nextId('led', db.ledger.map((l) => l.id)),
      accountId: id,
      at: new Date().toISOString(),
      kind: 'cash',
      ref: 'init',
      amount: initialCash,
      balanceAfter: initialCash,
      noteZh: '初始虚拟资金（演示）',
      noteEn: 'Initial virtual cash (demo)',
    })
    return id
  }, { requireRun: true })
}

export async function placePaperOrder(input: {
  accountId: string
  instrumentId: string
  side: 'buy' | 'sell'
  qty: number
  orderType: 'limit' | 'market'
  limitPrice?: number
}): Promise<{ orderId: string; status: string; rejectCode?: string }> {
  return command((db) => {
    const account = db.paperAccounts.find((a) => a.id === input.accountId)
    if (!account) throw new ApiError('ACCOUNT_MISSING', 'error.accountMissing')
    const instrument = db.instruments.find((i) => i.id === input.instrumentId)
    const quote = db.quotes.find((q) => q.instrumentId === input.instrumentId)
    if (!instrument || !quote) throw new ApiError('INSTRUMENT_MISSING', 'error.instrumentMissing')
    const id = nextId('po', db.paperOrders.map((o) => o.id))
    const reject = (code: string, zh: string, en: string) => {
      db.paperOrders.unshift({
        id,
        accountId: account.id,
        instrumentId: input.instrumentId,
        side: input.side,
        qty: input.qty,
        orderType: input.orderType,
        limitPrice: input.limitPrice,
        validity: 'day',
        status: 'rejected',
        filledQty: 0,
        rejectCode: code,
        rejectZh: zh,
        rejectEn: en,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      })
      return { orderId: id, status: 'rejected', rejectCode: code }
    }

    if (input.qty <= 0 || input.qty % instrument.lotSize !== 0) {
      return reject('LOT_SIZE', `数量必须为 ${instrument.lotSize} 的整数倍`, `Quantity must be a multiple of ${instrument.lotSize}`)
    }
    if (input.side === 'buy' && instrument.status === 'st') {
      return reject('RISK_ST', 'ST 标的禁止买入（演示规则）', 'ST instruments blocked for buy (demo rule)')
    }
    if (input.side === 'buy' && input.qty * quote.price > account.cash) {
      return reject('INSUFFICIENT_CASH', '可用资金不足', 'Insufficient cash')
    }
    if (input.side === 'sell') {
      const pos = account.positions.find((p) => p.instrumentId === input.instrumentId)
      if (!pos || pos.availableQty < input.qty) {
        return reject('T1_CONSTRAINT', 'T+1 可卖量不足（当日买入次日可卖）', 'T+1: sellable qty insufficient (bought today)')
      }
    }
    const limitUp = quote.prevClose * 1.1
    const limitDown = quote.prevClose * 0.9
    if (input.orderType === 'limit' && input.limitPrice && (input.limitPrice > limitUp || input.limitPrice < limitDown)) {
      return reject('PRICE_LIMIT', '委托价超出涨跌停范围', 'Limit price outside daily price band')
    }
    db.paperOrders.unshift({
      id,
      accountId: account.id,
      instrumentId: input.instrumentId,
      side: input.side,
      qty: input.qty,
      orderType: input.orderType,
      limitPrice: input.limitPrice,
      validity: 'day',
      status: 'submitted',
      filledQty: 0,
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    })
    createTask(db, 'paper-order', `委托撮合：${instrument.nameZh} ${input.side}`, `Order fill: ${instrument.nameEn} ${input.side}`, id, 0)
    return { orderId: id, status: 'submitted' }
  }, { requireRun: true })
}

export async function cancelPaperOrder(orderId: string): Promise<void> {
  return command((db) => {
    const order = db.paperOrders.find((o) => o.id === orderId)
    if (!order) throw new ApiError('ORDER_MISSING', 'error.orderMissing')
    if (order.status !== 'submitted') throw new ApiError('ORDER_STATE', 'error.orderState')
    order.status = 'cancelled'
    order.updatedAt = new Date().toISOString()
    const task = db.tasks.find((t) => t.relatedId === orderId && t.kind === 'paper-order' && t.status === 'running')
    if (task) {
      task.status = 'cancelled'
      task.finishedAt = new Date().toISOString()
    }
  }, { requireRun: true })
}

/* -------------------------------- 监控预警 -------------------------------- */

export async function createAlertRule(input: Omit<AlertRule, 'id' | 'createdAt'>): Promise<string> {
  return command((db) => {
    const id = nextId('ar', db.alertRules.map((r) => r.id))
    db.alertRules.unshift({ ...input, id, createdAt: new Date().toISOString() })
    return id
  }, { requireRun: true })
}

export async function toggleAlertRule(id: string, enabled: boolean): Promise<void> {
  return command((db) => {
    const rule = db.alertRules.find((r) => r.id === id)
    if (!rule) throw new ApiError('RULE_MISSING', 'error.ruleMissing')
    rule.enabled = enabled
  }, { requireRun: true })
}

export async function testAlertRule(id: string): Promise<string> {
  return command((db) => {
    const rule = db.alertRules.find((r) => r.id === id)
    if (!rule) throw new ApiError('RULE_MISSING', 'error.ruleMissing')
    rule.lastTestedAt = new Date().toISOString()
    rule.lastTestResult = `模拟评估通过：命中 1 项，未外发通知（${rule.type}）`
    return rule.lastTestResult
  }, { requireRun: true })
}

export async function ackAlert(id: string): Promise<void> {
  return command((db) => {
    const alert = db.alerts.find((a) => a.id === id)
    if (alert) alert.ack = true
  }, { requireRun: true })
}

/* --------------------------------- 数据中心 -------------------------------- */

export async function createDataSource(input: Pick<DataSource, 'name' | 'type' | 'provider' | 'license' | 'rateLimit'>): Promise<string> {
  return command((db) => {
    const id = nextId('dsr', db.dataSources.map((s) => s.id))
    db.dataSources.unshift({
      ...input,
      id,
      status: 'disabled',
      credentialRef: 'secret://demo/new-source',
      coverageZh: '待配置',
      coverageEn: 'Not configured',
    })
    return id
  }, { requireRun: true })
}

export async function testDataSource(id: string): Promise<{ ok: boolean; latencyMs: number; message: string }> {
  return command((db) => {
    const source = db.dataSources.find((s) => s.id === id)
    if (!source) throw new ApiError('SOURCE_MISSING', 'error.sourceMissing')
    source.lastSyncAt = source.lastSyncAt ?? new Date().toISOString()
    db.audit.unshift({
      id: nextId('aud', db.audit.map((a) => a.id)),
      at: new Date().toISOString(),
      actor: 'u-admin',
      action: 'data-source.test',
      target: id,
      result: 'success',
      detailZh: '连通性测试通过（模拟，未拉取真实数据）',
    })
    return { ok: true, latencyMs: 180, message: '模拟连通性测试通过，未拉取真实数据' }
  }, { requireRun: true })
}

export async function triggerSync(sourceId: string, table: string): Promise<{ syncId: string; taskId: string }> {
  return command((db) => {
    const source = db.dataSources.find((s) => s.id === sourceId)
    if (!source) throw new ApiError('SOURCE_MISSING', 'error.sourceMissing')
    const syncId = nextId('sync', db.dataSyncs.map((s) => s.id))
    const task = createTask(db, 'data-sync', `数据同步：${table}`, `Data sync: ${table}`, syncId, 0)
    db.dataSyncs.unshift({
      id: syncId,
      sourceId,
      table,
      range: '最近 1 个交易日',
      status: 'queued',
      rows: 0,
      gaps: 0,
      startedAt: new Date().toISOString(),
      taskId: task.id,
    })
    return { syncId, taskId: task.id }
  }, { requireRun: true })
}

export async function createSnapshot(name: string): Promise<string> {
  return command((db) => {
    const id = nextId('snap', db.snapshots.map((s) => s.id))
    db.snapshots.unshift({
      id,
      name,
      asOf: new Date().toISOString().slice(0, 10),
      hash: `sha256:${hashString(name).toString(16)}…demo`,
      rows: 128_400,
      quality: 96.1,
      createdAt: new Date().toISOString(),
      status: 'ready',
      createdAtBy: 'u-admin',
    })
    return id
  }, { requireRun: true })
}

/* --------------------------------- AI 管理 -------------------------------- */

export async function updateModelConfig(id: string, patch: Partial<ModelConfig>): Promise<void> {
  return command((db) => {
    const config = db.modelConfigs.find((m) => m.id === id)
    if (!config) throw new ApiError('MODEL_MISSING', 'error.modelMissing')
    Object.assign(config, patch)
    db.audit.unshift({
      id: nextId('aud', db.audit.map((a) => a.id)),
      at: new Date().toISOString(),
      actor: 'u-admin',
      action: 'model-config.update',
      target: id,
      result: 'success',
      detailZh: '配置更新（未发起真实模型调用）',
    })
  }, { requireRun: true })
}

export async function testModelConfig(id: string): Promise<string> {
  return command((db) => {
    const config = db.modelConfigs.find((m) => m.id === id)
    if (!config) throw new ApiError('MODEL_MISSING', 'error.modelMissing')
    config.lastTestAt = new Date().toISOString()
    config.lastTestResult = '原型阶段未执行真实调用；若接通将先展示预估费用再确认'
    db.audit.unshift({
      id: nextId('aud', db.audit.map((a) => a.id)),
      at: new Date().toISOString(),
      actor: 'u-admin',
      action: 'model-config.test',
      target: id,
      result: 'success',
      detailZh: '模拟测试：未调用付费 API',
    })
    return config.lastTestResult
  }, { requireRun: true })
}

export async function createWorkflowVersion(id: string, input: { descriptionZh: string; descriptionEn: string; publish: boolean }): Promise<number> {
  return command((db) => {
    const workflow = db.workflows.find((w) => w.id === id)
    if (!workflow) throw new ApiError('WORKFLOW_MISSING', 'error.workflowMissing')
    workflow.version += 1
    workflow.descriptionZh = input.descriptionZh
    workflow.descriptionEn = input.descriptionEn
    workflow.published = input.publish
    return workflow.version
  }, { requireRun: true })
}

export async function updateBudget(id: string, patch: { monthlyLimitUsd?: number; concurrencyLimit?: number; blockOnExceed?: boolean }): Promise<void> {
  return command((db) => {
    const budget = db.budgets.find((b) => b.id === id)
    if (!budget) throw new ApiError('BUDGET_MISSING', 'error.budgetMissing')
    Object.assign(budget, patch)
  }, { requireRun: true })
}

/* --------------------------------- 系统管理 -------------------------------- */

export async function updateMemberRole(id: string, roleId: string): Promise<void> {
  return command((db) => {
    const member = db.members.find((m) => m.id === id)
    if (!member) throw new ApiError('MEMBER_MISSING', 'error.memberMissing')
    if (id === 'u-admin' && roleId !== 'role-admin') throw new ApiError('SELF_DEMOTE', 'error.selfDemote')
    member.roleId = roleId
    db.audit.unshift({
      id: nextId('aud', db.audit.map((a) => a.id)),
      at: new Date().toISOString(),
      actor: 'u-admin',
      action: 'member.role-change',
      target: id,
      result: 'success',
      detailZh: `角色调整为 ${roleId}`,
    })
  }, { requireRun: true })
}

export async function createBackup(): Promise<{ taskId: string }> {
  return command((db) => {
    const task = createTask(db, 'backup', '备份：元数据 + 快照索引', 'Backup: metadata + snapshot index', 'backup', 0)
    return { taskId: task.id }
  }, { requireRun: true })
}

export async function createRestorePlan(backupId: string): Promise<{ planId: string; checks: string[] }> {
  return query((db) => {
    const backup = db.backups.find((b) => b.id === backupId)
    if (!backup) throw new ApiError('BACKUP_MISSING', 'error.backupMissing')
    return {
      planId: `restore-${backupId}`,
      checks: [
        '一致性检查：快照索引与元数据版本匹配',
        '影响范围：将进入维护窗口，运行中任务需先终止',
        '回滚点：当前数据库将保留 24 小时',
      ],
    }
  })
}

/* --------------------------------- 任务中心 -------------------------------- */

export async function cancelTask(taskId: string): Promise<void> {
  return command((db) => {
    const task = db.tasks.find((t) => t.id === taskId)
    if (!task) throw new ApiError('TASK_MISSING', 'error.taskMissing')
    if (task.status === 'running' || task.status === 'queued') {
      task.status = 'cancelling'
      task.events.push({
        seq: (task.events[task.events.length - 1]?.seq ?? 0) + 1,
        at: new Date().toISOString(),
        level: 'warn',
        messageZh: '取消请求已提交，等待 Worker 确认',
        messageEn: 'Cancellation requested; awaiting worker ack',
      })
    }
  }, { requireRun: true })
}

export async function retryTask(taskId: string): Promise<string> {
  return command((db) => {
    const task = db.tasks.find((t) => t.id === taskId)
    if (!task) throw new ApiError('TASK_MISSING', 'error.taskMissing')
    const newTask = createTask(db, task.kind, `${task.titleZh}（重试）`, `${task.titleEn} (retry)`, task.relatedId ?? '', task.budgetUsd)
    newTask.priority = task.priority
    const ana = db.analyses.find((a) => a.id === task.relatedId)
    if (ana) {
      ana.status = 'queued'
      ana.taskId = newTask.id
      ana.steps = ana.steps.map((s) => ({ ...s, status: 'pending' }))
    }
    const bt = db.backtests.find((b) => b.id === task.relatedId)
    if (bt) {
      bt.status = 'queued'
      bt.taskId = newTask.id
    }
    return newTask.id
  }, { requireRun: true })
}

export async function toggleSchedule(id: string, enabled: boolean): Promise<void> {
  return command((db) => {
    const schedule = db.schedules.find((s) => s.id === id)
    if (schedule) schedule.enabled = enabled
  }, { requireRun: true })
}

/* ------------------------------- 预检工具函数 ------------------------------ */

export function backtestMetricsPreview(bt: Backtest): Backtest['metrics'] {
  return bt.metrics ?? buildMetrics(bt.id)
}

export function ordersPreview(bt: Backtest, instrumentIds: string[]) {
  if (bt.orders.length) return bt.orders
  return generateBacktestOrders(bt.id, instrumentIds, buildMetrics(bt.id))
}

export type { Task }

import { fundamentalsFor } from '@/mock/derive'
/**
 * 原型任务引擎：用前端定时器模拟 Worker 推进，落库到同一持久化存储。
 * 仅用于演示任务状态机与副作用，不代表真实调度实现（正式实现见 docs/07、docs/09）。
 */
import type {
  AiAnalysis,
  Backtest,
  Db,
  Evidence,
  FactorEvaluation,
  PaperAccount,
  PaperOrder,
  Prediction,
  Report,
  ReportClaim,
  ScreenCandidate,
  ScreenRun,
  Task,
} from '@/mock/types'
import { buildMetrics, generateBacktestOrders, hashString, mulberry32, round } from '@/mock/series'

const now = () => new Date().toISOString()

function pushEvent(task: Task, level: 'info' | 'warn' | 'error', zh: string, en: string) {
  const seq = (task.events[task.events.length - 1]?.seq ?? 0) + 1
  task.events.push({ seq, at: now(), level, messageZh: zh, messageEn: en })
  task.logs.push(`[${now()}] ${level.toUpperCase()} ${en}`)
}

function nextId(prefix: string, existing: string[]): string {
  let n = existing.length + 1
  while (existing.includes(`${prefix}-${n}`)) n += 1
  return `${prefix}-${n}`
}

const ACTIVE = new Set(['queued', 'running', 'cancelling'])

export function tickDb(db: Db): void {
  db.tasks.filter((t) => ACTIVE.has(t.status)).forEach((task) => {
    if (task.status === 'queued') {
      task.status = 'running'
      task.startedAt = now()
      task.progress = 4
      pushEvent(task, 'info', '任务开始执行（模拟 Worker）', 'Task started (simulated worker)')
      syncRelated(db, task)
      return
    }
    if (task.status === 'cancelling') {
      task.status = 'cancelled'
      task.finishedAt = now()
      pushEvent(task, 'warn', '取消已生效', 'Cancellation applied')
      settleCancelled(db, task)
      return
    }
    // running
    const step = 16 + (hashString(task.id) % 11)
    task.progress = Math.min(100, task.progress + step)
    task.costUsd = round(task.budgetUsd * (task.progress / 100) * 0.7, 4)
    if (task.progress > 55 && task.failureCode && task.status === 'running' && !task.events.some((e) => e.level === 'error')) {
      task.status = 'failed'
      task.finishedAt = now()
      task.progress = Math.min(task.progress, 72)
      pushEvent(task, 'error', `失败：${task.failureCode}（演示失败注入）`, `Failed: ${task.failureCode} (demo failure)`)
      settleFailed(db, task)
      return
    }
    syncRelated(db, task)
    if (task.progress >= 100) {
      task.progress = 100
      task.status = 'succeeded'
      task.finishedAt = now()
      task.cancellable = false
      task.costUsd = round(task.budgetUsd * 0.64, 4)
      pushEvent(task, 'info', '任务完成，产物已写入', 'Task completed; artifacts stored')
      settleSucceeded(db, task)
    }
  })
}

function syncRelated(db: Db, task: Task): void {
  if (task.kind === 'ai-analysis') {
    const ana = db.analyses.find((a) => a.id === task.relatedId)
    if (!ana || ana.status === 'succeeded' || ana.status === 'failed' || ana.status === 'cancelled') return
    ana.status = 'running'
    ana.costUsd = task.costUsd
    const perStep = 100 / ana.steps.length
    ana.steps.forEach((s, i) => {
      const start = i * perStep
      if (task.progress >= start + perStep) {
        s.status = 'done'
        if (!s.startedAt) s.startedAt = task.startedAt
        s.finishedAt = s.finishedAt ?? now()
      } else if (task.progress >= start) {
        s.status = 'running'
        s.startedAt = s.startedAt ?? now()
      } else {
        s.status = 'pending'
      }
    })
  }
  if (task.kind === 'screen-run' || task.kind === 'factor-evaluation' || task.kind === 'quant-training' || task.kind === 'prediction' || task.kind === 'backtest') {
    const run = db.screenRuns.find((r) => r.id === task.relatedId)
    if (run && run.status === 'queued') run.status = 'running'
    const fe = db.factorEvaluations.find((r) => r.id === task.relatedId)
    if (fe && fe.status === 'queued') fe.status = 'running'
    const exp = db.experiments.find((r) => r.id === task.relatedId)
    if (exp && exp.status === 'queued') exp.status = 'running'
    const pred = db.predictions.find((r) => r.id === task.relatedId)
    if (pred && pred.status === 'queued') pred.status = 'running'
    const bt = db.backtests.find((r) => r.id === task.relatedId)
    if (bt && bt.status === 'queued') bt.status = 'running'
  }
}

function settleCancelled(db: Db, task: Task): void {
  const ana = db.analyses.find((a) => a.id === task.relatedId)
  if (ana) {
    ana.status = 'cancelled'
    ana.finishedAt = now()
    ana.steps.forEach((s) => {
      if (s.status === 'running') s.status = 'pending'
    })
  }
  const run = db.screenRuns.find((r) => r.id === task.relatedId)
  if (run) run.status = 'cancelled'
  const bt = db.backtests.find((r) => r.id === task.relatedId)
  if (bt) bt.status = 'cancelled'
  for (const collection of [db.factorEvaluations, db.experiments, db.predictions, db.dataSyncs]) {
    const entity = collection.find((r) => r.id === task.relatedId)
    if (entity) entity.status = 'cancelled'
  }
  task.cancellable = false
}

function settleFailed(db: Db, task: Task): void {
  const ana = db.analyses.find((a) => a.id === task.relatedId)
  if (ana) {
    ana.status = 'failed'
    ana.finishedAt = now()
    ana.failureCode = task.failureCode
    ana.failureZh = ana.failureZh ?? '执行失败：证据或数据校验未通过，未生成报告。'
    ana.failureEn = ana.failureEn ?? 'Failed: evidence or data validation did not pass; no report generated.'
    const running = ana.steps.find((s) => s.status === 'running')
    if (running) running.status = 'failed'
  }
  const run = db.screenRuns.find((r) => r.id === task.relatedId)
  if (run) run.status = 'failed'
  const fe = db.factorEvaluations.find((r) => r.id === task.relatedId)
  if (fe) fe.status = 'failed'
  const exp = db.experiments.find((r) => r.id === task.relatedId)
  if (exp) exp.status = 'failed'
  const pred = db.predictions.find((r) => r.id === task.relatedId)
  if (pred) pred.status = 'failed'
  const bt = db.backtests.find((r) => r.id === task.relatedId)
  if (bt) bt.status = 'failed'
  const sync = db.dataSyncs.find((r) => r.id === task.relatedId)
  if (sync) sync.status = 'failed'
  db.alerts.unshift({
    id: nextId('al', db.alerts.map((a) => a.id)),
    ruleId: 'ar-3',
    ruleName: '任务失败即告警',
    triggeredAt: now(),
    value: 'failed',
    threshold: 'failed',
    messageZh: `任务 ${task.titleZh} 失败`,
    messageEn: `Task ${task.titleEn} failed`,
    ack: false,
    notifyResult: '站内已送达',
  })
}

function settleSucceeded(db: Db, task: Task): void {
  switch (task.kind) {
    case 'ai-analysis':
      settleAnalysis(db, task)
      break
    case 'screen-run':
      settleScreenRun(db, task)
      break
    case 'factor-evaluation':
      settleFactorEvaluation(db, task)
      break
    case 'quant-training':
      settleTraining(db, task)
      break
    case 'prediction':
      settlePrediction(db, task)
      break
    case 'backtest':
      settleBacktest(db, task)
      break
    case 'data-sync':
      settleDataSync(db, task)
      break
    case 'export':
      settleExport(db, task)
      break
    case 'paper-order':
      settlePaperOrder(db, task)
      break
    case 'backup':
      db.backups.unshift({
        id: nextId('bk', db.backups.map((b) => b.id)),
        createdAt: now(),
        size: '187 MB',
        status: 'ready',
        checksum: 'sha256:new…demo',
        scope: '元数据 + 快照索引',
      })
      break
    default:
      break
  }
  if (task.budgetUsd > 0) {
    db.usage.unshift({
      id: nextId('u', db.usage.map((u) => u.id)),
      at: now(),
      modelConfigId: 'mc-1',
      model: 'demo-large-1',
      taskId: task.id,
      userId: 'u-admin',
      tokens: Math.round(task.budgetUsd * 120_000),
      costUsd: task.costUsd,
      billed: false,
    })
  }
}

function buildEvidence(db: Db, instrumentId: string): Evidence[] {
  const q = db.quotes.find((x) => x.instrumentId === instrumentId)
  const financial = fundamentalsFor(db, instrumentId).at(-1)
  const bot = db.predictions[0]?.signals.find((s) => s.instrumentId === instrumentId)
  return [
    {
      id: `ev-quote-${instrumentId}`,
      kind: 'quote',
      ref: `GET /api/v1/instruments/${instrumentId}/bars`,
      labelZh: '近 60 日行情与成交量',
      labelEn: '60-day quotes and volume',
      value: `${q ? `最新价 ${q.price}，涨跌 ${q.changePct}%` : '缺失'}`,
      asOf: q?.asOf ?? now(),
      source: q?.source ?? '演示源',
    },
    {
      id: `ev-fund-${instrumentId}`,
      kind: 'fundamental',
      ref: `GET /api/v1/instruments/${instrumentId}/fundamentals`,
      labelZh: '最近披露财报指标',
      labelEn: 'Latest disclosed fundamentals',
      value: `${financial?.period ?? "—"}: revenue=${financial?.revenue ?? "—"} CNY; netProfit=${financial?.netProfit ?? "—"} CNY`,
      asOf: now(),
      source: '演示财务快照',
    },
    ...(bot
      ? [
          {
            id: `ev-factor-${instrumentId}`,
            kind: 'factor' as const,
            ref: 'GET /api/v1/predictions',
            labelZh: '模型截面分数',
            labelEn: 'Model cross-section score',
            value: `分数 ${bot.score}，分位 ${bot.quantile}%`,
            asOf: now(),
            source: 'Qlib 演示模型',
          },
        ]
      : []),
  ]
}

function settleAnalysis(db: Db, task: Task): void {
  const ana = db.analyses.find((a) => a.id === task.relatedId)
  if (!ana) return
  ana.status = 'succeeded'
  ana.finishedAt = now()
  ana.costUsd = task.costUsd
  ana.tokens = Math.round(task.budgetUsd * 120_000)
  ana.steps.forEach((s) => {
    s.status = 'done'
    s.startedAt = s.startedAt ?? now()
    s.finishedAt = s.finishedAt ?? now()
    s.tokens = s.tokens || Math.round(ana.tokens / ana.steps.length)
    s.costUsd = s.costUsd || round(ana.costUsd / ana.steps.length, 4)
  })
  ana.evidence = ana.instrumentIds.flatMap((id) => buildEvidence(db, id))
  const report = buildReport(db, ana)
  db.reports.unshift(report)
  ana.reportId = report.id
  db.audit.unshift({
    id: nextId('aud', db.audit.map((a) => a.id)),
    at: now(),
    actor: 'u-admin',
    action: 'analysis.complete',
    target: ana.id,
    result: 'success',
    detailZh: `AI 分析完成，生成报告 ${report.id}`,
  })
}

function buildReport(db: Db, ana: AiAnalysis): Report {
  const names = ana.instrumentIds
    .map((id) => db.instruments.find((i) => i.id === id))
    .map((i) => (ana.language === 'zh-CN' ? i?.nameZh : i?.nameEn) ?? '')
    .join('、')
  const facts: ReportClaim[] = ana.evidence.map((ev, i) => ({
    id: `f${i + 1}`,
    textZh: `${ev.labelZh}：${ev.value}（证据 ${ev.id}）。`,
    textEn: `${ev.labelEn}: ${ev.value} (evidence ${ev.id}).`,
    evidenceIds: [ev.id],
  }))
  return {
    id: nextId('rep', db.reports.map((r) => r.id)),
    titleZh: `${names} AI 分析报告（${ana.asOf}）`,
    titleEn: `${names} AI analysis report (${ana.asOf})`,
    type: 'ai',
    instrumentIds: ana.instrumentIds,
    asOf: ana.asOf,
    createdAt: now(),
    runId: ana.id,
    workflowVersion: `${ana.workflowId} v${ana.workflowVersion ?? "legacy"}`,
    modelVersion: ana.modelConfigId,
    status: 'draft',
    facts,
    inferences: [
      {
        id: 'i1',
        textZh: '基于现有证据，基本面与量价信号方向一致；该判断为推断，不构成收益预测。',
        textEn: 'Evidence points the same way on fundamentals and price action; this is inference, not a return forecast.',
        evidenceIds: facts.slice(0, 2).map((f) => f.evidenceIds[0]),
      },
    ],
    risks: [
      { id: 'r1', textZh: '行业需求与政策变化可能改变当前假设；估值对一致预期敏感。', textEn: 'Demand and policy shifts may invalidate assumptions; valuation is consensus-sensitive.', evidenceIds: [] },
    ],
    gaps: [
      { id: 'g1', textZh: `数据截止 ${ana.asOf}，缺失分区域收入拆分；不覆盖截止后信息。`, textEn: `Data as of ${ana.asOf}; regional revenue split missing.`, evidenceIds: [] },
    ],
    evidence: ana.evidence,
  }
}

function settleScreenRun(db: Db, task: Task): void {
  const run = db.screenRuns.find((r) => r.id === task.relatedId)
  if (!run) return
  run.status = 'succeeded'
  run.finishedAt = now()
  if (run.mode === 'joint') {
    const prediction = db.predictions.find((p) => p.id === run.quantSignal)
    const top = [...(prediction?.signals ?? [])].sort((a, b) => b.score - a.score).slice(0, run.candidateLimit ?? 5)
    run.candidates = top.map((s, i) => {
      const ins = db.instruments.find((x) => x.id === s.instrumentId)
      return {
        instrumentId: s.instrumentId,
        quantScore: s.score,
        aiLabel: i < 3 ? 'positive' : 'neutral',
        reasonZh: `${ins?.nameZh ?? ''} 因子分位 ${s.quantile}%，AI 证据与景气方向一致。`,
        reasonEn: `${ins?.nameEn ?? ''} factor percentile ${s.quantile}%, AI evidence aligned.`,
        evidenceRefs: [`quote:${s.instrumentId}`, `factor:${s.instrumentId}`],
      } as ScreenCandidate
    })
    run.excluded = [
      {
        instrumentId: 'CN:600703',
        quantScore: 22.8,
        aiLabel: 'negative',
        reasonZh: 'ST 状态且停牌，触发风控排除。',
        reasonEn: 'ST and suspended; excluded by risk rule.',
        evidenceRefs: [],
      },
    ]
    run.unevaluated = [
      {
        instrumentId: 'CN:601127',
        quantScore: 0,
        aiLabel: 'unevaluated',
        reasonZh: '缺少当期财务，按缺失策略未评估。',
        reasonEn: 'Missing current fundamentals; not evaluated by policy.',
        evidenceRefs: [],
      },
    ]
  } else {
    const rand = mulberry32(hashString(run.id))
    const pool = db.instruments.filter((i) => i.market === 'CN' && i.status === 'listed').slice(0, 12)
    run.candidates = pool.slice(0, 5).map((ins, i) => ({
      instrumentId: ins.id,
      quantScore: round(60 + rand() * 38 - i * 2, 1),
      aiLabel: 'unevaluated',
      reasonZh: `满足条件组（版本 v${run.screenVersion}），量化分数为截面综合分。`,
      reasonEn: `Meets condition set (v${run.screenVersion}); score is cross-sectional composite.`,
      evidenceRefs: [`quote:${ins.id}`],
    }))
    run.excluded = pool.slice(5, 7).map((ins, i) => ({
      instrumentId: ins.id,
      quantScore: round(40 - i * 4, 1),
      aiLabel: 'negative',
      reasonZh: '不满足估值或盈利质量阈值。',
      reasonEn: 'Fails valuation or quality threshold.',
      evidenceRefs: [],
    }))
    run.unevaluated = pool.slice(7, 8).map((ins) => ({
      instrumentId: ins.id,
      quantScore: 0,
      aiLabel: 'unevaluated',
      reasonZh: '关键字段缺失，按缺失策略未评估。',
      reasonEn: 'Key fields missing; not evaluated.',
      evidenceRefs: [],
    }))
  }
}

function settleFactorEvaluation(db: Db, task: Task): void {
  const fe = db.factorEvaluations.find((r) => r.id === task.relatedId)
  if (!fe) return
  const rand = mulberry32(hashString(fe.id))
  fe.status = 'succeeded'
  fe.finishedAt = now()
  fe.ic = round((rand() - 0.45) * 0.12, 4)
  fe.icir = round(fe.ic * (8 + rand() * 8), 2)
  fe.quantileReturns = Array.from({ length: 10 }, (_, i) => round(-0.5 + i * 0.45 + (rand() - 0.5) * 0.3, 2))
  fe.topDecileExcess = round(fe.quantileReturns[9] - fe.quantileReturns[0], 2)
  const factor = db.factors.find((f) => f.id === fe.factorId)
  if (factor) {
    factor.ic = fe.ic
    factor.icir = fe.icir
    factor.evaluationId = fe.id
  }
}

function settleTraining(db: Db, task: Task): void {
  const exp = db.experiments.find((r) => r.id === task.relatedId)
  if (!exp) return
  const rand = mulberry32(hashString(exp.id))
  exp.status = 'succeeded'
  exp.metrics = {
    ic: round(0.03 + rand() * 0.05, 4),
    rankIc: round(0.035 + rand() * 0.05, 4),
    rmse: round(0.028 + rand() * 0.01, 4),
    sharpe: round(0.8 + rand() * 1.2, 2),
  }
  exp.artifacts = `qlib://${exp.id}/model.pkl`
  const existing = db.models.filter((m) => m.experimentId === exp.id)
  db.models.unshift({
    id: nextId('mdl', db.models.map((m) => m.id)),
    name: `${exp.model}-${exp.label}`,
    experimentId: exp.id,
    version: `v1.0.${existing.length}`,
    trainedAt: now(),
    trainWindow: `${exp.trainStart} → ${exp.trainEnd}`,
    testMetrics: { ic: exp.metrics.ic, rankIc: exp.metrics.rankIc, sharpe: exp.metrics.sharpe },
    status: 'ready',
    datasetId: exp.datasetId,
  })
}

function settlePrediction(db: Db, task: Task): void {
  const pred = db.predictions.find((r) => r.id === task.relatedId)
  if (!pred) return
  const rand = mulberry32(hashString(pred.id))
  pred.status = 'succeeded'
  pred.finishedAt = now()
  const pool = db.instruments.filter((i) => i.market === 'CN' && i.status === 'listed').slice(0, 12)
  pred.signals = pool
    .map((ins, i) => ({ instrumentId: ins.id, score: round(95 - i * 3.4 + rand() * 3, 1), rank: i + 1, quantile: Math.max(1, 100 - i * 7) }))
    .sort((a, b) => b.score - a.score)
    .map((s, i) => ({ ...s, rank: i + 1 }))
}

function settleBacktest(db: Db, task: Task): void {
  const bt = db.backtests.find((r) => r.id === task.relatedId)
  if (!bt) return
  bt.status = 'succeeded'
  bt.finishedAt = now()
  bt.metrics = bt.metrics ?? buildMetrics(bt.id)
  bt.orders = generateBacktestOrders(bt.id, ['CN:600036', 'CN:600418', 'CN:300750', 'CN:600276'], bt.metrics)
  const strategy = db.strategies.find((s) => s.id === bt.strategyId)
  if (strategy) strategy.lastBacktestId = bt.id
}

function settleDataSync(db: Db, task: Task): void {
  const sync = db.dataSyncs.find((r) => r.id === task.relatedId)
  if (!sync) return
  sync.status = 'succeeded'
  sync.finishedAt = now()
  sync.rows = sync.rows || 86_400
  const source = db.dataSources.find((s) => s.id === sync.sourceId)
  if (source) source.lastSyncAt = now()
}

function settleExport(db: Db, task: Task): void {
  const reportId = task.relatedId
  const report = db.reports.find((r) => r.id === reportId)
  if (!report) return
  report.exportArtifact = `artifact://${report.id}-${Date.now()}.md`
}

function settlePaperOrder(db: Db, task: Task): void {
  const order = db.paperOrders.find((o) => o.id === task.relatedId)
  if (!order || order.status !== 'submitted') return
  const account = db.paperAccounts.find((a) => a.id === order.accountId)
  const quote = db.quotes.find((q) => q.instrumentId === order.instrumentId)
  if (!account || !quote) return
  fillOrder(db, account, order, quote.price)
}

export function fillOrder(db: Db, account: PaperAccount, order: PaperOrder, price: number): void {
  const fee = round(order.qty * price * 0.00025 + order.qty * price * 0.00001, 2)
  order.status = 'filled'
  order.filledQty = order.qty
  order.avgFillPrice = price
  order.updatedAt = now()
  db.paperFills.unshift({
    id: nextId('fill', db.paperFills.map((f) => f.id)),
    orderId: order.id,
    accountId: account.id,
    instrumentId: order.instrumentId,
    side: order.side,
    qty: order.qty,
    price,
    fee,
    filledAt: now(),
  })
  if (order.side === 'buy') {
    account.cash = round(account.cash - order.qty * price - fee, 2)
    const pos = account.positions.find((p) => p.instrumentId === order.instrumentId)
    if (pos) {
      pos.avgCost = round((pos.avgCost * pos.qty + order.qty * price) / (pos.qty + order.qty), 2)
      pos.qty += order.qty
    } else {
      account.positions.push({
        instrumentId: order.instrumentId,
        qty: order.qty,
        availableQty: 0,
        avgCost: price,
        settlementDate: new Date(Date.now() + 86_400_000).toISOString().slice(0, 10),
      })
    }
  } else {
    account.cash = round(account.cash + order.qty * price - fee, 2)
    const pos = account.positions.find((p) => p.instrumentId === order.instrumentId)
    if (pos) {
      pos.qty = Math.max(0, pos.qty - order.qty)
      pos.availableQty = Math.max(0, pos.availableQty - order.qty)
    }
  }
  db.ledger.unshift({
    id: nextId('led', db.ledger.map((l) => l.id)),
    accountId: account.id,
    at: now(),
    kind: 'trade',
    ref: order.id,
    amount: order.side === 'buy' ? -order.qty * price : order.qty * price,
    balanceAfter: account.cash,
    noteZh: `${order.side === 'buy' ? '买入' : '卖出'} ${order.instrumentId} × ${order.qty}`,
    noteEn: `${order.side} ${order.instrumentId} x${order.qty}`,
  })
}

/** 新建任务时的统一构造：queued 状态，由 tick 推进 */
export function createTask(
  db: Db,
  kind: Task['kind'],
  titleZh: string,
  titleEn: string,
  relatedId: string,
  budgetUsd = 0,
  extra: Partial<Task> = {},
): Task {
  const task: Task = {
    id: nextId('tsk', db.tasks.map((t) => t.id)),
    kind,
    titleZh,
    titleEn,
    status: 'queued',
    progress: 0,
    createdAt: now(),
    owner: 'u-admin',
    priority: 'normal',
    budgetUsd,
    costUsd: 0,
    relatedId,
    cancellable: true,
    events: [{ seq: 1, at: now(), level: 'info', messageZh: '任务已入队', messageEn: 'Task queued' }],
    logs: [`[${now()}] queued ${kind}`],
    ...extra,
  }
  db.tasks.unshift(task)
  return task
}

export function markQueuedEntity<T extends { status: string }>(entity: T): void {
  entity.status = 'queued'
}

export function predictedRunId(_db: Db, prefix: string, ids: string[]): string {
  return nextId(prefix, ids)
}

export type { Backtest, FactorEvaluation, Prediction, Report, ScreenRun }

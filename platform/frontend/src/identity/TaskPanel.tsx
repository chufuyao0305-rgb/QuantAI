import TaskDetail, { detailZh, detailEn } from './TaskDetail'
import Quality from './Quality'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert, Button, Popconfirm, Spin } from 'antd'
import MarketReference, { referenceEn, referenceZh } from './MarketReference'
import DailyHistory, { dailyEn, dailyZh } from './DailyHistory'
import { watchEn, watchZh, type Api } from './Watchlists'

export const taskZh = {
  ...detailZh,
  taskFilterStatus: '任务状态', taskFilterType: '任务类型', taskFilterAll: '全部', taskSummary: '结果摘要', login_summary: '登录统计', data_sync: '数据同步', pit_prepare: '时点数据集准备', analysis: 'AI 投研分析', screen: '条件选股', backtest: '策略回测', train: '模型训练', predict_backtest: '预测回测', lake_research: '全市场湖滚动研究',
  LAKE_REFERENCE_MISSING: 'PIT 湖参考表未构建，请先同步通达信日包并重建参考表。', LAKE_EXPORT_OUT_OF_COVERAGE: '所选日期区间超出当前 PIT 湖参考表覆盖范围。', LAKE_RESEARCH_FAILED: '全市场 PIT 湖滚动研究执行失败。', LAKE_RESEARCH_TIMEOUT: '全市场 PIT 湖滚动研究执行超时。',
  retryTask: '重试失败任务', retryAsk: '使用原输入重试？最多执行三次。', TASK_RETRY_UNAVAILABLE: '此任务不可重试，请刷新状态。',
  ...referenceZh,
  ...dailyZh,
  ...watchZh,
  qualityDetails: '质量报告详情', qualityClose: '关闭报告', qualityExport: '导出质量 JSON', qualityCoverage: '仅记录首个失败；成功仅代表本地样本校验通过，不代表全量数据质量或回测适用性。', qualityOutcome: '同步结果', qualityAll: '全部结果', qualityPrevious: '上一页', qualityNext: '下一页', qualityRow: '第 {{n}} 行（从 1 开始）', qualityFields: '相关字段', qualityRuleVersion: '校验规则版本', qualityRuleUnknown: '历史版本未记录', quality: '同步质量记录', qualityEmpty: '暂无质量记录', EMPTY_BARS: '样本为空', MISSING_BAR_FIELDS: '日线缺少必填字段', INVALID_BAR_SCHEMA: '日线字段类型错误',
  snapshots: '本地日线快照', fixture: '合成样本', zhitu: '智兔历史样本', sync: '导入快照',
  restricted: '仅供个人查看，不可回测。智兔样本的成交量单位为推断值。', currentVersion: '当前版本',
  download: '下载 Parquet', rows: '{{n}} 条日线', emptySnapshots: '暂无快照', syncTasks: '任务记录',
  ARTIFACT_INVALID: '快照完整性检查失败', SOURCE_INVALID: '源文件校验失败', INVALID_BARS: '日线字段异常',
  SYNC_FAILED: '导入失败，请检查本地样本及存储', UNKNOWN_VOLUME_UNIT: '未知成交量单位', INVALID_VOLUME: '成交量校验失败',
  summary: '工作区登录统计', period: '统计周期', days: '近 {{days}} 天', submit: '生成统计',
  queued: '排队中', running: '执行中', succeeded: '已完成', failed: '失败', attempt: '第 {{n}} 次执行',
  numbers: '登录 {{logins}} 次 · {{accounts}} 个账号', noTasks: '暂无统计任务', reload: '刷新',
  IDEMPOTENCY_CONFLICT: '提交内容与上次不同，请刷新后重试。', LEASE_EXHAUSTED: '多次执行超时',
  SUMMARY_FAILED: '统计查询失败', taskError: '暂时无法获取任务，请重试。', recent: '本页任务（每页最多 20 条）',
  resubmit: '重试提交',
  allPeriods: '全部周期（1、7、30 天）', cancelTask: '取消任务', confirm: '确认取消', keep: '继续执行',
  confirmText: '取消此统计任务？其他周期不受影响。', cancel_requested: '正在取消', cancelled: '已取消',
  TASK_TERMINAL: '任务已结束，无法取消。', lost: '等待重新调度', reconnect: '连接中断，正在恢复…',
  totals: '共 {{total}} 项 · 成功 {{succeeded}} · 失败 {{failed}} · 取消 {{cancelled}}',
}
export const taskEn: Record<keyof typeof taskZh, string> = {
  ...detailEn,
  taskFilterStatus: 'Task status', taskFilterType: 'Task type', taskFilterAll: 'All', taskSummary: 'Result summary', login_summary: 'Sign-in summary', data_sync: 'Data sync', pit_prepare: 'PIT dataset prepare', analysis: 'AI research', screen: 'Stock screening', backtest: 'Strategy backtest', train: 'Model training', predict_backtest: 'Prediction backtest', lake_research: 'Lake rolling research',
  LAKE_REFERENCE_MISSING: 'PIT lake reference tables are not built yet. Sync TDX daily data and rebuild reference first.', LAKE_EXPORT_OUT_OF_COVERAGE: 'Selected date range exceeds the PIT lake reference coverage.', LAKE_RESEARCH_FAILED: 'Full-market PIT lake research run failed.', LAKE_RESEARCH_TIMEOUT: 'Full-market PIT lake research run timed out.',
  retryTask: 'Retry failed task', retryAsk: 'Retry the original input? Maximum three attempts.', TASK_RETRY_UNAVAILABLE: 'Retry unavailable. Refresh the task status.',
  ...referenceEn,
  ...dailyEn,
  ...watchEn,
  qualityDetails: 'Quality report details', qualityClose: 'Close report', qualityExport: 'Export quality JSON', qualityCoverage: 'First failure only. Success covers local sample validation, not full data quality or backtest suitability.', qualityOutcome: 'Sync outcome', qualityAll: 'All outcomes', qualityPrevious: 'Previous page', qualityNext: 'Next page', qualityRow: 'Row {{n}} (1-based)', qualityFields: 'Related fields', qualityRuleVersion: 'Validation rule version', qualityRuleUnknown: 'Historical version not recorded', quality: 'Sync quality records', qualityEmpty: 'No quality records', EMPTY_BARS: 'Empty sample', MISSING_BAR_FIELDS: 'Required bar fields missing', INVALID_BAR_SCHEMA: 'Invalid bar field types',
  snapshots: 'Local daily snapshots', fixture: 'Synthetic sample', zhitu: 'Zhitu historical sample', sync: 'Import snapshot',
  restricted: 'Personal inspection only. No backtesting. Zhitu volume units are inferred.', currentVersion: 'Current version',
  download: 'Download Parquet', rows: '{{n}} daily bars', emptySnapshots: 'No snapshots yet', syncTasks: 'Task history',
  ARTIFACT_INVALID: 'Snapshot integrity check failed', SOURCE_INVALID: 'Source integrity check failed', INVALID_BARS: 'Invalid daily bars',
  SYNC_FAILED: 'Import failed. Check the local sample and storage.', UNKNOWN_VOLUME_UNIT: 'Unknown volume unit', INVALID_VOLUME: 'Invalid volume',
  summary: 'Workspace sign-ins', period: 'Time range', days: 'Last {{days}} days', submit: 'Generate summary',
  queued: 'Queued', running: 'Running', succeeded: 'Completed', failed: 'Failed', attempt: 'Attempt {{n}}',
  numbers: '{{logins}} sign-ins · {{accounts}} accounts', noTasks: 'No tasks yet', reload: 'Refresh',
  IDEMPOTENCY_CONFLICT: 'Submission changed. Refresh and retry.', LEASE_EXHAUSTED: 'Retry limit reached',
  SUMMARY_FAILED: 'Summary query failed', taskError: 'Tasks unavailable. Please retry.', recent: 'Tasks on this page (up to 20)',
  resubmit: 'Retry submission',
  allPeriods: 'All periods (1, 7, 30 days)', cancelTask: 'Cancel task', confirm: 'Confirm cancellation', keep: 'Keep running',
  confirmText: 'Cancel this task? Other periods will continue.', cancel_requested: 'Cancelling', cancelled: 'Cancelled',
  TASK_TERMINAL: 'This task has already ended.', lost: 'Awaiting retry', reconnect: 'Disconnected. Reconnecting…',
  totals: '{{total}} tasks · {{succeeded}} succeeded · {{failed}} failed · {{cancelled}} cancelled',
}

type Task = {
  source_id: string | null
  last_event_id: number; can_cancel: boolean; can_retry: boolean; batch_id: string | null
  batch_counts: { total: number; succeeded: number; failed: number; cancelled: number } | null
  task_id: string; days: number; status: string; created_at: string; attempt: number
  result: { logins: number; accounts: number } | null; error_code: string | null
}
type SnapshotList = { workspace_id: string; zhitu: boolean; items: {
  instrument_id: string | null; alias_id: string | null; calendar_version_id: string | null
  id: string; source_id: string; version: string; artifact_id: string; current: boolean
  manifest: { instrument: string; start_date: string; end_date: string; rows: number;
    provenance: { capture?: { provider_code: string } } } | null
}[] }
type Props = {
  space: string; user: string; api: Api
  onExpired: () => void
}

export function TaskPanel({ space, user, api, onExpired }: Props) {
  const { t, i18n } = useTranslation()
  const [items, setItems] = useState<Task[]>()
  const [days, setDays] = useState(7)
  const [taskStatus, setTaskStatus] = useState('')
  const [taskType, setTaskType] = useState('')
  const [cursor, setCursor] = useState<string | null>(null)
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [pageHistory, setPageHistory] = useState<(string | null)[]>([])
  const [detail, setDetail] = useState<string>()
  const [snapshots, setSnapshots] = useState<SnapshotList>()
  const [source, setSource] = useState('fixture')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision, refresh] = useState(0)
  const [reconnecting, setReconnecting] = useState(false)
  const slot = ['qa.summary', user, space, days].join('.')
  const pending = sessionStorage.getItem(slot)

  useEffect(() => {
    if (busy) return
    let disposed = false
    let timer: number
    const streams: EventSource[] = []
    function rebuild() {
      if (!disposed) refresh(n => n + 1)
    }
    function subscribe(task: Task) {
      let cursor = task.last_event_id
      const stream = new EventSource('/api/v1/tasks/' + task.task_id + '/events?after=' + cursor)
      streams.push(stream)
      stream.onopen = () => { if (!disposed) setReconnecting(false) }
      stream.addEventListener('reset', rebuild)
      stream.onerror = () => {
        if (disposed) return
        setReconnecting(true)
        // EventSource sends Last-Event-ID automatically on transport retries.
        clearTimeout(timer)
        timer = window.setTimeout(rebuild, stream.readyState === EventSource.CLOSED ? 500 : 8000)
      }
      stream.onmessage = message => {
        if (disposed) return
        const event = JSON.parse(message.data)
        if (event.seq <= cursor) return
        if (event.task_id !== task.task_id || event.seq !== cursor + 1) return rebuild()
        if (taskStatus && event.type !== taskStatus) return rebuild()
        const seq = event.seq
        cursor = seq
        if (['succeeded', 'failed', 'cancelled'].includes(event.type)) {
          stream.close()
          return rebuild()
        }
        setItems(old => old?.map(row => row.task_id !== task.task_id ? row : {
          ...row, status: event.type, attempt: event.attempt, last_event_id: seq,
          can_cancel: ['queued', 'running'].includes(event.type),
        }))
      }
    }
    async function load() {
      try {
        const query = new URLSearchParams({ ...(cursor ? { cursor } : {}), ...(taskStatus ? { status: taskStatus } : {}), ...(taskType ? { operation: taskType } : {}) })
        const data = await api<{ workspace_id: string; items: Task[]; next_cursor: string | null }>('tasks?' + query)
        if (disposed) return
        if (data.workspace_id !== space) throw 'missing'
        setItems(data.items); setNextCursor(data.next_cursor)
        const versions = await api<SnapshotList>('snapshots')
        if (disposed) return
        if (versions.workspace_id !== space) throw 'missing'
        setSnapshots(versions)
        if (!versions.zhitu) setSource('fixture')
        setReconnecting(false)
        const active = data.items.filter(item => ['queued', 'running', 'cancel_requested'].includes(item.status))
        active.slice(0, 3).forEach(subscribe)
        if (active.length > 3) timer = window.setTimeout(rebuild, 5000)
      } catch (e) {
        if (disposed) return
        if (e === 'expired') onExpired()
        else {
          setItems(undefined)
          setSnapshots(undefined)
          setError(e === 'missing' || e === 'forbidden' ? e : 'taskError')
        }
      }
    }
    void load()
    return () => { disposed = true; clearTimeout(timer); streams.forEach(stream => stream.close()) }
  }, [space, busy, revision, api, taskStatus, taskType, cursor])

  async function submit(sync = false) {
    setBusy(true)
    setError('')
    const storageKey = sync ? ['qa.sync', user, space, source].join('.') : slot
    const key = sessionStorage.getItem(storageKey) || crypto.randomUUID()
    sessionStorage.setItem(storageKey, key)
    try {
      if (sync) await api('data-syncs', { workspace_id: space, source_id: source }, key)
      else if (days === 0) await api('tasks/login-summary-batch', { workspace_id: space }, key)
      else await api('tasks/login-summary', { workspace_id: space, days }, key)
      sessionStorage.removeItem(storageKey)
    } catch (e) {
      if (e === 'expired') onExpired()
      else if (e === 'IDEMPOTENCY_CONFLICT') {
        sessionStorage.removeItem(storageKey)
        setError(e)
      } else setError(e === 'forbidden' || e === 'missing' ? e : 'taskError')
    } finally { setBusy(false) }
  }

  async function retry(task: Task) {
    setBusy(true); setError('')
    try {
      await api('tasks/' + task.task_id + '/retries', { expected_attempt: task.attempt })
    } catch (e) {
      if (e === 'expired') onExpired()
      else setError(e === 'TASK_RETRY_UNAVAILABLE' || e === 'forbidden' || e === 'missing' ? e : 'taskError')
    } finally { setBusy(false) }
  }
  async function cancel(task: Task) {
    setBusy(true)
    setError('')
    try {
      await api('tasks/' + task.task_id + '/cancel', { reason: 'user_request' })
    } catch (e) {
      if (e === 'expired') onExpired()
      else setError(e === 'TASK_TERMINAL' || e === 'forbidden' || e === 'missing' ? e : 'taskError')
    } finally { setBusy(false) }
  }

  return <section className="tasks">
    {detail && <TaskDetail key={space + detail} id={detail} space={space} api={api} onExpired={onExpired} onClose={() => setDetail(undefined)} />}
    <DailyHistory space={space} snapshots={snapshots?.items ?? []} api={api} onExpired={onExpired} />
    <h3>{t('snapshots')}</h3>
    <small>{t('restricted')}</small>
    <select aria-label={t('snapshots')} disabled={busy} value={source} onChange={e => setSource(e.target.value)}>
      <option value="fixture">{t('fixture')}</option>
      {snapshots?.zhitu && <option value="zhitu">{t('zhitu')}</option>}
    </select>
    <Button disabled={busy || !snapshots} onClick={() => submit(true)}>{t('sync')}</Button>
    {snapshots?.items.length === 0 && <p>{t('emptySnapshots')}</p>}
    {snapshots?.items.map(s => <article key={s.id}>
      <p><strong>{t(s.source_id)}</strong>{s.current && t('currentVersion')}</p>
      <code title={s.version}>{s.version.slice(0, 16)}</code>
      {s.manifest ? <>
        <p>{s.manifest.instrument} · {t('rows', { n: s.manifest.rows })}</p>
        <small>{s.manifest.start_date} – {s.manifest.end_date}</small>
        <p><a href={'/api/v1/artifacts/' + s.artifact_id + '/download'}>{t('download')}</a></p>
        <MarketReference snapshot={s} api={api} onExpired={onExpired} />
      </> : <Alert type="error" message={t('ARTIFACT_INVALID')} />}
    </article>)}
    <Quality key={space} api={api} space={space} onExpired={onExpired} />
    <h3>{t('summary')}</h3>
    <label>{t('period')}
      <select value={days} disabled={busy} onChange={e => setDays(Number(e.target.value))}>
        {[1, 7, 30].map(n => <option key={n} value={n}>{t('days', { days: n })}</option>)}
        <option value={0}>{t('allPeriods')}</option>
      </select>
    </label>
    <Button loading={busy} type="primary" onClick={() => submit()}>{t(pending ? 'resubmit' : 'submit')}</Button>
    <Button type="link" disabled={busy} onClick={() => { setError(''); refresh(n => n + 1) }}>{t('reload')}</Button>
    {error && <Alert type="error" message={t(error)} />}
    {reconnecting && <Alert type="warning" message={t('reconnect')} />}
    <h3>{t('syncTasks')}</h3>
    <label>{t('taskFilterStatus')} <select aria-label={t('taskFilterStatus')} disabled={busy} value={taskStatus} onChange={e => { setItems(undefined); setNextCursor(null); setCursor(null); setPageHistory([]); setError(''); setTaskStatus(e.target.value) }}>
      <option value="">{t('taskFilterAll')}</option>
      {['queued', 'running', 'cancel_requested', 'succeeded', 'failed', 'cancelled'].map(status => <option key={status} value={status}>{t(status)}</option>)}
    </select></label>
    <label>{t('taskFilterType')} <select aria-label={t('taskFilterType')} disabled={busy} value={taskType} onChange={e => { setItems(undefined); setNextCursor(null); setCursor(null); setPageHistory([]); setError(''); setTaskType(e.target.value) }}>
      <option value="">{t('taskFilterAll')}</option>
      {['login_summary', 'data_sync', 'analysis', 'joint_screen', 'joint_evaluate', 'paper_step','news_import','alert_evaluate','notification_deliver'].map(type => <option key={type} value={type}>{t(type)}</option>)}
    </select></label>
    <div aria-live="polite">
      {!items && !error && <Spin size="small" />}
      {items && <p>{t(items.length ? 'recent' : 'noTasks')}</p>}
      {items?.map((item, index) => <article key={item.task_id}>
        {item.batch_counts && items[index-1]?.batch_id !== item.batch_id &&
          <p>{t('totals', { ...item.batch_counts })}</p>}
        <p><strong>{item.source_id ? t(item.source_id) : t('days', { days: item.days })}</strong><span>{t(item.status)}</span></p>
        <small>{new Date(item.created_at).toLocaleString(i18n.language)} · {t('attempt', { n: item.attempt })}</small>
        {!item.source_id && item.result && <p>{t('numbers', { ...item.result })}</p>}
        {item.error_code && <Alert type="error" message={t(item.error_code)} />}
        <Button size="small" onClick={() => setDetail(item.task_id)}>{t('taskDetails')}</Button>
        {item.can_retry && <Popconfirm title={t('retryAsk')} onConfirm={() => retry(item)}>
          <Button size="small" disabled={busy}>{t('retryTask')}</Button>
        </Popconfirm>}
        {item.can_cancel && <Popconfirm title={t('confirmText')} okText={t('confirm')} cancelText={t('keep')}
          onConfirm={() => cancel(item)}>
          <Button size="small" danger disabled={busy}>{t('cancelTask')}</Button>
        </Popconfirm>}
      </article>)}
    </div>
    <Button disabled={!items || busy || !pageHistory.length} onClick={() => {
      setItems(undefined); setNextCursor(null); setError(''); setCursor(pageHistory[pageHistory.length - 1]); setPageHistory(old => old.slice(0, -1))
    }}>{t('qualityPrevious')}</Button>
    <Button disabled={!items || busy || !nextCursor} onClick={() => {
      setItems(undefined); setError(''); setPageHistory(old => [...old, cursor]); setCursor(nextCursor); setNextCursor(null)
    }}>{t('qualityNext')}</Button>
  </section>
}







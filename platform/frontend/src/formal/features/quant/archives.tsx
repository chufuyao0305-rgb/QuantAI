import { useState } from 'react'
import { Alert, Button, Input, Select, Space, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { FormalPage } from '../../components'
import { useFormal } from '../../context'
import { Loadable, Panel, useLoad } from '../../kit'
import { fmtCnTime, short } from '../shared'

type Prediction = { id: string; model_id: string; as_of: string; lineage?: { dataset_name?: string } }
type Archive = {
  id: string
  hypothesis: string
  dataset_id: string
  training_task_id: string | null
  model_id: string | null
  prediction_id: string | null
  backtest_task_id: string | null
  strategy_version_id: string | null
  created_at: string
}
type Review = {
  id: string
  archive_id: string
  status: string
  version: number
  allowed: string[]
  reason: string
  rating?: { admission_blocked?: boolean; conclusion?: string; numeric_gates?: { note?: string }; blocking_failed?: string[]; checks?: { code: string; passed: boolean; reason: string }[] }
}
type Admission = {
  id: string
  review_id: string
  strategy_version_id: string
  account_id: string
  status: string
  allowed: string[]
  real_capital?: boolean
}
type Trace = {
  conclusion_trace: string
  steps: Array<Record<string, unknown>>
  rating: Review['rating']
}
type Strategy = { id: string; name: string; kind: string; latest_version_id?: string | null; strategy_version_id?: string }
type Account = { id: string; name: string }

const STATUS: Record<string, [string, string]> = {
  draft: ['草稿', 'Draft'],
  pending: ['待评审', 'Pending'],
  passed: ['通过', 'Passed'],
  rejected: ['驳回', 'Rejected'],
  archived: ['归档', 'Archived'],
  confirmed: ['已确认', 'Confirmed'],
  paused: ['已暂停', 'Paused'],
  revoked: ['已撤销', 'Revoked'],
  restored: ['已恢复', 'Restored'],
}

export function QuantArchivesPage() {
  const { i18n } = useTranslation()
  const zh = i18n.language !== 'en'
  const { api, can } = useFormal()
  const archives = useLoad<{ items: Archive[] }>('quant-archives', 'ml_models.read')
  const reviews = useLoad<{ items: Review[] }>('quant-reviews', 'ml_models.read')
  const admissions = useLoad<{ items: Admission[] }>('paper-admissions', 'strategies.read')
  const rules = useLoad<{ rule_version: string; numeric_gates: { note: string }; policy: string[] }>('quant-review-rules', 'ml_models.read')
  const predictions = useLoad<{ items: Prediction[] }>('predictions', 'ml_predictions.read')
  const strategies = useLoad<{ items: Strategy[] }>('strategies', 'strategies.read')
  const accounts = useLoad<{ items: Account[] }>('paper-accounts', 'paper.manage')
  const [hypothesis, setHypothesis] = useState('')
  const [predictionId, setPredictionId] = useState<string>()
  const [trace, setTrace] = useState<Trace>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const reviewReason = zh ? '提交策略评审' : 'Submit strategy review'
  const [accountId, setAccountId] = useState<string>()
  const [reviewId, setReviewId] = useState<string>()
  const [versionId, setVersionId] = useState<string>()

  const reload = () => {
    archives.reload(); reviews.reload(); admissions.reload(); rules.reload()
  }

  const run = async (work: () => Promise<void>) => {
    setBusy(true); setError('')
    try { await work(); reload() }
    catch (reason) { setError(String(reason)) }
    finally { setBusy(false) }
  }

  return <FormalPage title={zh ? '研究档案与策略评审' : 'Research archives and strategy review'}
    desc={zh ? '从研究结论追溯到原始证据。评级规则可解释、可版本化。数据核验失败或样本外证据不足时阻断模拟准入。具体绩效阈值待确认。' : 'Trace conclusions to original evidence. Rating rules are versioned. Verification failure or missing out-of-sample evidence blocks paper admission. Numeric thresholds await confirmation.'}>
    {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 12 }} />}
    <Panel title={zh ? '评级规则' : 'Rating rules'} testId="quant-review-rules">
      <Loadable loading={rules.loading} error={rules.error} reload={rules.reload}>
        <p>{zh ? '规则版本' : 'Rule version'}：{rules.data?.rule_version}</p>
        <p>{rules.data?.numeric_gates.note}</p>
        <Space wrap>{(rules.data?.policy ?? []).map(item => <Tag key={item}>{item}</Tag>)}</Space>
      </Loadable>
    </Panel>
    {can('trainings.submit') && <Panel title={zh ? '建立研究档案' : 'Create archive'} testId="archive-create-panel">
      <Space wrap>
        <Input aria-label={zh ? '研究假设' : 'Hypothesis'} value={hypothesis} onChange={e => setHypothesis(e.target.value)}
          placeholder={zh ? '研究假设' : 'Hypothesis'} style={{ width: 360 }} />
        <Select aria-label={zh ? '选择预测' : 'Select prediction'} style={{ width: 280 }} value={predictionId}
          onChange={setPredictionId} options={(predictions.data?.items ?? []).map(item => ({
            value: item.id, label: `${item.lineage?.dataset_name ?? short(item.model_id)} · ${item.as_of}`,
          }))} />
        <Button type="primary" disabled={busy || !hypothesis.trim() || !predictionId} onClick={() => run(async () => {
          await api('quant-archives', { hypothesis: hypothesis.trim(), prediction_id: predictionId })
          setHypothesis('')
        })}>{zh ? '建立档案' : 'Create archive'}</Button>
      </Space>
    </Panel>}
    <Panel title={zh ? '研究档案' : 'Archives'} testId="archives-panel">
      <Loadable loading={archives.loading} error={archives.error} reload={archives.reload}>
        <Table rowKey="id" size="small" pagination={false} dataSource={archives.data?.items ?? []} columns={[
          { title: zh ? '假设' : 'Hypothesis', dataIndex: 'hypothesis' },
          { title: zh ? '数据集' : 'Dataset', render: (_, row) => short(row.dataset_id) },
          { title: zh ? '预测' : 'Prediction', render: (_, row) => row.prediction_id ? short(row.prediction_id) : '—' },
          { title: zh ? '回测' : 'Backtest', render: (_, row) => row.backtest_task_id ? short(row.backtest_task_id) : '—' },
          { title: zh ? '时间' : 'Created', render: (_, row) => fmtCnTime(row.created_at) },
          { title: zh ? '追溯' : 'Trace', render: (_, row) => <Button onClick={() => run(async () => {
            setTrace(await api<Trace>(`quant-archives/${row.id}/trace`))
          })}>{zh ? '查看证据链' : 'Open trace'}</Button> },
          { title: zh ? '评审' : 'Review', render: (_, row) => can('trainings.submit') ? <Button onClick={() => run(async () => {
            await api('quant-reviews', { archive_id: row.id, reason: reviewReason })
          })}>{zh ? '建立草稿' : 'Create draft'}</Button> : null },
        ]} />
      </Loadable>
    </Panel>
    {trace && <Panel title={zh ? '结论追溯' : 'Conclusion trace'} testId="archive-trace-panel">
      <p>{trace.conclusion_trace}</p>
      <Table rowKey={(_, index) => String(index)} size="small" pagination={false} dataSource={trace.steps} columns={[
        { title: zh ? '环节' : 'Step', dataIndex: 'step' },
        { title: zh ? '证据' : 'Evidence', render: (_, row) => JSON.stringify(row) },
      ]} />
      <Space wrap>{(trace.rating?.checks ?? []).map(item =>
        <Tag key={item.code} color={item.passed ? 'success' : 'error'}>{item.code} · {item.reason}</Tag>)}</Space>
    </Panel>}
    <Panel title={zh ? '策略评审' : 'Strategy reviews'} testId="reviews-panel">
      <Loadable loading={reviews.loading} error={reviews.error} reload={reviews.reload}>
        <Table rowKey="id" size="small" pagination={false} dataSource={reviews.data?.items ?? []} columns={[
          { title: zh ? '状态' : 'Status', render: (_, row) => <Tag>{STATUS[row.status]?.[zh ? 0 : 1] ?? row.status}</Tag> },
          { title: zh ? '结论' : 'Conclusion', render: (_, row) => row.rating?.conclusion ?? '—' },
          { title: zh ? '阻断项' : 'Blocks', render: (_, row) => (row.rating?.blocking_failed ?? []).join(', ') || '—' },
          { title: zh ? '操作' : 'Actions', render: (_, row) => <Space wrap>
            {row.allowed.map(status => <Button key={status} disabled={busy} onClick={() => run(async () => {
              await api(`quant-reviews/${row.id}/transition`, { version: row.version, status, reason: reviewReason })
            })}>{STATUS[status]?.[zh ? 0 : 1] ?? status}</Button>)}
          </Space> },
        ]} />
      </Loadable>
    </Panel>
    {can('strategies.manage') && <Panel title={zh ? '模拟交易准入' : 'Paper admission'} testId="admission-panel">
      <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message={zh ? '仅已评审通过的冻结版本可进入模拟账户。确认、暂停、撤销和恢复都会留痕。系统不连接真实资金账户。' : 'Only passed frozen versions may enter a paper account. Confirm, pause, revoke and restore are recorded. Real-capital accounts are never connected.'} />
      <Space wrap style={{ marginBottom: 12 }}>
        <Select aria-label={zh ? '选择已通过评审' : 'Select passed review'} style={{ width: 240 }} value={reviewId}
          onChange={setReviewId} options={(reviews.data?.items ?? []).filter(item => item.status === 'passed').map(item => ({ value: item.id, label: short(item.id) }))} />
        <Select aria-label={zh ? '选择冻结策略' : 'Select frozen strategy'} style={{ width: 240 }} value={versionId}
          onChange={setVersionId} options={(strategies.data?.items ?? []).filter(item => item.kind === 'prediction_topk_dropout').map(item => ({
            value: item.latest_version_id || item.strategy_version_id || item.id, label: item.name,
          }))} />
        <Select aria-label={zh ? '选择模拟账户' : 'Select paper account'} style={{ width: 240 }} value={accountId}
          onChange={setAccountId} options={(accounts.data?.items ?? []).map(item => ({ value: item.id, label: item.name }))} />
        <Button type="primary" disabled={busy} onClick={() => run(async () => {
          if (!reviewId || !versionId || !accountId) throw new Error(zh ? '需要已通过评审、冻结策略和模拟账户' : 'Need a passed review, frozen strategy and paper account')
          await api('paper-admissions', {
            review_id: reviewId,
            strategy_version_id: versionId,
            account_id: accountId,
            reason: zh ? '人工确认模拟准入' : 'Manual paper admission',
          })
        })}>{zh ? '确认准入' : 'Confirm admission'}</Button>
      </Space>
      <Loadable loading={admissions.loading} error={admissions.error} reload={admissions.reload}>
        <Table rowKey="id" size="small" pagination={false} dataSource={admissions.data?.items ?? []} columns={[
          { title: zh ? '状态' : 'Status', render: (_, row) => <Tag>{STATUS[row.status]?.[zh ? 0 : 1] ?? row.status}</Tag> },
          { title: zh ? '冻结版本' : 'Frozen version', render: (_, row) => short(row.strategy_version_id) },
          { title: zh ? '真实资金' : 'Real capital', render: (_, row) => row.real_capital ? (zh ? '是' : 'Yes') : (zh ? '否' : 'No') },
          { title: zh ? '操作' : 'Actions', render: (_, row) => <Space wrap>
            {row.allowed.map(action => <Button key={action} disabled={busy} onClick={() => run(async () => {
              await api(`paper-admissions/${row.id}/action`, { action, reason: zh ? '人工操作' : 'Manual action' })
            })}>{action === 'pause' ? (zh ? '暂停' : 'Pause') : action === 'revoke' ? (zh ? '撤销' : 'Revoke') : (zh ? '恢复' : 'Restore')}</Button>)}
          </Space> },
        ]} />
      </Loadable>
    </Panel>}
  </FormalPage>
}

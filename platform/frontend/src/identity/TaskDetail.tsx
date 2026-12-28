import { useEffect, useState } from 'react'
import { Alert, Button, Descriptions, Modal, Spin } from 'antd'
import { useTranslation } from 'react-i18next'
import type { Api } from './Watchlists'

export const detailZh = {
  offlineReport: '历史模拟报告（已退役）：迁移前的离线运行，未调用模型，不构成投资分析。', liveReport: 'DeepSeek 实网生成，不构成投资建议。', replayReport: '回放报告：复用 {{at}} 的 DeepSeek 实网录制，未产生新的模型调用与费用。', reportEvidence: '证据快照与摘要', reportUncertainty: '历史可得时间未验证；无投资建议。',
  taskDetails: '任务详情', taskClose: '关闭详情', taskIdentifier: '任务 ID',
  taskRun: '运行 ID', taskInputHash: '输入摘要', taskResultHash: '结果摘要',
  taskEvents: '执行事件', taskNoEvents: '暂无执行事件', taskNoResult: '暂无结果',
  taskSnapshot: '已发布快照', taskVersion: '数据版本', taskUnknownResult: '当前结果类型尚无可用展示。',
  taskResult: '任务结果', taskStatus: '状态', taskSequence: '序号',
}
export const detailEn: Record<keyof typeof detailZh, string> = {
  offlineReport: 'Legacy simulation report (retired): pre-migration offline run without model calls; not investment analysis.', liveReport: 'Generated live by DeepSeek; not investment advice.', replayReport: 'Replay report: reuses the DeepSeek live recording from {{at}} with no new model calls or charges.', reportEvidence: 'Evidence snapshot and hash', reportUncertainty: 'Historical availability is unverified. No investment recommendation.',
  taskDetails: 'Task details', taskClose: 'Close details', taskIdentifier: 'Task ID',
  taskRun: 'Run ID', taskInputHash: 'Input hash', taskResultHash: 'Result hash',
  taskEvents: 'Execution events', taskNoEvents: 'No execution events', taskNoResult: 'No result yet',
  taskSnapshot: 'Published snapshot', taskVersion: 'Data version', taskUnknownResult: 'No display is available for this result type.',
  taskResult: 'Task result', taskStatus: 'Status', taskSequence: 'Sequence',
}
type Detail = {
  task_id: string; workspace_id: string; run_id: string; input_hash: string
  sha256: string | null; status: string; attempt: number; error_code: string | null
  operation: string; result: Record<string, unknown> | null
  events: { seq: number; attempt: number; type: string }[]
}
export default function TaskDetail({ id, space, api, onExpired, onClose }: {
  id: string; space: string; api: Api; onExpired: () => void; onClose: () => void
}) {
  const { t } = useTranslation()
  const [data, setData] = useState<Detail>()
  const [error, setError] = useState('')
  const [revision, refresh] = useState(0)
  useEffect(() => {
    let disposed = false
    setData(undefined); setError('')
    void api<Detail>('tasks/' + id).then(value => {
      if (disposed) return
      if (value.task_id !== id || value.workspace_id !== space) throw 'missing'
      setData(value)
    }).catch(reason => {
      if (disposed) return
      if (reason === 'expired') onExpired()
      else setError(reason === 'missing' || reason === 'forbidden' ? reason : 'taskError')
    })
    return () => { disposed = true }
  }, [id, space, api, revision])
  return <Modal open title={t('taskDetails')} onCancel={onClose} footer={[
    <Button key="refresh" onClick={() => refresh(n => n + 1)}>{t('reload')}</Button>,
    <Button key="close" onClick={onClose}>{t('taskClose')}</Button>,
  ]}>
    {error ? <Alert type="error" message={t(error)} /> : !data ? <Spin /> : <>
      <Descriptions column={1} size="small">
        {([
          ['taskIdentifier', data.task_id], ['taskRun', data.run_id],
          ['taskStatus', t(data.status)], ['taskInputHash', data.input_hash],
          ['taskResultHash', data.sha256 ?? '—'],
        ] as const).map(([label, value]) => <Descriptions.Item key={label} label={t(label)}>
          <span style={{ overflowWrap: 'anywhere' }}>{value}</span>
        </Descriptions.Item>)}
      </Descriptions>
      {data.error_code && <Alert type="error" message={t(data.error_code)} />}
      <h4>{t('taskEvents')}</h4>
      {data.events.length ? <ol>{data.events.map(event => <li key={event.seq}>
        {t('taskSequence')} {event.seq} · {t('attempt', { n: event.attempt })} · {t(event.type)}
      </li>)}</ol> : <p>{t('taskNoEvents')}</p>}
      <h4>{t('taskResult')}</h4>
      {!data.result ? <p>{t('taskNoResult')}</p>
        : data.operation === 'analysis' && data.result.kind === 'offline_research_report'
          ? <><Alert type="warning" message={t('offlineReport')} /><p>{t('reportUncertainty')}</p><h4>{t('reportEvidence')}</h4><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{JSON.stringify(data.result.facts,null,2)}</pre></>
        : data.operation === 'login_summary' && typeof data.result.logins === 'number' && typeof data.result.accounts === 'number'
          ? <p>{t('numbers', { logins: data.result.logins, accounts: data.result.accounts })}</p>
          : data.operation === 'data_sync' && typeof data.result.snapshot_id === 'string'
            ? <Descriptions column={1} size="small">
              <Descriptions.Item label={t('taskSnapshot')}>{data.result.snapshot_id}</Descriptions.Item>
              <Descriptions.Item label={t('taskVersion')}><span style={{ overflowWrap: 'anywhere' }}>{String(data.result.version ?? '—')}</span></Descriptions.Item>
              {typeof data.result.rows === 'number' && <Descriptions.Item label={t('snapshots')}>{t('rows', { n: data.result.rows })}</Descriptions.Item>}
            </Descriptions>
            : <p>{t('taskUnknownResult')}</p>}
    </>}
  </Modal>
}


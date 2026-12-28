import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Alert, Button, Select } from 'antd'
import { useFormal } from '../../context'
import { Panel } from '../../kit'
import { term } from '../shared'

/**
 * 登录统计提交入口（M1 异步任务验收入口）。
 * 从任务中心迁入系统管理·审计页：任务中心只负责运行监控，统计提交属于审计工具。
 */
export function LoginSummaryPanel() {
  const { api, space, user, onExpired } = useFormal()
  const { t } = useTranslation()
  const [days, setDays] = useState(7)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const slot = ['qa.summary', user, space, days].join('.')
  const pendingSubmit = typeof sessionStorage === 'undefined' ? null : sessionStorage.getItem(slot)

  async function submitSummary() {
    setBusy(true)
    setError('')
    const key = sessionStorage.getItem(slot) || crypto.randomUUID()
    sessionStorage.setItem(slot, key)
    try {
      if (days === 0) await api('tasks/login-summary-batch', { workspace_id: space }, key)
      else await api('tasks/login-summary', { workspace_id: space, days }, key)
      sessionStorage.removeItem(slot)
    } catch (e) {
      if (e === 'expired') onExpired()
      else if (e === 'IDEMPOTENCY_CONFLICT') {
        sessionStorage.removeItem(slot)
        setError(e)
      } else setError(e === 'forbidden' || e === 'missing' ? e : 'taskError')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title={t('summary')} testId="tasks-summary-panel">
      {error && <Alert type="error" showIcon message={term(t, error)} style={{ marginBottom: 12 }} />}
      <div className="formal-toolbar">
        <span className="qa-dim formal-note">{t('period')}</span>
        <Select
          style={{ width: 230 }}
          aria-label={t('period')}
          disabled={busy}
          value={days}
          onChange={(v) => setDays(v)}
          options={[
            ...[1, 7, 30].map((n) => ({ value: n, label: t('days', { days: n }) })),
            { value: 0, label: t('allPeriods') },
          ]}
        />
        <Button type="primary" loading={busy} onClick={() => void submitSummary()}>
          {t(pendingSubmit ? 'resubmit' : 'submit')}
        </Button>
        <span className="qa-dim formal-note">提交后可在「任务中心」查看进度与结果。</span>
      </div>
    </Panel>
  )
}

import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, Loadable, KpiRow, KpiCard, Panel } from '../../kit'
import { useState, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Alert, Input, Descriptions } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { AiUsageSummary, ModelUsage } from '../../modelManagement'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

/* ------------------------------------------------------------------ */
/* AI 管理：研究预算                                                    */
/* ------------------------------------------------------------------ */
type UnifiedBudget = {
  currency: string
  timezone: string
  workspace_limit: string
  workspace_used: string
  workspace_remaining: string
  global_limit: string
  global_spent: string
  global_remaining: string
  effective_remaining: string
  binding_cap: 'workspace' | 'global' | 'equal' | 'unconfigured'
}

type Budget = {
  configured: boolean
  period?: string
  monthly_limit: string
  concurrency: number
  version: number
  usage: { actual: string; pending: string; active: number }
  unified?: UnifiedBudget
}

export function AiAdminUsagePage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const { data, loading, error, reload, setData } = useLoad<Budget>('budgets')
  const [amount, setAmount] = useState('0')
  const [concurrency, setConcurrency] = useState('1')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const [saved, setSaved] = useState(false)
  const manage = can('budgets.manage')

  useEffect(() => {
    if (!data) return
    setAmount(String(data.monthly_limit))
    setConcurrency(String(data.concurrency))
  }, [data])

  const amountValid = amount.trim() !== '' && Number.isFinite(Number(amount)) && Number(amount) >= 0
  const concValue = Number(concurrency)
  const concValid = Number.isInteger(concValue) && concValue >= 1 && concValue <= 4

  async function save() {
    if (!data) return
    setBusy(true)
    setActionError('')
    setSaved(false)
    try {
      const updated = await api<Budget>(
        'budgets',
        { monthly_limit: amount, concurrency: concValue, expected_version: data.version },
        undefined,
        'PUT',
      )
      setData(updated)
      setSaved(true)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(reason === 'BUDGET_VERSION_CONFLICT' ? t('BUDGET_VERSION_CONFLICT') : t('budgetError'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.aiAdmin')} · ${tn('nav.aiAdminUsage')}`}
      desc={tf('desc.aiAdminUsage')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="budgets.read">
        <AiUsageSummary />
        <ModelUsage />
        <Loadable loading={loading} error={error} reload={reload}>
          {data && (
            <>
              <KpiRow>
                <KpiCard label={t('budgetAmount')} value={data.configured ? `${data.monthly_limit} CNY` : '—'} />
                <KpiCard label={t('budgetActual')} value={`${data.usage.actual} CNY`} />
                <KpiCard label={t('budgetPending')} value={`${data.usage.pending} CNY`} />
                <KpiCard label={t('budgetActive')} value={data.usage.active} />
                <KpiCard label={t('budgetConcurrency')} value={data.concurrency} />
                {data.unified && (
                  <>
                    <KpiCard
                      label={t('budgetEffectiveRemaining')}
                      value={`${data.unified.effective_remaining} CNY`}
                      foot={`${t('budgetBindingCap')}: ${t(`budgetCap_${data.unified.binding_cap}`)}`}
                    />
                    <KpiCard
                      label={t('budgetGlobalRemaining')}
                      value={`${data.unified.global_remaining} / ${data.unified.global_limit} CNY`}
                      foot={data.unified.timezone}
                    />
                  </>
                )}
              </KpiRow>
              {!data.configured && <Alert type="warning" showIcon message={t('budgetUnconfigured')} />}
              <Panel title={t('budgetTitle')} testId="budget-panel">
                <p className="qa-dim formal-note">{t('budgetHint')}</p>
                {manage ? (
                  <div className="formal-toolbar">
                    <Input
                      aria-label={t('budgetAmount')}
                      addonBefore={t('budgetAmount')}
                      type="number"
                      min="0"
                      max="1000000"
                      step="0.000001"
                      value={amount}
                      disabled={busy}
                      onChange={(e) => {
                        setAmount(e.target.value)
                        setSaved(false)
                      }}
                      style={{ width: 280 }}
                    />
                    <Input
                      aria-label={t('budgetConcurrency')}
                      addonBefore={t('budgetConcurrency')}
                      type="number"
                      min="1"
                      max="4"
                      step="1"
                      value={concurrency}
                      disabled={busy}
                      onChange={(e) => {
                        setConcurrency(e.target.value)
                        setSaved(false)
                      }}
                      style={{ width: 240 }}
                    />
                    <Button type="primary" disabled={busy || !amountValid || !concValid} onClick={() => void save()}>
                      {t('budgetSave')}
                    </Button>
                  </div>
                ) : (
                  <Descriptions column={2} size="small" bordered>
                    <Descriptions.Item label={t('budgetAmount')}>{data.monthly_limit} CNY</Descriptions.Item>
                    <Descriptions.Item label={t('budgetConcurrency')}>{data.concurrency}</Descriptions.Item>
                  </Descriptions>
                )}
                {actionError && <Alert type="error" showIcon message={actionError} />}
                {saved && <Alert type="success" showIcon message={t('budgetSaved')} />}
              </Panel>
            </>
          )}
        </Loadable>
      </Guard>
    </FormalPage>
  )
}

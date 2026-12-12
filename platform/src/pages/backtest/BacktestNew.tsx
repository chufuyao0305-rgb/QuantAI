import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Alert, Button, Form, Input, InputNumber, Radio, Select, message } from 'antd'
import { CheckCircleOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createBacktest, precheckBacktest, type BacktestPrecheck } from '@/mock/api'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { fmtNum } from '@/utils/format'

export default function BacktestNew() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [form] = Form.useForm()
  const [precheck, setPrecheck] = useState<BacktestPrecheck | null>(null)
  const [busy, setBusy] = useState(false)

  const strategyId = params.get('strategyId') ?? db.strategies[0]?.id ?? ''
  const version = Number(params.get('version') ?? db.strategies[0]?.versions.filter((v) => v.published).slice(-1)[0]?.version ?? 1)

  const [draft, setDraft] = useState({
    name: '新建回测',
    strategyId,
    strategyVersion: version,
    datasetId: db.datasets[0]?.id ?? '',
    universe: '沪深 300',
    start: '2023-01-03',
    end: '2026-11-28',
    benchmark: '000300.SH',
    initialCash: 1_000_000,
    feeBps: 2.5,
    slippageBps: 5,
    mode: 'strict' as 'strict' | 'exploratory',
  })

  useEffect(() => {
    setPrecheck(null)
  }, [draft])

  const dataset = db.datasets.find((d) => d.id === draft.datasetId)
  const strategy = db.strategies.find((s) => s.id === draft.strategyId)
  const versions = strategy?.versions ?? []

  const doPrecheck = async () => {
    setBusy(true)
    try {
      const result = await precheckBacktest(draft)
      setPrecheck(result)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const submit = async () => {
    if (!precheck) {
      message.warning(t('backtest.precheck'))
      return
    }
    if (precheck.blocking.length) {
      message.error(t('backtest.strictBlocked'))
      return
    }
    setBusy(true)
    try {
      const result = await createBacktest(draft)
      message.success(t('common.success'))
      navigate(`/backtests/${result.backtestId}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title={`${t('backtest.title')} · ${t('backtest.newBacktest')}`}
        desc={t('backtest.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/backtests')}>
            {t('common.back')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(380px, 1fr) minmax(320px, 420px)', gap: 12, alignItems: 'start' }}>
            <Panel title={t('backtest.newBacktest')}>
              <Form form={form} layout="vertical">
                <Form.Item label={t('backtest.name')} required>
                  <Input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} data-testid="input-backtest-name" />
                </Form.Item>
                <div className="qa-grid-2" style={{ gap: 10 }}>
                  <Form.Item label={t('backtest.strategyVersion')}>
                    <div className="qa-flex" style={{ gap: 6 }}>
                      <Select
                        style={{ flex: 1 }}
                        value={draft.strategyId}
                        onChange={(value) => {
                          const s = db.strategies.find((x) => x.id === value)
                          const pub = s?.versions.filter((v) => v.published).slice(-1)[0]
                          setDraft({ ...draft, strategyId: value, strategyVersion: pub?.version ?? 1 })
                        }}
                        data-testid="select-backtest-strategy"
                        options={db.strategies.map((s) => ({ value: s.id, label: s.name }))}
                      />
                      <Select
                        style={{ width: 90 }}
                        value={draft.strategyVersion}
                        onChange={(value) => setDraft({ ...draft, strategyVersion: value })}
                        options={versions.map((v) => ({ value: v.version, label: `v${v.version}${v.published ? '' : '*'}` }))}
                      />
                    </div>
                  </Form.Item>
                  <Form.Item label={t('backtest.dataset')}>
                    <Select
                      value={draft.datasetId}
                      onChange={(value) => setDraft({ ...draft, datasetId: value })}
                      data-testid="select-backtest-dataset"
                      options={db.datasets.map((d) => ({ value: d.id, label: `${d.name} · q${fmtNum(d.quality, 1)}` }))}
                    />
                  </Form.Item>
                  <Form.Item label={t('backtest.start')}>
                    <Input value={draft.start} onChange={(e) => setDraft({ ...draft, start: e.target.value })} />
                  </Form.Item>
                  <Form.Item label={t('backtest.end')}>
                    <Input value={draft.end} onChange={(e) => setDraft({ ...draft, end: e.target.value })} />
                  </Form.Item>
                  <Form.Item label={t('backtest.benchmark')}>
                    <Select value={draft.benchmark} onChange={(value) => setDraft({ ...draft, benchmark: value })} options={['000300.SH', '000905.SH', '000852.SH'].map((b) => ({ value: b, label: b }))} />
                  </Form.Item>
                  <Form.Item label={t('backtest.initialCash')}>
                    <InputNumber style={{ width: '100%' }} value={draft.initialCash} onChange={(v) => setDraft({ ...draft, initialCash: v ?? 0 })} />
                  </Form.Item>
                  <Form.Item label={t('backtest.fee')}>
                    <InputNumber style={{ width: '100%' }} value={draft.feeBps} onChange={(v) => setDraft({ ...draft, feeBps: v ?? 0 })} />
                  </Form.Item>
                  <Form.Item label={t('backtest.slippage')}>
                    <InputNumber style={{ width: '100%' }} value={draft.slippageBps} onChange={(v) => setDraft({ ...draft, slippageBps: v ?? 0 })} />
                  </Form.Item>
                </div>
                <Form.Item label={t('backtest.mode')}>
                  <Radio.Group
                    value={draft.mode}
                    onChange={(e) => setDraft({ ...draft, mode: e.target.value })}
                    data-testid="radio-backtest-mode"
                  >
                    <Radio.Button value="strict">{t('backtest.strict')}</Radio.Button>
                    <Radio.Button value="exploratory">{t('backtest.exploratory')}</Radio.Button>
                  </Radio.Group>
                </Form.Item>
                <div className="qa-flex">
                  <Button icon={<CheckCircleOutlined />} onClick={doPrecheck} loading={busy} disabled={!canRun} data-testid="button-precheck-backtest">
                    {t('backtest.precheck')}
                  </Button>
                  <Button
                    type="primary"
                    icon={<PlayCircleOutlined />}
                    onClick={submit}
                    disabled={!canRun || !precheck || precheck.blocking.length > 0}
                    loading={busy}
                    data-testid="button-run-backtest"
                  >
                    {t('backtest.run')}
                  </Button>
                </div>
              </Form>
            </Panel>

            <div className="qa-col">
              <Panel title={t('backtest.precheck')} extra={precheck ? <StatusTag status={precheck.blocking.length ? 'failed' : 'succeeded'} text={precheck.blocking.length ? t('precheck.blocked') : t('precheck.passed')} /> : null}>
                {!precheck ? (
                  <div className="qa-muted qa-small" data-testid="precheck-empty">
                    {t('backtest.precheck')} · {t('backtest.compareHint')}
                  </div>
                ) : (
                  <div className="qa-col">
                    <FieldGrid
                      items={[
                        { label: t('common.quality'), value: <span className="qa-mono">{fmtNum(precheck.snapshotQuality, 1)}</span> },
                        { label: t('backtest.strict'), value: <StatusTag status={precheck.strictAllowed ? 'succeeded' : 'failed'} text={precheck.strictAllowed ? t('common.yes') : t('common.no')} /> },
                        { label: t('common.period'), value: <span className="qa-mono qa-small">{draft.start} → {draft.end}</span> },
                        { label: t('common.dataset'), value: <span className="qa-mono">{dataset?.id ?? '—'}</span> },
                      ]}
                    />
                    {precheck.blocking.length ? (
                      <Alert
                        type="error"
                        showIcon
                        message={t('backtest.strictBlocked')}
                        description={
                          <ul style={{ margin: 0, paddingLeft: 16 }}>
                            {precheck.blocking.map((b) => (
                              <li key={b.code} className="qa-small">
                                {locale === 'zh-CN' ? b.detailZh : b.detailEn}
                              </li>
                            ))}
                          </ul>
                        }
                        data-testid="alert-strict-blocked"
                      />
                    ) : (
                      <Alert type="success" showIcon message={t('precheck.passed')} data-testid="alert-precheck-ok" />
                    )}
                    {precheck.warnings.map((w) => (
                      <Alert key={w.code} type="warning" showIcon message={locale === 'zh-CN' ? w.detailZh : w.detailEn} data-testid="alert-mode-warning" />
                    ))}
                  </div>
                )}
              </Panel>
              <Panel title={t('common.hint')}>
                <ul className="qa-small qa-muted" style={{ margin: 0, paddingLeft: 16, lineHeight: 1.9 }}>
                  <li>{t('backtest.modeWarning')}</li>
                  <li>strict 要求：PIT 财务、历史成分股、停复牌与涨跌停规则齐备</li>
                  <li>回测结果需固定输入与版本方可复现</li>
                  <li>{t('common.estimateOnly')}</li>
                </ul>
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

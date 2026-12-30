import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, KpiRow, KpiCard, Panel, Loadable } from '../../kit'
import { useState, useRef, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Select, Input, Alert, Table, Tag, Tabs } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link, useSearchParams } from 'react-router-dom'
import { ACTIVE, errorLabel, fmtCnTime, term, useAutoReload } from '../shared'
import { CrossSectionScreenPanel } from './cross-section-panel'
import { FundamentalAnomaliesPanel } from './fundamental-anomalies-panel'
import { DEFAULT_FORM, rulesToForm, type ScreenFormState } from './screening-contract'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'error') return 'error'
  if (['queued', 'running', 'cancel_requested', 'retry_wait', 'partial'].includes(status)) return 'processing'
  return undefined
}

type ScreenCandidate = { instrument_id: string; close: number; momentum: number; volume: number; dataset_version_id?: string; symbol?: string }
type ScreenResult = { kind: string; total: number; as_of: string; candidates: ScreenCandidate[]; rules?: Record<string, unknown> }
type ScreenTask = { task_id: string; status: string; created_at: string; result?: ScreenResult | null }

export function ScreeningRulesPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
  const [params, setParams] = useSearchParams()
  const { data, loading, error, reload } = useLoad<{ items: ScreenTask[] }>('screens', 'screens.submit')
  const inputs = useLoad<{ items: { id: string; manifest: { instrument: string } }[] }>(
    can('analyses.submit') ? 'research-inputs' : null,
  )
  const [snapshot, setSnapshot] = useState('')
  const [minMomentum, setMinMomentum] = useState('0')
  const [minVolume, setMinVolume] = useState('0')
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState('')
  const submitKey = useRef(crypto.randomUUID())
  const [tab, setTab] = useState(params.get('tab') || 'strategy')
  const [form, setForm] = useState<ScreenFormState>({ ...DEFAULT_FORM, weights: DEFAULT_FORM.weights.map((row) => ({ ...row })) })
  const reuseId = params.get('reuse') || ''

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
  }, [snapshot, minMomentum, minVolume])

  useEffect(() => {
    if (!reuseId) return
    let stale = false
    api<{ result?: { rules?: Record<string, unknown> } | null }>('tasks/' + reuseId)
      .then((task) => {
        if (stale) return
        if (task.result?.rules) setForm(rulesToForm(task.result.rules))
        setTab('strategy')
      })
      .catch((reason) => {
        if (reason === 'expired') onExpired()
      })
    return () => {
      stale = true
    }
  }, [api, onExpired, reuseId])

  const items = data?.items ?? []
  const active = items.some((row) => ACTIVE.includes(row.status))
  useAutoReload(reload, active, 3000)

  async function run() {
    setBusy(true)
    setActionError('')
    try {
      await api(
        'screens',
        {
          min_momentum: Number(minMomentum) || 0,
          min_volume: Number(minVolume) || 0,
          ...(snapshot ? { dataset_version_id: snapshot } : {}),
        },
        submitKey.current,
      )
      submitKey.current = crypto.randomUUID()
      reload()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setActionError(errorLabel(t, typeof reason === 'string' ? reason : '', t('screenError')))
    } finally {
      setBusy(false)
    }
  }

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tn('nav.screeningRules')}`}
      desc={tf('desc.screeningRules')}
      status="live"
      actions={
        <>
          {can('joint.manage') && (
            <Link to="/screening/joint" className="qa-link">
              {tf('screen.jointLink')}
            </Link>
          )}
          <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
            {t('reload')}
          </Button>
        </>
      }
    >
      <Guard perm="screens.submit">
        <KpiRow>
          <KpiCard label={tf('ui.runTotal')} value={items.length} />
          <KpiCard label={tf('ui.runDone')} value={items.filter((row) => row.status === 'succeeded').length} />
          <KpiCard label={tf('ui.runActive')} value={items.filter((row) => ACTIVE.includes(row.status)).length} />
        </KpiRow>
        <Tabs
          activeKey={tab}
          onChange={(key) => {
            setTab(key)
            const next = new URLSearchParams(params)
            next.set('tab', key)
            setParams(next, { replace: true })
          }}
          items={[
            { key: 'strategy', label: tf('screen.tabStrategy') },
            { key: 'professional', label: tf('screen.tabProfessional') },
            { key: 'runs', label: tf('screen.tabRuns') },
          ]}
        />
        {(tab === 'strategy' || tab === 'professional') && (
          <CrossSectionScreenPanel
            form={form}
            setForm={setForm}
            professional={tab === 'professional'}
            onSubmitted={reload}
          />
        )}
        {(tab === 'runs' || tab === 'strategy' || tab === 'professional') && (
        <Panel title={t('screensTitle')} flush testId="screens-panel">
          <Loadable loading={loading} error={error} reload={reload}>
            <Table<ScreenTask>
              className="qa-table"
              rowKey="task_id"
              size="small"
              dataSource={items}
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              locale={{ emptyText: t('screensEmpty') }}
              columns={[
                {
                  title: tf('ui.id'),
                  dataIndex: 'task_id',
                  render: (value: string) => (
                    <Link to={'/screening/runs/' + value} className="qa-link qa-mono qa-small">
                      {value}
                    </Link>
                  ),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (value: string) => <Tag color={statusColor(value)}>{term(t, value)}</Tag>,
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (value: string) => fmtCnTime(value) },
                {
                  title: t('screenCandidates'),
                  width: 100,
                  render: (_value, row) => row.result?.total ?? '—',
                },
                {
                  title: tf('ui.actions'),
                  width: 220,
                  render: (_value, row) =>
                    row.status === 'succeeded' && row.result ? (
                      <>
                        <Link to={'/screening/runs/' + row.task_id} className="qa-link">
                          {t('screenView')}
                        </Link>
                        {row.result.kind === 'cross_section_screen' && (
                          <>
                            {' · '}
                            <Link to={`/screening/rules?reuse=${row.task_id}&tab=strategy`} className="qa-link">
                              {tf('screen.reuseConfig')}
                            </Link>
                          </>
                        )}
                      </>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
        </Panel>
        )}
        <details style={{ marginBottom: 16, marginTop: 16 }}>
          <summary className="qa-dim" style={{ cursor: 'pointer', fontSize: 12, marginBottom: 8 }}>
            {tf('screen.secondaryTools')}
          </summary>
          <FundamentalAnomaliesPanel />
        </details>
        <details style={{ marginBottom: 16 }}>
          <summary className="qa-dim" style={{ cursor: 'pointer', fontSize: 12, marginBottom: 8 }}>
            {tf('screen.legacyDemo')}（{t('screenRun')}）
          </summary>
          <Panel title={t('screenRun')} testId="screen-run-panel">
            <p className="qa-dim formal-note">{t('screensHint')}</p>
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 280 }}
                aria-label={t('screenEvidence')}
                value={snapshot}
                onChange={setSnapshot}
                disabled={busy}
                options={[
                  { value: '', label: t('screenUniverse') },
                  ...(inputs.data?.items ?? []).map((item) => ({
                    value: item.id,
                    label: `${item.manifest.instrument} · ${item.id}`,
                  })),
                ]}
              />
              <Input type="number" step="0.01" min={-1} max={1} aria-label={t('screenMinMomentum')} addonBefore={t('screenMinMomentum')} value={minMomentum} onChange={(e) => setMinMomentum(e.target.value)} style={{ width: 210 }} />
              <Input type="number" min={0} aria-label={t('screenMinVolume')} addonBefore={t('screenMinVolume')} value={minVolume} onChange={(e) => setMinVolume(e.target.value)} style={{ width: 230 }} />
              <Button type="primary" disabled={busy} onClick={() => void run()}>
                {t('screenRun')}
              </Button>
            </div>
            {actionError && <Alert type="error" showIcon message={actionError} />}
          </Panel>
        </details>
      </Guard>
    </FormalPage>
  )
}

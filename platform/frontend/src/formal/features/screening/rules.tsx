import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { useLoad, KpiRow, KpiCard, Panel, Loadable } from '../../kit'
import { useState, useRef, useEffect } from 'react'
import { FormalPage, Guard } from '../../components'
import { Button, Select, Input, Alert, Table, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { ACTIVE, errorLabel, fmtCnTime, term, useAutoReload } from '../shared'
import { CrossSectionScreenPanel } from './cross-section-panel'
import { FundamentalAnomaliesPanel } from './fundamental-anomalies-panel'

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

/* ------------------------------------------------------------------ */
/* 条件选股：运行表单 + 运行记录表                                      */
/* ------------------------------------------------------------------ */
type ScreenCandidate = { instrument_id: string; close: number; momentum: number; volume: number; dataset_version_id?: string; symbol?: string }

type ScreenResult = { kind: string; total: number; as_of: string; candidates: ScreenCandidate[] }

type ScreenTask = { task_id: string; status: string; created_at: string; result?: ScreenResult | null }

export function ScreeningRulesPage() {
  const { api, onExpired, can } = useFormal()
  const { tn, tf, t } = useLabels()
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

  useEffect(() => {
    submitKey.current = crypto.randomUUID()
  }, [snapshot, minMomentum, minVolume])

  const items = data?.items ?? []
  const active = items.some((r) => ACTIVE.includes(r.status))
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
        <Button size="small" icon={<ReloadOutlined />} onClick={reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="screens.submit">
        <KpiRow>
          <KpiCard label={tf('ui.runTotal')} value={items.length} />
          <KpiCard label={tf('ui.runDone')} value={items.filter((r) => r.status === 'succeeded').length} />
          <KpiCard label={tf('ui.runActive')} value={items.filter((r) => ACTIVE.includes(r.status)).length} />
        </KpiRow>
        <CrossSectionScreenPanel onSubmitted={reload} />
        <FundamentalAnomaliesPanel />
        <details style={{ marginBottom: 16 }}>
          <summary className="qa-dim" style={{ cursor: 'pointer', fontSize: 12, marginBottom: 8 }}>
            开发 / 回归测试：旧单快照与合成宇宙规则选股（{t('screenRun')}）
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
                  ...(inputs.data?.items ?? []).map((s) => ({
                    value: s.id,
                    label: `${s.manifest.instrument} · ${s.id}`,
                  })),
                ]}
              />
              <Input
                type="number"
                step="0.01"
                min={-1}
                max={1}
                aria-label={t('screenMinMomentum')}
                addonBefore={t('screenMinMomentum')}
                value={minMomentum}
                onChange={(e) => setMinMomentum(e.target.value)}
                style={{ width: 210 }}
              />
              <Input
                type="number"
                min={0}
                aria-label={t('screenMinVolume')}
                addonBefore={t('screenMinVolume')}
                value={minVolume}
                onChange={(e) => setMinVolume(e.target.value)}
                style={{ width: 230 }}
              />
              <Button type="primary" disabled={busy} onClick={() => void run()}>
                {t('screenRun')}
              </Button>
            </div>
            {actionError && <Alert type="error" showIcon message={actionError} />}
          </Panel>
        </details>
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
                  render: (v: string) => (
                    <Link to={'/screening/runs/' + v} className="qa-link qa-mono qa-small">
                      {v}
                    </Link>
                  ),
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'status',
                  width: 130,
                  render: (v: string) => <Tag color={statusColor(v)}>{term(t, v)}</Tag>,
                },
                { title: tf('ui.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
                {
                  title: t('screenCandidates'),
                  width: 100,
                  render: (_v, row) => row.result?.total ?? '—',
                },
                {
                  title: tf('ui.actions'),
                  width: 130,
                  render: (_v, row) =>
                    row.status === 'succeeded' && row.result ? (
                      <Link to={'/screening/runs/' + row.task_id} className="qa-link">
                        {t('screenView')}
                      </Link>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
          </Loadable>
        </Panel>
      </Guard>
    </FormalPage>
  )
}

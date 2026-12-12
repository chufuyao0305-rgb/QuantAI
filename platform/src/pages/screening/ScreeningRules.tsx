import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Input, InputNumber, Modal, Select, Tag, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createScreen, runScreen, updateScreen } from '@/mock/api'
import type { ScreenerCondition, Screen, ScreenRun } from '@/mock/types'
import {
  AsyncBoundary,
  FieldGrid,
  PageHeader,
  Panel,
  ReadOnlyAlert,
  RunConfirmModal,
  StatusTag,
  usePageLoad,
  usePermission,
} from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime } from '@/utils/format'

const FIELDS = [
  { value: 'pe', label: 'PE' },
  { value: 'roe', label: 'ROE (%)' },
  { value: 'marketCap', label: 'Market cap' },
  { value: 'momentum20', label: 'Momentum 20D (%)' },
  { value: 'turnoverRate', label: 'Turnover (%)' },
]

const OPS = [
  { value: 'gt', label: '>' },
  { value: 'gte', label: '≥' },
  { value: 'lt', label: '<' },
  { value: 'lte', label: '≤' },
  { value: 'between', label: 'between' },
]

export default function ScreeningRules() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [selectedId, setSelectedId] = useState<string>(db.screens.find((s) => s.mode === 'rule')?.id ?? '')
  const [editOpen, setEditOpen] = useState(false)
  const [draft, setDraft] = useState<{ name: string; universe: string; conditions: ScreenerCondition[] }>({
    name: '',
    universe: '沪深 300',
    conditions: [{ id: 'c1', field: 'pe', op: 'lt', value: 30, missingPolicy: 'exclude' }],
  })
  const [editingId, setEditingId] = useState<string | null>(null)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [busy, setBusy] = useState(false)

  const ruleScreens = useMemo(() => db.screens.filter((s) => s.mode === 'rule'), [db.screens])
  const selected = ruleScreens.find((s) => s.id === selectedId) ?? ruleScreens[0]
  const runs = db.screenRuns.filter((r) => ruleScreens.some((s) => s.id === r.screenId))

  const openCreate = () => {
    setEditingId(null)
    setDraft({ name: '', universe: '沪深 300', conditions: [{ id: 'c1', field: 'pe', op: 'lt', value: 30, missingPolicy: 'exclude' }] })
    setEditOpen(true)
  }

  const openEdit = (screen: Screen) => {
    setEditingId(screen.id)
    setDraft({ name: screen.name, universe: screen.universe, conditions: structuredClone(screen.conditions) })
    setEditOpen(true)
  }

  const save = async () => {
    if (!draft.name.trim()) {
      message.warning(t('common.pleaseInput'))
      return
    }
    setBusy(true)
    try {
      if (editingId) {
        const version = await updateScreen(editingId, draft)
        message.success(`${t('common.save')} · v${version}`)
      } else {
        const id = await createScreen({ ...draft, mode: 'rule', asOf: new Date().toISOString().slice(0, 10) })
        setSelectedId(id)
        message.success(t('common.success'))
      }
      setEditOpen(false)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const run = async () => {
    if (!selected) return
    setBusy(true)
    try {
      const result = await runScreen(selected.id)
      setConfirmOpen(false)
      message.success(t('common.success'))
      navigate(`/screening/runs/${result.runId}`)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const runColumns: ColumnsType<ScreenRun> = [
    {
      title: t('common.code'),
      width: 90,
      render: (_v, row) => (
        <a className="qa-link" onClick={() => navigate(`/screening/runs/${row.id}`)} data-testid={`link-run-${row.id}`}>
          {row.id}
        </a>
      ),
    },
    { title: t('common.name'), render: (_v, row) => row.screenName },
    { title: t('common.version'), width: 80, render: (_v, row) => <span className="qa-mono">v{row.screenVersion}</span> },
    {
      title: t('common.status'),
      width: 100,
      render: (_v, row) => <StatusTag status={row.status} text={t(`taskStatus.${row.status}` as never)} />,
    },
    {
      title: t('screening.candidates'),
      align: 'right',
      width: 100,
      render: (_v, row) => <span className="qa-num">{row.candidates.length}</span>,
    },
    { title: t('screening.snapshot'), width: 110, render: (_v, row) => <span className="qa-mono qa-small">{row.dataSnapshot}</span> },
    { title: t('common.time'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.createdAt, locale)}</span> },
    {
      title: t('common.actions'),
      width: 110,
      render: (_v, row) => (
        <Button size="small" type="link" onClick={() => navigate(`/screening/runs/${row.id}`)}>
          {t('common.detail')}
        </Button>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={`${t('screening.title')} · ${t('screening.rules')}`}
        desc={t('screening.desc')}
        actions={
          <>
            <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={openCreate} data-testid="button-new-screen">
              {t('screening.newScreen')}
            </Button>
            <Button size="small" onClick={() => navigate('/screening/joint')}>
              {t('screening.joint')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div style={{ display: 'grid', gridTemplateColumns: '260px 1fr', gap: 12, alignItems: 'start' }}>
            <Panel title={t('screening.rules')} flush>
              <div style={{ padding: 6 }}>
                {ruleScreens.map((screen) => (
                  <div
                    key={screen.id}
                    className={`qa-wl-item${screen.id === selected?.id ? ' active' : ''}`}
                    onClick={() => setSelectedId(screen.id)}
                    data-testid={`screen-item-${screen.id}`}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 600, fontSize: 12.5 }}>{screen.name}</div>
                      <div className="qa-dim" style={{ fontSize: 10.5 }}>
                        v{screen.version} · {screen.conditions.length} conditions · {screen.asOf}
                      </div>
                    </div>
                    <Tag bordered={false}>v{screen.version}</Tag>
                  </div>
                ))}
              </div>
            </Panel>

            <div className="qa-col">
              <Panel
                title={selected?.name ?? t('screening.rules')}
                extra={
                  <>
                    <Button size="small" disabled={!canRun} onClick={() => selected && openEdit(selected)} data-testid="button-edit-screen">
                      {t('common.edit')}
                    </Button>
                    <Button
                      size="small"
                      type="primary"
                      icon={<ThunderboltOutlined />}
                      disabled={!canRun || !selected}
                      onClick={() => setConfirmOpen(true)}
                      data-testid="button-run-screen"
                    >
                      {t('screening.runScreen')}
                    </Button>
                  </>
                }
              >
                {selected ? (
                  <>
                    <FieldGrid
                      items={[
                        { label: t('screening.universe'), value: selected.universe },
                        { label: t('common.version'), value: <span className="qa-mono">v{selected.version}</span> },
                        { label: t('common.asOf'), value: <span className="qa-mono">{selected.asOf}</span> },
                        { label: t('screening.snapshot'), value: <span className="qa-mono">snap-1</span> },
                      ]}
                    />
                    <div className="qa-mt12">
                      <div className="qa-small qa-muted qa-mb8">{t('screening.conditions')}</div>
                      <DataTable
                        rowKey="id"
                        pagination={false}
                        testId="table-conditions"
                        columns={[
                          { title: t('screening.field'), dataIndex: 'field', width: 140, render: (v: string) => FIELDS.find((f) => f.value === v)?.label ?? v },
                          { title: t('screening.op'), dataIndex: 'op', width: 90, render: (v: string) => OPS.find((o) => o.value === v)?.label ?? v },
                          {
                            title: t('screening.value'),
                            align: 'right',
                            render: (_v, row) => <span className="qa-num">{Array.isArray(row.value) ? row.value.join(' ~ ') : String(row.value)}</span>,
                          },
                          {
                            title: t('screening.missingPolicy'),
                            width: 130,
                            render: (_v, row) =>
                              row.missingPolicy === 'exclude' ? t('screening.missingExclude') : row.missingPolicy === 'warn' ? t('screening.missingWarn') : t('screening.missingKeep'),
                          },
                        ]}
                        dataSource={selected.conditions}
                      />
                    </div>
                    <div className="qa-dim qa-small qa-mt8">{t('screening.previewHint')}</div>
                  </>
                ) : (
                  <div className="qa-muted qa-small">{t('common.empty')}</div>
                )}
              </Panel>

              <Panel title={t('screening.runHistory')} flush>
                <DataTable
                  rowKey="id"
                  columns={runColumns}
                  dataSource={runs}
                  pagination={{ pageSize: 8 }}
                  testId="table-screen-runs"
                />
              </Panel>
            </div>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={editOpen}
        title={editingId ? t('common.edit') : t('screening.newScreen')}
        onCancel={() => setEditOpen(false)}
        onOk={save}
        confirmLoading={busy}
        okText={t('common.save')}
        cancelText={t('common.cancel')}
        width={720}
        destroyOnClose
      >
        <div className="qa-col">
          <div>
            <div className="qa-small qa-muted qa-mb8">{t('screening.screenName')}</div>
            <Input value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} data-testid="input-screen-name" />
          </div>
          <div>
            <div className="qa-small qa-muted qa-mb8">{t('screening.universe')}</div>
            <Select
              style={{ width: '100%' }}
              value={draft.universe}
              onChange={(value) => setDraft({ ...draft, universe: value })}
              options={['沪深 300', '中证 500', '沪深主板 + 创业板', 'A 股全市场（剔除 ST）', '自定义候选池'].map((u) => ({ value: u, label: u }))}
            />
          </div>
          <div>
            <div className="qa-flex-between qa-mb8">
              <span className="qa-small qa-muted">{t('screening.conditions')}</span>
              <Button
                size="small"
                icon={<PlusOutlined />}
                onClick={() =>
                  setDraft({
                    ...draft,
                    conditions: [
                      ...draft.conditions,
                      { id: `c${draft.conditions.length + 1}`, field: 'roe', op: 'gte', value: 10, missingPolicy: 'exclude' },
                    ],
                  })
                }
                data-testid="button-add-condition"
              >
                {t('screening.addCondition')}
              </Button>
            </div>
            {draft.conditions.map((cond, index) => (
              <div key={cond.id} className="qa-flex" style={{ marginBottom: 6 }}>
                <Select
                  size="small"
                  style={{ width: 150 }}
                  value={cond.field}
                  options={FIELDS}
                  onChange={(value) => {
                    const next = [...draft.conditions]
                    next[index] = { ...cond, field: value }
                    setDraft({ ...draft, conditions: next })
                  }}
                  data-testid={`select-field-${index}`}
                />
                <Select
                  size="small"
                  style={{ width: 100 }}
                  value={cond.op}
                  options={OPS}
                  onChange={(value) => {
                    const next = [...draft.conditions]
                    next[index] = { ...cond, op: value }
                    setDraft({ ...draft, conditions: next })
                  }}
                />
                <InputNumber
                  size="small"
                  style={{ width: 120 }}
                  value={typeof cond.value === 'number' ? cond.value : undefined}
                  onChange={(value) => {
                    const next = [...draft.conditions]
                    next[index] = { ...cond, value: value ?? 0 }
                    setDraft({ ...draft, conditions: next })
                  }}
                  data-testid={`input-value-${index}`}
                />
                <Select
                  size="small"
                  style={{ width: 120 }}
                  value={cond.missingPolicy}
                  options={[
                    { value: 'exclude', label: t('screening.missingExclude') },
                    { value: 'keep', label: t('screening.missingKeep') },
                    { value: 'warn', label: t('screening.missingWarn') },
                  ]}
                  onChange={(value) => {
                    const next = [...draft.conditions]
                    next[index] = { ...cond, missingPolicy: value }
                    setDraft({ ...draft, conditions: next })
                  }}
                />
                <Button
                  size="small"
                  danger
                  type="text"
                  disabled={draft.conditions.length === 1}
                  onClick={() => setDraft({ ...draft, conditions: draft.conditions.filter((c) => c.id !== cond.id) })}
                >
                  {t('common.remove')}
                </Button>
              </div>
            ))}
          </div>
          <div className="qa-dim qa-small">
            {t('screening.previewHint')} · {t('common.estimateOnly')}
          </div>
        </div>
      </Modal>

      <RunConfirmModal
        open={confirmOpen}
        title={t('screening.runScreen')}
        summary={
          selected ? (
            <FieldGrid
              items={[
                { label: t('screening.screenName'), value: selected.name },
                { label: t('common.version'), value: <span className="qa-mono">v{selected.version}</span> },
                { label: t('screening.snapshot'), value: <span className="qa-mono">snap-1</span> },
                { label: t('common.asOf'), value: <span className="qa-mono">{selected.asOf}</span> },
                { label: t('screening.missingPolicy'), value: selected.conditions.map((c) => c.missingPolicy).join(' / ') },
                { label: t('screening.universe'), value: selected.universe },
              ]}
            />
          ) : null
        }
        warnings={`${t('screening.previewHint')} · ${t('common.estimateOnly')}`}
        estimateUsd={0.01}
        onCancel={() => setConfirmOpen(false)}
        onConfirm={run}
        loading={busy}
      />
    </>
  )
}

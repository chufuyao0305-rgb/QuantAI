import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Empty, Input, Modal, Popconfirm, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { DeleteOutlined, EditOutlined, PlusOutlined, RobotOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { createWatchlistGroup, deleteWatchlistGroup, removeFromWatchlist, renameWatchlistGroup } from '@/mock/api'
import type { Instrument, Quote } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { dirGlyph, fmtNum, fmtPct, signedClass } from '@/utils/format'

interface Row {
  instrument: Instrument
  quote?: Quote
}

export default function Watchlists() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [activeId, setActiveId] = useState<string>(db.watchlistGroups[0]?.id ?? '')
  const [createOpen, setCreateOpen] = useState(false)
  const [renameOpen, setRenameOpen] = useState(false)
  const [nameValue, setNameValue] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!db.watchlistGroups.some((g) => g.id === activeId)) {
      setActiveId(db.watchlistGroups[0]?.id ?? '')
    }
  }, [db.watchlistGroups, activeId])

  const group = db.watchlistGroups.find((g) => g.id === activeId)
  const rows = useMemo<Row[]>(() => {
    if (!group) return []
    const mapped: Array<{ instrument?: Instrument; quote?: Quote }> = group.instrumentIds.map((id) => ({
      instrument: db.instruments.find((i) => i.id === id),
      quote: db.quotes.find((q) => q.instrumentId === id),
    }))
    return mapped.filter((r): r is Row => Boolean(r.instrument))
  }, [group, db.instruments, db.quotes])

  const remove = async (instrumentId: string) => {
    if (!group) return
    try {
      await removeFromWatchlist(instrumentId, group.id)
      message.success(t('common.remove'))
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    }
  }

  const columns: ColumnsType<Row> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div>
          <div style={{ fontWeight: 600 }}>{locale === 'zh-CN' ? row.instrument.nameZh : row.instrument.nameEn}</div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.instrument.symbol} · {locale === 'zh-CN' ? row.instrument.industryZh : row.instrument.industry}
          </div>
        </div>
      ),
    },
    {
      title: t('common.price'),
      align: 'right',
      width: 120,
      render: (_v, row) => (
        <div className={`qa-num ${signedClass(row.quote?.changePct)}`}>
          <div>{fmtNum(row.quote?.price, 2)}</div>
          <div style={{ fontSize: 10.5 }}>
            {dirGlyph(row.quote?.changePct)} {fmtPct(row.quote?.changePct)}
          </div>
        </div>
      ),
    },
    {
      title: t('common.turnover'),
      align: 'right',
      width: 100,
      render: (_v, row) => <span className="qa-num">{fmtPct(row.quote?.turnoverRate, 2, false)}</span>,
    },
    {
      title: t('market.lastResearch'),
      width: 220,
      render: (_v, row) => {
        const report = db.reports.find((r) => r.instrumentIds.includes(row.instrument.id))
        const analysis = db.analyses.find((a) => a.instrumentIds.includes(row.instrument.id))
        if (!report && !analysis) return <span className="qa-dim qa-small">—</span>
        return (
          <div className="qa-small">
            {report ? (
              <a className="qa-link" onClick={(e) => { e.stopPropagation(); navigate(`/reports/${report.id}`) }}>
                {locale === 'zh-CN' ? report.titleZh : report.titleEn}
              </a>
            ) : null}
            {!report && analysis ? (
              <a className="qa-link" onClick={(e) => { e.stopPropagation(); navigate(`/ai-research/runs/${analysis.id}`) }}>
                {analysis.id}
              </a>
            ) : null}
          </div>
        )
      },
    },
    {
      title: t('common.actions'),
      width: 150,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 4 }} onClick={(e) => e.stopPropagation()}>
          <Button size="small" type="link" onClick={() => navigate(`/stocks/${row.instrument.id}`)}>
            {t('common.detail')}
          </Button>
          <Button
            size="small"
            type="link"
            danger
            disabled={!canRun}
            icon={<DeleteOutlined />}
            onClick={() => remove(row.instrument.id)}
            data-testid={`button-remove-${row.instrument.symbol}`}
          >
            {t('common.remove')}
          </Button>
        </div>
      ),
    },
  ]

  const submitCreate = async () => {
    if (!nameValue.trim()) {
      message.warning(t('common.pleaseInput'))
      return
    }
    setBusy(true)
    try {
      const id = await createWatchlistGroup(nameValue.trim())
      setActiveId(id)
      setCreateOpen(false)
      setNameValue('')
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  const submitRename = async () => {
    if (!group || !nameValue.trim()) return
    setBusy(true)
    try {
      await renameWatchlistGroup(group.id, nameValue.trim())
      setRenameOpen(false)
      setNameValue('')
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title={`${t('market.title')} · ${t('market.watchlists')}`}
        desc={t('market.desc')}
        actions={
          <>
            <Button size="small" icon={<PlusOutlined />} disabled={!canRun} onClick={() => setCreateOpen(true)} data-testid="button-new-group">
              {t('market.newGroup')}
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<RobotOutlined />}
              disabled={!canRun || !group || group.instrumentIds.length === 0}
              onClick={() => navigate(`/ai-research/new?instruments=${group?.instrumentIds.join(',') ?? ''}&from=watchlist`)}
              data-testid="button-batch-analyze"
            >
              {t('market.batchAnalyze')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div style={{ display: 'grid', gridTemplateColumns: '220px 1fr', gap: 12, alignItems: 'start' }}>
            <Panel title={t('market.groups')} flush>
              <div style={{ padding: 6 }}>
                {db.watchlistGroups.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('common.empty')} />
                ) : (
                  db.watchlistGroups.map((g) => (
                    <div
                      key={g.id}
                      className={`qa-wl-item${g.id === activeId ? ' active' : ''}`}
                      onClick={() => setActiveId(g.id)}
                      data-testid={`watch-group-${g.id}`}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontWeight: 600, fontSize: 12.5 }}>{g.name}</div>
                        <div className="qa-dim" style={{ fontSize: 10.5 }}>
                          {g.instrumentIds.length} · {g.note || '—'}
                        </div>
                      </div>
                      <div className="qa-flex" style={{ gap: 2 }} onClick={(e) => e.stopPropagation()}>
                        <Button
                          size="small"
                          type="text"
                          icon={<EditOutlined />}
                          disabled={!canRun}
                          onClick={() => {
                            setNameValue(g.name)
                            setActiveId(g.id)
                            setRenameOpen(true)
                          }}
                          data-testid={`button-rename-${g.id}`}
                        />
                        <Popconfirm
                          title={t('market.deleteGroupConfirm')}
                          okText={t('common.confirm')}
                          cancelText={t('common.cancel')}
                          onConfirm={async () => {
                            try {
                              await deleteWatchlistGroup(g.id)
                              message.success(t('common.delete'))
                            } catch (error) {
                              message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
                            }
                          }}
                          disabled={!canRun}
                        >
                          <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled={!canRun} data-testid={`button-delete-${g.id}`} />
                        </Popconfirm>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </Panel>

            <Panel
              title={group ? `${group.name} · ${group.instrumentIds.length}` : t('market.watchlists')}
              extra={<span className="qa-dim qa-small">{t('market.batchAnalyzeHint')}</span>}
              flush
            >
              {rows.length === 0 ? (
                <div style={{ padding: 24 }} data-testid="state-empty">
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('market.noWatch')} />
                  <div className="qa-small qa-dim qa-mt8">{t('market.addFirst')}</div>
                </div>
              ) : (
                <DataTable
                  rowKey={(row) => row.instrument.id}
                  columns={columns}
                  dataSource={rows}
                  onRowClick={(row) => navigate(`/stocks/${row.instrument.id}`)}
                  pagination={false}
                  testId="table-watchlist"
                />
              )}
            </Panel>
          </div>
        )}
      </AsyncBoundary>

      <Modal
        open={createOpen}
        title={t('market.newGroup')}
        onCancel={() => setCreateOpen(false)}
        onOk={submitCreate}
        confirmLoading={busy}
        okText={t('common.create')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Input
          placeholder={t('market.groupName')}
          value={nameValue}
          onChange={(e) => setNameValue(e.target.value)}
          data-testid="input-group-name"
          onPressEnter={submitCreate}
        />
      </Modal>

      <Modal
        open={renameOpen}
        title={t('common.edit')}
        onCancel={() => setRenameOpen(false)}
        onOk={submitRename}
        confirmLoading={busy}
        okText={t('common.save')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <Input value={nameValue} onChange={(e) => setNameValue(e.target.value)} data-testid="input-rename" />
      </Modal>
    </>
  )
}

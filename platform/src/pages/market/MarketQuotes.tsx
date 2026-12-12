import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Input, Modal, Select, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { addToWatchlist } from '@/mock/api'
import type { Instrument, Quote } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, StatusTag, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { dirGlyph, fmtCompact, fmtNum, fmtPct, signedClass, timeAgo } from '@/utils/format'

interface Row {
  instrument: Instrument
  quote?: Quote
}

export default function MarketQuotes() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [keyword, setKeyword] = useState('')
  const [market, setMarket] = useState<'ALL' | 'CN' | 'HK' | 'US'>('CN')
  const [industry, setIndustry] = useState<string>('ALL')
  const [status, setStatus] = useState<string>('ALL')
  const [target, setTarget] = useState<Row | null>(null)
  const [groupId, setGroupId] = useState<string>('')
  const [submitting, setSubmitting] = useState(false)

  const industries = useMemo(() => Array.from(new Set(db.instruments.map((i) => i.industryZh))), [db.instruments])

  const rows = useMemo(() => {
    const kw = keyword.trim().toLowerCase()
    return db.instruments
      .map<Row>((instrument) => ({ instrument, quote: db.quotes.find((q) => q.instrumentId === instrument.id) }))
      .filter((row) => (market === 'ALL' ? true : row.instrument.market === market))
      .filter((row) => (industry === 'ALL' ? true : row.instrument.industryZh === industry))
      .filter((row) => (status === 'ALL' ? true : row.instrument.status === status))
      .filter(
        (row) =>
          !kw ||
          row.instrument.symbol.toLowerCase().includes(kw) ||
          row.instrument.nameZh.toLowerCase().includes(kw) ||
          row.instrument.nameEn.toLowerCase().includes(kw),
      )
  }, [db.instruments, db.quotes, keyword, market, industry, status])

  const columns: ColumnsType<Row> = [
    {
      title: t('common.name'),
      fixed: 'left',
      width: 180,
      render: (_v, row) => (
        <div style={{ minWidth: 0 }}>
          <div style={{ fontWeight: 600, display: 'flex', alignItems: 'center', gap: 6 }}>
            {locale === 'zh-CN' ? row.instrument.nameZh : row.instrument.nameEn}
            {row.instrument.status !== 'listed' ? (
              <StatusTag status={row.instrument.status} text={t(`market.${row.instrument.status}` as never)} />
            ) : null}
          </div>
          <div className="qa-dim" style={{ fontSize: 10.5 }}>
            {row.instrument.symbol} · {row.instrument.exchange} · {row.instrument.board}
          </div>
        </div>
      ),
      sorter: (a, b) => a.instrument.symbol.localeCompare(b.instrument.symbol),
    },
    {
      title: t('common.price'),
      align: 'right',
      width: 110,
      render: (_v, row) => <span className="qa-num">{fmtNum(row.quote?.price, 2)}</span>,
      sorter: (a, b) => (a.quote?.price ?? 0) - (b.quote?.price ?? 0),
    },
    {
      title: t('common.changePct'),
      align: 'right',
      width: 110,
      render: (_v, row) => (
        <span className={`qa-num ${signedClass(row.quote?.changePct)}`}>
          {dirGlyph(row.quote?.changePct)} {fmtPct(row.quote?.changePct)}
        </span>
      ),
      sorter: (a, b) => (a.quote?.changePct ?? 0) - (b.quote?.changePct ?? 0),
      defaultSortOrder: 'descend',
    },
    {
      title: t('common.volume'),
      align: 'right',
      width: 110,
      render: (_v, row) => <span className="qa-num">{fmtCompact(row.quote?.volume)}</span>,
      sorter: (a, b) => (a.quote?.volume ?? 0) - (b.quote?.volume ?? 0),
    },
    {
      title: t('common.turnover'),
      align: 'right',
      width: 90,
      render: (_v, row) => <span className="qa-num">{fmtPct(row.quote?.turnoverRate, 2, false)}</span>,
    },
    {
      title: t('common.pe'),
      align: 'right',
      width: 80,
      render: (_v, row) => <span className="qa-num">{fmtNum(row.quote?.pe, 1)}</span>,
      sorter: (a, b) => (a.quote?.pe ?? 0) - (b.quote?.pe ?? 0),
    },
    {
      title: t('common.marketCap'),
      align: 'right',
      width: 110,
      render: (_v, row) => <span className="qa-num">{fmtCompact(row.quote?.marketCap)}</span>,
    },
    {
      title: t('common.industry'),
      width: 100,
      render: (_v, row) => <span className="qa-small">{locale === 'zh-CN' ? row.instrument.industryZh : row.instrument.industry}</span>,
    },
    {
      title: t('market.delay'),
      width: 130,
      render: (_v, row) => (
        <span className="qa-small qa-dim">
          {row.quote?.source} · {row.quote?.delaySec}s
        </span>
      ),
    },
    {
      title: t('common.actions'),
      width: 130,
      fixed: 'right',
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 4 }} onClick={(e) => e.stopPropagation()}>
          <Button
            size="small"
            type="link"
            icon={<PlusOutlined />}
            disabled={!canRun}
            onClick={() => {
              setTarget(row)
              setGroupId(db.watchlistGroups[0]?.id ?? '')
            }}
            data-testid={`button-add-watch-${row.instrument.symbol}`}
          >
            {t('market.addWatch')}
          </Button>
        </div>
      ),
    },
  ]

  const confirmAdd = async () => {
    if (!target) return
    setSubmitting(true)
    try {
      const result = await addToWatchlist(target.instrument.id, groupId)
      message.success(result.duplicated ? t('market.duplicated') : t('market.added'))
      setTarget(null)
    } catch (error) {
      message.error(t(((error as { messageKey?: string }).messageKey ?? 'error.generic') as never))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <>
      <PageHeader
        title={t('market.title')}
        desc={t('market.desc')}
        actions={
          <>
            <Button size="small" icon={<ReloadOutlined />} onClick={load.reload}>
              {t('common.refresh')}
            </Button>
            <Button size="small" onClick={() => navigate('/market/watchlists')}>
              {t('nav.marketWatchlists')}
            </Button>
          </>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <>
            <Panel
              title={t('market.quotes')}
              extra={<span className="qa-dim qa-small">{timeAgo(db.quotes[0]?.asOf, locale)}</span>}
              flush
            >
              <div style={{ padding: 10, borderBottom: '1px solid var(--qa-border)', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <Input
                  size="small"
                  allowClear
                  style={{ width: 220 }}
                  placeholder={t('market.searchPlaceholder')}
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  data-testid="input-quote-search"
                />
                <Select
                  size="small"
                  style={{ width: 110 }}
                  value={market}
                  onChange={setMarket}
                  data-testid="select-market"
                  options={[
                    { value: 'ALL', label: t('common.all') },
                    { value: 'CN', label: 'A 股' },
                    { value: 'HK', label: '港股' },
                    { value: 'US', label: '美股' },
                  ]}
                />
                <Select
                  size="small"
                  style={{ width: 150 }}
                  value={industry}
                  onChange={setIndustry}
                  data-testid="select-industry"
                  options={[{ value: 'ALL', label: t('common.all') }, ...industries.map((i) => ({ value: i, label: i }))]}
                />
                <Select
                  size="small"
                  style={{ width: 120 }}
                  value={status}
                  onChange={setStatus}
                  data-testid="select-status"
                  options={[
                    { value: 'ALL', label: t('common.all') },
                    { value: 'listed', label: t('market.listed') },
                    { value: 'st', label: t('market.st') },
                    { value: 'suspended', label: t('market.suspended') },
                  ]}
                />
                <Button
                  size="small"
                  onClick={() => {
                    setKeyword('')
                    setIndustry('ALL')
                    setStatus('ALL')
                    setMarket('CN')
                  }}
                  data-testid="button-reset-filters"
                >
                  {t('common.reset')}
                </Button>
                <span className="qa-dim qa-small" style={{ marginLeft: 'auto' }}>
                  {rows.length} / {db.instruments.length}
                </span>
              </div>
              {rows.length === 0 ? (
                <div style={{ padding: 24 }} data-testid="state-empty">
                  <div className="qa-muted">{t('market.emptyFilter')}</div>
                  <Button
                    size="small"
                    className="qa-mt8"
                    onClick={() => {
                      setKeyword('')
                      setIndustry('ALL')
                      setStatus('ALL')
                      setMarket('CN')
                    }}
                  >
                    {t('common.reset')}
                  </Button>
                </div>
              ) : (
                <DataTable
                  rowKey={(row) => row.instrument.id}
                  columns={columns}
                  dataSource={rows}
                  onRowClick={(row) => navigate(`/stocks/${row.instrument.id}`)}
                  pagination={{ pageSize: 15, showSizeChanger: false }}
                  testId="table-quotes"
                />
              )}
            </Panel>
          </>
        )}
      </AsyncBoundary>

      <Modal
        open={Boolean(target)}
        title={t('market.addWatch')}
        onCancel={() => setTarget(null)}
        onOk={confirmAdd}
        confirmLoading={submitting}
        okText={t('common.confirm')}
        cancelText={t('common.cancel')}
        destroyOnClose
      >
        <div className="qa-col">
          <div className="qa-small qa-muted">
            {target ? `${locale === 'zh-CN' ? target.instrument.nameZh : target.instrument.nameEn} (${target.instrument.symbol})` : ''}
          </div>
          <Select
            style={{ width: '100%' }}
            value={groupId}
            onChange={setGroupId}
            placeholder={t('market.selectGroup')}
            options={db.watchlistGroups.map((g) => ({ value: g.id, label: `${g.name} (${g.instrumentIds.length})` }))}
            data-testid="select-watch-group"
          />
          {db.watchlistGroups.length === 0 ? <span className="qa-small qa-dim">{t('common.empty')}</span> : null}
        </div>
      </Modal>
    </>
  )
}

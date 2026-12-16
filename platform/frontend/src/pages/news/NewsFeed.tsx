import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Input, Select, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { RobotOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import { timeAgo } from '@/utils/format'
import type { NewsItem } from '@/mock/types'
import { AsyncBoundary, PageHeader, Panel, ReadOnlyAlert, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'

export default function NewsFeed() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [keyword, setKeyword] = useState('')
  const [source, setSource] = useState('ALL')
  const [instrument, setInstrument] = useState('ALL')

  const sources = Array.from(new Set(db.news.map((n) => n.source)))
  const rows = useMemo(
    () =>
      db.news
        .filter((n) => (source === 'ALL' ? true : n.source === source))
        .filter((n) => (instrument === 'ALL' ? true : n.instrumentIds.includes(instrument)))
        .filter((n) => {
          const kw = keyword.trim()
          if (!kw) return true
          return (locale === 'zh-CN' ? n.titleZh : n.titleEn).includes(kw) || n.summaryZh.includes(kw)
        }),
    [db.news, source, instrument, keyword, locale],
  )

  const duplicateGroups = useMemo(() => {
    const map = new Map<string, number>()
    db.news.forEach((n) => map.set(n.dupGroup, (map.get(n.dupGroup) ?? 0) + 1))
    return map
  }, [db.news])

  const columns: ColumnsType<NewsItem> = [
    {
      title: t('common.name'),
      render: (_v, row) => (
        <div style={{ minWidth: 0 }}>
          <div className="qa-small" style={{ fontWeight: 600 }}>
            {locale === 'zh-CN' ? row.titleZh : row.titleEn}
          </div>
          <div className="qa-dim" style={{ fontSize: 10.5, marginTop: 2 }}>
            {locale === 'zh-CN' ? row.summaryZh : row.summaryEn}
          </div>
        </div>
      ),
    },
    { title: t('news.source'), width: 130, dataIndex: 'source' },
    {
      title: t('news.relatedInstruments'),
      width: 190,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 3, flexWrap: 'wrap' }}>
          {row.instrumentIds.length ? (
            row.instrumentIds.map((id) => {
              const ins = db.instruments.find((i) => i.id === id)
              return (
                <a key={id} className="qa-link qa-small" onClick={() => navigate(`/stocks/${id}`)}>
                  {ins?.symbol ?? id}
                </a>
              )
            })
          ) : (
            <span className="qa-dim qa-small">{t('news.noInstrument')}</span>
          )}
        </div>
      ),
    },
    {
      title: t('news.topics'),
      width: 130,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 3 }}>
          {row.topics.map((topicId) => {
            const topic = db.newsTopics.find((x) => x.id === topicId)
            return (
              <Tag key={topicId} bordered={false} className="qa-mini-tag">
                {topic ? (locale === 'zh-CN' ? topic.nameZh : topic.nameEn) : topicId}
              </Tag>
            )
          })}
        </div>
      ),
    },
    {
      title: t('news.sentiment'),
      align: 'right',
      width: 90,
      render: (_v, row) => (
        <span className={`qa-num ${row.sentiment >= 0 ? 'up' : 'down'}`}>{row.sentiment.toFixed(2)}</span>
      ),
    },
    {
      title: t('news.duplicateGroup'),
      width: 120,
      render: (_v, row) => (
        <span className="qa-small qa-dim">
          {row.dupGroup}
          {duplicateGroups.get(row.dupGroup)! > 1 ? ` ×${duplicateGroups.get(row.dupGroup)}` : ''}
        </span>
      ),
    },
    {
      title: t('news.publishedAt'),
      width: 110,
      render: (_v, row) => <span className="qa-small qa-dim">{timeAgo(row.publishedAt, locale)}</span>,
    },
    {
      title: t('common.actions'),
      width: 210,
      render: (_v, row) => (
        <div className="qa-flex" style={{ gap: 2 }} onClick={(e) => e.stopPropagation()}>
          {row.contentRestricted ? (
            <Tag color="orange" bordered={false}>{t('news.restricted')}</Tag>
          ) : (
            <Button size="small" type="link" href={row.url} target="_blank" rel="noreferrer" data-testid={`button-open-${row.id}`}>
              {t('news.openOriginal')}
            </Button>
          )}
          <Button
            size="small"
            type="link"
            icon={<RobotOutlined />}
            disabled={!canRun || row.instrumentIds.length === 0}
            onClick={() => navigate(`/ai-research/new?instruments=${row.instrumentIds.join(',')}&from=news`)}
            data-testid={`button-news-analysis-${row.id}`}
          >
            {t('news.toAnalysis')}
          </Button>
        </div>
      ),
    },
  ]

  return (
    <>
      <PageHeader
        title={t('news.title')}
        desc={t('news.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/news/topics')}>
            {t('news.topics')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <Panel title={t('news.feed')} flush extra={<span className="qa-dim qa-small">{rows.length} / {db.news.length}</span>}>
            <div style={{ padding: 10, borderBottom: '1px solid var(--qa-border)', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Input
                size="small"
                allowClear
                style={{ width: 220 }}
                placeholder={t('common.search')}
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                data-testid="input-news-search"
              />
              <Select
                size="small"
                style={{ width: 160 }}
                value={source}
                onChange={setSource}
                data-testid="select-news-source"
                options={[{ value: 'ALL', label: t('common.all') }, ...sources.map((s) => ({ value: s, label: s }))]}
              />
              <Select
                size="small"
                style={{ width: 200 }}
                value={instrument}
                onChange={setInstrument}
                data-testid="select-news-instrument"
                options={[{ value: 'ALL', label: t('common.all') }, ...db.instruments.map((i) => ({ value: i.id, label: `${locale === 'zh-CN' ? i.nameZh : i.nameEn} (${i.symbol})` }))]}
              />
              <span className="qa-dim qa-small" style={{ marginLeft: 'auto' }}>{t('news.freezeHint')}</span>
            </div>
            <DataTable rowKey="id" columns={columns} dataSource={rows} testId="table-news" pagination={{ pageSize: 12 }} scroll={{ x: 'max-content' }} />
          </Panel>
        )}
      </AsyncBoundary>
    </>
  )
}

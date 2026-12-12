import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Tag } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { RobotOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { useAppStore } from '@/store/app'
import type { NewsTopic } from '@/mock/types'
import { AsyncBoundary, FieldGrid, PageHeader, Panel, ReadOnlyAlert, usePageLoad, usePermission } from '@/components/common'
import { DataTable } from '@/components/table'
import { fmtDateTime, fmtPct } from '@/utils/format'

export default function NewsTopics() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const db = useAppStore((s) => s.db)
  const locale = useAppStore((s) => s.prefs.locale)
  const load = usePageLoad()
  const { canRun } = usePermission()
  const [activeId, setActiveId] = useState(db.newsTopics[0]?.id ?? '')
  const active = db.newsTopics.find((x) => x.id === activeId) ?? db.newsTopics[0]
  const articles = db.news.filter((n) => active?.articleIds.includes(n.id))

  const columns: ColumnsType<NewsTopic> = [
    {
      title: t('news.topic'),
      render: (_v, row) => (
        <a className="qa-link" onClick={() => setActiveId(row.id)}>
          {locale === 'zh-CN' ? row.nameZh : row.nameEn}
        </a>
      ),
    },
    {
      title: t('news.sentiment'),
      align: 'right',
      width: 100,
      render: (_v, row) => <span className={`qa-num ${row.sentiment >= 0 ? 'up' : 'down'}`}>{row.sentiment.toFixed(2)}</span>,
      sorter: (a, b) => a.sentiment - b.sentiment,
    },
    { title: t('news.sampleSize'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{row.sampleSize}</span> },
    { title: t('news.coverage'), align: 'right', width: 100, render: (_v, row) => <span className="qa-num">{fmtPct(row.coverage * 100, 1, false)}</span> },
    { title: t('news.modelVersion'), width: 180, render: (_v, row) => <span className="qa-text qa-small qa-dim">{row.modelVersion}</span> },
    { title: t('news.updatedAt'), width: 150, render: (_v, row) => <span className="qa-small qa-dim">{fmtDateTime(row.updatedAt, locale)}</span> },
  ]

  return (
    <>
      <PageHeader
        title={`${t('news.title')} · ${t('news.topics')}`}
        desc={t('news.desc')}
        actions={
          <Button size="small" onClick={() => navigate('/news')}>
            {t('news.feed')}
          </Button>
        }
      />
      <ReadOnlyAlert />
      <AsyncBoundary state={load}>
        {() => (
          <div className="qa-col">
            <Panel title={t('news.topics')} flush>
              <DataTable rowKey="id" columns={columns} dataSource={db.newsTopics} pagination={false} testId="table-news-topics" onRowClick={(row) => setActiveId(row.id)} />
            </Panel>

            {active ? (
              <div className="qa-grid-2">
                <Panel title={locale === 'zh-CN' ? active.nameZh : active.nameEn} extra={<Tag bordered={false}>{active.modelVersion}</Tag>}>
                  <FieldGrid
                    items={[
                      { label: t('news.sentiment'), value: <span className={`qa-mono ${active.sentiment >= 0 ? 'up' : 'down'}`}>{active.sentiment.toFixed(2)}</span> },
                      { label: t('news.sampleSize'), value: <span className="qa-mono">{active.sampleSize}</span> },
                      { label: t('news.coverage'), value: <span className="qa-mono">{fmtPct(active.coverage * 100, 1, false)}</span> },
                      { label: t('news.updatedAt'), value: <span className="qa-mono qa-small">{fmtDateTime(active.updatedAt, locale)}</span> },
                    ]}
                  />
                  <div className="qa-dim qa-small qa-mt12">{t('news.freezeHint')}</div>
                  <div className="qa-mt12">
                    <Button
                      size="small"
                      icon={<RobotOutlined />}
                      disabled={!canRun}
                      onClick={() => {
                        const ids = articles.flatMap((a) => a.instrumentIds)
                        navigate(`/ai-research/new?instruments=${Array.from(new Set(ids)).join(',')}&from=news`)
                      }}
                      data-testid="button-topic-analysis"
                    >
                      {t('news.toAnalysis')}
                    </Button>
                  </div>
                </Panel>

                <Panel title={`${t('news.articles')} · ${articles.length}`} flush>
                  {articles.map((a) => (
                    <div key={a.id} style={{ padding: '8px 12px', borderBottom: '1px solid var(--qa-border)' }}>
                      <div className="qa-small" style={{ fontWeight: 600 }}>
                        {locale === 'zh-CN' ? a.titleZh : a.titleEn}
                      </div>
                      <div className="qa-dim" style={{ fontSize: 10.5 }}>
                        {a.source} · {fmtDateTime(a.publishedAt, locale)} · {a.contentRestricted ? t('news.restricted') : t('news.openOriginal')}
                      </div>
                    </div>
                  ))}
                </Panel>
              </div>
            ) : null}
          </div>
        )}
      </AsyncBoundary>
    </>
  )
}

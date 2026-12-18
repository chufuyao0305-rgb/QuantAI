import { useState } from 'react'
import { Alert, Button, Space, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'

type NewsTopic = { instrument: string; total: number; positive: number; negative: number; mixed: number; unassessed: number }
type EventSummary = {
  by_event: { event_type: string; label_zh: string; label_en: string; count: number }[]
  by_sentiment: Record<string, number>
  high_impact_count: number
}
type ExtractedEvent = {
  id: string
  title: string
  source_id: string | null
  event_type: string
  event_label_zh: string
  event_label_en: string
  sentiment: string
  confidence: number
  impact_level: string
  is_announcement: boolean
  matched_keywords: string[]
}
type TopicArticle = {
  id: string
  content: { title: Record<string, string>; summary: Record<string, string>; rights: string }
  annotation: { label: string }
  sources: { source_id: string; canonical_uri: string; published_at: string }[]
}

function TopicArticles({ topic, cutoff }: { topic: NewsTopic; cutoff: string }) {
  const { t, i18n } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const language = i18n.language === 'en' ? 'en' : 'zh'
  const query = new URLSearchParams({ instrument: topic.instrument, as_of: cutoff, limit: '50' })
  const articles = useLoad<{ items: TopicArticle[] }>('news?' + query)
  const [events, setEvents] = useState<ExtractedEvent[] | null>(null)
  const [busy, setBusy] = useState(false)

  async function extractEvents() {
    setBusy(true)
    try {
      const res = await api<{ items: ExtractedEvent[] }>('news/extract-events', {
        instrument: topic.instrument,
        as_of: cutoff,
        limit: 50,
      })
      setEvents(res.items)
    } catch (reason) {
      if (reason === 'expired') onExpired()
    } finally {
      setBusy(false)
    }
  }

  const eventMap = new Map((events ?? []).map((e) => [e.id, e]))

  return (
    <Panel
      title={topic.instrument}
      testId="news-topic-detail"
      extra={
        <Button size="small" type="primary" loading={busy} onClick={() => void extractEvents()} data-testid="extract-news-events">
          {language === 'en' ? 'Extract Announcement Events' : '公告/舆情事件抽取'}
        </Button>
      }
    >
      <KpiRow>
        <KpiCard label={t('completion.total')} value={topic.total} />
        <KpiCard label={t('completion.positive')} value={topic.positive} />
        <KpiCard label={t('completion.negative')} value={topic.negative} />
      </KpiRow>
      <Loadable {...articles}>
        <Table<TopicArticle>
          size="small"
          rowKey="id"
          dataSource={articles.data?.items}
          columns={[
            {
              title: t('completion.article'),
              render: (_, row) => {
                const evt = eventMap.get(row.id)
                return (
                  <>
                    <strong>{row.content.title[language]}</strong>
                    <div className="qa-dim">{row.content.summary[language]}</div>
                    {evt && (
                      <Space size={4} wrap style={{ marginTop: 4 }}>
                        <Tag color={evt.impact_level === 'high' ? 'volcano' : 'blue'}>
                          {language === 'en' ? evt.event_label_en : evt.event_label_zh}
                        </Tag>
                        <Tag color={evt.sentiment === 'positive' ? 'success' : evt.sentiment === 'negative' ? 'error' : 'default'}>
                          {evt.sentiment} ({Math.round(evt.confidence * 100)}%)
                        </Tag>
                        {evt.matched_keywords.slice(0, 3).map((kw) => (
                          <Tag key={kw}>{kw}</Tag>
                        ))}
                      </Space>
                    )}
                  </>
                )
              },
            },
            { title: t('completion.label'), render: (_, row) => <Tag>{t('completion.' + row.annotation.label)}</Tag> },
            { title: t('completion.source'), render: (_, row) => row.sources[0]?.source_id ?? '—' },
            {
              title: t('completion.publishedAt'),
              render: (_, row) =>
                row.sources[0]?.published_at
                  ? new Date(row.sources[0].published_at).toLocaleString(language === 'en' ? 'en-US' : 'zh-CN', { hour12: false })
                  : '—',
            },
            {
              title: t('completion.originalLink'),
              render: (_, row) => {
                const uri = row.sources[0]?.canonical_uri
                return uri && /^https?:\/\//.test(uri) ? (
                  <a className="qa-link" href={uri} target="_blank" rel="noreferrer">
                    {t('completion.originalLink')}
                  </a>
                ) : (
                  <span className="qa-dim">{t('completion.noOriginalLink')}</span>
                )
              },
            },
          ]}
        />
      </Loadable>
    </Panel>
  )
}

export function NewsTopicsPage() {
  const { t: tn } = useTranslation('translation')
  const { t, i18n } = useTranslation('formal')
  const zh = i18n.language !== 'en'
  const topics = useLoad<{ items: NewsTopic[]; as_of: string; event_summary?: EventSummary | null }>('news/topics', 'news.manage')
  const [selected, setSelected] = useState('')
  const topic = topics.data?.items.find((item) => item.instrument === selected)
  const title = tn('nav.newsTopics')
  const evSummary = topics.data?.event_summary

  return (
    <FormalPage title={title} desc={t('desc.newsTopics')} status="live">
      <Guard perm="news.manage">
        <Alert type="info" showIcon message={t('completion.newsScope')} />
        {evSummary && evSummary.by_event.length > 0 && (
          <Panel title={zh ? '近期公告与舆情事件结构化分布' : 'Structured Announcement & News Event Distribution'} testId="news-event-summary">
            <Space size={6} wrap>
              <Tag color="volcano">
                {zh ? `高影响事件 ${evSummary.high_impact_count}` : `High Impact: ${evSummary.high_impact_count}`}
              </Tag>
              {evSummary.by_event.map((row) => (
                <Tag key={row.event_type} color="geekblue">
                  {(zh ? row.label_zh : row.label_en) + ' · ' + row.count}
                </Tag>
              ))}
            </Space>
          </Panel>
        )}
        <Panel title={title} testId="news-topic-list" extra={<Link to="/news">{tn('nav.news')}</Link>}>
          <Loadable {...topics}>
            <Table<NewsTopic>
              size="small"
              rowKey="instrument"
              dataSource={topics.data?.items}
              columns={[
                {
                  title: t('ui.marketSymbol'),
                  render: (_, row) => (
                    <Button type="link" onClick={() => setSelected(row.instrument)}>
                      {row.instrument}
                    </Button>
                  ),
                },
                ...(['total', 'positive', 'negative', 'mixed', 'unassessed'] as const).map((key) => ({
                  title: t('completion.' + key),
                  dataIndex: key,
                  sorter: (a: NewsTopic, b: NewsTopic) => a[key] - b[key],
                })),
              ]}
            />
          </Loadable>
        </Panel>
        {topic && topics.data && <TopicArticles key={topic.instrument} topic={topic} cutoff={topics.data.as_of} />}
      </Guard>
    </FormalPage>
  )
}

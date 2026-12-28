import { useEffect, useState } from 'react'
import { Alert, Button, Select, Space, Table, Tag, Tooltip } from 'antd'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { fmtCnTime, fmtTimeText } from '../shared'
import type { NewsArticle } from '../news/alerts-types'
import { CN_INSTRUMENT, impactColor, newsError, NewsTrendChart, SentimentTag, useSourceName } from '../news/news-shared'
import type { NewsInsights, NewsList } from '../news/news-shared'

type NewsTopic = {
  instrument: string
  name: string | null
  total: number
  positive: number
  negative: number
  mixed: number
  neutral: number
  unassessed: number
  high_impact: number
  last_24h: number
  heat: number | null
  sentiment_index: number
  latest_at: string | null
}
type EventSummary = {
  by_event: { event_type: string; count: number }[]
  by_sentiment: Record<string, number>
  high_impact_count: number
}
type Topics = { items: NewsTopic[]; as_of: string; days: number | null; event_summary?: EventSummary | null }

type StudyGroup = {
  key: string
  n: number
  t1_count: number
  t1_mean_excess: number | null
  t1_win_rate: number | null
  t5_count: number
  t5_mean_excess: number | null
  t5_win_rate: number | null
}
type StudyItem = {
  id: string
  title: string
  event_type: string
  label: string
  impact_level: string | null
  available_at: string
  session: string | null
  t1_return: number | null
  t1_excess: number | null
  t5_return: number | null
  t5_excess: number | null
}
type EventStudy = {
  items: StudyItem[]
  evaluated: number
  benchmark_available?: boolean
  by_event: StudyGroup[]
  by_label: StudyGroup[]
}

const WINDOWS = ['7', '30', '90', 'all']

function pct(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  const color = value > 0 ? '#cf1322' : value < 0 ? '#389e0d' : undefined
  return <span style={{ color }}>{(value > 0 ? '+' : '') + value.toFixed(2) + '%'}</span>
}

function heatTag(heat: number | null) {
  if (heat === null) return <span className="qa-dim">—</span>
  return <Tag color={heat >= 2 ? 'volcano' : heat >= 1.2 ? 'orange' : undefined}>{heat.toFixed(1)}×</Tag>
}

function EventStudyPanel({ instrument }: { instrument: string }) {
  const { t } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const [study, setStudy] = useState<EventStudy | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function run() {
    setBusy(true)
    setError('')
    try {
      setStudy(await api<EventStudy>('news/event-study?instrument=' + encodeURIComponent(instrument)))
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(newsError(t, reason))
    } finally {
      setBusy(false)
    }
  }

  const groupColumns = (kind: 'event' | 'label') => [
    {
      title: t('news.studyGroup'),
      render: (_: unknown, g: StudyGroup) => (kind === 'event' ? t('news.event.' + g.key) : <SentimentTag label={g.key} />),
    },
    { title: t('news.studyN'), dataIndex: 'n', width: 70 },
    { title: t('news.studyT1'), width: 110, render: (_: unknown, g: StudyGroup) => pct(g.t1_mean_excess) },
    { title: t('news.studyWin1'), width: 90, render: (_: unknown, g: StudyGroup) => (g.t1_win_rate === null ? '—' : g.t1_win_rate + '%') },
    { title: t('news.studyT5'), width: 110, render: (_: unknown, g: StudyGroup) => pct(g.t5_mean_excess) },
    { title: t('news.studyWin5'), width: 90, render: (_: unknown, g: StudyGroup) => (g.t5_win_rate === null ? '—' : g.t5_win_rate + '%') },
  ]

  return (
    <Panel
      title={t('news.study')}
      testId="news-event-study"
      extra={
        <Button size="small" type="primary" loading={busy} onClick={() => void run()}>
          {t('news.studyRun')}
        </Button>
      }
    >
      <div className="qa-dim qa-small" style={{ marginBottom: 8 }}>
        {t('news.studyHint')}
      </div>
      {error && <Alert type="warning" showIcon message={error} />}
      {study && (
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <span className="qa-small">{t('news.studyEvaluated', { n: study.evaluated, total: study.items.length })}</span>
          {study.benchmark_available === false && <Alert type="warning" showIcon message={t('news.studyNoBench')} />}
          <div className="formal-grid-2" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: 12 }}>
            <div>
              <strong className="qa-small">{t('news.studyByEvent')}</strong>
              <Table size="small" rowKey="key" pagination={false} dataSource={study.by_event} columns={groupColumns('event')} />
            </div>
            <div>
              <strong className="qa-small">{t('news.studyByLabel')}</strong>
              <Table size="small" rowKey="key" pagination={false} dataSource={study.by_label} columns={groupColumns('label')} />
            </div>
          </div>
          <Table<StudyItem>
            size="small"
            rowKey="id"
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            dataSource={study.items}
            columns={[
              { title: t('completion.article'), render: (_, r) => r.title },
              { title: t('news.filterEvent'), width: 130, render: (_, r) => t('news.event.' + r.event_type) },
              { title: t('news.filterLabel'), width: 100, render: (_, r) => <SentimentTag label={r.label} /> },
              { title: t('news.studySession'), width: 110, render: (_, r) => r.session ?? '—' },
              { title: t('news.studyEx1'), width: 95, render: (_, r) => pct(r.t1_excess ?? r.t1_return) },
              { title: t('news.studyEx5'), width: 95, render: (_, r) => pct(r.t5_excess ?? r.t5_return) },
            ]}
          />
        </Space>
      )}
    </Panel>
  )
}

function TopicDetail({ topic, cutoff }: { topic: NewsTopic; cutoff: string }) {
  const { t, i18n } = useTranslation('formal')
  const sourceName = useSourceName()
  const lang = i18n.language === 'en' ? 'en' : 'zh'
  const live = CN_INSTRUMENT.test(topic.instrument)
  const query = new URLSearchParams({ instrument: topic.instrument, as_of: cutoff, limit: '50' })
  const articles = useLoad<NewsList>('news?' + query)
  const insights = useLoad<NewsInsights>(live ? `news/insights?days=60&instrument=${encodeURIComponent(topic.instrument)}` : null)
  const title = topic.name ? `${topic.name} · ${topic.instrument}` : topic.instrument

  return (
    <>
      <Panel title={title} testId="news-topic-detail" extra={<Link to="/news">{t('news.feed')}</Link>}>
        <KpiRow>
          <KpiCard label={t('completion.total')} value={topic.total} />
          <KpiCard label={t('news.topic24h')} value={topic.last_24h} />
          <KpiCard label={t('news.topicHeat')} value={topic.heat === null ? '—' : topic.heat.toFixed(1) + '×'} foot={t('news.topicHeatHint')} />
          <KpiCard label={t('news.topicSentiment')} value={(topic.sentiment_index > 0 ? '+' : '') + topic.sentiment_index} foot={t('news.kpiSentimentFoot')} />
          <KpiCard label={t('news.topicHigh')} value={topic.high_impact} />
        </KpiRow>
        {live && insights.data && insights.data.total > 0 && (
          <div style={{ marginBottom: 12 }}>
            <strong className="qa-small">{t('news.topicTrend')}</strong>
            <NewsTrendChart series={insights.data.series} height={200} />
          </div>
        )}
        <Loadable {...articles}>
          <Table<NewsArticle>
            size="small"
            rowKey="id"
            pagination={{ pageSize: 10, hideOnSinglePage: true }}
            dataSource={articles.data?.items}
            columns={[
              {
                title: t('completion.article'),
                render: (_, row) => (
                  <>
                    <strong>{row.content.title[lang] || row.content.title.zh}</strong>
                    <div className="qa-dim qa-small">{row.content.summary[lang] || row.content.summary.zh}</div>
                    <Space size={4} wrap style={{ marginTop: 4 }}>
                      <SentimentTag label={row.annotation.label} score={row.annotation.score} />
                      {row.annotation.event_type && row.annotation.event_type !== 'general' && (
                        <Tag color="geekblue">{t('news.event.' + row.annotation.event_type)}</Tag>
                      )}
                      {row.annotation.impact_level === 'high' && <Tag color={impactColor('high')}>{t('news.impact.high')}</Tag>}
                      {articles.data?.reviews[row.id] && (
                        <Tag color="cyan">AI：{t('news.label.' + articles.data.reviews[row.id].sentiment)}</Tag>
                      )}
                    </Space>
                  </>
                ),
              },
              {
                title: t('completion.source'),
                width: 120,
                render: (_, row) => [...new Set(row.sources.map((s) => sourceName(s.source_id)))].join(' / '),
              },
              { title: t('completion.publishedAt'), width: 170, render: (_, row) => fmtCnTime(row.sources[0]?.published_at) },
              {
                title: t('completion.originalLink'),
                width: 90,
                render: (_, row) => {
                  const uri = row.sources.find((s) => /^https?:\/\//.test(s.canonical_uri))?.canonical_uri
                  return uri ? (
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
      {live && <EventStudyPanel instrument={topic.instrument} />}
    </>
  )
}

export function NewsTopicsPage() {
  const { t: tn } = useTranslation('translation')
  const { t } = useTranslation('formal')
  const [params, setParams] = useSearchParams()
  const [span, setSpan] = useState('30')
  const topics = useLoad<Topics>('news/topics' + (span === 'all' ? '' : '?days=' + span), 'news.manage')
  const selected = params.get('instrument') ?? ''
  const select = (instrument: string) => setParams(instrument ? { instrument } : {}, { replace: true })
  const topic = topics.data?.items.find((item) => item.instrument === selected)
  const title = tn('nav.newsTopics')
  const summary = topics.data?.event_summary

  useEffect(() => {
    if (selected && topics.data && !topic && span !== 'all') setSpan('all')
  }, [selected, topics.data, topic, span])

  return (
    <FormalPage title={title} desc={t('desc.newsTopics')} status="live">
      <Guard perm="news.manage">
        <Alert type="info" showIcon message={t('completion.newsScope')} style={{ marginBottom: 12 }} />
        {summary && summary.by_event.length > 0 && (
          <Panel title={t('news.filterEvent')} testId="news-event-summary">
            <Space size={6} wrap>
              <Tag color="volcano">
                {t('news.topicHigh')} {summary.high_impact_count}
              </Tag>
              {summary.by_event.map((row) => (
                <Tag key={row.event_type} color="geekblue">
                  {t('news.event.' + row.event_type)} · {row.count}
                </Tag>
              ))}
              {Object.entries(summary.by_sentiment).map(([label, count]) => (
                <Tag key={label}>
                  {t('news.label.' + label)} · {count}
                </Tag>
              ))}
            </Space>
          </Panel>
        )}
        <Panel
          title={title}
          testId="news-topic-list"
          extra={
            <Space>
              <Select
                size="small"
                style={{ width: 100 }}
                aria-label={t('news.window')}
                value={span}
                onChange={setSpan}
                options={WINDOWS.map((w) => ({ value: w, label: w === 'all' ? t('news.allTime') : t('news.days', { n: w }) }))}
              />
              <Link to="/news">{tn('nav.news')}</Link>
            </Space>
          }
        >
          <Loadable {...topics}>
            <Table<NewsTopic>
              size="small"
              rowKey="instrument"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={topics.data?.items}
              rowClassName={(row) => (row.instrument === selected ? 'ant-table-row-selected' : '')}
              columns={[
                {
                  title: t('news.topicInstrument'),
                  render: (_, row) => (
                    <Space size={4}>
                      <Button type="link" size="small" onClick={() => select(row.instrument)}>
                        {row.instrument}
                      </Button>
                      {row.name && <span>{row.name}</span>}
                    </Space>
                  ),
                },
                { title: t('completion.total'), dataIndex: 'total', width: 80, sorter: (a, b) => a.total - b.total },
                { title: t('news.topic24h'), dataIndex: 'last_24h', width: 95, sorter: (a, b) => a.last_24h - b.last_24h },
                {
                  title: (
                    <Tooltip title={t('news.topicHeatHint')}>
                      <span>{t('news.topicHeat')}</span>
                    </Tooltip>
                  ),
                  width: 80,
                  sorter: (a, b) => (a.heat ?? -1) - (b.heat ?? -1),
                  render: (_, row) => heatTag(row.heat),
                },
                {
                  title: t('news.topicSentiment'),
                  width: 100,
                  sorter: (a, b) => a.sentiment_index - b.sentiment_index,
                  render: (_, row) => (row.sentiment_index > 0 ? '+' : '') + row.sentiment_index,
                },
                { title: t('completion.positive'), dataIndex: 'positive', width: 70 },
                { title: t('completion.negative'), dataIndex: 'negative', width: 70 },
                { title: t('completion.neutral'), dataIndex: 'neutral', width: 70 },
                { title: t('news.topicHigh'), dataIndex: 'high_impact', width: 80, sorter: (a, b) => a.high_impact - b.high_impact },
                { title: t('news.topicLatest'), width: 150, render: (_, row) => <span className="qa-small">{fmtTimeText(row.latest_at)}</span> },
              ]}
            />
          </Loadable>
        </Panel>
        {topic && topics.data && <TopicDetail key={topic.instrument} topic={topic} cutoff={topics.data.as_of} />}
      </Guard>
    </FormalPage>
  )
}

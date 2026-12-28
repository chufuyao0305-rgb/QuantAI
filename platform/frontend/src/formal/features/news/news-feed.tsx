import { useEffect, useMemo, useState } from 'react'
import { Alert, Button, Descriptions, Drawer, Empty, Input, List, Segmented, Select, Space, Spin, Table, Tag } from 'antd'
import { RobotOutlined } from '@ant-design/icons'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useFormal } from '../../context'
import { Panel } from '../../kit'
import { fmtCnTime, fmtTimeText } from '../shared'
import type { NewsArticle } from './alerts-types'
import {
  CN_INSTRUMENT,
  impactColor,
  LIVE_SOURCES,
  NEWS_EVENT_TYPES,
  NEWS_IMPACTS,
  newsError,
  SENTIMENT_LABELS,
  SentimentTag,
  useSourceName,
} from './news-shared'
import type { NewsList, NewsReview } from './news-shared'

const PAGE = 30

type Filters = { source: string; label: string; event: string; impact: string; instrument: string; q: string }
const EMPTY: Filters = { source: '', label: '', event: '', impact: '', instrument: '', q: '' }

/** Accepts 600519, 600519.SH or CN:SH:600519; returns the canonical id or '' when not recognisable. */
export function canonicalInstrument(value: string): string {
  const v = value.trim().toUpperCase()
  if (!v) return ''
  if (CN_INSTRUMENT.test(v) || /^SYNTH_[0-3]$/.test(v)) return v
  const dotted = v.match(/^(\d{6})\.(SH|SZ|BJ)$/)
  if (dotted) return `CN:${dotted[2]}:${dotted[1]}`
  const digits = v.match(/^\d{6}$/)
  if (digits) {
    const exchange = /^(6|9)/.test(v) ? 'SH' : /^(4|8)/.test(v) ? 'BJ' : 'SZ'
    return `CN:${exchange}:${v}`
  }
  return ''
}

function query(filters: Filters, before?: string | null) {
  const params = new URLSearchParams({ limit: String(PAGE), public_only: 'true' })
  if (filters.source) params.set('source', filters.source)
  if (filters.label) params.set('label', filters.label)
  if (filters.event) params.set('event_type', filters.event)
  if (filters.impact) params.set('impact', filters.impact)
  if (filters.instrument) params.set('instrument', filters.instrument)
  if (filters.q) params.set('q', filters.q)
  if (before) params.set('before', before)
  return 'news?' + params
}

function firstAvailable(n: NewsArticle) {
  return n.sources.map((s) => s.available_at).sort()[0]
}

function InstrumentTags({ instruments, names }: { instruments: string[]; names: Record<string, string> }) {
  if (!instruments.length) return null
  return (
    <>
      {instruments.slice(0, 6).map((code) => (
        <Link key={code} to={'/news/topics?instrument=' + encodeURIComponent(code)}>
          <Tag color="blue" style={{ cursor: 'pointer' }}>
            {names[code] ? `${names[code]} ${code.slice(-6)}` : code}
          </Tag>
        </Link>
      ))}
      {instruments.length > 6 && <Tag>+{instruments.length - 6}</Tag>}
    </>
  )
}

function ReviewBlock({ review }: { review: NewsReview }) {
  const { t } = useTranslation('formal')
  return (
    <div data-testid="news-ai-review">
      <Space size={4} wrap style={{ marginBottom: 6 }}>
        <SentimentTag label={review.sentiment} />
        <Tag color={impactColor(review.impact)}>{t('news.impact.' + review.impact)}</Tag>
        {review.agrees_with_rule !== null && (
          <Tag color={review.agrees_with_rule ? 'success' : 'warning'}>
            {t(review.agrees_with_rule ? 'news.aiAgrees' : 'news.aiDisagrees')}
          </Tag>
        )}
        {review.cost_cny && <span className="qa-dim qa-small">{t('news.aiCost', { cost: review.cost_cny })}</span>}
      </Space>
      <div>{review.summary}</div>
      {review.rationale && (
        <div className="qa-small">
          <span className="qa-dim">{t('news.aiRationale')}：</span>
          {review.rationale}
        </div>
      )}
      {review.uncertainty && (
        <div className="qa-small">
          <span className="qa-dim">{t('news.aiUncertainty')}：</span>
          {review.uncertainty}
        </div>
      )}
      {review.affected.length > 0 && (
        <div className="qa-small">
          <span className="qa-dim">{t('news.aiAffected')}：</span>
          {review.affected.join('、')}
        </div>
      )}
      <div className="qa-dim qa-small">{t('news.aiDisclaimer')}</div>
    </div>
  )
}

export function NewsFeedPanel({ revision, onChanged }: { revision: number; onChanged?: () => void }) {
  const { t, i18n } = useTranslation('formal')
  const { api, onExpired } = useFormal()
  const sourceName = useSourceName()
  const lang = i18n.language === 'en' ? 'en' : 'zh'
  const [draft, setDraft] = useState<Filters>(EMPTY)
  const [filters, setFilters] = useState<Filters>(EMPTY)
  const [items, setItems] = useState<NewsArticle[]>([])
  const [names, setNames] = useState<Record<string, string>>({})
  const [reviews, setReviews] = useState<Record<string, NewsReview>>({})
  const [cursor, setCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [open, setOpen] = useState<NewsArticle | null>(null)
  const [reviewing, setReviewing] = useState('')
  const [reviewError, setReviewError] = useState<{ id: string; text: string } | null>(null)

  useEffect(() => {
    let stale = false
    setLoading(true)
    setError('')
    api<NewsList>(query(filters))
      .then((data) => {
        if (stale) return
        setItems(data.items)
        setNames(data.names)
        setReviews(data.reviews)
        setCursor(data.next_cursor)
        setLoading(false)
      })
      .catch((reason) => {
        if (stale) return
        if (reason === 'expired') return onExpired()
        setError(newsError(t, reason))
        setLoading(false)
      })
    return () => {
      stale = true
    }
  }, [api, onExpired, filters, revision, t])

  async function more() {
    if (!cursor) return
    setLoading(true)
    try {
      const data = await api<NewsList>(query(filters, cursor))
      setItems((current) => [...current, ...data.items.filter((n) => !current.some((c) => c.id === n.id))])
      setNames((current) => ({ ...current, ...data.names }))
      setReviews((current) => ({ ...current, ...data.reviews }))
      setCursor(data.next_cursor)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(newsError(t, reason))
    } finally {
      setLoading(false)
    }
  }

  async function review(n: NewsArticle) {
    setReviewing(n.id)
    setReviewError(null)
    try {
      const result = await api<NewsReview>(`news/${n.id}/ai-review`, {})
      setReviews((current) => ({ ...current, [n.id]: result }))
      onChanged?.()
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setReviewError({ id: n.id, text: newsError(t, reason) })
    } finally {
      setReviewing('')
    }
  }

  const instrumentValid = !draft.instrument || canonicalInstrument(draft.instrument) !== ''
  const apply = () => setFilters({ ...draft, instrument: canonicalInstrument(draft.instrument), q: draft.q.trim() })
  const tabs = useMemo(
    () => [{ value: '', label: t('news.tabAll') }, ...LIVE_SOURCES.map((s) => ({ value: s, label: sourceName(s) }))],
    [t, sourceName],
  )

  const reviewButton = (n: NewsArticle) => (
    <Button
      size="small"
      icon={<RobotOutlined />}
      loading={reviewing === n.id}
      disabled={reviewing !== '' && reviewing !== n.id}
      onClick={() => void review(n)}
    >
      {t('news.aiReview')}
    </Button>
  )

  return (
    <Panel title={t('news.feed')} testId="news-feed-panel">
      <Space direction="vertical" size={8} style={{ width: '100%', marginBottom: 8 }}>
        <Segmented
          value={filters.source}
          options={tabs}
          onChange={(value) => {
            const source = String(value)
            setDraft((d) => ({ ...d, source }))
            setFilters((f) => ({ ...f, source }))
          }}
        />
        <div className="formal-toolbar">
          <Select
            style={{ width: 120 }}
            aria-label={t('news.filterLabel')}
            value={draft.label}
            onChange={(label) => setDraft((d) => ({ ...d, label }))}
            options={[{ value: '', label: t('news.filterLabel') }, ...SENTIMENT_LABELS.map((l) => ({ value: l, label: t('news.label.' + l) }))]}
          />
          <Select
            style={{ width: 160 }}
            aria-label={t('news.filterEvent')}
            value={draft.event}
            onChange={(event) => setDraft((d) => ({ ...d, event }))}
            options={[{ value: '', label: t('news.filterEvent') }, ...NEWS_EVENT_TYPES.map((e) => ({ value: e, label: t('news.event.' + e) }))]}
          />
          <Select
            style={{ width: 110 }}
            aria-label={t('news.filterImpact')}
            value={draft.impact}
            onChange={(impact) => setDraft((d) => ({ ...d, impact }))}
            options={[{ value: '', label: t('news.filterImpact') }, ...NEWS_IMPACTS.map((i) => ({ value: i, label: t('news.impact.' + i) }))]}
          />
          <Input
            style={{ width: 150 }}
            aria-label={t('news.filterInstrument')}
            placeholder={t('news.filterInstrument')}
            value={draft.instrument}
            status={instrumentValid ? undefined : 'error'}
            onChange={(e) => setDraft((d) => ({ ...d, instrument: e.target.value }))}
            onPressEnter={() => instrumentValid && apply()}
          />
          <Input
            style={{ width: 180 }}
            aria-label={t('news.filterKeyword')}
            placeholder={t('news.filterKeyword')}
            maxLength={40}
            value={draft.q}
            onChange={(e) => setDraft((d) => ({ ...d, q: e.target.value }))}
            onPressEnter={() => instrumentValid && apply()}
          />
          <Button type="primary" disabled={!instrumentValid} onClick={apply}>
            {t('news.search')}
          </Button>
          <Button
            onClick={() => {
              setDraft(EMPTY)
              setFilters(EMPTY)
            }}
          >
            {t('news.reset')}
          </Button>
        </div>
      </Space>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 8 }} />}
      <Spin spinning={loading}>
        <List
          dataSource={items}
          locale={{ emptyText: <Empty description={t('news.empty')} /> }}
          renderItem={(n) => {
            const sources = [...new Set(n.sources.map((s) => s.source_id))]
            const link = n.sources.find((s) => /^https?:\/\//.test(s.canonical_uri))?.canonical_uri
            const a = n.annotation
            const saved = reviews[n.id]
            return (
              <List.Item
                key={n.id}
                className="formal-news-item"
                actions={[
                  <a key="detail" className="qa-link" onClick={() => setOpen(n)}>
                    {t('news.detail')}
                  </a>,
                  ...(saved ? [] : [reviewButton(n)]),
                ]}
              >
                <div style={{ minWidth: 0, width: '100%' }}>
                  <Space size={6} wrap className="qa-small">
                    <span className="qa-mono qa-dim">{fmtTimeText(firstAvailable(n))}</span>
                    {sources.map((s) => (
                      <Tag key={s} bordered={false}>
                        {sourceName(s)}
                      </Tag>
                    ))}
                    {sources.length > 1 && <Tag color="purple">{t('news.multiSource', { n: sources.length })}</Tag>}
                  </Space>
                  <div style={{ margin: '4px 0' }}>
                    {link ? (
                      <a href={link} target="_blank" rel="noreferrer" className="qa-link">
                        <strong>{n.content.title[lang] || n.content.title.zh}</strong>
                      </a>
                    ) : (
                      <strong>{n.content.title[lang] || n.content.title.zh}</strong>
                    )}
                  </div>
                  {n.content.summary[lang] && n.content.summary[lang] !== n.content.title[lang] && (
                    <div className="qa-dim qa-small" style={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>
                      {n.content.summary[lang]}
                    </div>
                  )}
                  <Space size={4} wrap style={{ marginTop: 4 }}>
                    <SentimentTag label={a.label} score={a.score} />
                    {a.event_type && a.event_type !== 'general' && <Tag color="geekblue">{t('news.event.' + a.event_type)}</Tag>}
                    {a.impact_level === 'high' && <Tag color={impactColor('high')}>{t('news.impact.high')}</Tag>}
                    <InstrumentTags instruments={n.content.instruments} names={names} />
                    {saved && (
                      <Tag icon={<RobotOutlined />} color="cyan" style={{ cursor: 'pointer' }} onClick={() => setOpen(n)}>
                        AI：{t('news.label.' + saved.sentiment)} · {t('news.impact.' + saved.impact)}
                      </Tag>
                    )}
                  </Space>
                  {reviewError?.id === n.id && <Alert type="warning" showIcon message={reviewError.text} style={{ marginTop: 6 }} />}
                </div>
              </List.Item>
            )
          }}
        />
      </Spin>
      {cursor && (
        <div style={{ textAlign: 'center', marginTop: 8 }}>
          <Button disabled={loading} onClick={() => void more()}>
            {t('news.more')}
          </Button>
        </div>
      )}
      <Drawer width={640} title={t('news.detailTitle')} open={open !== null} onClose={() => setOpen(null)} destroyOnClose>
        {open && (
          <Space direction="vertical" size={12} style={{ width: '100%' }}>
            <div>
              <h3 style={{ marginTop: 0 }}>{open.content.title[lang] || open.content.title.zh}</h3>
              <div>{open.content.summary[lang] || open.content.summary.zh}</div>
            </div>
            <Descriptions size="small" column={1} bordered>
              <Descriptions.Item label={t('news.filterLabel')}>
                <SentimentTag label={open.annotation.label} score={open.annotation.score} />
                <span className="qa-dim qa-small">{open.annotation.algorithm}</span>
              </Descriptions.Item>
              {open.annotation.event_type && (
                <Descriptions.Item label={t('news.filterEvent')}>
                  {t('news.event.' + open.annotation.event_type)}
                  {open.annotation.impact_level && (
                    <Tag color={impactColor(open.annotation.impact_level)} style={{ marginLeft: 8 }}>
                      {t('news.impact.' + open.annotation.impact_level)}
                    </Tag>
                  )}
                </Descriptions.Item>
              )}
              <Descriptions.Item label={t('news.terms')}>{open.annotation.matched_terms.join('、') || '—'}</Descriptions.Item>
              {open.annotation.event_terms && (
                <Descriptions.Item label={t('news.eventTerms')}>{open.annotation.event_terms.join('、') || '—'}</Descriptions.Item>
              )}
              {open.annotation.negated_terms && open.annotation.negated_terms.length > 0 && (
                <Descriptions.Item label={t('news.negated')}>{open.annotation.negated_terms.join('、')}</Descriptions.Item>
              )}
              <Descriptions.Item label={t('news.topicInstrument')}>
                <InstrumentTags instruments={open.content.instruments} names={names} />
                {!open.content.instruments.length && '—'}
              </Descriptions.Item>
            </Descriptions>
            <Table
              size="small"
              rowKey="id"
              pagination={false}
              dataSource={open.sources}
              columns={[
                { title: t('news.colSource'), render: (_, s) => sourceName(s.source_id) },
                { title: t('news.colPublished'), render: (_, s) => fmtCnTime(s.published_at) },
                { title: t('news.colAvailable'), render: (_, s) => fmtCnTime(s.available_at) },
                { title: t('news.colRetrieved'), render: (_, s) => fmtCnTime(s.retrieved_at) },
                {
                  title: t('news.original'),
                  render: (_, s) =>
                    /^https?:\/\//.test(s.canonical_uri) ? (
                      <a className="qa-link" href={s.canonical_uri} target="_blank" rel="noreferrer">
                        {t('news.original')}
                      </a>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
            {open.content.origin === 'public_scraped' && <Alert type="info" showIcon message={t('news.scope')} />}
            <Panel title={t('news.aiTitle')}>
              {reviews[open.id] ? (
                <ReviewBlock review={reviews[open.id]} />
              ) : (
                <Space direction="vertical">
                  {reviewButton(open)}
                  {reviewError?.id === open.id && <Alert type="warning" showIcon message={reviewError.text} />}
                </Space>
              )}
            </Panel>
          </Space>
        )}
      </Drawer>
    </Panel>
  )
}

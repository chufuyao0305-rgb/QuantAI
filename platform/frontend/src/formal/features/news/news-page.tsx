import { useCallback, useEffect, useRef, useState } from 'react'
import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Segmented } from 'antd'
import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'
import { term } from '../shared'
import { useAlertsController } from './alerts-controller'
import { AlertsModals } from './alerts-modals'
import { NewsCollectionPanel } from './news-collection'
import { NewsFeedPanel } from './news-feed'
import { NewsPanel } from './news-panel'
import type { NewsInsights } from './news-shared'
import { NewsTrendChart } from './news-shared'

const WINDOWS = [7, 30, 90]

function signed(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return value > 0 ? '+' + value : String(value)
}

function NewsOverview({ revision }: { revision: number }) {
  const { t } = useTranslation('formal')
  const [days, setDays] = useState(30)
  const insights = useLoad<NewsInsights>(`news/insights?days=${days}`, 'news.manage')
  const { reload } = insights
  const first = useRef(true)
  useEffect(() => {
    if (first.current) first.current = false
    else reload()
  }, [revision])
  const today = insights.data?.series[insights.data.series.length - 1]
  return (
    <>
      <KpiRow>
        <KpiCard
          label={t('news.kpiDay')}
          value={today?.total ?? '—'}
          foot={insights.data ? t('news.windowTotal', { n: insights.data.days, total: insights.data.total }) : undefined}
          testId="news-day-kpi"
        />
        <KpiCard label={t('news.kpiHigh')} value={today?.high_impact ?? '—'} />
        <KpiCard label={t('news.kpiSentiment')} value={signed(today?.sentiment_index)} foot={t('news.kpiSentimentFoot')} />
        <KpiCard label={t('news.kpiMulti')} value={insights.data?.multi_source_items ?? '—'} />
      </KpiRow>
      <Panel
        title={t('news.trend')}
        testId="news-trend-panel"
        extra={
          <Segmented
            size="small"
            aria-label={t('news.window')}
            value={days}
            onChange={(value) => setDays(Number(value))}
            options={WINDOWS.map((n) => ({ value: n, label: t('news.days', { n }) }))}
          />
        }
      >
        <Loadable {...insights}>{insights.data && <NewsTrendChart series={insights.data.series} />}</Loadable>
      </Panel>
    </>
  )
}

function ReplaySection() {
  const ctrl = useAlertsController('news')
  const { t, tf, busy, error, article, refreshNow } = ctrl
  return (
    <>
      <div className="formal-toolbar" style={{ justifyContent: 'space-between', margin: '16px 0 8px' }}>
        <strong>{tf('news.replay')}</strong>
        <Button size="small" icon={<ReloadOutlined />} disabled={busy} onClick={refreshNow}>
          {tf('alerts.refresh')}
        </Button>
      </div>
      <Alert type="warning" showIcon message={tf('news.replayHint')} description={t('m4cHint')} style={{ marginBottom: 8 }} />
      {error && !article && <Alert type="error" showIcon message={term(t, error)} />}
      <NewsPanel ctrl={ctrl} />
      <AlertsModals ctrl={ctrl} />
    </>
  )
}

function NewsContent() {
  const { t } = useTranslation('formal')
  const [revision, setRevision] = useState(0)
  const bump = useCallback(() => setRevision((n) => n + 1), [])
  return (
    <>
      <Alert type="info" showIcon message={t('news.scope')} style={{ marginBottom: 12 }} />
      <NewsOverview revision={revision} />
      <NewsCollectionPanel onCollected={bump} />
      <NewsFeedPanel revision={revision} />
      <ReplaySection />
    </>
  )
}

export function NewsPage() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  return (
    <FormalPage title={tn('nav.news')} desc={tf('desc.news')} status="live">
      <Guard perm="news.manage">
        <NewsContent />
      </Guard>
    </FormalPage>
  )
}

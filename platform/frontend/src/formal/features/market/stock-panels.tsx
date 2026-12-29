import { useTranslation } from 'react-i18next'
import { useLoad, Panel, Loadable } from '../../kit'
import i18n from '../../i18n'
import { Button, Alert, Spin, Descriptions, Table, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { ReportItem, fmtCnTime, short } from '../shared'
import { SentimentTag } from '../news/news-shared'

function useLabels() {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t } = useTranslation()
  return { tn, tf, t }
}

type FundamentalItem = {
  kind: string
  report_period: string | null
  disclosed_at: string | null
  disclosure_basis: 'plrq' | 'eastmoney_notice_date' | 'no_disclosure_date'
  roe?: number | null
  revenue_yoy?: number | null
  net_profit_yoy?: number | null
  debt_to_assets?: number | null
}

type FundamentalResponse = {
  instrument_id: string
  research_key: string | null
  reason: string | null
  dataset: { id: string; source_id: string | null; start_date: string | null; end_date: string | null; restrictions: string[] } | null
  items: FundamentalItem[]
}

export function StockFundamentals({ instrumentId, ready }: { instrumentId: string; ready: boolean }) {
  const { tf, t } = useLabels()
  const data = useLoad<FundamentalResponse>(ready ? 'instruments/' + instrumentId + '/fundamental-disclosures' : null)
  const response = data.data
  const errorText = data.error === 'forbidden' ? tf('ui.fundForbidden')
    : data.error === 'PIT_DATASET_CHANGED' ? tf('ui.fundChanged') : tf('ui.fundUnavailable')
  return <Panel title={tf('ui.fundTitle')} testId="stock-fundamentals"
    extra={<Button size="small" icon={<ReloadOutlined />} loading={data.loading} onClick={data.reload}>{t('reload')}</Button>}>
    <p className="qa-dim formal-note">{tf('ui.fundHint')}</p>
    {data.error && <Alert type="warning" showIcon message={errorText} />}
    {!data.error && !response && data.loading && <div className="formal-loading"><Spin /></div>}
    {response && <>
      {response.reason && <Alert type="info" showIcon message={tf('ui.fundReason.' + response.reason)} />}
      {response.dataset && <Descriptions size="small" column={2} bordered className="qa-mt12">
        <Descriptions.Item label={tf('ui.fundSource')}>{response.dataset.source_id}</Descriptions.Item>
        <Descriptions.Item label={tf('ui.fundWindow')}>
          <span className="qa-mono">{response.dataset.start_date ?? '—'} – {response.dataset.end_date ?? '—'}</span>
        </Descriptions.Item>
        <Descriptions.Item label={tf('ui.fundDatasetId')}><span className="qa-mono">{short(response.dataset.id, 24)}</span></Descriptions.Item>
        <Descriptions.Item label={tf('ui.fundRestrictions')}>{response.dataset.restrictions.join(' · ') || '—'}</Descriptions.Item>
      </Descriptions>}
      {response.items.length > 0 && <Table<FundamentalItem> className="qa-mt12" size="small" rowKey={(row) => row.kind + row.report_period + row.disclosed_at}
        pagination={false} dataSource={response.items} columns={[
          { title: tf('ui.fundColKind'), render: (_, row) => tf('ui.fundKind.' + row.kind) },
          { title: tf('ui.fundColPeriod'), dataIndex: 'report_period', render: (value: string | null) => value ?? '—' },
          { title: tf('ui.fundColDisclosed'), dataIndex: 'disclosed_at', render: (value: string | null) => value ?? '—' },
          { title: tf('ui.fundColBasis'), dataIndex: 'disclosure_basis',
            render: (value: string) =>
              value === 'eastmoney_notice_date' ? tf('ui.fundBasisEastmoney')
              : value === 'plrq' ? tf('ui.fundBasisPlrq')
              : tf('ui.fundBasisNone') },
          ...(response.items.some((r) => r.roe != null || r.net_profit_yoy != null) ? [
            { title: 'ROE', dataIndex: 'roe', align: 'right' as const,
              render: (v: number | null | undefined) => v == null ? '—' : `${(v * 100).toFixed(2)}%` },
            { title: i18n.language === 'en' ? 'Rev YoY' : '营收同比', dataIndex: 'revenue_yoy', align: 'right' as const,
              render: (v: number | null | undefined) => v == null ? '—' : `${(v * 100).toFixed(1)}%` },
            { title: i18n.language === 'en' ? 'NP YoY' : '净利同比', dataIndex: 'net_profit_yoy', align: 'right' as const,
              render: (v: number | null | undefined) => v == null ? '—' : `${(v * 100).toFixed(1)}%` },
          ] : []),
        ]} />}
    </>}
  </Panel>
}

type StockArticle = {
  id: string
  content: { title: Record<string, string>; summary: Record<string, string>; provider?: string; origin?: string }
  annotation: { label: string; score?: number; event_type?: string; impact_level?: string }
  sources: { source_id: string; canonical_uri: string; available_at: string }[]
}

export function StockNews({ researchKey, ready }: { researchKey: string | null; ready: boolean }) {
  const { tn, tf, t } = useLabels()
  const language = i18n.language === 'en' ? 'en' : 'zh'
  const query = researchKey ? new URLSearchParams({ instrument: researchKey, limit: '20' }) : null
  const news = useLoad<{ items: StockArticle[]; as_of: string; synthetic: boolean }>(
    ready && query ? 'news?' + query : null)
  if (!ready) return null
  if (!researchKey) return <Alert type="info" showIcon message={tf('ui.newsNonCn')} />
  return <Panel title={tf('ui.newsTitle')} testId="stock-news"
    extra={<Link to={'/news/topics?instrument=' + encodeURIComponent(researchKey)}>{tn('nav.newsTopics')}</Link>}>
    <Loadable {...news}>
      {news.data && <>
        <p className="qa-dim formal-note">
          {tf('ui.newsScope').replace('{{key}}', researchKey).replace('{{asOf}}', news.data.as_of)}
          {news.data.synthetic && ' · ' + tf('ui.newsSynthetic')}
        </p>
        {news.data.items.length === 0
          ? <Alert type="info" showIcon message={tf('ui.newsEmpty')} />
          : <Table<StockArticle> className="qa-table" size="small" rowKey="id" pagination={false} dataSource={news.data.items} columns={[
            { title: t('completion.article'), render: (_, row) => {
              const uri = row.sources.find((s) => /^https?:\/\//.test(s.canonical_uri))?.canonical_uri
              const title = row.content.title[language] ?? row.content.title.zh
              return <>
                {uri ? <a className="qa-link" href={uri} target="_blank" rel="noreferrer"><strong>{title}</strong></a> : <strong>{title}</strong>}
                <div className="qa-dim">{row.content.summary[language] ?? row.content.summary.zh}</div>
              </>
            } },
            { title: t('completion.label'), width: 150, render: (_, row) => <>
              <SentimentTag label={row.annotation.label} score={row.annotation.score} />
              {row.annotation.event_type && row.annotation.event_type !== 'general' && <Tag color="geekblue">{t('news.event.' + row.annotation.event_type)}</Tag>}
            </> },
            { title: tf('ui.newsColProvider'), width: 90, render: (_, row) => row.content.provider ?? '—' },
            { title: t('news.colAvailable'), width: 150, render: (_, row) => fmtCnTime(row.sources.map((s) => s.available_at).sort()[0]) },
          ]} />}
      </>}
    </Loadable>
  </Panel>
}

export function StockReports({ instrumentId }: { instrumentId: string }) {
  const { tn, tf } = useLabels()
  const reports = useLoad<{ items: ReportItem[] }>('reports?instrument_id=' + encodeURIComponent(instrumentId))
  return <Panel title={tf('ui.stockReportsTitle')} testId="stock-reports">
    <p className="qa-dim formal-note">{tf('ui.reportsScope')}</p>
    <Loadable {...reports}>
      <Table<ReportItem> size="small" rowKey="id" dataSource={reports.data?.items}
        locale={{ emptyText: tf('ui.reportsEmpty') }} columns={[
          { title: tf('ui.id'), render: (_, report) => <Link to={'/reports/' + report.id}>{short(report.id)}</Link> },
          { title: tn('common.createdAt'), dataIndex: 'created_at', width: 170, render: (v: string) => fmtCnTime(v) },
        ]} />
    </Loadable>
  </Panel>
}

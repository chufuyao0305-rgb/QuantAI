import { Button, Input, Select, Spin, Table, Tag } from 'antd'
import { Panel } from '../../kit'
import { term } from '../shared'
import { AlertsController } from './alerts-controller'
import {
  isPendingStatus,
  NEWS_INSTRUMENTS,
  NEWS_LABELS,
  NEWS_SOURCES,
  NewsArticle,
  newsLabelKey,
} from './alerts-types'

type Props = { ctrl: AlertsController }

export function NewsPanel({ ctrl }: Props) {
  const {
    t,
    tf,
    lang,
    busy,
    error,
    loaded,
    fixture,
    setFixture,
    newsSource,
    setNewsSource,
    newsCode,
    setNewsCode,
    importTask,
    asOf,
    setAsOf,
    symbolFilter,
    setSymbolFilter,
    labelFilter,
    setLabelFilter,
    articles,
    newsCursor,
    perStock,
    codeValid,
    date,
    importNews,
    cancel,
    applyAsOfFilter,
    loadMoreNews,
    openNews,
  } = ctrl

  return (
    <Panel
      title={t('m4cNews')}
      flush
      testId="news-panel"
      extra={
        newsCursor ? (
          <Button size="small" disabled={busy} onClick={loadMoreNews}>
            {t('m4cMore')}
          </Button>
        ) : null
      }
    >
      <div className="formal-inner-toolbar">
        <div className="formal-toolbar">
          <Select
            style={{ width: 170 }}
            aria-label={t('m4cSourceKind')}
            disabled={busy}
            value={newsSource}
            onChange={setNewsSource}
            options={NEWS_SOURCES.map((s) => ({ value: s, label: t('m4c_src_' + s) }))}
          />
          {newsSource === 'fixture' && (
            <Select
              style={{ width: 210 }}
              aria-label={t('m4cFixture')}
              disabled={busy}
              value={fixture}
              onChange={setFixture}
              options={[
                { value: 'synthetic-news-v1', label: 'synthetic-news-v1' },
                { value: 'synthetic-news-v2', label: 'synthetic-news-v2' },
              ]}
            />
          )}
          {perStock && (
            <Input
              style={{ width: 150 }}
              aria-label={t('m4cCode')}
              placeholder="600519.SH"
              disabled={busy}
              value={newsCode}
              status={newsCode && !codeValid ? 'error' : undefined}
              onChange={(e) => setNewsCode(e.target.value.trim().toUpperCase())}
            />
          )}
          <Button disabled={busy || (perStock && !codeValid)} onClick={() => void importNews()}>
            {t(newsSource === 'fixture' ? 'm4cImport' : 'm4cImportPublic')}
          </Button>
          <span className="qa-dim formal-note">{t('m4cImportStatus')}</span>
          {importTask && (
            <>
              <span className="qa-mono qa-small">
                {importTask.id} · {term(t, importTask.status)}
              </span>
              {isPendingStatus(importTask.status) && (
                <Button size="small" disabled={busy} onClick={() => cancel(importTask.id)}>
                  {t('m4cCancel')}
                </Button>
              )}
            </>
          )}
          {newsSource !== 'fixture' && <span className="qa-dim formal-note">{t('m4cPublicNote')}</span>}
        </div>
        <div className="formal-toolbar">
          <span className="qa-dim formal-note">{t('m4cAsOf')}</span>
          <Input
            aria-label={t('m4cAsOf')}
            type="datetime-local"
            value={asOf}
            onChange={(e) => setAsOf(e.target.value)}
            style={{ width: 210 }}
          />
          <Button disabled={busy || !asOf} onClick={applyAsOfFilter}>
            {t('m4cFilter')}
          </Button>
          <Select
            style={{ width: 150 }}
            aria-label={t('m4cSymbol')}
            value={symbolFilter}
            onChange={setSymbolFilter}
            options={[
              { value: '', label: t('m4cAny') },
              ...[...new Set([...NEWS_INSTRUMENTS, ...articles.flatMap((a) => a.content.instruments)])].map((s) => ({
                value: s,
                label: s,
              })),
            ]}
          />
          <Select
            style={{ width: 190 }}
            aria-label={t('m4cLabel')}
            value={labelFilter}
            onChange={setLabelFilter}
            options={[
              { value: '', label: t('m4cAny') },
              ...NEWS_LABELS.map((l) => ({ value: l, label: t('m4c_label_' + l) })),
            ]}
          />
        </div>
      </div>
      {!loaded && !error && (
        <div className="formal-loading">
          <Spin />
        </div>
      )}
      {loaded && (
        <Table<NewsArticle>
          className="qa-table"
          rowKey="id"
          size="small"
          pagination={{ pageSize: 20, hideOnSinglePage: true }}
          dataSource={articles}
          locale={{ emptyText: t('m4cNoNews') }}
          columns={[
            {
              title: t('m4cNews'),
              dataIndex: 'id',
              render: (_v, n) => (
                <div>
                  <strong>{n.content.title[lang]}</strong>
                  <div className="qa-dim formal-note" style={{ margin: 0 }}>
                    {n.content.summary[lang]}
                  </div>
                </div>
              ),
            },
            {
              title: t('m4cAnnotation'),
              width: 170,
              render: (_v, n) => <Tag>{t(newsLabelKey(n))}</Tag>,
            },
            {
              title: t('m4cSymbol'),
              dataIndex: ['content', 'instruments'],
              width: 170,
              render: (v: string[]) => (v.length ? v.join(', ') : '—'),
            },
            {
              title: t('m4cPublished'),
              width: 180,
              render: (_v, n) => (n.sources[0] ? date(n.sources[0].published_at) : '—'),
            },
            {
              title: tf('ui.actions'),
              width: 150,
              render: (_v, n) => (
                <a className="qa-link" onClick={() => void openNews(n.id)}>
                  {t('m4cViewNews')}
                </a>
              ),
            },
          ]}
        />
      )}
    </Panel>
  )
}

import { Alert, Button, Descriptions, Modal, Table, Tag } from 'antd'
import { term } from '../shared'
import { AlertsController } from './alerts-controller'
import { isPublicNews, newsLabelKey } from './alerts-types'

type Props = { ctrl: AlertsController }

export function AlertsModals({ ctrl }: Props) {
  const {
    t,
    tf,
    lang,
    busy,
    error,
    article,
    setArticle,
    evaluation,
    setEvaluation,
    alert,
    setAlert,
    date,
    observationText,
    download,
    openAlert,
    openNews,
    retry,
    acknowledgeAlert,
    navigateToAccount,
  } = ctrl

  return (
    <>
      {article && (
        <Modal
          width={1000}
          open
          title={t('m4cViewNews')}
          onCancel={() => setArticle(undefined)}
          footer={<Button onClick={() => setArticle(undefined)}>{t('m4cClose')}</Button>}
        >
          {error && <Alert type="error" showIcon message={term(t, error)} />}
          <Alert type="warning" showIcon message={t('m4cHint')} />
          <h3 style={{ marginTop: 12 }}>{article.content.title[lang]}</h3>
          <p>{article.content.summary[lang]}</p>
          <p className="qa-dim formal-note">
            {article.content.body?.[lang] ?? t(isPublicNews(article) ? 'm4cPublicNote' : 'm4cSummaryOnly')}
          </p>
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item label={t('m4cAnnotation')}>
              {article.annotation.algorithm} · {t(newsLabelKey(article))}
            </Descriptions.Item>
            <Descriptions.Item label={t('m4cMatched')}>
              {article.annotation.matched_terms.join(', ') || '—'} / {article.annotation.coverage.matched_occurrences} /{' '}
              {article.annotation.coverage.token_count}
            </Descriptions.Item>
            <Descriptions.Item label="SHA-256">
              <span className="qa-mono qa-small">{article.sha256}</span>
            </Descriptions.Item>
          </Descriptions>
          <h4 className="formal-subhead">{t('m4cSources')}</h4>
          <Table
            className="qa-table"
            rowKey="id"
            size="small"
            pagination={false}
            dataSource={article.sources}
            columns={[
              {
                title: tf('ui.source'),
                dataIndex: 'source_id',
                render: (_v: string, s) => (
                  <div>
                    <strong>{s.source_id}</strong>
                    <div className="qa-mono qa-small qa-dim">
                      {s.canonical_uri.startsWith('https://') ? (
                        <a href={s.canonical_uri} target="_blank" rel="noopener noreferrer nofollow">
                          {s.canonical_uri}
                        </a>
                      ) : (
                        s.canonical_uri
                      )}
                    </div>
                  </div>
                ),
              },
              {
                title: t('m4cPublished'),
                width: 180,
                render: (_v: unknown, s) => date(s.published_at),
              },
              {
                title: t('m4cAvailable'),
                width: 180,
                render: (_v: unknown, s) => date(s.available_at),
              },
              {
                title: t('m4cRetrieved'),
                width: 180,
                render: (_v: unknown, s) => date(s.retrieved_at),
              },
            ]}
          />
          <div className="formal-row-actions">
            <Button
              size="small"
              disabled={busy}
              onClick={() => void download('news/' + article.id + '/export?as_of=' + encodeURIComponent(article.as_of))}
            >
              {t('m4cExport')}
            </Button>
          </div>
        </Modal>
      )}
      {evaluation && (
        <Modal
          width={1000}
          open
          title={t('m4cViewEval')}
          onCancel={() => setEvaluation(undefined)}
          footer={<Button onClick={() => setEvaluation(undefined)}>{t('m4cClose')}</Button>}
        >
          {error && <Alert type="error" showIcon message={term(t, error)} />}
          <p className="qa-dim formal-note">
            <span className="qa-mono qa-small">{evaluation.task_id}</span> · {term(t, evaluation.status)} ·{' '}
            {date(evaluation.as_of)}
          </p>
          {evaluation.result?.outcomes.map((o) => (
            <div key={o.rule_version_id} className="formal-rule-row">
              <span className="qa-mono qa-small">{o.rule_version_id}</span>
              <p className="qa-dim formal-note" style={{ margin: '4px 0' }}>
                {observationText(o.observation)}
              </p>
              <p style={{ margin: '4px 0' }}>
                {t('m4cDecision')}: <Tag>{term(t, 'm4c_' + o.decision)}</Tag>
              </p>
              {o.alert_id && (
                <Button size="small" onClick={() => void openAlert(o.alert_id!)}>
                  {t('m4cViewAlert')}
                </Button>
              )}
            </div>
          ))}
          <div className="formal-row-actions">
            <Button
              size="small"
              disabled={busy}
              onClick={() => void download('alert-evaluations/' + evaluation.task_id + '/export')}
            >
              {t('m4cExport')}
            </Button>
          </div>
        </Modal>
      )}
      {alert && (
        <Modal
          width={1050}
          open
          title={t('m4cViewAlert')}
          onCancel={() => setAlert(undefined)}
          footer={<Button onClick={() => setAlert(undefined)}>{t('m4cClose')}</Button>}
        >
          {error && <Alert type="error" showIcon message={term(t, error)} />}
          <Alert type="warning" showIcon message={t('m4cHint')} />
          <h3 style={{ marginTop: 12 }}>{alert.payload.rule_version.name}</h3>
          <p>{observationText(alert.payload.observation)}</p>
          <Descriptions column={2} size="small" bordered>
            <Descriptions.Item label={t('m4cObservedAt')}>{date(alert.payload.observed_at)}</Descriptions.Item>
            <Descriptions.Item label={t('m4cEvaluatedAt')}>{date(alert.payload.evaluated_at)}</Descriptions.Item>
            <Descriptions.Item label={t('m4cDelivery')}>
              {alert.delivery ? term(t, alert.delivery.status) : '—'} · {alert.delivery?.generation ?? '—'}
            </Descriptions.Item>
            <Descriptions.Item label="SHA-256">
              <span className="qa-mono qa-small">{alert.sha256}</span>
            </Descriptions.Item>
            <Descriptions.Item label={tf('ui.id')} span={2}>
              <span className="qa-mono qa-small">
                {alert.id} · {alert.payload.rule_version.id}
              </span>
            </Descriptions.Item>
          </Descriptions>
          <div className="formal-row-actions">
            <Button
              type="primary"
              disabled={busy || !!alert.acknowledged_at}
              onClick={() => acknowledgeAlert(alert.id)}
            >
              {alert.acknowledged_at ? t('m4cAcked') : t('m4cAck')}
            </Button>
            {alert.delivery?.can_retry && (
              <Button disabled={busy} onClick={() => void retry(alert)}>
                {t('m4cRetry')}
              </Button>
            )}
            <Button onClick={() => navigateToAccount(alert.payload.observation.source.account_id)}>
              {t('m4cSourceAccount')}
            </Button>
            {alert.payload.observation.source.items?.map((n) => (
              <Button
                key={n.id}
                onClick={() => {
                  const at = alert.payload.observation.source.as_of
                  setAlert(undefined)
                  void openNews(n.id, at)
                }}
              >
                {t('m4cSourceNews')} · {n.id.slice(0, 8)}
              </Button>
            ))}
          </div>
        </Modal>
      )}
    </>
  )
}

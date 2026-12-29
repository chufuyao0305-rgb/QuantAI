import { Alert, Button, Descriptions, Modal, Table } from 'antd'
import { term } from '../shared'
import { useCompareLabels } from './compare-controller'
import { Curves } from './compare-curves'
import type { CompareRef, CompareReport, Metric, StrategyVersion } from './compare-types'

type Props = {
  busy: boolean
  error: string
  report?: CompareReport
  onCloseReport: () => void
  detail: unknown
  onCloseDetail: () => void
  versionDetail?: StrategyVersion
  onCloseVersionDetail: () => void
  formatMetric: (m?: Metric) => string
  onOpenRun: (ref: CompareRef) => void
  onOpenVersion: (id: string) => void
  onDownloadReport: (id: string) => void
}

export function CompareModals({
  busy,
  error,
  report,
  onCloseReport,
  detail,
  onCloseDetail,
  versionDetail,
  onCloseVersionDetail,
  formatMetric,
  onOpenRun,
  onOpenVersion,
  onDownloadReport,
}: Props) {
  const { t, tf } = useCompareLabels()

  return (
    <>
      {report && (
        <Modal
          width={1180}
          open
          title={t('m3bReport')}
          onCancel={onCloseReport}
          footer={<Button onClick={onCloseReport}>{t('m3bClose')}</Button>}
        >
          <Alert type="info" showIcon message={tf('bt.compareHint')} />
          <p className="qa-dim formal-note" style={{ marginTop: 8 }}>
            {t('m3bShort')}
          </p>
          <Alert
            type={report.comparability.comparable ? 'info' : 'warning'}
            showIcon
            message={t(report.comparability.comparable ? 'm3bComparable' : 'm3bNotComparable')}
          />
          <h4 className="formal-subhead">{t('m3bDifferences')}</h4>
          {report.comparability.differences.map((d) => (
            <details key={d.field}>
              <summary>
                {t('m3bField_' + d.field)}: {term(t, d.reason)}
              </summary>
              <pre className="formal-pre">{JSON.stringify(d.values, null, 2)}</pre>
            </details>
          ))}
          <h4 className="formal-subhead">{t('m3bMetrics')}</h4>
          <Table
            className="qa-table"
            rowKey="metric"
            size="small"
            pagination={false}
            dataSource={[...new Set(report.members.flatMap((m) => Object.keys(m.metrics.values)))].map((key) => ({
              metric: key,
            }))}
            columns={[
              {
                title: t('m3bMetrics'),
                dataIndex: 'metric',
                width: 200,
                render: (v: string) => term(t, 'm3bMetric_' + v),
              },
              ...report.members.map((m) => ({
                title: `${m.manifest?.strategy?.name ?? m.run_id.slice(0, 8)} · ${m.run_id.slice(0, 6)}`,
                key: m.run_id,
                render: (_v: unknown, row: { metric: string }) => formatMetric(m.metrics.values[row.metric]),
              })),
            ]}
          />
          <h4 className="formal-subhead">{t('m3bEquity')}</h4>
          <Curves report={report} field="equity" label={t('m3bEquity')} initial={t('m3bInitial')} />
          <h4 className="formal-subhead">{t('m3bDrawdown')}</h4>
          <Curves report={report} field="drawdown" label={t('m3bDrawdown')} initial={t('m3bInitial')} />
          <h4 className="formal-subhead">{t('m3bSource')}</h4>
          {report.members.map((m) => (
            <div key={m.run_id} className="formal-row-actions" style={{ marginTop: 6 }}>
              <span className="qa-dim formal-note" style={{ margin: 0 }}>
                {t('m3bRunId')}: <span className="qa-mono qa-small">{m.run_id}</span> · {m.reproduced_from ?? '—'}
              </span>
              <span className="qa-mono qa-small">
                {t('m3bHash')}: {m.result_sha256}
              </span>
              <Button
                size="small"
                onClick={() => {
                  onCloseReport()
                  onOpenRun(m)
                }}
              >
                {t('m3bViewRun')}
              </Button>
              {m.strategy_version_id && (
                <Button
                  size="small"
                  onClick={() => {
                    onCloseReport()
                    onOpenVersion(m.strategy_version_id!)
                  }}
                >
                  {t('m3bViewVersion')}
                </Button>
              )}
              {m.reason && <span className="qa-dim formal-note">{term(t, m.reason)}</span>}
              {m.reason && m.original_metrics && (
                <details>
                  <summary>{t('m3bLegacyValues')}</summary>
                  <pre className="formal-pre">{JSON.stringify(m.original_metrics, null, 2)}</pre>
                </details>
              )}
            </div>
          ))}
          {error && <Alert type="error" showIcon message={term(t, error)} />}
          <div className="formal-row-actions">
            <Button disabled={busy} onClick={() => onDownloadReport(report.comparison_id)}>
              {t('m3bExport')}
            </Button>
          </div>
        </Modal>
      )}
      {detail !== undefined && (
        <Modal
          open
          width={900}
          title={t('m3bViewRun')}
          onCancel={onCloseDetail}
          footer={<Button onClick={onCloseDetail}>{t('m3bClose')}</Button>}
        >
          <Alert type="info" showIcon message={tf('bt.compareHint')} />
          <pre className="formal-pre" style={{ maxHeight: 500, marginTop: 10 }}>
            {JSON.stringify(detail, null, 2)}
          </pre>
        </Modal>
      )}
      {versionDetail && (
        <Modal
          open
          title={t('m3bViewVersion')}
          onCancel={onCloseVersionDetail}
          footer={<Button onClick={onCloseVersionDetail}>{t('m3bClose')}</Button>}
        >
          <Descriptions column={1} size="small" bordered>
            <Descriptions.Item label={t('m3bVersion')}>
              {versionDetail.config.name} · {versionDetail.ordinal}
            </Descriptions.Item>
            <Descriptions.Item label={t('m3bParent')}>
              <span className="qa-mono qa-small">{versionDetail.parent_version_id ?? '—'}</span>
            </Descriptions.Item>
            <Descriptions.Item label={t('m3bHash')}>
              <span className="qa-mono qa-small">{versionDetail.sha256}</span>
            </Descriptions.Item>
          </Descriptions>
          <pre className="formal-pre" style={{ marginTop: 10 }}>
            {JSON.stringify(versionDetail.config, null, 2)}
          </pre>
          {Boolean(versionDetail.config.provenance.prediction_id) && (
            <div className="formal-row-actions">
              <Button
                onClick={() => {
                  onCloseVersionDetail()
                  document.getElementById('ml-predictions')?.scrollIntoView({ behavior: 'smooth' })
                }}
              >
                {t('trainingPredictions')}
              </Button>
            </div>
          )}
        </Modal>
      )}
    </>
  )
}

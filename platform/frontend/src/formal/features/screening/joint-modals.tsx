import type { Dispatch, SetStateAction } from 'react'
import { Alert, Button, Checkbox, Descriptions, Modal, Space, Table, Tag } from 'antd'
import { KpiCard, KpiRow } from '../../kit'
import { fmtCnTime, term } from '../shared'
import { useJointLabels } from './joint-controller'
import { JointMapDetails } from './joint-mapping-panel'
import type { JointCandidate, JointDetail, JointDraft } from './joint-types'

type JointDetailModalProps = {
  view: JointDetail
  error: string
  busy: boolean
  selection: string[]
  setSelection: Dispatch<SetStateAction<string[]>>
  numeric: (value: number | null) => string
  reason: (code: string | null) => string
  onClose: () => void
  onCreateDraft: () => Promise<void>
  onDownload: (id: string) => Promise<void>
}

export function JointDetailModal({
  view,
  error,
  busy,
  selection,
  setSelection,
  numeric,
  reason,
  onClose,
  onCreateDraft,
  onDownload,
}: JointDetailModalProps) {
  const { tf, t } = useJointLabels()
  return (
    <Modal
      width={1180}
      open
      title={t('jointView')}
      onCancel={onClose}
      footer={<Button onClick={onClose}>{t('jointClose')}</Button>}
    >
      <Alert type="warning" showIcon message={view.result?.mode === 'deepseek_live' ? 'DeepSeek Flash' : view.result?.mode === 'replay' ? t('jointModeReplay') : t('jointEvaluated')} />
      {error && <Alert type="error" showIcon message={term(t, error)} className="formal-inner-alert" />}
      <p className="qa-dim formal-note" style={{ marginTop: 10 }}>
        <span className="qa-mono">{view.task_id}</span> · {term(t, view.status)} · {t('jointAsOf')}:{' '}
        {view.request.as_of}
      </p>
      <p className="qa-dim formal-note">
        <span className="qa-mono qa-small">{view.input_sha256}</span>
      </p>
      {view.result && (
        <>
          <Alert
            type={view.result.completion === 'complete' ? 'info' : 'warning'}
            showIcon
            message={t(
              view.result.completion === 'complete'
                ? 'jointComplete'
                : view.result.completion === 'partial'
                  ? 'jointPartial'
                  : 'jointUnassessed',
            )}
          />
          <KpiRow>
            <KpiCard
              label={t('jointCount')}
              value={`${view.result.counts.evaluated} / ${view.result.counts.selected} / ${view.result.counts.total}`}
            />
            <KpiCard
              label={view.result.source_kind === 'lake_research' ? '5年湖研究源' : t('jointQuantScore')}
              value={view.result.lake_research_task_id ?? view.result.prediction_id ?? '—'}
            />
            {view.result.universe_size && (
              <KpiCard label="全市场截面标的数" value={view.result.universe_size} />
            )}
            {view.result.fusion_summary && (
              <KpiCard
                label="共识 / 分歧 / 部分"
                value={`${view.result.fusion_summary.aligned} / ${view.result.fusion_summary.divergent} / ${view.result.fusion_summary.partial}`}
              />
            )}
          </KpiRow>
          {view.result.lake_research_evidence && (
            <Space wrap size={[6, 6]} style={{ marginBottom: 12 }}>
              <Tag color="blue">OOS 天数: {view.result.lake_research_evidence.oos_days ?? '—'}</Tag>
              <Tag color="cyan">
                OOS Rank IC: {view.result.lake_research_evidence.oos_rank_ic_mean?.toFixed(4) ?? '—'}
              </Tag>
              <Tag color="cyan">
                Rank ICIR: {view.result.lake_research_evidence.oos_rank_icir?.toFixed(4) ?? '—'}
              </Tag>
              <Tag color={view.result.lake_research_evidence.reconciliation_passed ? 'green' : 'red'}>
                独立对账: {view.result.lake_research_evidence.reconciliation_passed ? 'PASS' : 'FAIL'}
              </Tag>
              {view.result.lake_research_evidence.top_features.slice(0, 4).map((f) => (
                <Tag key={f.feature}>
                  {f.feature} ({f.gain})
                </Tag>
              ))}
            </Space>
          )}
          <JointMapDetails mapping={view.result.mapping} />
          <h4 className="formal-subhead">{t('jointAll')}</h4>
          <Table<JointCandidate>
            className="qa-table"
            rowKey="instrument"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={view.result.candidates}
            columns={[
              {
                title: t('jointSelect'),
                width: 70,
                render: (_v, row) => (
                  <Checkbox
                    aria-label={t('jointSelect') + ' ' + row.instrument}
                    disabled={busy || row.ai_status !== 'evaluated'}
                    checked={selection.includes(row.instrument)}
                    onChange={(e) =>
                      setSelection((old) =>
                        e.target.checked ? [...old, row.instrument] : old.filter((x) => x !== row.instrument),
                      )
                    }
                  />
                ),
              },
              { title: t('jointSymbol'), dataIndex: 'instrument' },
              { title: t('jointOriginal'), dataIndex: 'raw_score', render: (v: number) => numeric(v) },
              { title: t('jointQuantRank'), dataIndex: 'quant_rank', width: 100 },
              { title: t('jointQuantScore'), dataIndex: 'quant_score', render: (v: number) => numeric(v) },
              {
                title: t('jointStatus'),
                width: 150,
                render: (_v, row) =>
                  t(
                    row.ai_status === 'evaluated'
                      ? view.result?.mode === 'deepseek_live'
                        ? 'jointEvaluatedLive'
                        : view.result?.mode === 'replay'
                          ? 'jointEvaluatedReplay'
                          : 'jointEvaluated'
                      : row.ai_status === 'not_selected'
                        ? 'jointNotSelected'
                        : 'jointMissing',
                  ),
              },
              {
                title: '立场 / 分歧',
                width: 140,
                render: (_v, row) =>
                  row.divergence ? (
                    <Space size={4}>
                      <Tag
                        color={
                          row.divergence === 'aligned'
                            ? 'green'
                            : row.divergence === 'divergent'
                              ? 'red'
                              : 'gold'
                        }
                      >
                        {row.divergence === 'aligned' ? '共识' : row.divergence === 'divergent' ? '分歧' : '部分'}
                      </Tag>
                      <span className="qa-dim qa-small">
                        Q:{row.quant_stance ?? '—'} / A:{row.ai_stance ?? '—'}
                      </span>
                    </Space>
                  ) : (
                    '—'
                  ),
              },
              {
                title: t('jointLabel'),
                dataIndex: 'label',
                render: (v: string | null) => (v ? term(t, v) : '—'),
              },
              { title: t('jointScore'), dataIndex: 'joint_score', render: (v: number | null) => numeric(v) },
              {
                title: t('jointRank'),
                dataIndex: 'joint_rank',
                width: 90,
                render: (v: number | null) => v ?? '—',
              },
              {
                title: t('jointReason'),
                dataIndex: 'reason',
                render: (v: string | null) => (v ? reason(v) : '—'),
              },
            ]}
            expandable={{
              rowExpandable: (row) => row.selected,
              expandedRowRender: (row) => (
                <div>
                  <p className="qa-dim formal-note">
                    {t('jointChildEvidence')}: <span className="qa-mono qa-small">{row.evidence_sha256}</span> ·{' '}
                    {view.result?.as_of} · <span className="qa-mono qa-small">{row.child_task_id}</span>
                  </p>
                  <p className="qa-dim formal-note">{fmtCnTime(row.evidence.available_at)}</p>
                  {row.assessment && <p>{row.assessment}</p>}
                  <Table
                    className="qa-table"
                    rowKey="date"
                    size="small"
                    pagination={false}
                    dataSource={row.evidence.bars}
                    columns={[
                      { title: t('dayColumn'), dataIndex: 'date' },
                      { title: t('openPrice'), dataIndex: 'open', render: (v: number) => numeric(v) },
                      { title: t('closePrice'), dataIndex: 'close', render: (v: number) => numeric(v) },
                    ]}
                  />
                  <pre className="formal-pre">{JSON.stringify(row.citations, null, 2)}</pre>
                </div>
              ),
            }}
          />
          <div className="formal-row-actions">
            <Button disabled={busy || selection.length === 0} onClick={() => void onCreateDraft()}>
              {t('jointDraft')}
            </Button>
            <Button disabled={busy} onClick={() => void onDownload(view.task_id)}>
              {t('jointExport')}
            </Button>
            <span className="qa-dim formal-note">{t('jointDraftHint')}</span>
          </div>
        </>
      )}
      <h4 className="formal-subhead">{t('jointChildren')}</h4>
      <Table
        className="qa-table"
        rowKey="task_id"
        size="small"
        pagination={false}
        dataSource={view.children}
        columns={[
          { title: t('jointQuantRank'), dataIndex: 'quant_rank', width: 100 },
          {
            title: tf('ui.taskId'),
            dataIndex: 'task_id',
            render: (v: string) => <span className="qa-mono qa-small">{v}</span>,
          },
          { title: tf('ui.status'), dataIndex: 'status', render: (v: string) => term(t, v) },
          {
            title: t('jointReason'),
            dataIndex: 'reason',
            render: (v: string | null) => (v ? reason(v) : '—'),
          },
        ]}
      />
    </Modal>
  )
}

type JointDraftModalProps = {
  draftView: JointDraft
  onClose: () => void
  onOpenParent: (parentId: string) => void
}

export function JointDraftModal({ draftView, onClose, onOpenParent }: JointDraftModalProps) {
  const { tf, t } = useJointLabels()
  return (
    <Modal
      open
      title={t('jointDraftView')}
      onCancel={onClose}
      footer={<Button onClick={onClose}>{t('jointClose')}</Button>}
    >
      <Alert type="warning" showIcon message={t('jointDraftHint')} />
      <Descriptions column={1} size="small" bordered style={{ marginTop: 10 }}>
        <Descriptions.Item label={tf('ui.id')}>
          <span className="qa-mono">{draftView.id}</span>
        </Descriptions.Item>
        <Descriptions.Item label={t('jointSource')}>
          <span className="qa-mono">{draftView.parent_task_id}</span>
        </Descriptions.Item>
        <Descriptions.Item label={t('jointAsOf')}>{draftView.as_of}</Descriptions.Item>
        <Descriptions.Item label={t('jointSelect')}>{draftView.instruments.join(' → ')}</Descriptions.Item>
        <Descriptions.Item label="SHA-256">
          <span className="qa-mono qa-small">{draftView.report_sha256}</span>
        </Descriptions.Item>
      </Descriptions>
      <div style={{ marginTop: 10 }}>
        <JointMapDetails mapping={draftView.mapping} />
      </div>
      <div className="formal-row-actions">
        <Button
          onClick={() => {
            const parent = draftView.parent_task_id
            onClose()
            onOpenParent(parent)
          }}
        >
          {t('jointSource')}
        </Button>
      </div>
    </Modal>
  )
}

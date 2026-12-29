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
  const { tf, t, instance } = useJointLabels()
  const isZh = (instance.language || 'zh').startsWith('zh')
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
        {view.request.evidence_profile === 'pit_rich_v2' && (
          <> · <Tag color="blue">{isZh ? 'PIT 多维证据包 v2' : 'PIT Rich v2'}</Tag></>
        )}
        {view.request.blind_eval && (
          <> · <Tag color="purple">{isZh ? '双盲去锚定' : 'Blind Eval'}</Tag></>
        )}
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
              label={
                view.result.source_kind === 'lake_research'
                  ? (isZh ? '5年湖研究源' : 'Lake Source')
                  : view.result.source_kind === 'screen_cross_section'
                    ? (isZh ? '条件选股源' : 'Screen Source')
                    : t('jointQuantScore')
              }
              value={view.result.lake_research_task_id ?? view.result.screen_task_id ?? view.result.prediction_id ?? '—'}
            />
            {view.result.universe_size && (
              <KpiCard label="全市场截面标的数" value={view.result.universe_size} />
            )}
            {view.result.fusion_summary && (
              <KpiCard
                label={isZh ? '共识 / 分歧 / 部分 / 否决' : 'Aligned / Div / Partial / Veto'}
                value={`${view.result.fusion_summary.aligned} / ${view.result.fusion_summary.divergent} / ${view.result.fusion_summary.partial}${view.result.fusion_summary.vetoed != null ? ` / ${view.result.fusion_summary.vetoed}` : ''}`}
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
              {
                title: isZh ? 'AI 评分' : 'AI Score',
                dataIndex: 'ai_score',
                align: 'right',
                width: 110,
                render: (v: number | undefined, row) =>
                  v !== undefined && v !== null ? (
                    <Space size={4}>
                      <span>{numeric(v)}</span>
                      {row.score_source === 'ai_score' && <Tag color="blue">{isZh ? '直出' : 'Direct'}</Tag>}
                    </Space>
                  ) : row.ai_status === 'evaluated' ? (
                    <Tag>{isZh ? '标签映射' : 'Label'}</Tag>
                  ) : (
                    '—'
                  ),
              },
              {
                title: isZh ? '置信度' : 'Confidence',
                dataIndex: 'confidence',
                width: 90,
                render: (v: 'low' | 'medium' | 'high' | undefined) => {
                  if (!v) return '—'
                  const color = v === 'high' ? 'green' : v === 'medium' ? 'gold' : 'default'
                  const label = isZh ? (v === 'high' ? '高' : v === 'medium' ? '中' : '低') : v
                  return <Tag color={color}>{label}</Tag>
                },
              },
              {
                title: t('jointScore'),
                dataIndex: 'joint_score',
                render: (v: number | null, row) => (
                  <Space size={4} wrap>
                    <span>{numeric(v)}</span>
                    {row.risk_veto && (
                      <Tag color="red">
                        {row.risk_veto === 'fundamental_and_ai_veto'
                          ? (isZh ? '双重否决' : 'Dual Veto')
                          : row.risk_veto === 'ai_low_score_veto'
                            ? (isZh ? 'AI低分否决' : 'AI Veto')
                            : (isZh ? '财报红旗降权' : 'Risk Penalty')}
                      </Tag>
                    )}
                    {row.effective_ai_weight != null && (
                      <span className="qa-dim qa-small">w:{row.effective_ai_weight.toFixed(2)}</span>
                    )}
                  </Space>
                ),
              },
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
                  {row.key_risks && row.key_risks.length > 0 && (
                    <Space wrap size={[4, 4]} style={{ marginBottom: 8 }}>
                      <span className="qa-dim qa-small">{isZh ? '关键风险：' : 'Key risks: '}</span>
                      {row.key_risks.map((risk, idx) => (
                        <Tag key={`${row.instrument}-risk-${idx}`} color="orange">
                          {risk}
                        </Tag>
                      ))}
                    </Space>
                  )}
                  {row.evidence.evidence_bundle && (
                    <div style={{ marginBottom: 10 }}>
                      <Space wrap size={[6, 6]} style={{ marginBottom: 6 }}>
                        <Tag color="blue">{row.evidence.evidence_bundle.industry || (isZh ? '未分类行业' : 'Unknown Ind')}</Tag>
                        {row.evidence.evidence_bundle.valuation?.pe_ttm != null && (
                          <Tag>PE {row.evidence.evidence_bundle.valuation.pe_ttm.toFixed(1)}</Tag>
                        )}
                        {row.evidence.evidence_bundle.valuation?.pb_mrq != null && (
                          <Tag>PB {row.evidence.evidence_bundle.valuation.pb_mrq.toFixed(2)}</Tag>
                        )}
                        {row.evidence.evidence_bundle.fundamentals?.roe != null && (
                          <Tag>ROE {(row.evidence.evidence_bundle.fundamentals.roe * 100).toFixed(1)}%</Tag>
                        )}
                        {row.evidence.evidence_bundle.fundamentals?.net_profit_yoy != null && (
                          <Tag>
                            {isZh ? '净利同比' : 'NP YoY'} {(row.evidence.evidence_bundle.fundamentals.net_profit_yoy * 100).toFixed(1)}%
                          </Tag>
                        )}
                        {row.evidence.evidence_bundle.fundamentals?.debt_to_assets != null && (
                          <Tag>
                            {isZh ? '负债率' : 'Debt'} {(row.evidence.evidence_bundle.fundamentals.debt_to_assets * 100).toFixed(1)}%
                          </Tag>
                        )}
                        {row.evidence.evidence_bundle.tech_summary?.return_20d != null && (
                          <Tag>
                            20D {(row.evidence.evidence_bundle.tech_summary.return_20d * 100).toFixed(1)}%
                          </Tag>
                        )}
                        {row.evidence.evidence_bundle.tech_summary?.max_drawdown_60d != null && (
                          <Tag>
                            60D MDD {(row.evidence.evidence_bundle.tech_summary.max_drawdown_60d * 100).toFixed(1)}%
                          </Tag>
                        )}
                        {row.evidence.evidence_bundle.anomaly_flags?.flags?.map((f) => (
                          <Tag key={f.code} color={f.severity === 'high' ? 'red' : f.severity === 'medium' ? 'gold' : 'green'}>
                            {f.label}
                          </Tag>
                        ))}
                      </Space>
                      {row.evidence.evidence_bundle.recent_news && row.evidence.evidence_bundle.recent_news.length > 0 && (
                        <div className="qa-small qa-dim">
                          {isZh ? 'PIT 资讯：' : 'PIT News: '}
                          {row.evidence.evidence_bundle.recent_news.map((n) => n.title).join(' · ')}
                        </div>
                      )}
                    </div>
                  )}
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

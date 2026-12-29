import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Radio, Space, Table, Tag } from 'antd'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { KpiCard, KpiRow, Loadable, Panel, useLoad } from '../../kit'

type GroupSummary = {
  group: string
  count: number
  avg_quant_score: number | null
  avg_ai_score: number | null
  avg_joint_score: number | null
  eval_5d_count: number
  avg_fwd_5d: number | null
  avg_excess_5d?: number | null
  win_rate_5d: number | null
  eval_20d_count: number
  avg_fwd_20d: number | null
  avg_excess_20d?: number | null
  win_rate_20d: number | null
}

type SampleRow = {
  task_id: string
  mode: string
  as_of: string
  instrument: string
  quant_rank: number | null
  joint_rank: number | null
  quant_score: number | null
  ai_score: number | null
  joint_score: number | null
  quant_stance: string | null
  ai_stance: string | null
  divergence: string
  confidence: string | null
  risk_veto?: string | null
  fwd_5d: number | null
  fwd_20d: number | null
  excess_5d?: number | null
  excess_20d?: number | null
}

type DivergenceStatsPayload = {
  mode: string
  runs_count: number
  as_of_dates: string[]
  sample_count: number
  raw_sample_count?: number
  lake_available: boolean
  groups: GroupSummary[]
  overall: GroupSummary
  rank_comparison: {
    quant_top3: GroupSummary
    joint_top3: GroupSummary
    ai_promoted?: GroupSummary
    ai_demoted?: GroupSummary
  }
  veto_comparison?: {
    vetoed: GroupSummary
    passed: GroupSummary
  }
  samples: SampleRow[]
  methodology: string
}

function fmtPct(v: number | null | undefined, signed = true): string {
  if (v == null || !Number.isFinite(v)) return '—'
  const pct = v * 100
  return `${signed && pct > 0 ? '+' : ''}${pct.toFixed(2)}%`
}

function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return '—'
  return v.toFixed(digits)
}

function groupTag(group: string, isZh: boolean) {
  if (group === 'aligned') return <Tag color="green">{isZh ? '量化/AI 共识' : 'Aligned'}</Tag>
  if (group === 'divergent') return <Tag color="red">{isZh ? '明确分歧' : 'Divergent'}</Tag>
  if (group === 'vetoed') return <Tag color="red">{isZh ? '风险否决/降权' : 'Vetoed'}</Tag>
  if (group === 'passed') return <Tag color="blue">{isZh ? '正常通过' : 'Passed'}</Tag>
  if (group === 'ai_promoted') return <Tag color="green">{isZh ? 'AI 提拔进 Top3' : 'AI Promoted'}</Tag>
  if (group === 'ai_demoted') return <Tag color="volcano">{isZh ? 'AI 挤出 Top3' : 'AI Demoted'}</Tag>
  return <Tag color="orange">{isZh ? '部分分歧' : 'Partial'}</Tag>
}

export function JointDivergenceStatsPanel() {
  const { i18n } = useTranslation()
  const isZh = (i18n.language || 'zh').startsWith('zh')
  const [filterMode, setFilterMode] = useState<'deepseek_live' | 'all'>('deepseek_live')
  const stats = useLoad<DivergenceStatsPayload>(`joint-screens/divergence-stats?mode=${filterMode}&limit=30`)
  const data = stats.data

  const extraBuckets: GroupSummary[] = []
  if (data?.rank_comparison?.ai_promoted) extraBuckets.push(data.rank_comparison.ai_promoted)
  if (data?.rank_comparison?.ai_demoted) extraBuckets.push(data.rank_comparison.ai_demoted)
  if (data?.veto_comparison?.vetoed) extraBuckets.push(data.veto_comparison.vetoed)
  if (data?.veto_comparison?.passed) extraBuckets.push(data.veto_comparison.passed)

  return (
    <Panel
      title={isZh ? '跨截面分歧样本统计与超额收益复盘' : 'Cross-Section Divergence & Excess Return Review'}
      testId="joint-divergence-stats-panel"
      extra={
        <Space size="small">
          <Radio.Group
            size="small"
            value={filterMode}
            onChange={(e) => setFilterMode(e.target.value)}
          >
            <Radio.Button value="deepseek_live">{isZh ? '仅 DeepSeek 实跑' : 'DeepSeek Live'}</Radio.Button>
            <Radio.Button value="all">{isZh ? '全部模式' : 'All Modes'}</Radio.Button>
          </Radio.Group>
          <Button size="small" icon={<ReloadOutlined />} onClick={stats.reload}>
            {isZh ? '刷新' : 'Reload'}
          </Button>
        </Space>
      }
    >
      <Loadable loading={stats.loading} error={stats.error} reload={stats.reload}>
        {data && (
          <>
            <KpiRow>
              <KpiCard label={isZh ? '纳入实跑任务' : 'Runs'} value={data.runs_count} foot={data.as_of_dates.join(', ') || '—'} />
              <KpiCard
                label={isZh ? '去重样本数' : 'Dedup Samples'}
                value={data.sample_count}
                foot={data.raw_sample_count != null ? `${isZh ? '原始' : 'Raw'} ${data.raw_sample_count}` : undefined}
              />
              <KpiCard
                label={isZh ? '事后 5D 均收益' : 'Overall 5D'}
                value={fmtPct(data.overall.avg_fwd_5d)}
                foot={`${isZh ? '胜率' : 'Win'} ${fmtPct(data.overall.win_rate_5d, false)} (n=${data.overall.eval_5d_count})`}
              />
              <KpiCard
                label={isZh ? '事后 20D 均收益' : 'Overall 20D'}
                value={fmtPct(data.overall.avg_fwd_20d)}
                foot={`${isZh ? '胜率' : 'Win'} ${fmtPct(data.overall.win_rate_20d, false)} (n=${data.overall.eval_20d_count})`}
              />
              <KpiCard
                label={isZh ? '量化 Top3 20D 超额' : 'Quant Top3 20D Ex'}
                value={fmtPct(data.rank_comparison.quant_top3.avg_excess_20d ?? data.rank_comparison.quant_top3.avg_fwd_20d)}
                foot={`n=${data.rank_comparison.quant_top3.eval_20d_count}`}
              />
              <KpiCard
                label={isZh ? '联合 Top3 20D 超额' : 'Joint Top3 20D Ex'}
                value={fmtPct(data.rank_comparison.joint_top3.avg_excess_20d ?? data.rank_comparison.joint_top3.avg_fwd_20d)}
                foot={`n=${data.rank_comparison.joint_top3.eval_20d_count}`}
              />
            </KpiRow>

            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 12 }}
              message={
                isZh
                  ? '事后 5D / 20D 收益按 (截面日, 标的) 去重，并相对同截面样本等权均值计算超额收益，严格基于本地 PIT 湖后复权日线（HFQ）；仅供研究检验，不构成投资建议。'
                  : 'Deduplicated by (as_of, instrument) with excess returns computed vs the cross-sectional equal-weight baseline on PIT-lake HFQ daily bars; research only.'
              }
            />

            <Table<GroupSummary>
              className="qa-table"
              rowKey="group"
              size="small"
              pagination={false}
              dataSource={[...data.groups, ...extraBuckets]}
              style={{ marginBottom: 12 }}
              columns={[
                { title: isZh ? '信号分组' : 'Group', dataIndex: 'group', render: (g) => groupTag(g, isZh) },
                { title: isZh ? '样本数' : 'Count', dataIndex: 'count', align: 'right' },
                { title: isZh ? '量化均分' : 'Avg Quant', dataIndex: 'avg_quant_score', align: 'right', render: (v) => fmtNum(v) },
                { title: isZh ? 'AI 均分' : 'Avg AI', dataIndex: 'avg_ai_score', align: 'right', render: (v) => fmtNum(v) },
                { title: isZh ? '联合均分' : 'Avg Joint', dataIndex: 'avg_joint_score', align: 'right', render: (v) => fmtNum(v) },
                {
                  title: isZh ? '5D 均收益 / 超额 / 胜率' : '5D / Ex / Win',
                  align: 'right',
                  render: (_, r) => `${fmtPct(r.avg_fwd_5d)} / ${fmtPct(r.avg_excess_5d)} / ${fmtPct(r.win_rate_5d, false)} (n=${r.eval_5d_count})`,
                },
                {
                  title: isZh ? '20D 均收益 / 超额 / 胜率' : '20D / Ex / Win',
                  align: 'right',
                  render: (_, r) => `${fmtPct(r.avg_fwd_20d)} / ${fmtPct(r.avg_excess_20d)} / ${fmtPct(r.win_rate_20d, false)} (n=${r.eval_20d_count})`,
                },
              ]}
            />

            {data.samples.length > 0 && (
              <Table<SampleRow>
                className="qa-table"
                rowKey={(r, i) => `${r.task_id}-${r.instrument}-${i}`}
                size="small"
                pagination={{ pageSize: 10, hideOnSinglePage: true }}
                dataSource={data.samples}
                columns={[
                  { title: isZh ? '截面日期' : 'As Of', dataIndex: 'as_of' },
                  { title: isZh ? '标的' : 'Instrument', dataIndex: 'instrument' },
                  {
                    title: isZh ? '排名 (量→联)' : 'Rank (Q→J)',
                    align: 'right',
                    render: (_, r) => `${r.quant_rank ?? '—'} → ${r.joint_rank ?? '—'}`,
                  },
                  { title: isZh ? '量化分' : 'Quant', dataIndex: 'quant_score', align: 'right', render: (v) => fmtNum(v) },
                  { title: isZh ? 'AI 分' : 'AI', dataIndex: 'ai_score', align: 'right', render: (v) => fmtNum(v) },
                  {
                    title: isZh ? '分组 / 否决' : 'Divergence / Veto',
                    render: (_, r) => (
                      <Space size={4}>
                        {groupTag(r.divergence, isZh)}
                        {r.risk_veto && <Tag color="red">{isZh ? '否决' : 'Veto'}</Tag>}
                      </Space>
                    ),
                  },
                  { title: isZh ? '置信度' : 'Conf', dataIndex: 'confidence', render: (v) => v ?? '—' },
                  { title: isZh ? '5D (超额)' : '5D (Ex)', align: 'right', render: (_, r) => `${fmtPct(r.fwd_5d)} (${fmtPct(r.excess_5d)})` },
                  { title: isZh ? '20D (超额)' : '20D (Ex)', align: 'right', render: (_, r) => `${fmtPct(r.fwd_20d)} (${fmtPct(r.excess_20d)})` },
                ]}
              />
            )}
          </>
        )}
      </Loadable>
    </Panel>
  )
}

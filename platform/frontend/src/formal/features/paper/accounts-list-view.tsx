import { Link } from 'react-router-dom'
import { Alert, Button, Input, Select, Spin, Table, Tag } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow, Panel } from '../../kit'
import { short, term } from '../shared'
import { PaperAccountListItem, PaperRule, useLabels } from './accounts-types'

type PaperAccountsListViewProps = {
  canRules: boolean
  rules: PaperRule[]
  items: PaperAccountListItem[] | undefined
  busy: boolean
  error: string
  name: string
  setName: (v: string) => void
  initial: string
  setInitial: (v: string) => void
  rule: string
  setRule: (v: string) => void
  pitDatasets: { id: string; start_date: string; end_date: string; instrument_count: number }[]
  pitDatasetId: string
  setPitDatasetId: (v: string) => void
  mode: 'replay' | 'forward'
  setMode: (v: 'replay' | 'forward') => void
  useSynthetic: boolean
  setUseSynthetic: (v: boolean) => void
  ruleName: string
  setRuleName: (v: string) => void
  rate: string
  setRate: (v: string) => void
  minimum: string
  setMinimum: (v: string) => void
  participation: string
  setParticipation: (v: string) => void
  onRefresh: () => void
  onCreate: () => Promise<void>
  onCreateRule: () => Promise<void>
}

export function PaperAccountsListView({
  canRules,
  rules,
  items,
  busy,
  error,
  name,
  setName,
  initial,
  setInitial,
  rule,
  setRule,
  pitDatasets,
  pitDatasetId,
  setPitDatasetId,
  mode,
  setMode,
  useSynthetic,
  setUseSynthetic,
  ruleName,
  setRuleName,
  rate,
  setRate,
  minimum,
  setMinimum,
  participation,
  setParticipation,
  onRefresh,
  onCreate,
  onCreateRule,
}: PaperAccountsListViewProps) {
  const { tn, tf, t } = useLabels()

  return (
    <FormalPage
      title={`${tn('nav.paper')} · ${tn('nav.paperAccounts')}`}
      desc={tf('desc.paperAccounts')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} disabled={busy} onClick={onRefresh}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="paper.manage">
        <Alert type="warning" showIcon message={t('paperHint')} />
        {error && <Alert type="error" showIcon message={term(t, error)} />}
        <KpiRow>
          <KpiCard label={t('paperTitle')} value={items?.length ?? '—'} testId="paper-accounts-kpi" />
          <KpiCard label={t('paperRule')} value={rules.length} />
          <KpiCard
            label={t('paperInitial')}
            value={items?.filter((a) => a.integrity_valid).length ?? '—'}
            foot={tf('ui.enabled')}
          />
        </KpiRow>
        <div className="formal-grid-2">
          <Panel title={t('paperCreate')} testId="paper-create-panel">
            <div className="formal-toolbar">
              <Input
                placeholder={t('paperAccountName')}
                aria-label={t('paperAccountName')}
                value={name}
                maxLength={80}
                onChange={(e) => setName(e.target.value)}
                style={{ width: 220 }}
              />
              <Input
                aria-label={t('paperInitial')}
                addonBefore={t('paperInitial')}
                type="number"
                min="1000"
                max="10000000"
                value={initial}
                onChange={(e) => setInitial(e.target.value)}
                style={{ width: 230 }}
              />
              <Select
                style={{ minWidth: 200 }}
                aria-label={t('paperRule')}
                placeholder={t('paperRule')}
                value={rule || undefined}
                onChange={setRule}
                options={rules.map((r) => ({ value: r.id, label: r.config.name }))}
              />
              <Select
                style={{ minWidth: 260 }}
                aria-label="行情源"
                placeholder="真实 PIT 数据集"
                disabled={useSynthetic}
                value={useSynthetic ? undefined : pitDatasetId || undefined}
                onChange={(v) => setPitDatasetId(v ?? '')}
                options={pitDatasets.map((p) => ({
                  value: p.id,
                  label: `真实PIT · ${p.start_date}~${p.end_date} (${p.instrument_count}只)`,
                }))}
              />
              <Select
                style={{ minWidth: 180 }}
                aria-label="账户模式"
                disabled={useSynthetic}
                value={useSynthetic ? 'replay' : mode}
                onChange={(v) => setMode(v)}
                options={[
                  { value: 'forward', label: '前瞻跟踪' },
                  { value: 'replay', label: '时点回放' },
                ]}
              />
              <Button disabled={busy} onClick={() => setUseSynthetic(!useSynthetic)}>
                {useSynthetic ? '改用真实 PIT' : '合成测试账户'}
              </Button>
              <Button type="primary" disabled={busy || !name.trim() || !rule} onClick={() => void onCreate()}>
                {t('paperCreate')}
              </Button>
            </div>
          </Panel>
          {canRules ? (
            <Panel title={t('paperRuleSave')} testId="paper-rule-panel">
              <div className="formal-toolbar">
                <Input
                  placeholder={t('paperRuleName')}
                  aria-label={t('paperRuleName')}
                  value={ruleName}
                  maxLength={80}
                  onChange={(e) => setRuleName(e.target.value)}
                  style={{ width: 190 }}
                />
                <Input
                  aria-label={t('paperRate')}
                  addonBefore={t('paperRate')}
                  type="number"
                  min="0"
                  max="0.01"
                  step="0.000001"
                  value={rate}
                  onChange={(e) => setRate(e.target.value)}
                  style={{ width: 190 }}
                />
                <Input
                  aria-label={t('paperMin')}
                  addonBefore={t('paperMin')}
                  type="number"
                  min="0"
                  max="100"
                  step="0.000001"
                  value={minimum}
                  onChange={(e) => setMinimum(e.target.value)}
                  style={{ width: 180 }}
                />
                <Input
                  aria-label={t('paperParticipation')}
                  addonBefore={t('paperParticipation')}
                  type="number"
                  min="0.01"
                  max="0.5"
                  step="0.001"
                  value={participation}
                  onChange={(e) => setParticipation(e.target.value)}
                  style={{ width: 220 }}
                />
                <Button type="primary" disabled={busy || !ruleName.trim()} onClick={() => void onCreateRule()}>
                  {t('paperRuleSave')}
                </Button>
              </div>
              <p className="qa-dim formal-note">{t('paperRuleHint')}</p>
            </Panel>
          ) : (
            <Panel title={t('paperRule')}>
              <p className="qa-dim formal-note">{t('paperRuleHint')}</p>
              <Table<PaperRule>
                className="qa-table"
                rowKey="id"
                size="small"
                pagination={false}
                dataSource={rules}
                locale={{ emptyText: tf('ui.empty') }}
                columns={[
                  { title: t('paperRuleName'), dataIndex: ['config', 'name'] },
                  { title: t('paperRate'), dataIndex: ['config', 'fee_rate'], width: 100 },
                  { title: t('paperMin'), dataIndex: ['config', 'minimum_fee'], width: 100 },
                  { title: t('paperParticipation'), dataIndex: ['config', 'participation'], width: 130 },
                ]}
              />
            </Panel>
          )}
        </div>
        <Panel title={t('paperTitle')} flush testId="paper-accounts-panel">
          {!items && !error && (
            <div className="formal-loading">
              <Spin />
            </div>
          )}
          {items && (
            <Table
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={{ pageSize: 20, hideOnSinglePage: true }}
              dataSource={items}
              locale={{ emptyText: t('paperEmpty') }}
              columns={[
                { title: t('paperAccountName'), dataIndex: 'name' },
                {
                  title: tf('ui.id'),
                  dataIndex: 'id',
                  render: (v: string) => <span className="qa-mono qa-small">{short(v, 16)}</span>,
                },
                {
                  title: tf('ui.status'),
                  dataIndex: 'integrity_valid',
                  width: 180,
                  render: (v: boolean) =>
                    v ? (
                      <Tag color="success">{tf('ui.enabled')}</Tag>
                    ) : (
                      <Tag color="error">{t('paperIntegrity')}</Tag>
                    ),
                },
                {
                  title: tf('ui.actions'),
                  width: 150,
                  render: (_v, row) => (
                    <Link to={'/paper/accounts/' + row.id} className="qa-link">
                      {t('paperOpen')}
                    </Link>
                  ),
                },
              ]}
            />
          )}
        </Panel>
      </Guard>
    </FormalPage>
  )
}

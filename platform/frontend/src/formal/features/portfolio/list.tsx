import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import i18n from '../../i18n'
import { Button, Alert, Tag, Table, Input, Select, Modal } from 'antd'
import { KpiRow, KpiCard, Panel } from '../../kit'
import { FormalPage, Guard } from '../../components'
import { ReloadOutlined } from '@ant-design/icons'
import { short, term } from '../shared'
import { RebalanceReviewContent } from './rebalance-review'
import { PortfolioTargetEditor } from './target-editor'
import { usePortfolioController } from './controller'

function statusColor(status: string): string | undefined {
  if (status === 'succeeded' || status === 'complete' || status === 'confirmed' || status === 'ready') return 'success'
  if (status === 'failed' || status === 'cancelled' || status === 'blocked' || status === 'stale' || status === 'invalid')
    return 'error'
  if (['queued', 'running', 'cancel_requested', 'evaluating', 'partial', 'retry_wait'].includes(status)) return 'processing'
  return undefined
}

export function PortfoliosPage({ initialPortfolio = '' }: { initialPortfolio?: string }) {
  const { t: tn } = useTranslation('translation')
  const { t: tf } = useTranslation('formal')
  const { t, i18n: instance } = useTranslation()
  const navigate = useNavigate()
  const ctrl = usePortfolioController(initialPortfolio)

  const fmt = (v: string | number) =>
    new Intl.NumberFormat(instance.language === 'zh' ? 'zh-CN' : 'en-US', { maximumFractionDigits: 6 }).format(Number(v))
  const reason = (code: string) => t(i18n.exists(code, { ns: 'identity' }) ? code : 'portfolioError')

  const current = ctrl.versions.find((v) => v.id === ctrl.selected)?.version
  const selectedPortfolio = ctrl.items?.find((p) => p.id === ctrl.portfolio)
  const weightsInvalid =
    Object.values(ctrl.weights).some((v) => !Number.isFinite(Number(v)) || Number(v) < 0) ||
    Object.values(ctrl.weights).reduce((n, v) => n + Number(v), 0) > 1.0000000001 ||
    (!!ctrl.draft && !ctrl.ack)

  const closeReview = <Button onClick={() => ctrl.setView(undefined)}>{t('portfolioClose')}</Button>
  const review = ctrl.view && (
    <RebalanceReviewContent
      view={ctrl.view}
      error={ctrl.error}
      busy={ctrl.busy}
      t={t}
      fmt={fmt}
      reason={reason}
      statusColor={statusColor}
      onConfirm={() => void ctrl.confirm()}
      onDownload={() => void ctrl.download()}
      onOpenPaper={(id) => {
        ctrl.setView(undefined)
        navigate('/paper/accounts/' + id)
      }}
      onOpenJoint={(parentTaskId) => {
        ctrl.setView(undefined)
        window.dispatchEvent(new CustomEvent('quantai-joint-open', { detail: parentTaskId }))
        navigate('/screening/joint')
      }}
    />
  )

  return (
    <FormalPage
      title={initialPortfolio ? tf('title.portfolioRebalance') : tn('nav.portfolios')}
      desc={tf(initialPortfolio ? 'desc.portfolioRebalance' : 'desc.portfolios')}
      status="live"
      actions={
        <Button
          size="small"
          icon={<ReloadOutlined />}
          disabled={ctrl.busy}
          onClick={() =>
            void ctrl.action(async () => {
              ctrl.refresh((n) => n + 1)
              if (ctrl.portfolio) await ctrl.reload(ctrl.portfolio)
            })
          }
        >
          {t('portfolioRefresh')}
        </Button>
      }
    >
      <Guard perm="portfolios.manage">
        <Alert type="warning" showIcon message={t('portfolioHint')} />
        {ctrl.error && !ctrl.view && <Alert type="error" showIcon message={term(t, ctrl.error)} />}
        <KpiRow>
          <KpiCard label={t('portfolioTitle')} value={ctrl.items?.length ?? '—'} testId="portfolios-count-kpi" />
          <KpiCard label={t('portfolioVersion')} value={ctrl.versions.length} />
          <KpiCard label={t('portfolioEmptyPlans')} value={ctrl.plans.length} testId="portfolios-plans-kpi" />
          <KpiCard
            label={t('portfolioAccount')}
            value={selectedPortfolio ? short(selectedPortfolio.account_id, 10) : '—'}
            foot={selectedPortfolio?.name}
          />
        </KpiRow>
        {!initialPortfolio && (
          <Panel title={t('portfolioLedger')} flush testId="portfolio-ledger-panel">
            <Table
              className="qa-table"
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={ctrl.items ?? []}
              locale={{ emptyText: t('portfolioEmpty') }}
              columns={[
                {
                  title: t('portfolioName'),
                  dataIndex: 'name',
                  render: (v: string, row: { id: string; integrity_valid: boolean }) =>
                    row.integrity_valid ? <Link to={'/portfolios/' + row.id}>{v}</Link> : v,
                },
                { title: t('portfolioAccount'), dataIndex: 'account_name', render: (v?: string) => v ?? '—' },
                { title: t('portfolioAsOf'), dataIndex: 'as_of', width: 120, render: (v?: string) => v ?? '—' },
                { title: t('portfolioEquity'), dataIndex: 'equity', align: 'right', render: (v?: string) => (v ? fmt(v) : '—') },
                { title: t('portfolioAvailable'), dataIndex: 'cash', align: 'right', render: (v?: string) => (v ? fmt(v) : '—') },
                { title: t('portfolioHoldings'), dataIndex: 'holdings_count', width: 90, render: (v?: number) => v ?? '—' },
                {
                  title: tf('ui.status'),
                  dataIndex: 'integrity_valid',
                  width: 140,
                  render: (v: boolean) => (v ? <Tag color="success">{tf('ui.enabled')}</Tag> : <Tag color="error">{t('portfolioIntegrity')}</Tag>),
                },
                {
                  title: tf('ui.actions'),
                  width: 200,
                  render: (_v, row: { id: string; integrity_valid: boolean }) =>
                    row.integrity_valid ? (
                      <>
                        <Link className="qa-link" to={'/portfolios/' + row.id}>
                          {t('portfolioOpenDetail')}
                        </Link>
                        {' · '}
                        <Link className="qa-link" to={'/portfolios/' + row.id + '/rebalance'}>
                          {t('portfolioOpenRebalance')}
                        </Link>
                      </>
                    ) : null,
                },
              ]}
            />
          </Panel>
        )}
        <div className="formal-grid-2">
          {!initialPortfolio && (
            <Panel title={t('portfolioCreate')} testId="portfolio-create-panel">
              <div className="formal-toolbar">
                <Input
                  placeholder={t('portfolioName')}
                  aria-label={t('portfolioName')}
                  value={ctrl.name}
                  maxLength={80}
                  onChange={(e) => ctrl.setName(e.target.value)}
                  style={{ width: 220 }}
                />
                <Select
                  style={{ minWidth: 220 }}
                  aria-label={t('portfolioAccount')}
                  placeholder={t('portfolioAccount')}
                  value={ctrl.account || undefined}
                  onChange={ctrl.setAccount}
                  options={ctrl.accounts.map((a) => ({ value: a.id, label: a.name, disabled: !a.integrity_valid }))}
                />
                <Button type="primary" disabled={ctrl.busy || !ctrl.name.trim() || !ctrl.account} onClick={() => void ctrl.create()}>
                  {t('portfolioCreate')}
                </Button>
              </div>
              {ctrl.items?.length === 0 && <p className="qa-dim formal-note">{t('portfolioEmpty')}</p>}
            </Panel>
          )}
          <Panel title={t('portfolioSelect')} testId="portfolio-select-panel">
            <div className="formal-toolbar">
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioSelect')}
                disabled={ctrl.busy || !!initialPortfolio}
                value={ctrl.portfolio || undefined}
                placeholder={t('portfolioSelect')}
                onChange={(v) => void ctrl.action(() => ctrl.choose(v))}
                options={(ctrl.items ?? []).map((p) => ({ value: p.id, label: p.name, disabled: !p.integrity_valid }))}
              />
              <Select
                style={{ minWidth: 220 }}
                aria-label={t('portfolioVersion')}
                disabled={ctrl.busy || !ctrl.portfolio}
                value={ctrl.selected || undefined}
                placeholder={t('portfolioVersion')}
                onChange={ctrl.setSelected}
                options={ctrl.versions.map((v) => ({ value: v.id, label: `v${v.ordinal} · ${short(v.id, 12)}`, disabled: !v.integrity_valid }))}
              />
              <Button type="primary" disabled={ctrl.busy || !ctrl.selected} onClick={() => void ctrl.generate()}>
                {t('portfolioGenerate')}
              </Button>
            </div>
            {current && (
              <p className="qa-dim formal-note">
                v{current.ordinal} · <span className="qa-mono qa-small">{current.sha256}</span> · {t('portfolioCash')}: {current.config.cash_weight}
              </p>
            )}
            {ctrl.portfolio && !initialPortfolio && (
              <PortfolioTargetEditor
                t={t}
                busy={ctrl.busy}
                weights={ctrl.weights}
                setWeights={ctrl.setWeights}
                maxWeight={ctrl.maxWeight}
                setMaxWeight={ctrl.setMaxWeight}
                turnover={ctrl.turnover}
                setTurnover={ctrl.setTurnover}
                draft={ctrl.draft}
                sources={ctrl.sources}
                excluded={ctrl.excluded}
                setExcluded={ctrl.setExcluded}
                ack={ctrl.ack}
                setAck={ctrl.setAck}
                weightsInvalid={weightsInvalid}
                hasIntegrityError={ctrl.versions.some((v) => !v.integrity_valid)}
                onLoadDraft={(v) => void ctrl.action(() => ctrl.loadDraft(v))}
                onOptimize={(method) => void ctrl.optimize(method)}
                onSave={() => void ctrl.save()}
              />
            )}
          </Panel>
        </div>
        {review && initialPortfolio && (
          <Panel title={t('portfolioView')} extra={closeReview} testId="rebalance-review">
            {review}
          </Panel>
        )}
        <Panel
          title={t('portfolioEmptyPlans')}
          flush
          testId="portfolio-plans-panel"
          extra={
            ctrl.cursor ? (
              <Button size="small" disabled={ctrl.busy} onClick={() => void ctrl.loadMorePlans()}>
                {t('portfolioMore')}
              </Button>
            ) : null
          }
        >
          <Table
            className="qa-table"
            rowKey="id"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={ctrl.plans}
            locale={{ emptyText: t('portfolioEmptyPlans') }}
            columns={[
              { title: tf('ui.id'), dataIndex: 'id', render: (v: string) => <span className="qa-mono qa-small">{short(v, 18)}</span> },
              { title: t('portfolioStatus'), dataIndex: 'status', width: 180, render: (v: string) => <Tag color={statusColor(v)}>{term(t, 'portfolio_' + v)}</Tag> },
              {
                title: tf('ui.status'),
                dataIndex: 'integrity_valid',
                width: 170,
                render: (v: boolean) => (v ? <Tag color="success">{tf('ui.enabled')}</Tag> : <Tag color="error">{t('portfolioIntegrity')}</Tag>),
              },
              {
                title: tf('ui.actions'),
                width: 190,
                render: (_v, row) => (
                  <a className="qa-link" onClick={() => void ctrl.openPlan(row.id)}>
                    {t('portfolioView')}
                  </a>
                ),
              },
            ]}
          />
        </Panel>
        {review && !initialPortfolio && (
          <Modal width={1180} open title={t('portfolioView')} onCancel={() => ctrl.setView(undefined)} footer={closeReview}>
            {review}
          </Modal>
        )}
      </Guard>
    </FormalPage>
  )
}

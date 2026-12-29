import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Collapse } from 'antd'
import { Link, useSearchParams } from 'react-router-dom'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow } from '../../kit'
import { term } from '../shared'
import { useBacktestCompareController, useCompareLabels } from './compare-controller'
import { CompareModals } from './compare-modals'
import { CompareReportsPanel } from './compare-reports-panel'
import { CompareRunsPanel } from './compare-runs-panel'
import { CompareStrategyPanels } from './compare-strategy-panels'
import { PortfolioAllocatePanel } from './portfolio-allocate-panel'

export function BacktestComparePage() {
  const { tn, tf, t } = useCompareLabels()
  const c = useBacktestCompareController()
  const [query] = useSearchParams()

  return (
    <FormalPage
      title={`${tn('nav.backtests')} · ${tn('nav.backtestsCompare')}`}
      desc={tf('desc.backtestsCompare')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} disabled={c.busy} onClick={c.reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="comparisons.manage">
        <Alert type="info" showIcon message={tf('bt.compareHint')} />
        {c.error && <Alert type="error" showIcon message={term(t, c.error)} />}
        <KpiRow>
          <KpiCard label={t('m3bFamily')} value={c.families.length} testId="compare-families-kpi" />
          <KpiCard label={t('m3bVersion')} value={c.versions.length} />
          <KpiCard label={t('m3bRuns')} value={c.runItems.length} testId="compare-runs-kpi" />
          <KpiCard label={tf('ui.runDone')} value={c.succeeded} />
          <KpiCard label={tf('ui.runActive')} value={c.activeRuns} />
          <KpiCard label={t('m3bReports')} value={c.reports.length} />
        </KpiRow>
        <CompareRunsPanel
          busy={c.busy}
          error={c.error}
          runs={c.runs}
          runItems={c.runItems}
          selected={c.selected}
          setSelected={c.setSelected}
          onCompare={() => void c.compareSelected()}
          onOpenRun={(ref) => void c.openRun(ref)}
          onOpenVersion={(id) => void c.openVersion(id)}
          onReproduceRun={(row) => void c.reproduceRun(row)}
          onCancelRun={c.cancelRun}
        />
        <Collapse defaultActiveKey={query.has('prediction') ? ['versions'] : []} items={[
          { key: 'versions', label: tf('bt.settings'), children: <>
            <p>{tf('bt.settingsHint')} <Link to="/strategies">{tn('nav.strategies')}</Link></p>
            <CompareStrategyPanels
          canManage={c.canManage}
          busy={c.busy}
          families={c.families}
          family={c.family}
          onSelectFamily={(v) => {
            c.setFamily(v)
            c.setVersion('')
          }}
          onResetFamily={() => {
            c.setFamily('')
            c.setVersion('')
            c.setName('')
          }}
          versions={c.versions}
          version={c.version}
          onSelectVersion={c.setVersion}
          onOpenVersion={(id) => void c.openVersion(id)}
          selectedVersion={c.selectedVersion}
          rank={c.rank}
          kind={c.kind}
          onKindChange={c.setKind}
          name={c.name}
          onNameChange={c.setName}
          windowSize={c.windowSize}
          onWindowChange={c.setWindow}
          topk={c.topk}
          onTopkChange={c.setTopk}
          drop={c.drop}
          onDropChange={c.setDrop}
          predictions={c.predictions}
          prediction={c.prediction}
          onPredictionChange={c.setPrediction}
          engine={c.engine}
          onEngineChange={c.setEngine}
          onDerive={() => void c.derive()}
          onRunBacktest={() => void c.runBacktest()}
          onCreateFamily={() => void c.createFamily()}
        />
          </> },
          { key: 'portfolio', label: tf('bt.portfolio'), children: <>
            <p>{tf('bt.portfolioHint')} <Link to="/portfolios">{tn('nav.portfolios')}</Link></p>
            <PortfolioAllocatePanel runItems={c.runItems} selected={c.selected} />
          </> },
        ]} />
        <CompareReportsPanel
          busy={c.busy}
          reports={c.reports}
          cursor={c.cursor}
          onLoadMore={() => void c.loadMoreReports()}
          onOpenReport={(id) => void c.openReport(id)}
          onDownloadReport={(id) => void c.downloadReport(id)}
        />
        <CompareModals
          busy={c.busy}
          error={c.error}
          report={c.report}
          onCloseReport={() => c.setReport(undefined)}
          detail={c.detail}
          onCloseDetail={() => c.setDetail(undefined)}
          versionDetail={c.versionDetail}
          onCloseVersionDetail={() => c.setVersionDetail(undefined)}
          formatMetric={c.formatMetric}
          onOpenRun={(ref) => void c.openRun(ref)}
          onOpenVersion={(id) => void c.openVersion(id)}
          onDownloadReport={(id) => void c.downloadReport(id)}
        />
      </Guard>
    </FormalPage>
  )
}

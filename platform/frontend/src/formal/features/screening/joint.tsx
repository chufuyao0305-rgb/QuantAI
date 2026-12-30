import { ReloadOutlined } from '@ant-design/icons'
import { Alert, Button, Select } from 'antd'
import { FormalPage, Guard } from '../../components'
import { KpiCard, KpiRow } from '../../kit'
import { term } from '../shared'
import { useJointController } from './joint-controller'
import { JointMappingPanel } from './joint-mapping-panel'
import { JointDivergenceStatsPanel } from './joint-divergence-panel'
import { JointDetailModal, JointDraftModal } from './joint-modals'
import { JointSubmitPanel } from './joint-submit-panel'
import { JointDraftsPanel, JointRunsPanel } from './joint-tables'

/* ------------------------------------------------------------------ */
/* AI + 量化联合选股                                                    */
/* ------------------------------------------------------------------ */

export function JointScreensPage() {
  const c = useJointController()
  const { tn, tf, t } = c

  return (
    <FormalPage
      title={`${tn('nav.screening')} · ${tn('nav.screeningJoint')}`}
      desc={tf('desc.screeningJoint')}
      status="live"
      actions={
        <Button size="small" icon={<ReloadOutlined />} disabled={c.busy} onClick={c.reload}>
          {t('reload')}
        </Button>
      }
    >
      <Guard perm="joint.manage">
        <Alert
          type="warning"
          showIcon
          message={
            c.mode === 'deepseek_live'
              ? c.language === 'zh'
                ? '入选候选的 PIT 证据包将发送给 DeepSeek，共用上海自然月 20 元共享预算。'
                : 'Selected candidates’ PIT evidence bundles are sent to DeepSeek under the shared CNY 20 monthly budget (Asia/Shanghai).'
              : t('jointHint')
          }
        />
        <Select
          aria-label="Model transport"
          value={c.mode}
          onChange={c.setMode}
          disabled={c.busy}
          options={[
            { value: 'deepseek_live', label: 'DeepSeek Flash' },
            { value: 'replay', label: c.language === 'zh' ? '回放实网录制（0 费用）' : 'Replay recordings (0 cost)' },
          ]}
        />
        {c.error && (
          <Alert
            type="error"
            showIcon
            message={c.error === 'JOINT_SCREEN_SOURCE_MISSING' ? tf('screen.jointSourceMissing') : term(t, c.error)}
          />
        )}
        <KpiRow>
          <KpiCard label="5年湖研究源" value={c.lakeSources.filter((s) => s.available).length} testId="joint-lake-sources-kpi" />
          <KpiCard label={t('jointPrediction')} value={c.predictions.length} testId="joint-predictions-kpi" />
          <KpiCard label={t('jointMapping')} value={c.maps.length} />
          <KpiCard label={t('jointEmpty')} value={c.runs.length} foot={tf('ui.createdAt')} />
          <KpiCard label={tf('ui.runDone')} value={c.done} testId="joint-runs-kpi" />
          <KpiCard label={tf('ui.runActive')} value={c.active} />
          <KpiCard label={t('jointDrafts')} value={c.drafts.length} />
        </KpiRow>
        <div className="formal-grid-2">
          <JointSubmitPanel
            sourceKind={c.sourceKind}
            setSourceKind={c.setSourceKind}
            lakeSources={c.lakeSources}
            lakeTaskId={c.lakeTaskId}
            setLakeTaskId={c.setLakeTaskId}
            selectedLakeSource={c.selectedLakeSource}
            screenSources={c.screenSources}
            screenTaskId={c.screenTaskId}
            setScreenTaskId={c.setScreenTaskId}
            selectedScreenSource={c.selectedScreenSource}
            predictions={c.predictions}
            maps={c.maps}
            models={c.models}
            prediction={c.prediction}
            setPrediction={c.setPrediction}
            map={c.map}
            setMap={c.setMap}
            model={c.model}
            setModel={c.setModel}
            limit={c.limit}
            setLimit={c.setLimit}
            language={c.language}
            setLanguage={c.setLanguage}
            evidenceProfile={c.evidenceProfile}
            setEvidenceProfile={c.setEvidenceProfile}
            blindEval={c.blindEval}
            setBlindEval={c.setBlindEval}
            mode={c.mode}
            asOf={c.asOf}
            busy={c.busy}
            canSubmit={c.canSubmit}
            quote={c.quote}
            numeric={c.numeric}
            onPrecheck={c.precheck}
            onSubmit={c.submit}
          />
          <JointMappingPanel
            canMap={c.canMap}
            maps={c.maps}
            name={c.name}
            setName={c.setName}
            weight={c.weight}
            setWeight={c.setWeight}
            fusionMode={c.fusionMode}
            setFusionMode={c.setFusionMode}
            vetoAiThreshold={c.vetoAiThreshold}
            setVetoAiThreshold={c.setVetoAiThreshold}
            vetoPenalty={c.vetoPenalty}
            setVetoPenalty={c.setVetoPenalty}
            confidenceGating={c.confidenceGating}
            setConfidenceGating={c.setConfidenceGating}
            up={c.up}
            setUp={c.setUp}
            down={c.down}
            setDown={c.setDown}
            flat={c.flat}
            setFlat={c.setFlat}
            busy={c.busy}
            onSaveMap={c.saveMap}
          />
        </div>
        <JointRunsPanel
          items={c.items}
          runs={c.runs}
          error={c.error}
          cursor={c.cursor}
          busy={c.busy}
          onLoadMore={c.loadMoreRuns}
          onOpen={c.open}
          onCancel={c.cancel}
        />
        <JointDraftsPanel
          drafts={c.drafts}
          draftCursor={c.draftCursor}
          busy={c.busy}
          onLoadMore={c.loadMoreDrafts}
          onOpenDraft={c.openDraft}
        />
        <JointDivergenceStatsPanel />
        {c.view && (
          <JointDetailModal
            view={c.view}
            error={c.error}
            busy={c.busy}
            selection={c.selection}
            setSelection={c.setSelection}
            numeric={c.numeric}
            reason={c.reason}
            onClose={() => c.setView(undefined)}
            onCreateDraft={c.createDraft}
            onDownload={c.download}
          />
        )}
        {c.draftView && (
          <JointDraftModal
            draftView={c.draftView}
            onClose={() => c.setDraftView(undefined)}
            onOpenParent={(parent) => void c.open(parent)}
          />
        )}
      </Guard>
    </FormalPage>
  )
}

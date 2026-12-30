import {useEffect, useState} from 'react'
import {Alert, Button, Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'

export const modelZh = {modelsTitle:'研究模型配置', modelsHint:'模型配置只能选择服务端模型目录中的 DeepSeek 型号，调用按真实用量计费并受预算约束。配置保存后不可修改；变更参数须创建新配置版本。', modelsName:'配置名称', modelsTokens:'最大输出 Token', modelsSave:'保存配置版本', modelsEmpty:'暂无模型配置', modelsSaved:'配置版本已保存', modelsOffline:'供应商 / 型号', modelsLimit:'最多显示最近 50 个配置版本', modelsFailure:'模型配置操作失败，请刷新后重试。', modelsStatus:'状态', modelsEnabled:'启用', modelsDisabled:'已停用', modelsDisable:'停用', modelsEnable:'重新启用', modelsDisableConfirm:'停用后不能再用于新的研究预检与提交；已提交的任务和历史报告不受影响。确认停用？', modelsRuns:'研究运行引用', modelsCreated:'创建时间', modelsTotal:'配置版本', modelsActiveCount:'可用于新研究', modelsExisting:'相同参数的配置版本已存在，未新建。', MODEL_CONFIG_DISABLED:'该模型配置已停用，请选择其他配置或由管理员重新启用。',
 modelsLegacy:'历史模拟（已退役）', modelsLegacyHint:'旧版离线模拟配置，不调用真实模型。仅为已有报告保留可追溯性，不能重新启用；升级时已按相同名称和输出上限生成 DeepSeek 配置。',
 MODEL_CONFIG_LEGACY:'历史模拟配置已退役，请选择 DeepSeek 配置。',
 ANALYSIS_MODE_RETIRED:'离线模拟模式已退役，请改用 DeepSeek 实网或回放。', ANALYSIS_WORKFLOW_RETIRED:'该工作流版本已退役，请选择当前可用的工作流。',
 ANALYSIS_DATA_SYNTHETIC:'所选数据是合成样例，AI 研究只接受真实数据源。', ANALYSIS_DATA_NOT_AUTHORIZED:'当前工作区未获授权使用该真实数据快照。',
 ANALYSIS_REPLAY_MISSING:'没有相同输入的实网录制，请先运行一次 DeepSeek 实网分析。',
 JOINT_MODE_RETIRED:'离线模拟模式已退役，请改用 DeepSeek 实网或回放。', JOINT_DATA_SYNTHETIC:'候选包含合成证券，联合选股只接受真实标的。',
 JOINT_REPLAY_MISSING:'部分候选没有相同证据的实网录制，请先用 DeepSeek 实网运行一次。',
 MULTI_AGENT_REPLAY_MISSING:'没有相同证据的多智能体实网录制，请先用 DeepSeek 实网运行一次。',
 DEEPSEEK_ENDPOINT_INVALID:'DeepSeek 端点配置无效：覆盖地址只允许本机测试替身。',
 REPLAY_RECORDING_MISSING:'回放录制不存在或不属于当前工作区。', REPLAY_INTEGRITY_FAILED:'回放录制完整性校验失败。',
 ANALYSIS_INPUT_MISSING:'研究输入缺失或与当前工作区不匹配，请重新选择标的、模型与截止日。', ANALYSIS_AS_OF_MISMATCH:'截止日期与所选证据快照不一致。',
 ANALYSIS_PRECHECK_STALE:'预检已过期或预算策略已变化，请重新预检。', ANALYSIS_PRECHECK_MISMATCH:'预检后输入已变化，请重新预检。',
 ANALYSIS_EXECUTION_MODE_UNSUPPORTED:'所选工作流不支持多智能体执行模式。', ANALYSIS_WORKFLOW_INVALID:'自定义工作流不支持改动研究重点或执行模式，请恢复默认后重试。',
 ANALYSIS_SOURCE_CHANGED:'执行前数据源发生变化，请重新发起研究。', ANALYSIS_FAILED:'研究执行失败，请查看任务事件或稍后重试。', ANALYSIS_SUBMIT_STALE:'提交时的预检凭证已失效，请重新预检。',
 MODEL_CONFIG_MISMATCH:'模型配置与预检时不一致，请重新预检。', ENGINE_EVIDENCE_REQUIRED:'缺少研究证据，无法启动引擎。', ENGINE_INVALID_LIMIT:'引擎参数超出允许范围。',
 MULTI_AGENT_TOOL_MARKUP_LEAK:'多智能体输出包含未执行的工具调用标记，已拒绝。'}
export const modelEn:Record<keyof typeof modelZh,string> = {modelsTitle:'Research model configurations',modelsHint:'Configurations can only reference DeepSeek models from the server catalog; calls are billed by actual usage within budgets. Saved configurations are immutable; create a new configuration version to change parameters.',modelsName:'Configuration name',modelsTokens:'Maximum output tokens',modelsSave:'Save configuration version',modelsEmpty:'No model configurations',modelsSaved:'Configuration version saved',modelsOffline:'Provider / model',modelsLimit:'Showing up to 50 recent configuration versions',modelsFailure:'Model configuration request failed. Refresh and retry.',modelsStatus:'Status',modelsEnabled:'Enabled',modelsDisabled:'Disabled',modelsDisable:'Disable',modelsEnable:'Re-enable',modelsDisableConfirm:'Disabled configurations cannot be used for new research prechecks or submissions. Submitted tasks and past reports are unaffected. Disable?',modelsRuns:'Research runs',modelsCreated:'Created at',modelsTotal:'Configuration versions',modelsActiveCount:'Available for new research',modelsExisting:'A configuration version with identical parameters already exists; nothing new was created.',MODEL_CONFIG_DISABLED:'This model configuration is disabled. Choose another one or ask an administrator to re-enable it.',
 modelsLegacy:'Legacy simulation (retired)', modelsLegacyHint:'Former offline simulation configuration with no real model calls. Kept only so existing reports stay traceable and cannot be re-enabled; the upgrade created a DeepSeek configuration with the same name and output limit.',
 MODEL_CONFIG_LEGACY:'Legacy simulation configurations are retired. Choose a DeepSeek configuration.',
 ANALYSIS_MODE_RETIRED:'The offline simulation mode is retired. Use DeepSeek live or replay.', ANALYSIS_WORKFLOW_RETIRED:'This workflow version is retired. Choose a current workflow.',
 ANALYSIS_DATA_SYNTHETIC:'The selected data is a synthetic sample; AI research only accepts real data sources.', ANALYSIS_DATA_NOT_AUTHORIZED:'This workspace is not authorized to use that real data snapshot.',
 ANALYSIS_REPLAY_MISSING:'No live recording exists for identical inputs. Run a DeepSeek live analysis first.',
 JOINT_MODE_RETIRED:'The offline simulation mode is retired. Use DeepSeek live or replay.', JOINT_DATA_SYNTHETIC:'Candidates include synthetic instruments; joint screening only accepts real instruments.',
 JOINT_REPLAY_MISSING:'Some candidates have no live recording for identical evidence. Run once with DeepSeek live first.',
 MULTI_AGENT_REPLAY_MISSING:'No multi-agent live recording exists for identical evidence. Run once with DeepSeek live first.',
 DEEPSEEK_ENDPOINT_INVALID:'Invalid DeepSeek endpoint: overrides are only allowed for the local test double.',
 REPLAY_RECORDING_MISSING:'The replay recording is missing or belongs to another workspace.', REPLAY_INTEGRITY_FAILED:'Replay recording integrity check failed.',
 ANALYSIS_INPUT_MISSING:'Research inputs are missing or do not match this workspace. Re-select the instrument, model and cutoff.', ANALYSIS_AS_OF_MISMATCH:'The cutoff date does not match the selected evidence snapshot.',
 ANALYSIS_PRECHECK_STALE:'The precheck expired or the budget policy changed. Precheck again.', ANALYSIS_PRECHECK_MISMATCH:'Inputs changed after precheck. Precheck again.',
 ANALYSIS_EXECUTION_MODE_UNSUPPORTED:'The selected workflow does not support multi-agent execution.', ANALYSIS_WORKFLOW_INVALID:'This custom workflow does not allow changing the research focus or execution mode. Restore defaults and retry.',
 ANALYSIS_SOURCE_CHANGED:'The data source changed before execution. Start a new research run.', ANALYSIS_FAILED:'Research execution failed. Inspect task events or retry later.', ANALYSIS_SUBMIT_STALE:'The precheck token expired at submission. Precheck again.',
 MODEL_CONFIG_MISMATCH:'The model configuration differs from the precheck. Precheck again.', ENGINE_EVIDENCE_REQUIRED:'Evidence is missing; the engine cannot start.', ENGINE_INVALID_LIMIT:'Engine parameters are outside the allowed range.',
 MULTI_AGENT_TOOL_MARKUP_LEAK:'Multi-agent output contained unexecuted tool-call markup and was rejected.'}
type Model = {id:string;name:string;provider:string;model:string;max_output_tokens:number;input_hash:string;legacy?:boolean}
export default function Models({api,onExpired,canManage}:{api:Api;onExpired:()=>void;canManage:boolean}) {
 const {t}=useTranslation()
 const [items,setItems]=useState<Model[]>(); const [name,setName]=useState(''); const [tokens,setTokens]=useState(4096)
 const [busy,setBusy]=useState(false); const [error,setError]=useState(false); const [saved,setSaved]=useState(false); const [revision,refresh]=useState(0)
 useEffect(()=>{let active=true;setError(false);api<{items:Model[]}>('model-configs').then(r=>{if(active)setItems(r.items)}).catch(e=>{if(active){setError(true);if(e==='expired')onExpired()}});return()=>{active=false}},[api,onExpired,revision])
 return <section><h3>{t('modelsTitle')}</h3><p>{t('modelsHint')}</p>
 <Button disabled={busy} onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>
 {error&&<Alert type="error" message={t('modelsFailure')}/>}{saved&&<Alert type="success" message={t('modelsSaved')}/>}
 {!items&&!error&&<Spin/>}{items?.length===0&&<p>{t('modelsEmpty')}</p>}
 {items?.map(m=><article key={m.id}><p>{m.name} · {m.provider} / {m.model}{m.legacy&&<> · <span title={t('modelsLegacyHint')}>{t('modelsLegacy')}</span></>}</p><p>{t('modelsTokens')}: {m.max_output_tokens}</p><code>{m.id}</code></article>)}
 <p>{t('modelsLimit')}</p>
 {canManage&&<form onSubmit={async e=>{e.preventDefault();setBusy(true);setError(false);setSaved(false);try{await api('model-configs',{name:name.trim(),max_output_tokens:tokens});setSaved(true);refresh(n=>n+1)}catch(e){setError(true);if(e==='expired')onExpired()}finally{setBusy(false)}}}>
 <label>{t('modelsName')}<input value={name} maxLength={80} required disabled={busy} onChange={e=>{setName(e.target.value);setSaved(false)}}/></label>
 <label>{t('modelsTokens')}<input type="number" min={64} max={4096} step={1} required disabled={busy} value={tokens} onChange={e=>{setTokens(e.target.valueAsNumber);setSaved(false)}}/></label>
 <Button htmlType="submit" disabled={busy||!name.trim()||!Number.isInteger(tokens)||tokens<64||tokens>4096}>{t('modelsSave')}</Button>
 </form>}</section>
}

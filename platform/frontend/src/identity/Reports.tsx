import {EvidenceDetails} from './DailyHistory'
import {useEffect,useState} from 'react'
import {Alert,Button,Modal,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'
export const engineZh={reportEngine:'执行引擎',reportEngineHint:'TradingAgents 实际编排，模型响应来自 DeepSeek 实网或其实网录制回放。',reportInputTokens:'输入 Token',reportOutputTokens:'输出 Token',reportEngineEvents:'引擎事件'}
export const engineEn:Record<keyof typeof engineZh,string>={reportEngine:'Execution engine',reportEngineHint:'Actual TradingAgents orchestration with DeepSeek live responses or replays of their recordings.',reportInputTokens:'Input tokens',reportOutputTokens:'Output tokens',reportEngineEvents:'Engine events'}
export const reportZh={reportsTitle:'研究报告',reportsHint:'报告由 DeepSeek 实网生成或回放实网录制；迁移前的历史模拟报告会单独标注。不构成投资建议。',reportsEmpty:'暂无已完成报告',reportOpen:'查看报告',reportDownload:'导出报告 JSON',reportClose:'关闭报告',reportFacts:'事实与证据',reportInferences:'推断',reportRisks:'风险',reportUncertainties:'不确定性',reportNone:'无',reportError:'报告读取失败或完整性校验未通过，请刷新重试。',reportSnapshot:'证据快照',reportModel:'模型版本',reportAsOf:'证据截止日期',reportHash:'报告摘要',reportStrategy:'以此报告创建策略',SYNTHETIC_DATA_REFERENCE:'合成数据引用',SYNTHETIC_ONLY:'仅合成数据',NOT_INVESTMENT_ANALYSIS:'不是投资分析',HISTORICAL_AVAILABILITY_UNVERIFIED:'历史可得时间未验证'}
export const reportEn:Record<keyof typeof reportZh,string>={reportsTitle:'Research reports',reportsHint:'Reports are generated live by DeepSeek or replayed from live recordings; pre-migration legacy simulation reports are labeled separately. Not investment advice.',reportsEmpty:'No completed reports',reportOpen:'View report',reportDownload:'Export report JSON',reportClose:'Close report',reportFacts:'Facts and evidence',reportInferences:'Inferences',reportRisks:'Risks',reportUncertainties:'Uncertainties',reportNone:'None',reportError:'Report unavailable or integrity verification failed. Refresh and retry.',reportSnapshot:'Evidence snapshot',reportModel:'Model version',reportAsOf:'Evidence cutoff',reportHash:'Report hash',reportStrategy:'Create strategy from report',SYNTHETIC_DATA_REFERENCE:'Synthetic data reference',SYNTHETIC_ONLY:'Synthetic data only',NOT_INVESTMENT_ANALYSIS:'Not investment analysis',HISTORICAL_AVAILABILITY_UNVERIFIED:'Historical availability unverified'}
type Item={id:string;created_at:string;sha256:string}
type Detail=Item&{report:{engine?:string;engine_result?:{commit:string;usage:{inputTokens:number;outputTokens:number};events:{seq:number;type:string}[]}|null;inputs:{dataset_version_id:string;model_config_version_id:string;as_of:string};facts:{code:string;snapshot_id:string;sha256:string}[];inferences:string[];risks:string[];uncertainties:string[]}}
export default function Reports({api,onExpired,onStrategy}:{api:Api;onExpired:()=>void;onStrategy?:(id:string)=>void}){
 const {t}=useTranslation();const [items,setItems]=useState<Item[]>();const [cursor,setCursor]=useState<string|null>(null);const [next,setNext]=useState<string|null>(null);const [history,setHistory]=useState<(string|null)[]>([]);const [revision,refresh]=useState(0);const [error,setError]=useState(false);const [id,setId]=useState<string>()
 useEffect(()=>{let active=true;setItems(undefined);setNext(null);setError(false);api<{items:Item[];next_cursor:string|null}>('reports'+(cursor?'?cursor='+encodeURIComponent(cursor):'')).then(r=>{if(active){setItems(r.items);setNext(r.next_cursor)}}).catch(e=>{if(active){setError(true);if(e==='expired')onExpired()}});return()=>{active=false}},[api,onExpired,cursor,revision])

 return <section id="research-reports"><h3>{t('reportsTitle')}</h3><p>{t('reportsHint')}</p><Button onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>{error&&<Alert type="error" message={t('reportError')}/>}{!items&&!error&&<Spin/>}{items?.length===0&&<p>{t('reportsEmpty')}</p>}
 {items?.map(r=><article key={r.id}><p>{r.created_at} · {r.id}</p><Button onClick={()=>setId(r.id)}>{t('reportOpen')}</Button>{onStrategy&&<Button onClick={()=>onStrategy(r.id)}>{t('reportStrategy')}</Button>}</article>)}
 <Button disabled={!items||!history.length} onClick={()=>{setCursor(history[history.length-1]);setHistory(history.slice(0,-1))}}>{t('qualityPrevious')}</Button><Button disabled={!items||!next} onClick={()=>{setHistory([...history,cursor]);setCursor(next)}}>{t('qualityNext')}</Button>
 {id&&<ReportViewer api={api} onExpired={onExpired} id={id} onClose={()=>setId(undefined)}/> }
 </section>
}

export function ReportViewer({api,onExpired,id,onClose}:{api:Api;onExpired:()=>void;id:string;onClose:()=>void}){
 const {t}=useTranslation()
 const [evidence,setEvidence]=useState<string>();
 const [detail,setDetail]=useState<Detail>()
 const [detailError,setDetailError]=useState(false)
 useEffect(()=>{let active=true;setDetail(undefined);setDetailError(false);if(id)api<Detail>('reports/'+id).then(r=>{if(active){if(r.id!==id)throw 'missing';setDetail(r)}}).catch(e=>{if(active){setDetailError(true);if(e==='expired')onExpired()}});return()=>{active=false}},[api,id])
 return <> {id&&<Modal open={!evidence} title={t('reportsTitle')} onCancel={()=>onClose()} footer={<Button onClick={()=>onClose()}>{t('reportClose')}</Button>}>
 {detailError?<Alert type="error" message={t('reportError')}/>:!detail?<Spin/>:<><Alert type="warning" message={t('reportsHint')}/><p>{t('reportSnapshot')}: {detail.report.inputs.dataset_version_id}</p><p>{t('reportModel')}: {detail.report.inputs.model_config_version_id}</p><p>{t('reportAsOf')}: {detail.report.inputs.as_of}</p><p style={{overflowWrap:'anywhere'}}>{t('reportHash')}: {detail.sha256}</p>
 {detail.report.engine_result&&<><h4>{t('reportEngine')}</h4><p>{t('reportEngineHint')}</p><p>{detail.report.engine} · {detail.report.engine_result.commit}</p><p>{t('reportInputTokens')}: {detail.report.engine_result.usage.inputTokens} · {t('reportOutputTokens')}: {detail.report.engine_result.usage.outputTokens}</p><h4>{t('reportEngineEvents')}</h4><ol>{detail.report.engine_result.events.map(e=><li key={e.seq}>{e.seq} · {e.type}</li>)}</ol></>}
 <h4>{t('reportFacts')}</h4>{detail.report.facts.map((f,n)=><p key={n} style={{overflowWrap:'anywhere'}}>{t(f.code)} · {f.snapshot_id} · {f.sha256}</p>)}
 {(['inferences','risks','uncertainties'] as const).map((key,n)=><div key={key}><h4>{t(['reportInferences','reportRisks','reportUncertainties'][n])}</h4>{detail.report[key].length?detail.report[key].map((v,i)=><p key={i}>{t(v)}</p>):<p>{t('reportNone')}</p>}</div>)}
 <Button onClick={()=>setEvidence(detail.report.inputs.dataset_version_id)}>{t('historyTitle')}</Button><a href={'/api/v1/reports/'+id+'/download'}>{t('reportDownload')}</a></>}
 </Modal>}{evidence&&<EvidenceDetails onNavigate={onClose} snapshotId={evidence} api={api} onExpired={onExpired} onClose={()=>setEvidence(undefined)}/>}
 </>
}

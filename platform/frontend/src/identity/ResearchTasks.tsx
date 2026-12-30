import {useEffect,useState} from 'react'
import {Alert,Button,Popconfirm,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import {ReportViewer} from './Reports'
import type {Api} from './Watchlists'
export const researchTaskZh={researchTasks:'我的研究任务',researchTasksHint:'最近20项研究任务；完成报告可在研究报告区域查看。',researchTasksEmpty:'暂无研究任务',researchCancelAsk:'取消此研究任务？',researchCancel:'取消研究任务',TASK_NOT_CANCELLABLE:'任务当前状态无法取消。',TASK_FAILED:'任务执行失败，请查看任务详情。'}
export const researchTaskEn:Record<keyof typeof researchTaskZh,string>={researchTasks:'My research tasks',researchTasksHint:'Latest 20 research tasks. Completed reports are available in Research reports.',researchTasksEmpty:'No research tasks',researchCancelAsk:'Cancel this research task?',researchCancel:'Cancel research task',TASK_NOT_CANCELLABLE:'The task cannot be cancelled in its current state.',TASK_FAILED:'The task failed. Open task details.'}
type Task={task_id:string;status:string;can_cancel:boolean;error_code:string|null}
export default function ResearchTasks({api,onExpired}:{api:Api;onExpired:()=>void}){
 const {t}=useTranslation();const [items,setItems]=useState<Task[]>();const [error,setError]=useState(false);const [revision,refresh]=useState(0);const [busy,setBusy]=useState(false);const [reportId,setReportId]=useState<string>()
 useEffect(()=>{
  let active=true
  let timer:ReturnType<typeof setTimeout>|undefined
  const load=async()=>{
   try{
    const result=await api<{items:Task[]}>('analyses')
    if(active){setItems(result.items);setError(false)}
   }catch(e){
    if(active){setError(true);if(e==='expired'){onExpired();return}}
   }
   if(active)timer=setTimeout(load,3000)
  }
  void load()
  return()=>{active=false;clearTimeout(timer)}
 },[api,onExpired,revision])
 return <section><h3>{t('researchTasks')}</h3><p>{t('researchTasksHint')}</p><Button disabled={busy} onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>{error&&<Alert type="error" message={t('taskError')}/>}{!items&&!error&&<Spin/>}{items?.length===0&&<p>{t('researchTasksEmpty')}</p>}
 {items?.map(task=><article key={task.task_id}><p>{task.task_id} · {t(task.status)}</p>{task.status==='succeeded'&&<Button onClick={()=>setReportId(task.task_id)}>{t('reportOpen')}</Button>}{task.error_code&&<Alert type="error" message={t('taskError')}/>}{task.can_cancel&&<Popconfirm title={t('researchCancelAsk')} okText={t('confirm')} cancelText={t('keep')} onConfirm={async()=>{setBusy(true);setError(false);try{await api('analyses/'+task.task_id+'/cancel',{reason:'user_request'});refresh(n=>n+1)}catch(e){setError(true);if(e==='expired')onExpired()}finally{setBusy(false)}}}><Button disabled={busy}>{t('researchCancel')}</Button></Popconfirm>}</article>)}
 {reportId&&<ReportViewer api={api} onExpired={onExpired} id={reportId} onClose={()=>setReportId(undefined)}/>}
 </section>
}

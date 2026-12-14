import {useEffect,useState} from 'react'
import {Alert,Button,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
export const healthZh={healthTitle:'服务状态',healthReady:'服务就绪',healthDegraded:'服务未就绪',healthHint:'进程心跳仅表示近期活动；任务执行能力需结合任务记录。',health_database:'数据库',health_schema:'数据库版本',health_broker:'任务队列连接',health_artifacts:'文件目录',health_worker:'Worker 活动',health_coordinator:'协调器活动',healthUp:'正常',healthDown:'异常'}
export const healthEn:Record<keyof typeof healthZh,string>={healthTitle:'Service status',healthReady:'Service ready',healthDegraded:'Service not ready',healthHint:'Heartbeats show recent process activity. Check task history for execution results.',health_database:'Database',health_schema:'Database revision',health_broker:'Queue connection',health_artifacts:'Artifact directory',health_worker:'Worker activity',health_coordinator:'Coordinator activity',healthUp:'Healthy',healthDown:'Unhealthy'}
type Health={ready:boolean;checks:Record<string,boolean>}
export default function ServiceHealth({onExpired}:{onExpired:()=>void}) {
 const {t}=useTranslation();const [data,setData]=useState<Health>();const [error,setError]=useState(false);const [revision,refresh]=useState(0)
 useEffect(()=>{let active=true;setData(undefined);setError(false)
 fetch('/api/v1/health/ready').then(async r=>{if(r.status===401){if(active)onExpired();return}const body=await r.json();if(!body.data?.checks)throw new Error();if(active)setData(body.data)}).catch(()=>{if(active)setError(true)})
 return()=>{active=false}},[revision,onExpired])
 return <section><h3>{t('healthTitle')}</h3><p>{t('healthHint')}</p><Button onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>
 {error&&<Alert type="error" message={t('unavailable')}/>}{!data&&!error&&<Spin/>}
 {data&&<><Alert type={data.ready?'success':'warning'} message={t(data.ready?'healthReady':'healthDegraded')}/>{Object.entries(data.checks).map(([key,ok])=><p key={key}>{t('health_'+key)}: {t(ok?'healthUp':'healthDown')}</p>)}</>}
 </section>
}

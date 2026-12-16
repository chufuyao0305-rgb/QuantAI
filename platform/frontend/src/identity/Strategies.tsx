import {useEffect,useState} from 'react'
import {Alert,Button,Input,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'

export const strategyZh={strategiesTitle:'策略模板',strategiesHint:'仅合成规则策略（收盘动量），不构成投资建议。',strategiesEmpty:'暂无策略',strategyName:'策略名称',strategyWindow:'动量窗口',strategyCreate:'创建策略',strategyKind:'类型',strategyError:'策略读取或创建失败，请重试。',strategyBacktest:'使用此版本回测',strategySource:'来源研究报告',strategySourceClear:'移除来源引用'}
export const strategyEn:Record<keyof typeof strategyZh,string>={strategiesTitle:'Strategy templates',strategiesHint:'Synthetic rule strategies (close momentum) only; not investment advice.',strategiesEmpty:'No strategies',strategyName:'Strategy name',strategyWindow:'Momentum window',strategyCreate:'Create strategy',strategyKind:'Kind',strategyError:'Strategy read or create failed. Retry.',strategyBacktest:'Backtest this version',strategySource:'Source research report',strategySourceClear:'Remove source reference'}

type Strategy={id:string;name:string;kind:string;params:{window:number};created_at:string;provenance?:{report_id?:string}}
export default function Strategies({api,onExpired,canCreate,onBacktest,selectedReport}:{api:Api;onExpired:()=>void;canCreate:boolean;onBacktest?:(id:string)=>void;selectedReport?:{id:string}}){
 const {t}=useTranslation();const [sourceReport,setSourceReport]=useState('');
 useEffect(()=>{if(selectedReport)setSourceReport(selectedReport.id)},[selectedReport]);const [items,setItems]=useState<Strategy[]>();const [revision,refresh]=useState(0);const [error,setError]=useState(false);const [name,setName]=useState('');const [lookback,setLookback]=useState(1);const [busy,setBusy]=useState(false)
 useEffect(()=>{let active=true;setItems(undefined);setError(false);api<{items:Strategy[]}>('strategies').then(r=>{if(active)setItems(r.items)}).catch(e=>{if(active){setError(true);if(e==='expired')onExpired()}});return()=>{active=false}},[api,onExpired,revision])
 async function create(){setBusy(true);setError(false);try{await api('strategies',{name,kind:'close_momentum',params:{window:lookback},...(sourceReport?{source_report_id:sourceReport}:{})});setName('');refresh(n=>n+1)}catch(e){setError(true);if(e==='expired')onExpired()}finally{setBusy(false)}}
 return <section id="research-strategies"><h3>{t('strategiesTitle')}</h3><p>{t('strategiesHint')}</p><Button onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>{error&&<Alert type="error" message={t('strategyError')}/>}{!items&&!error&&<Spin/>}{items?.length===0&&<p>{t('strategiesEmpty')}</p>}
 {items?.map(s=><article key={s.id}><p>{s.name} · {t('strategyKind')}: {s.kind} · {t('strategyWindow')}: {s.params.window} · {s.provenance?.report_id}</p>{onBacktest&&<Button onClick={()=>onBacktest(s.id)}>{t('strategyBacktest')}</Button>}</article>)}
 {canCreate&&<>{sourceReport&&<p>{t('strategySource')}: {sourceReport}<Button onClick={()=>setSourceReport('')}>{t('strategySourceClear')}</Button></p>}<Input aria-label={t('strategyName')} value={name} onChange={e=>setName(e.target.value)} placeholder={t('strategyName')}/><Input aria-label={t('strategyWindow')} type="number" min={1} max={30} value={lookback} onChange={e=>setLookback(Number(e.target.value))}/><Button disabled={busy||!name.trim()} onClick={create}>{t('strategyCreate')}</Button></>}
 </section>
}

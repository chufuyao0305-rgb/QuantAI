import {useEffect,useState} from 'react'
import {Alert,Button,Input,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'

export const datasetZh={datasetsTitle:'数据集',datasetsHint:'合成多证券数据集，非市场证据。',datasetsEmpty:'暂无数据集',datasetName:'数据集名称',datasetSecurities:'证券数',datasetSessions:'会话数',datasetSeed:'种子',datasetCreate:'创建数据集',datasetError:'数据集读取或创建失败，请重试。'}
export const datasetEn:Record<keyof typeof datasetZh,string>={datasetsTitle:'Datasets',datasetsHint:'Synthetic multi-security datasets; not market evidence.',datasetsEmpty:'No datasets',datasetName:'Dataset name',datasetSecurities:'Securities',datasetSessions:'Sessions',datasetSeed:'Seed',datasetCreate:'Create dataset',datasetError:'Dataset read or create failed. Retry.'}

export const factorZh={factorTitle:'因子版本',factorWindow:'历史窗口（会话）',factorAvailable:'可得时点',factorSource:'数据来源'}
export const factorEn:Record<keyof typeof factorZh,string>={factorTitle:'Factor version',factorWindow:'History window (sessions)',factorAvailable:'Available at',factorSource:'Data source'}
type Dataset={id:string;name:string;config:{securities:number;sessions:number;seed:number};created_at:string;factor_version:string;factor_spec:{expressions:Record<string,string>;window_sessions:number;available_at:string;source:string}}
export default function Datasets({api,onExpired,canCreate}:{api:Api;onExpired:()=>void;canCreate:boolean}){
 const {t}=useTranslation();const [items,setItems]=useState<Dataset[]>();const [revision,refresh]=useState(0);const [error,setError]=useState(false);const [name,setName]=useState('');const [sec,setSec]=useState(5);const [sess,setSess]=useState(60);const [seed,setSeed]=useState(42);const [busy,setBusy]=useState(false)
 useEffect(()=>{let active=true;setItems(undefined);setError(false);api<{items:Dataset[]}>('datasets').then(r=>{if(active)setItems(r.items)}).catch(e=>{if(active){setError(true);if(e==='expired')onExpired()}});return()=>{active=false}},[api,onExpired,revision])
 async function create(){setBusy(true);setError(false);try{await api('datasets',{name,kind:'synthetic_multi',config:{securities:sec,sessions:sess,seed}});setName('');refresh(n=>n+1)}catch(e){setError(true);if(e==='expired')onExpired()}finally{setBusy(false)}}
 return <section id="ml-datasets"><h3>{t('datasetsTitle')}</h3><p>{t('datasetsHint')}</p><Button onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>{error&&<Alert type="error" message={t('datasetError')}/>}{!items&&!error&&<Spin/>}{items?.length===0&&<p>{t('datasetsEmpty')}</p>}
 {items?.map(d=><article key={d.id}><p>{d.name} · {t('datasetSecurities')}: {d.config.securities} · {t('datasetSessions')}: {d.config.sessions} · {t('datasetSeed')}: {d.config.seed}</p><p style={{overflowWrap:'anywhere'}}>{t('factorTitle')}: {d.factor_version}</p><p>{t('factorWindow')}: {d.factor_spec.window_sessions} · {t('factorAvailable')}: {d.factor_spec.available_at}</p>{Object.entries(d.factor_spec.expressions).map(([name,formula])=><p key={name}>{name}: {formula}</p>)}</article>)}
 {canCreate&&<><Input aria-label={t('datasetName')} value={name} onChange={e=>setName(e.target.value)} placeholder={t('datasetName')}/><Input aria-label={t('datasetSecurities')} type="number" min={3} max={20} value={sec} onChange={e=>setSec(Number(e.target.value))}/><Input aria-label={t('datasetSessions')} type="number" min={20} max={120} value={sess} onChange={e=>setSess(Number(e.target.value))}/><Input aria-label={t('datasetSeed')} type="number" value={seed} onChange={e=>setSeed(Number(e.target.value))}/><Button disabled={busy||!name.trim()} onClick={create}>{t('datasetCreate')}</Button></>}
 </section>
}

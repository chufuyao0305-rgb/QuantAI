import {useEffect,useState,useRef} from 'react'
import {Alert,Button,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'
export const sourceZh = {sourcesTitle:'数据源配置',sourceHint:'仅本地样本。停用阻止新同步，不撤销历史读取或取消已排队任务。',sourceOn:'启用同步',sourceOff:'停用同步',sourceUnauthorized:'未获当前工作区授权',sourceVersion:'配置版本',SOURCE_DISABLED:'数据源已停用，请先启用。',onlineEnd:'在线日线截止日期',onlineRun:'手动同步 000001.SZ',onlineHint:'最多八行日线、两次请求，无自动重试。仅查看，不可回测。'}
export const sourceEn:Record<keyof typeof sourceZh,string> = {sourcesTitle:'Data sources',sourceHint:'Local samples only. Disabling blocks new syncs; history and queued tasks remain available.',sourceOn:'Enable sync',sourceOff:'Disable sync',sourceUnauthorized:'Not authorized for this workspace',sourceVersion:'Configuration version',SOURCE_DISABLED:'Source disabled. Enable it before syncing.',onlineEnd:'Online daily history end date',onlineRun:'Sync 000001.SZ manually',onlineHint:'Up to eight daily bars and two requests. No automatic retries. Viewing only; no backtest.'}
type Source={source_id:string;enabled:boolean;version:number;authorized:boolean}
export default function Sources({api,onExpired}:{api:Api;onExpired:()=>void}) {
 const [end,setEnd]=useState(''); const key=useRef(crypto.randomUUID());
 const {t}=useTranslation(); const [items,setItems]=useState<Source[]>(); const [error,setError]=useState(false); const [busy,setBusy]=useState(false); const [revision,refresh]=useState(0)
 useEffect(()=>{let active=true; setError(false); api<{items:Source[]}>('data-sources').then(r=>{if(active)setItems(r.items)}).catch(e=>{if(active){setError(true);if(e==='expired')onExpired()}});return()=>{active=false}},[api,onExpired,revision])
 return <section><h3>{t('sourcesTitle')}</h3><p>{t('sourceHint')}</p><Button onClick={()=>refresh(n=>n+1)} disabled={busy}>{t('reload')}</Button>
 {error&&<Alert type="error" message={t('unavailable')}/>}{!items&&!error&&<Spin/>}
 {items?.map(s=><article key={s.source_id}><p>{t(s.source_id)} · {t('sourceVersion')}: {s.version}</p>{!s.authorized?<p>{t('sourceUnauthorized')}</p>:<Button disabled={busy} onClick={async()=>{setBusy(true);setError(false);try{await api('data-sources/'+s.source_id,{enabled:!s.enabled,expected_version:s.version},undefined,'PUT');refresh(n=>n+1)}catch(e){setError(true);if(e==='expired')onExpired()}finally{setBusy(false)}}}>{t(s.enabled?'sourceOff':'sourceOn')}</Button>}</article>)}
 {items?.some(s=>s.source_id==='zhitu'&&s.authorized&&s.enabled)&&<div><p>{t('onlineHint')}</p><label>{t('onlineEnd')}<input type="date" value={end} disabled={busy} onChange={e=>{setEnd(e.target.value);key.current=crypto.randomUUID()}}/></label>
 <Button disabled={busy||!end} onClick={async()=>{setBusy(true);setError(false);try{await api('data-syncs/online',{end_date:end},key.current);window.location.reload()}catch(e){setError(true);if(e==='expired')onExpired();setBusy(false)}}}>{t('onlineRun')}</Button></div>}
 </section>
}

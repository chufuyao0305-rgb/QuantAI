import {useEffect, useState} from 'react'
import {Alert, Button, Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'

export const modelZh = {modelsTitle:'研究模型配置', modelsHint:'当前仅离线契约测试模型，不调用真实模型，不生成投资分析。配置保存后不可修改；变更参数须创建新配置版本。', modelsName:'配置名称', modelsTokens:'最大输出 Token', modelsSave:'保存配置版本', modelsEmpty:'暂无模型配置', modelsSaved:'配置版本已保存', modelsOffline:'离线契约测试', modelsLimit:'最多显示最近 50 个配置版本', modelsFailure:'模型配置操作失败，请刷新后重试。'}
export const modelEn:Record<keyof typeof modelZh,string> = {modelsTitle:'Research model configurations',modelsHint:'Offline contract fixture only. No live model calls or investment analysis. Saved configurations are immutable; create a new configuration version to change parameters.',modelsName:'Configuration name',modelsTokens:'Maximum output tokens',modelsSave:'Save configuration version',modelsEmpty:'No model configurations',modelsSaved:'Configuration version saved',modelsOffline:'Offline contract test',modelsLimit:'Showing up to 50 recent configuration versions',modelsFailure:'Model configuration request failed. Refresh and retry.'}
type Model = {id:string;name:string;model:string;max_output_tokens:number;input_hash:string}
export default function Models({api,onExpired,canManage}:{api:Api;onExpired:()=>void;canManage:boolean}) {
 const {t}=useTranslation()
 const [items,setItems]=useState<Model[]>(); const [name,setName]=useState(''); const [tokens,setTokens]=useState(512)
 const [busy,setBusy]=useState(false); const [error,setError]=useState(false); const [saved,setSaved]=useState(false); const [revision,refresh]=useState(0)
 useEffect(()=>{let active=true;setError(false);api<{items:Model[]}>('model-configs').then(r=>{if(active)setItems(r.items)}).catch(e=>{if(active){setError(true);if(e==='expired')onExpired()}});return()=>{active=false}},[api,onExpired,revision])
 return <section><h3>{t('modelsTitle')}</h3><p>{t('modelsHint')}</p>
 <Button disabled={busy} onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>
 {error&&<Alert type="error" message={t('modelsFailure')}/>}{saved&&<Alert type="success" message={t('modelsSaved')}/>}
 {!items&&!error&&<Spin/>}{items?.length===0&&<p>{t('modelsEmpty')}</p>}
 {items?.map(m=><article key={m.id}><p>{m.name} · {t('modelsOffline')} · {m.model}</p><p>{t('modelsTokens')}: {m.max_output_tokens}</p><code>{m.id}</code></article>)}
 <p>{t('modelsLimit')}</p>
 {canManage&&<form onSubmit={async e=>{e.preventDefault();setBusy(true);setError(false);setSaved(false);try{await api('model-configs',{name:name.trim(),max_output_tokens:tokens});setSaved(true);refresh(n=>n+1)}catch(e){setError(true);if(e==='expired')onExpired()}finally{setBusy(false)}}}>
 <label>{t('modelsName')}<input value={name} maxLength={80} required disabled={busy} onChange={e=>{setName(e.target.value);setSaved(false)}}/></label>
 <label>{t('modelsTokens')}<input type="number" min={64} max={4096} step={1} required disabled={busy} value={tokens} onChange={e=>{setTokens(e.target.valueAsNumber);setSaved(false)}}/></label>
 <Button htmlType="submit" disabled={busy||!name.trim()||!Number.isInteger(tokens)||tokens<64||tokens>4096}>{t('modelsSave')}</Button>
 </form>}</section>
}

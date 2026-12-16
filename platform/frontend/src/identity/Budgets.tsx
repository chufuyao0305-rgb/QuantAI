import {useEffect,useState} from 'react'
import {Alert,Button,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'
export const budgetZh={budgetTitle:'研究预算',budgetHint:'工作区月度人民币上限，按 UTC 自然月计。保存不启用外部调用；降低额度不抹掉在途责任。',budgetAmount:'每月额度（CNY）',budgetConcurrency:'并发上限',budgetActual:'已结算',budgetPending:'在途预留',budgetActive:'在途任务数',budgetSave:'保存预算',budgetUnconfigured:'尚未配置，分析提交将被阻止。',budgetSaved:'预算已保存',budgetError:'预算操作失败，请刷新后重试。',BUDGET_VERSION_CONFLICT:'预算已被修改，请刷新后重试。'}
export const budgetEn:Record<keyof typeof budgetZh,string>={budgetTitle:'Research budget',budgetHint:'Workspace monthly CNY limit, using UTC calendar months. Saving does not enable external calls. Lower limits preserve pending liabilities.',budgetAmount:'Monthly limit (CNY)',budgetConcurrency:'Concurrency limit',budgetActual:'Settled',budgetPending:'Pending reservations',budgetActive:'Active reservations',budgetSave:'Save budget',budgetUnconfigured:'Not configured. Analysis submission will be blocked.',budgetSaved:'Budget saved',budgetError:'Budget request failed. Refresh and retry.',BUDGET_VERSION_CONFLICT:'Budget changed. Refresh and retry.'}
type Budget={configured:boolean;monthly_limit:string;concurrency:number;version:number;usage:{actual:string;pending:string;active:number}}
export default function Budgets({api,onExpired,canManage}:{api:Api;onExpired:()=>void;canManage:boolean}){
 const {t}=useTranslation();const [data,setData]=useState<Budget>();const [amount,setAmount]=useState('0');const [concurrency,setConcurrency]=useState(1);const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [saved,setSaved]=useState(false);const [revision,refresh]=useState(0)
 useEffect(()=>{let active=true;setError('');api<Budget>('budgets').then(r=>{if(active){setData(r);setAmount(r.monthly_limit);setConcurrency(r.concurrency)}}).catch(e=>{if(active){setError('budgetError');if(e==='expired')onExpired()}});return()=>{active=false}},[api,onExpired,revision])
 return <section><h3>{t('budgetTitle')}</h3><p>{t('budgetHint')}</p><Button disabled={busy} onClick={()=>refresh(n=>n+1)}>{t('reload')}</Button>
 {error&&<Alert type="error" message={t(error)}/>}{saved&&<Alert type="success" message={t('budgetSaved')}/>}{!data&&!error&&<Spin/>}
 {data&&<><p>{!data.configured&&t('budgetUnconfigured')}</p><p>{t('budgetActual')}: {data.usage.actual} CNY · {t('budgetPending')}: {data.usage.pending} CNY · {t('budgetActive')}: {data.usage.active}</p>
 {canManage&&<form onSubmit={async e=>{e.preventDefault();setBusy(true);setError('');setSaved(false);try{const r=await api<Budget>('budgets',{monthly_limit:amount,concurrency,expected_version:data.version},undefined,'PUT');setData(r);setSaved(true)}catch(e){setError(e==='BUDGET_VERSION_CONFLICT'?e:'budgetError');if(e==='expired')onExpired()}finally{setBusy(false)}}}>
 <label>{t('budgetAmount')}<input aria-label={t('budgetAmount')} type="number" min="0" max="1000000" step="0.000001" required disabled={busy} value={amount} onChange={e=>{setAmount(e.target.value);setSaved(false)}}/></label>
 <label>{t('budgetConcurrency')}<input aria-label={t('budgetConcurrency')} type="number" min="1" max="4" step="1" required disabled={busy} value={concurrency} onChange={e=>{setConcurrency(e.target.valueAsNumber);setSaved(false)}}/></label>
 <Button htmlType="submit" disabled={busy}>{t('budgetSave')}</Button></form>}
 {!canManage&&<p>{t('budgetAmount')}: {data.monthly_limit} · {t('budgetConcurrency')}: {data.concurrency}</p>}</>}
 </section>
}

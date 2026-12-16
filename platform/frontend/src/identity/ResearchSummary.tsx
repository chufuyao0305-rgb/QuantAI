import {useEffect,useState} from 'react'
import {Alert,Spin} from 'antd'
import {useTranslation} from 'react-i18next'
import type {Api} from './Watchlists'

export const summaryZh={summaryTitle:'研究摘要',summaryReports:'研究报告',summaryBacktests:'回测',summaryScreens:'选股',summaryAnalyses:'分析任务',summaryError:'研究摘要读取失败。'}
export const summaryEn:Record<keyof typeof summaryZh,string>={summaryTitle:'Research summary',summaryReports:'Research reports',summaryBacktests:'Backtests',summaryScreens:'Screens',summaryAnalyses:'Analysis tasks',summaryError:'Research summary failed to load.'}

export default function ResearchSummary({api,onExpired}:{api:Api;onExpired:()=>void}){
 const {t}=useTranslation();const [counts,setCounts]=useState<Record<string,number>>();const [error,setError]=useState(false)
 useEffect(()=>{let active=true;let timer:ReturnType<typeof setTimeout>;async function update(){try{const r=await api<Record<string,number>>('research-summary');if(active){setCounts(r);setError(false)}}catch(e){if(active){setError(true);if(e==='expired'){onExpired();return}}}if(active)timer=setTimeout(update,5000)}void update();return()=>{active=false;clearTimeout(timer)}},[api,onExpired])
 return <section><h3>{t('summaryTitle')}</h3>{error&&<Alert type="error" message={t('summaryError')}/>}{!counts&&!error&&<Spin/>}{counts&&<p>{t('summaryReports')}: {counts.reports} · {t('summaryBacktests')}: {counts.backtests} · {t('summaryScreens')}: {counts.screens} · {t('summaryAnalyses')}: {counts.analyses}</p>}</section>
}

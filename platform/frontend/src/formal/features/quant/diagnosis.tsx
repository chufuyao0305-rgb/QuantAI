import { useState } from 'react'
import { Alert, Button, Popconfirm, Space } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'

const flags = {
  synthetic:['合成样本仅供流程测试。','Synthetic data is for testing only.'],
  limited:['有效窗口不足，无法充分评估跨期稳定性。','Insufficient windows for stability assessment.'],
  unstable:['窗口间 Rank IC 出现正负方向变化。','Rank IC changes direction across windows.'],
  nonpositive:['各有效窗口的 Rank IC 均未超过零。','No valid window has positive Rank IC.'],
  drift:['至少一个模型触发漂移复核，请展开模型记录查看。','At least one model triggered drift review.'],
}
type Diagnosis = {flags:(keyof typeof flags)[]; note?:string; cost?:string; mode:string}

export function DiagnosisPanel({task,result}:{task:string;result:object}) {
  const {api,onExpired}=useFormal()
  const zh=useTranslation().i18n.language!=='en'
  const [busy,setBusy]=useState(false)
  const [report,setReport]=useState<Diagnosis>()
  const [error,setError]=useState('')
  async function run(mode:'rules'|'live'){
    setBusy(true)
    setError('')
    try { setReport(await api<Diagnosis>('trainings/'+task+'/diagnose',{mode})) }
    catch(e){ if(e==='expired') onExpired(); else setError(String(e)) }
    finally { setBusy(false) }
  }
  function download(){
    const blob=new Blob([JSON.stringify({task_id:task,result,diagnosis:report},null,2)],{type:'application/json'})
    const a=document.createElement('a')
    a.href=URL.createObjectURL(blob)
    a.download='study-'+task+'.json'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  return <div style={{marginBlock:12}}>
    <Space wrap>
      <Button disabled={busy} onClick={()=>run('rules')}>{zh?'规则诊断':'Rule checks'}</Button>
      <Popconfirm title={zh?'仅向 DeepSeek 发送汇总指标及预警，调用计入研究预算。继续？':'Send aggregate metrics and flags to DeepSeek using the research budget?'} onConfirm={()=>run('live')}>
        <Button disabled={busy}>{zh?'AI 实验诊断':'AI diagnosis'}</Button>
      </Popconfirm>
      <Button disabled={busy} onClick={download}>{zh?'导出研究报告 JSON':'Export research JSON'}</Button>
    </Space>
    {busy && <p>{zh?'正在诊断…':'Analyzing…'}</p>}
    {error && <Alert type="error" message={error}/>}
    {report && <Alert type={report.flags.length?'warning':'info'} showIcon
      message={report.flags.map(f=>flags[f][zh?0:1]).join(' ') || (zh?'未触发规则预警，仍需独立验证。':'No rule triggered. Independent validation is still required.')}
      description={report.note ? <div>AI · {report.note} {report.cost && <p>{zh?'计费金额':'Cost'} {report.cost}</p>}</div> : undefined}/>}
  </div>
}

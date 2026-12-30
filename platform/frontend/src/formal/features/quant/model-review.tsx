import { useState } from 'react'
import { Alert, Button, Input, Select, Space, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'
import { fmtCnTime } from '../shared'

const stages = {
  trained:['已训练','Trained'],review:['评审中','In review'],candidate:['候选','Candidate'],
  paper:['模拟观察','Paper observation'],paused:['暂停','Paused'],retired:['退役','Retired'],
}
type Stage = keyof typeof stages
const monitorLabels = {
  pending:['等待检查','Pending'], checking:['正在检查','Checking'], waiting:['等待兼容的新增 PIT 数据','Waiting for compatible PIT data'],
  observed:['未触发预警','No alert'],review:['新增样本待复核','Review new data'],insufficient:['新增有效日不足','Insufficient days'],
  off:['已关闭','Off'],error:['检查失败','Check failed'],
}
type Monitor = {
  enabled:boolean; status:keyof typeof monitorLabels; checked_at:string|null; next_check:string|null
  report?:{start:string;end:string;cutoff:string;dataset_id:string;status:keyof typeof monitorLabels;
    shift:number|null; sessions:number; metrics:{rank_ic_mean:number|null;days:number};baseline:{rank_ic_mean?:number|null}}
}
type Period = {start:string; end:string; days:number; score_mean:number; score_std:number; rank_ic:number|null}
export type ReviewInfo = {
  id:string
  monitor?:Monitor|null
  lineage?:{synthetic?:boolean; model_type?:string; composite?:{size:boolean;industry:boolean}}
  review:{stage:Stage; version:number; allowed:Stage[]; events:{stage:Stage;version:number;created_at:string;reason:string;reviewer:string}[]}
  drift:{status:string;days:number;early?:Period;late?:Period;standardized_shift?:number|null}
}

export function StageTags({row}:{row:ReviewInfo}) {
  const zh=useTranslation().i18n.language!=='en'
  const flag=row.drift.status
  return <Space wrap>
    {row.monitor?.enabled && <Tag color={row.monitor.report?.status==='review'||row.monitor.status==='error'?'orange':'blue'}>
      {zh?'跟踪':'Monitor'} · {monitorLabels[row.monitor.status][zh?0:1]}
      {row.monitor.report?.status==='review' && row.monitor.status!=='review' && (zh?' · 待复核':' · Review')}
    </Tag>}
    <Tag>{stages[row.review.stage][zh?0:1]}</Tag>
    <Tag color={flag==='review'?'orange':'default'}>
      {flag==='review' ? zh?'漂移待复核':'Review drift' : flag==='insufficient' ? zh?'样本不足':'Insufficient' : zh?'未触发预警':'No alert'}
    </Tag>
  </Space>
}

export function ModelReview({row,reload}:{row:ReviewInfo;reload:()=>void}) {
  const {api,can,onExpired}=useFormal()
  const zh=useTranslation().i18n.language!=='en'
  const [stage,setStage]=useState<Stage>()
  const [reason,setReason]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const {review,drift,monitor,lineage}=row
  const latest=monitor?.report
  const eligible=lineage?.synthetic===false && !!lineage.model_type && !lineage.composite?.size && !lineage.composite?.industry
    && !['paused','retired'].includes(review.stage)
  async function changeMonitor(enabled:boolean){
    setBusy(true)
    setError('')
    try {
      await api('models/'+row.id+'/monitor',{enabled})
      reload()
    } catch(e) {
      if(e==='expired') onExpired()
      else setError(String(e))
    } finally {setBusy(false)}
  }
  async function submit(){
    setBusy(true)
    setError('')
    try {
      await api('models/'+row.id+'/review',{version:review.version,stage,reason:reason.trim()})
      reload()
    } catch(e){
      if(e==='expired') onExpired()
      else setError(String(e))
    } finally {setBusy(false)}
  }
  return <div style={{padding:12}}>
    <h4>{zh?'持续监控 · 新增交易日':'Ongoing monitoring · extended PIT history'}</h4>
    <p>{zh?'每 15 分钟检查同股票池、同价格口径、历史一致的扩展数据集。只使用本工作区已登记的行情，不自动同步或交易。':'Checks registered PIT extensions every 15 minutes. Requires matching universe, price basis and history. No external sync or trading.'}</p>
    {!eligible && <p>{zh?'仅支持未暂停、未退役的真实 PIT 模型。冻结行业或市值暴露的组合缺少后续暴露，暂不可跟踪。':'Requires an active PIT model without frozen industry or size exposures.'}</p>}
    <Space wrap>
      {can('trainings.submit') && (eligible || monitor?.enabled) &&
        <Button loading={busy} onClick={()=>changeMonitor(!monitor?.enabled)}>
          {monitor?.enabled ? zh?'关闭监控':'Disable monitoring' : zh?'开启持续监控':'Enable monitoring'}
        </Button>}
      {monitor && <Tag>{monitorLabels[monitor.status][zh?0:1]}</Tag>}
      {monitor?.checked_at && <span>{zh?'最近检查':'Checked'} {fmtCnTime(monitor.checked_at)}</span>}
      {monitor?.next_check && <span>{zh?'下次检查':'Next'} {fmtCnTime(monitor.next_check)}</span>}
    </Space>
    {latest && <Alert type={latest.status==='review'?'warning':'info'} showIcon
      message={monitorLabels[latest.status][zh?0:1]+' · '+latest.start+' – '+latest.end}
      description={<Space wrap>
        <span>PIT {latest.dataset_id}</span>
        <span>{zh?'训练快照截止':'Snapshot cutoff'} {latest.cutoff}</span>
        <span>Rank IC {latest.baseline.rank_ic_mean??'—'} → {latest.metrics.rank_ic_mean??'—'}</span>
        <span>{zh?'有效日':'Valid days'} {latest.metrics.days}/{latest.sessions}</span>
        <span>{zh?'标准化均值偏移':'Standardized shift'} {latest.shift??'—'}</span>
      </Space>}/>}
    <h4>{zh?'历史样本外漂移检查':'Historical OOS drift'} · {drift.days}d</h4>
    <p>{zh?'按时间平分测试期，每段至少需要 5 个有效日。Rank IC 从正转为非正，或分数均值变化达到前段标准差的 1 倍时提示复核。':'Each half needs five valid days. Review if Rank IC turns nonpositive or the mean score moves by at least one early-period standard deviation.'}</p>
    {drift.early && drift.late && <>
      <Table<Period> size="small" pagination={false} rowKey="start" dataSource={[drift.early,drift.late]}
        columns={[
          {title:zh?'区间':'Period',render:(_,p)=>p.start+' – '+p.end},
          {title:zh?'有效日':'Days',dataIndex:'days'},
          {title:'Rank IC',render:(_,p)=>p.rank_ic?.toFixed(4)??'—'},
          {title:zh?'分数均值':'Mean',render:(_,p)=>p.score_mean.toFixed(6)},
          {title:zh?'标准差':'Std. dev.',render:(_,p)=>p.score_std.toFixed(6)},
        ]}/>
      <p>{zh?'标准化均值偏移':'Standardized shift'} {drift.standardized_shift??'—'}</p>
    </>}
    <h4>{zh?'评审记录 · 仅管理研究状态，不改变部署或交易':'Review log · research status only, no deployment or trading'}</h4>
    {review.events.map(e=><p key={e.version}>v{e.version} · {fmtCnTime(e.created_at)} · {stages[e.stage][zh?0:1]} · <span title={e.reviewer}>{e.reviewer.slice(0,8)}</span> · {e.reason}</p>)}
    {can('trainings.submit') && review.allowed.length>0 && <Space wrap>
      <Select style={{width:165}} disabled={busy} placeholder={zh?'下一阶段':'Next stage'} value={stage} onChange={setStage}
        options={review.allowed.map(value=>({value,label:stages[value][zh?0:1]}))}/>
      <Input style={{width:330}} disabled={busy} maxLength={300} placeholder={zh?'填写评审依据':'Review reason'} value={reason} onChange={e=>setReason(e.target.value)}/>
      <Button loading={busy} disabled={!reason.trim() || !stage} onClick={submit}>{zh?'保存评审':'Save review'}</Button>
    </Space>}
    {error && <Alert type="error" message={zh?'保存失败，请刷新并核对最新阶段。':'Refresh and check the latest stage.'} description={error}/>}
  </div>
}

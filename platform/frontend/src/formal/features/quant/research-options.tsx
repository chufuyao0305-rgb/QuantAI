import { useState } from 'react'
import { Alert, Button, Checkbox, Input, Popconfirm, Space, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { useFormal } from '../../context'

export type Idea = {family:string; window:number; expression:string}
export type Composite = {
  weights:Record<string,number>
  industry:boolean
  size:boolean
  caps:{date:string;instrument_id:string;market_cap:number}[]
}
// Keep imported capitalization rows in memory, outside URLs, history state and storage.
type Draft = {id:string; owner:string; dataset:string; sessions:number; composite:Composite}
let draft:Draft|undefined
export function stageCombination(input:Omit<Draft,'id'>){
  const id=crypto.randomUUID()
  draft={id,...input}
  setTimeout(()=>{if(draft?.id===id) draft=undefined},300000)
  return id
}
export function readCombination(id:string|null,owner:string){
  return draft && draft.id===id && draft.owner===owner ? draft : undefined
}

type Trial = {days:number; rank_ic_mean:number|null}
export type Tuning = {parameter:string; selected:number; trials:(Trial & {value:number})[]}
export type Mining = {
  winner:string; train_start:string; last_label:string; expression:string
  trials:(Trial & {name:string;expression:string})[]
}

export function ResearchOptions({ideas,setIdeas,optimize,setOptimize,disabled,composite,clear}:{
  ideas:Idea[]; setIdeas:(v:Idea[])=>void; optimize:boolean; setOptimize:(v:boolean)=>void
  disabled:boolean; composite?:Composite; clear:()=>void
}) {
  const zh=useTranslation().i18n.language!=='en'
  const {api,onExpired}=useFormal()
  const [goal,setGoal]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [source,setSource]=useState('')
  async function propose(mode:'rules'|'live'){
    setBusy(true)
    setError('')
    try {
      const data=await api<{ideas:Idea[];cost?:string}>('factor-discovery',{mode,goal:mode==='live'?goal:''})
      setIdeas(data.ideas)
      setSource(mode==='live'?'DeepSeek · '+(data.cost??'—'):zh?'本地候选':'Local candidates')
    } catch(e){
      if(e==='expired') onExpired()
      else setError(String(e))
    } finally {setBusy(false)}
  }
  return <div style={{marginBlock:16}}>
    {composite && <Alert showIcon type="info" closable onClose={clear}
      message={zh?'已加入组合特征 · 训练标签为下一交易日开盘至收盘收益':'Composite added · training target is next-session open-to-close return'}
      description={<Space wrap>
        {Object.entries(composite.weights).map(([k,v])=><Tag key={k}>{k} × {v}</Tag>)}
        {composite.size && <Tag>{zh?'市值中性':'Size neutral'}</Tag>}
        {composite.industry && <Tag>{zh?'行业中性':'Industry neutral'}</Tag>}
      </Space>}/>}
    <h4>{zh?'自动因子筛选与参数优化':'Factor screening and tuning'}</h4>
    <Space wrap>
      <Button disabled={disabled || busy} onClick={()=>propose('rules')}>{zh?'生成本地候选':'Local candidates'}</Button>
      <Input maxLength={250} style={{width:290}} disabled={disabled || busy} value={goal}
        placeholder={zh?'AI 研究假设，例如短期量价反转':'Hypothesis for AI suggestions'} onChange={e=>setGoal(e.target.value)}/>
      <Popconfirm title={zh?'仅发送研究假设至 DeepSeek，使用研究预算。继续？':'Send the hypothesis to DeepSeek using the research budget?'} onConfirm={()=>propose('live')}>
        <Button loading={busy} disabled={disabled || !goal.trim()}>{zh?'AI 挖掘候选':'AI candidates'}</Button>
      </Popconfirm>
    </Space>
    {error && <Alert type="error" message={error}/>}
    {ideas.length>0 && <>
      <p>{source} · {zh?'首窗训练段按绝对 Rank IC 选一个特征并冻结，点击 × 可移除候选。':'Freeze the highest absolute training Rank IC feature from the first split. Remove candidates with ×.'}</p>
      <Space wrap>{ideas.map(i=><Tag key={i.expression} closable={!disabled}
        onClose={()=>setIdeas(ideas.filter(v=>v!==i))}>{i.family}_{i.window} · {i.expression}</Tag>)}</Space>
    </>}
    <p><Checkbox checked={optimize} disabled={disabled} onChange={e=>setOptimize(e.target.checked)}>
      {zh?'逐窗自动选参 · 每个模型至多 3 次验证集试验，按 Rank IC 选择':'Tune by validation Rank IC · up to three trials per model per window'}
    </Checkbox></p>
    {(optimize||ideas.length>0||composite) && <div className="qa-dim">{zh?
      '至少 3 只证券。预热后训练段及验证段各需至少 3 个有效日，长周期因子请扩大窗口。测试集仅用于最终评价。':
      'Use at least three securities and three valid training and validation days after warmup. Reserve the test set for final evaluation.'}</div>}
  </div>
}

export function SelectionReport({mining,tuning}:{mining?:Mining;tuning?:Tuning}){
  const zh=useTranslation().i18n.language!=='en'
  return <>
    {mining && <>
      <h4>{zh?'训练段因子筛选':'Training selection'} · {mining.train_start} – {mining.last_label} · {mining.winner}</h4>
      <Table size="small" rowKey="name" pagination={false} dataSource={mining.trials} scroll={{x:560}}
        columns={[
          {title:zh?'候选':'Candidate',render:(_,r)=><Tag color={mining.winner===r.name?'blue':undefined}>{r.name}</Tag>},
          {title:zh?'表达式':'Expression',dataIndex:'expression'},
          {title:'Rank IC',render:(_,r)=>r.rank_ic_mean??'—'},
          {title:zh?'有效日':'Days',dataIndex:'days'},
        ]}/>
    </>}
    {tuning && <>
      <h4>{zh?'当前窗口验证集选参':'Window validation search'} · {tuning.parameter} = {tuning.selected}</h4>
      <Space wrap>{tuning.trials.map(t=><Tag key={t.value} color={t.value===tuning.selected?'blue':undefined}>
        {t.value} · Rank IC {t.rank_ic_mean??'—'} · {t.days}d
      </Tag>)}</Space>
    </>}
  </>
}

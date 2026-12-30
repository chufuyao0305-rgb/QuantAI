import { useState } from 'react'
import { Alert, Button, Checkbox, Collapse, InputNumber, Select, Space, Table, Tag } from 'antd'
import { useTranslation } from 'react-i18next'
import { stageCombination, type Composite } from './research-options'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useFormal } from '../../context'
import { Panel } from '../../kit'

type Stat = number | null
type Factor = {
  name: string; formula: string; observations: number
  ic_mean: Stat; rank_ic_mean: Stat; icir: Stat; ic_positive_ratio: Stat
  top_turnover: Stat; long_short_return: Stat
  quantiles: {quantile:string; cumulative_return:Stat; periods:number}[]
}
const names = ['return_1','return_3','return_5','return_20','intraday','range','volatility_5','volume_ratio_5']
type Correlation = {mean:Stat; days:number}
type Report = {
  dataset_id:string; sessions:number; recipe:Composite
  industry:boolean; size:boolean; correlations:Record<string,Record<string,Correlation>>
  dataset_name:string; synthetic:boolean; horizon:number; quantiles:number; factors:Factor[]}
const percent = (v: Stat) => v == null ? '—' : (100*v).toFixed(2)+'%'
const metric = (v: Stat) => v?.toFixed(4) ?? '—'

export function FactorTest({datasets}:{datasets:{id:string; name:string; kind:string}[]}) {
  const {t,i18n} = useTranslation('formal')
  const zh = i18n.language !== 'en'
  const {api,onExpired,can,session} = useFormal()
  const navigate=useNavigate()
  function transfer(r:Report){
    const key=stageCombination({owner:session.workspace_id+session.user.id,dataset:r.dataset_id,sessions:r.sessions,composite:r.recipe})
    navigate('/quant/experiments?tab=new&recipe='+key)
  }
  const [query] = useSearchParams()
  const [id, choose] = useState(query.get('dataset') || '')
  const [horizon, setHorizon] = useState(5)
  const [quantiles, setQuantiles] = useState(5)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [weights, setWeights] = useState<Record<string,number>>({})
  const [industry, setIndustry] = useState(false)
  const [size, setSize] = useState(false)
  const [file, setFile] = useState<File>()
  const active = Object.fromEntries(Object.entries(weights).filter(([,v])=>v !== 0))
  const synthetic = datasets.find(d=>d.id===id)?.kind === 'synthetic_multi'
  const [report, setReport] = useState<Report>()
  async function evaluate() {
    setBusy(true)
    setError('')
    setReport(undefined)
    try {
      const caps = []
      if (size) {
        if (!file || file.size > 5000000) throw 'CAP_FILE'
        const [header,...lines] = (await file.text()).trim().split(/\r?\n/)
        if (header.trim() !== 'date,instrument_id,market_cap' || !lines.length || lines.length>50000) throw 'CAP_FILE'
        for (const line of lines) {
          const [date,instrument_id,value,...other] = line.split(',').map(s=>s.trim())
          if (!date || !instrument_id || other.length || !Number.isFinite(+value) || !(+value>0)) throw 'CAP_FILE'
          caps.push({date,instrument_id,market_cap:+value})
        }
      }
      const recipe={weights:active,industry,size,caps}
      const data=await api<Omit<Report,'recipe'>>('datasets/'+id+'/factor-eval',{horizon,quantiles,...recipe})
      setReport({...data,recipe})
    } catch(e) {
      if (e === 'expired') onExpired()
      else setError(typeof e==='string'?e:'ERROR')
    } finally { setBusy(false) }
  }
  return <Panel title={zh?'单因子检验 · 内置量价因子':'Built-in price and volume factor tests'}>
    <Collapse style={{marginBottom:12}} items={[{key:'controls',label:zh?'组合权重与中性化':'Weights and neutralization',children:<>
      <p>{zh?'至少两个非零权重可合成因子。每日先中性化，再对共同样本做截面标准化，按绝对权重之和归一。全为零时只检验单因子。':'Set at least two nonzero weights. Neutralize before daily cross-sectional z-scoring on common samples. Weights are normalized by absolute sum. Zero all for individual tests.'}</p>
      <Space wrap>
        {names.map(name=><InputNumber key={name} disabled={busy} aria-label={name} addonBefore={name}
          style={{width:230}} value={weights[name]??0} min={-100} max={100} precision={4}
          onChange={v=>setWeights(old=>({...old,[name]:v??0}))}/>)}
        <Button disabled={busy} onClick={()=>setWeights({})}>{zh?'重置权重':'Reset weights'}</Button>
      </Space>
      <p><Space wrap>
        <Checkbox disabled={busy || synthetic} checked={industry} onChange={e=>setIndustry(e.target.checked)}>{zh?'申万一级行业中性':'SW industry neutral'}</Checkbox>
        <Checkbox disabled={busy} checked={size} onChange={e=>setSize(e.target.checked)}>{zh?'对数总市值中性':'Log market cap neutral'}</Checkbox>
      </Space></p>
      {size && <div>
        <p>{zh?'导入当日已知总市值 CSV，统一单位，最多 5 万行。表头须为':'Upload same-day, point-in-time caps in consistent units. Up to 50,000 rows with header'} <code>date,instrument_id,market_cap</code></p>
        <input type="file" accept=".csv" disabled={busy} onChange={e=>setFile(e.target.files?.[0])}/>
      </div>}
      {(size || industry) && <p>{zh?'仅使用当日匹配的暴露，剔除缺失值和单只股票行业。请核对有效截面数。':'Missing exposures and singleton industries are excluded. Check valid session counts.'}</p>}
    </>}]} />
    <Space wrap>
      <Select style={{minWidth:240}} placeholder={t('ui.factorEvalDataset')} disabled={busy}
        value={id || undefined} onChange={v=>{choose(v); setIndustry(false); setSize(false); setFile(undefined); setReport(undefined)}} options={datasets.map(d=>({value:d.id,
          label:d.name+' · '+(d.kind==='pit_real'?'PIT':zh?'合成测试':'Synthetic')}))}/>
      {t('ui.factorEvalHorizon')}
      <Select disabled={busy} value={horizon} onChange={setHorizon} options={[1,3,5,10,20].map(value=>({value,label:value+'d'}))}/>
      {t('ui.factorEvalQuantiles')}
      <Select disabled={busy} value={quantiles} onChange={setQuantiles} options={[2,3,5,10].map(value=>({value,label:value}))}/>
      <Button type="primary" loading={busy} disabled={!datasets.some(d=>d.id===id) || (size && !file) || Object.keys(active).length===1} onClick={evaluate}>{t('ui.factorEvalRun')}</Button>
    </Space>
    {Object.keys(active).length===1 && <Alert type="warning" message={zh?'请再选择一个因子或清零权重。':'Add another factor or reset weights.'}/>}
    {error && <Alert type="error" description={error} message={error==='INSUFFICIENT_EXPOSURES' ? (zh?'可用暴露或剩余样本不足，未降级为原始因子。':'Insufficient exposures or residual samples.') : error==='CAP_FILE' ? (zh?'请检查市值文件格式和大小。':'Check cap file format and size.') : zh?'检验失败，请检查数据覆盖后重试。':'Evaluation failed. Check coverage and retry.'}/>}
    {report && <>
      <h4>{report.dataset_name} · {report.synthetic ? zh?'合成测试':'Synthetic' : 'PIT'} · {report.horizon}d · {report.quantiles} {zh?'层':'groups'}</h4>
      {can('trainings.submit') && report.factors.some(r=>r.name==='composite' && r.observations>0) &&
        <Space wrap style={{marginBottom:10}}>
          <Button type="primary" disabled={report.synthetic && report.size} onClick={()=>transfer(report)}>
            {zh?'用该组合新建实验':'Train with this composite'}
          </Button>
          {report.synthetic && report.size && <span>{zh?'中性组合训练仅支持真实 PIT 数据。':'Neutralized training requires PIT data.'}</span>}
          <span>{zh?'全样本检验仅供探索，请另留独立测试期。':'Exploratory results. Reserve an independent holdout.'}</span>
        </Space>}
      {report.industry && <Tag>{zh?'行业中性':'Industry neutral'}</Tag>}
      {report.size && <Tag>{zh?'市值中性':'Size neutral'}</Tag>}
      <Table<Factor> rowKey="name" size="small" scroll={{x:850}} pagination={false} dataSource={report.factors}
        expandable={{expandedRowRender:r=><Space wrap>{r.formula} · {t('ui.factorEvalBuckets')}
          {r.quantiles.map(g=><span key={g.quantile}>{g.quantile} {percent(g.cumulative_return)} ({g.periods})</span>)}
        </Space>}}
        columns={[
          {title:zh?'因子':'Factor',dataIndex:'name'},
          {title:t('ui.factorEvalObs'),dataIndex:'observations'},
          {title:'IC',dataIndex:'ic_mean',render:metric},
          {title:'Rank IC',dataIndex:'rank_ic_mean',render:metric},
          {title:'ICIR',dataIndex:'icir',render:metric},
          {title:t('ui.factorEvalWinRate'),dataIndex:'ic_positive_ratio',render:percent},
          {title:zh?'首尾层累计收益差（高−低）':'High − low cumulative',dataIndex:'long_short_return',render:percent},
          {title:t('ui.factorEvalTurnover'),dataIndex:'top_turnover',render:percent},
        ]}/>
      <h4>{zh?'因子相关矩阵 · 每日截面 Spearman 均值（括号内为有效日数）':'Daily cross-sectional Spearman mean (valid days)'}</h4>
      <Table size="small" rowKey="name" scroll={{x:1150}} pagination={false}
        dataSource={Object.keys(report.correlations).map(name=>({name}))}
        columns={[{title:zh?'因子':'Factor',dataIndex:'name',fixed:'left',width:145},
          ...Object.keys(report.correlations).map(k=>({title:k,render:(_:unknown,r:{name:string})=>{
            const cell=report.correlations[r.name][k]
            return <span style={{fontWeight:r.name!==k && Math.abs(cell.mean??0)>=0.8?700:400}}>
              {cell.mean?.toFixed(2)??'—'} ({cell.days})
            </span>
          }}))]}/>
    </>}
  </Panel>
}

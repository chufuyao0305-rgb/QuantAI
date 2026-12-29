import { useState } from 'react'
import { Alert, Button, Select, Space, Table } from 'antd'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { useFormal } from '../../context'
import { Panel } from '../../kit'

type Stat = number | null
type Factor = {
  name: string; formula: string; observations: number
  ic_mean: Stat; rank_ic_mean: Stat; icir: Stat; ic_positive_ratio: Stat
  top_turnover: Stat; long_short_return: Stat
  quantiles: {quantile:string; cumulative_return:Stat; periods:number}[]
}
type Report = {dataset_name:string; synthetic:boolean; horizon:number; quantiles:number; factors:Factor[]}
const percent = (v: Stat) => v == null ? '—' : (100*v).toFixed(2)+'%'
const metric = (v: Stat) => v?.toFixed(4) ?? '—'

export function FactorTest({datasets}:{datasets:{id:string; name:string; kind:string}[]}) {
  const {t,i18n} = useTranslation('formal')
  const zh = i18n.language !== 'en'
  const {api,onExpired} = useFormal()
  const [query] = useSearchParams()
  const [id, choose] = useState(query.get('dataset') || '')
  const [horizon, setHorizon] = useState(5)
  const [quantiles, setQuantiles] = useState(5)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const [report, setReport] = useState<Report>()
  async function evaluate() {
    setBusy(true)
    setError(false)
    setReport(undefined)
    try {
      setReport(await api<Report>('datasets/'+id+'/factor-eval',{horizon,quantiles}))
    } catch(e) {
      if (e === 'expired') onExpired()
      else setError(true)
    } finally { setBusy(false) }
  }
  return <Panel title={zh?'单因子检验 · 内置量价因子':'Built-in price and volume factor tests'}>
    <Space wrap>
      <Select style={{minWidth:240}} placeholder={t('ui.factorEvalDataset')} disabled={busy}
        value={id || undefined} onChange={choose} options={datasets.map(d=>({value:d.id,
          label:d.name+' · '+(d.kind==='pit_real'?'PIT':zh?'合成测试':'Synthetic')}))}/>
      {t('ui.factorEvalHorizon')}
      <Select disabled={busy} value={horizon} onChange={setHorizon} options={[1,3,5,10,20].map(value=>({value,label:value+'d'}))}/>
      {t('ui.factorEvalQuantiles')}
      <Select disabled={busy} value={quantiles} onChange={setQuantiles} options={[2,3,5,10].map(value=>({value,label:value}))}/>
      <Button type="primary" loading={busy} disabled={!datasets.some(d=>d.id===id)} onClick={evaluate}>{t('ui.factorEvalRun')}</Button>
    </Space>
    {error && <Alert type="error" message={zh?'检验失败，请检查数据覆盖后重试。':'Evaluation failed. Check coverage and retry.'}/>}
    {report && <>
      <h4>{report.dataset_name} · {report.synthetic ? zh?'合成测试':'Synthetic' : 'PIT'} · {report.horizon}d · {report.quantiles} {zh?'层':'groups'}</h4>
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
    </>}
  </Panel>
}

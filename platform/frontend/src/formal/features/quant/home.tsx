import { Button, Space, Table, Tag } from 'antd'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { FormalPage } from '../../components'
import { useFormal } from '../../context'
import { useLoad, Panel, KpiRow, KpiCard, Loadable } from '../../kit'
import { term, fmtCnTime } from '../shared'
import { overall, type TrainingTask } from './experiments'

export function ResearchHome() {
  const { t, i18n } = useTranslation()
  const { t: tn } = useTranslation('translation')
  const { can } = useFormal()
  const zh = i18n.language !== 'en'
  const runs = useLoad<{items:TrainingTask[]}>('trainings?compact=true','trainings.submit')
  const lake = useLoad<{items:(Omit<TrainingTask,'result'> & {result?:{oos?:{rank_ic_mean?:number}}})[]}>('lake-research?compact=true','trainings.submit')
  const sets = useLoad<{items:{kind:string}[]}>('datasets','datasets.read')
  const rows = [...(runs.data?.items ?? []).map(r=>({...r,lake:false as const})), ...(lake.data?.items ?? []).map(r=>({...r,lake:true as const}))]
    .sort((a,b)=>b.created_at.localeCompare(a.created_at))
  const links = [
    ['datasets','quantData',can('datasets.read') || can('datasets.manage')],
    ['factors','quantFactors',can('datasets.read')],
    ['experiments','quantStudies',can('trainings.submit')],
    ['models','quantRegistry',can('ml_models.read')],
    ['signals','quantSignals',can('ml_predictions.read')],
    ['archives','quantArchives',can('ml_models.read')],
  ] as const
  const ready = runs.data && lake.data
  return <FormalPage title={tn('nav.quantHome')} desc={zh?'概览按最近返回的实验记录统计，含数据集训练和全市场研究。':'Recent dataset and market-wide runs.'}
    actions={<Space>
      <Button onClick={()=>{sets.reload(); runs.reload(); lake.reload()}}>{t('reload')}</Button>
      {can('trainings.submit') && <Link to="/quant/experiments?tab=new"><Button type="primary">{zh?'新建实验':'New experiment'}</Button></Link>}
    </Space>}>
    <KpiRow>
      {can('datasets.read') && <KpiCard label={zh?'真实 PIT 数据集':'PIT datasets'} value={sets.data?.items.filter(d=>d.kind==='pit_real').length ?? '—'}/>}
      {can('trainings.submit') && <>
        <KpiCard label={zh?'进行中':'Active'} value={ready ? rows.filter(r=>['running','queued','retry_wait','cancel_requested'].includes(r.status)).length : '—'}/>
        <KpiCard label={zh?'已完成':'Succeeded'} value={ready ? rows.filter(r=>r.status==='succeeded').length : '—'}/>
        <KpiCard label={zh?'失败待排查':'Failed'} value={ready ? rows.filter(r=>r.status==='failed').length : '—'}/>
      </>}
    </KpiRow>
    <Space wrap>{links.filter(l=>l[2]).map(([path,key])=><Link key={path} to={'/quant/'+path}><Button>{tn('nav.'+key)}</Button></Link>)}</Space>
    {sets.error && <Loadable loading={false} error={sets.error} reload={sets.reload}>{null}</Loadable>}
    {can('trainings.submit') && <Panel title={zh?'近期实验':'Recent experiments'}>
      <Loadable loading={runs.loading || lake.loading} error={runs.error || lake.error} reload={()=>{runs.reload(); lake.reload()}}>
        <Table rowKey="task_id" size="small" dataSource={rows.slice(0,10)} pagination={false} scroll={{x:650}} columns={[
          {title:zh?'任务':'Task',render:(_,r)=><Link to={'/tasks/'+r.task_id}>{r.task_id.slice(0,8)}</Link>},
          {title:zh?'研究范围':'Scope',render:(_,r)=>r.lake ? zh?'全市场':'Market' : r.result?.dataset?.name ?? '—'},
          {title:zh?'状态':'Status',render:(_,r)=><Tag color={r.status==='failed'?'red':r.status==='succeeded'?'green':'default'}>{term(t,r.status)}</Tag>},
          {title:'Rank IC',render:(_,r)=>(r.lake ? r.result?.oos?.rank_ic_mean : overall(r.result)?.rank_ic_mean) ?? '—'},
          {title:zh?'创建时间':'Created',render:(_,r)=>fmtCnTime(r.created_at)},
        ]}/>
      </Loadable>
    </Panel>}
  </FormalPage>
}

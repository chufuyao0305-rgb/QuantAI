import { useEffect, useState } from 'react'
import { Alert, Button, Input, Select, Space, Table, Tag } from 'antd'
import { Link, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { FormalPage, Guard } from '../../components'
import { useFormal } from '../../context'
import { KpiRow, KpiCard, Panel, useLoad } from '../../kit'

type Security = { instrument_id: string; name: string; local_symbol: string; market: string }
type Metrics = { close: number; change: number; relative: number; drawdown: number }
type Row = { id: string; name: string; code: string; industry?: string; industry_basis: string; last?: string; metrics: Metrics | null; sha256?: string }
type Summary = { count: number; positive: number; median: number | null }
type Group = Summary & { industry: string; basis: string }
type Result = { fingerprint: string; periods: number; as_of: string; dates: string[]; items: Row[]; summary: Summary | null; industries: Group[] }
type Review = { baseline?: string; latest?: string; previous?: string; disclosure?: string; change: number | null }

const percent = (x?: number | null) => x == null ? '—' : (x * 100).toFixed(2) + '%'
const today = () => new Date(Date.now() + 28800000).toISOString().slice(0, 10)

export function ResearchComparison() {
  const { t, i18n } = useTranslation('translation')
  const l = (zh: string, en: string) => i18n.language === 'en' ? en : zh
  const { api, can, onExpired } = useFormal()
  const [params] = useSearchParams()
  const [ids, setIds] = useState(() => [...new Set(params.getAll('instrument'))].slice(0, 12))
  const [asOf, setAsOf] = useState(() => params.get('as_of') || today())
  const [periods, setPeriods] = useState(() => {
    const requested = Number(params.get('periods'))
    return [5,20,60,120].includes(requested) ? requested : 20
  })
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [labels, setLabels] = useState<Record<string, string>>({})
  const [result, setResult] = useState<Result>()
  const [error, setError] = useState(false)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const timer = window.setTimeout(() => setSearch(query.trim()), 250)
    return () => window.clearTimeout(timer)
  }, [query])
  const options = useLoad<{ items: Security[] }>('instruments?page_size=30&query=' + encodeURIComponent(search), 'market.read')
  const label = (s: Security) => [s.local_symbol, s.name, s.market].filter(Boolean).join(' · ')
  const available = options.data?.items ?? []
  useEffect(() => {
    let live = true
    for (const id of ids) {
      if (labels[id] || !can('market.read') || !/^[0-9a-f-]{36}$/i.test(id)) continue
      api<Security>('instruments/' + id).then(s => {
        if (live) setLabels(prev => ({ ...prev, [id]: label(s) }))
      }).catch(() => { if (live) setError(true) })
    }
    return () => { live = false }
  }, [api, can, ids, labels])
  function clear() { setError(false); setResult(undefined) }
  async function compare() {
    clear()
    setBusy(true)
    try {
      setResult(await api<Result>('research-comparison', { instruments: ids, as_of: asOf, periods }))
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(true)
    } finally { setBusy(false) }
  }
  const included = result?.items.filter(r => r.metrics) ?? []
  const dates = result?.dates ?? []
  const end = dates[dates.length - 1]
  const backtest = new URLSearchParams({ engine: 'pit_lake', start: dates[0] || '', end: end || '', symbols: included.map(r => r.code).join(',') })
  const basis = (v: string) => v === 'sw_history' ? l('申万历史分类','Historical SW') : l('当前目录','Current catalog')
  return <FormalPage title={t('nav.aiCompare')} status="live"
    desc={l('按共同交易日比较收益、回撤和行业样本。本地计算免费，AI 联合研究需单独确认。','Compare returns, drawdowns and industry samples across shared sessions using local data.')}
    actions={<Link to="/ai-research/desk">{t('nav.aiDesk')}</Link>}>
    <Guard perm="analyses.submit">
      <Panel title={l('研究样本','Sample')}>
        <div><IndustryPicker key={asOf} asOf={asOf} disabled={busy} onSelect={items => {
          setIds(items.map(i => i.instrument_id))
          setLabels(Object.fromEntries(items.map(i => [i.instrument_id, label(i)])))
          setQuery(''); clear()
        }} /></div>
        <Space wrap style={{ marginBottom: 12 }}>
          <Select mode="multiple" showSearch allowClear maxCount={12} style={{ width:'min(460px, 70vw)' }}
            placeholder={l('搜索代码或名称，选择 2–12 只股票','Select 2–12 stocks by name or code')}
            aria-label={l('对比标的','Securities')} filterOption={false} loading={options.loading}
            disabled={busy} onSearch={setQuery} value={ids}
            options={[...ids.filter(id => !available.some(s => s.instrument_id === id)).map(id => ({ value:id, label:labels[id] || id })),
              ...available.map(s => ({ value:s.instrument_id, label:label(s) }))]}
            onChange={values => {
              setIds(values)
              setLabels(prev => ({ ...prev, ...Object.fromEntries(available.map(s => [s.instrument_id, label(s)])) }))
              setQuery(''); clear()
            }} />
          <label>{l('截止日','As of')} <Input aria-label={l('对比截止日','Comparison cutoff')} type="date" style={{ width:160 }} max={today()} value={asOf} disabled={busy}
            onChange={e => { setAsOf(e.target.value); clear() }} /></label>
          <Select value={periods} disabled={busy} onChange={v => { setPeriods(v); clear() }}
            options={[5,20,60,120].map(value => ({ value, label:value + l(' 个交易区间',' intervals') }))} />
          <Button type="primary" loading={busy} disabled={ids.length < 2 || !asOf || asOf > today()} onClick={compare}>{l('开始对比','Compare')}</Button>
        </Space>
        {(!can('market.read') || options.error) && <Alert type="warning" message={l('无法读取证券目录，请检查行情权限。','Cannot load the security catalog. Check market access.')} />}
        {error && <Alert type="error" message={l('对比未完成，请核对标的、权限和日期后重试。','Check securities, permissions and date, then retry.')} />}
        <p className="qa-dim">{l('按未复权收盘价计算，不含分红。除权、停牌和缺失交易日会影响结果。样本不代表整个行业。','Raw closing prices exclude dividends. Corporate actions and gaps can distort sample returns.')}</p>
      </Panel>
      {result && <>
        {result.summary ? <KpiRow>
          <KpiCard label={l('共同截止日','Last common close')} value={end} foot={l('起始日 ','From ') + dates[0]} />
          <KpiCard label={l('有效样本','Eligible')} value={included.length + ' / ' + ids.length} />
          <KpiCard label={l('上涨家数','Advancers')} value={result.summary.positive} />
          <KpiCard label={l('涨跌幅中位数','Median return')} value={percent(result.summary.median)} />
        </KpiRow> : <Alert type="warning" message={l('共同交易日不足。可缩短区间、调整截止日或补齐本地日线。','Insufficient common dates. Shorten the window or check local coverage.')} />}
        {end && end < result.as_of && <Alert type="info" message={l('共同数据仅截至 ','Shared coverage ends on ') + end} />}
        <Panel title={l('标的表现','Performance')} testId="research-comparison">
          <Table<Row> size="small" rowKey="id" pagination={false} dataSource={result.items} scroll={{ x:900 }} columns={[
            { title:l('标的','Security'), render:(_,r) => <><strong>{r.name}</strong><br />{r.code}</> },
            { title:l('行业','Industry'), render:(_,r) => r.industry ? <>{r.industry}<br /><small>{basis(r.industry_basis)}</small></> : '—' },
            { title:l('最新可用日','Last available'), render:(_,r) => r.last || l('无数据','Missing') },
            { title:l('区间末价','End close'), render:(_,r) => r.metrics?.close ?? '—' },
            { title:l('涨跌幅','Return'), render:(_,r) => percent(r.metrics?.change) },
            { title:l('相对中位数','vs median'), render:(_,r) => r.metrics ? (100*r.metrics.relative).toFixed(2) + l(' 个百分点',' pp') : '—' },
            { title:l('最大回撤','Max drawdown'), render:(_,r) => percent(r.metrics?.drawdown) },
            { title:l('研究','Research'), render:(_,r) => <Link to={'/ai-research/new?instrument=' + r.id + '&as_of=' + (end || result.as_of)}>{t('nav.aiNew')}</Link> },
          ]} />
          {end && <details style={{ marginTop:12 }}><summary>{l('交易日与收盘价摘要哈希','Dates and price hashes')}</summary>
            <p>{dates.join(' · ')}</p>{included.map(r => <p key={r.id} style={{ overflowWrap:'anywhere' }}>{r.code} · {r.sha256}</p>)}</details>}
        </Panel>
        {result.industries.length > 0 && <Panel title={l('行业样本','Industry samples')}>
          <Table<Group> size="small" pagination={false} rowKey={r => r.basis + r.industry} dataSource={result.industries} columns={[
            { title:l('行业','Industry'), dataIndex:'industry' },
            { title:l('分类来源','Classification'), render:(_,r) => basis(r.basis) },
            { title:l('上涨 / 样本','Up / total'), render:(_,r) => r.positive + ' / ' + r.count },
            { title:l('涨跌幅中位数','Median return'), render:(_,r) => r.count < 2 ? l('样本不足','Too few') : percent(r.median) },
          ]} />
          <p>{l('历史分类按截止日查询。当前目录仅供分组参考，不能当作历史成分。','Catalog labels are current and cannot establish historical membership.')}</p>
        </Panel>}
        {end && included.length === result.items.length && <PeerResearch key={result.fingerprint} result={result} />}
        {end && included.length !== result.items.length && <Alert type="info" message={l('移除缺少数据的标的并重新对比后，可发起联合研究。','Remove missing securities and compare again to enable AI research.')} />}
        {end && <Validation key={result.fingerprint} result={result} />}
        {end && can('backtests.submit') && <Panel title={l('策略验证','Strategy validation')}>
          <Link to={'/backtests/new?' + backtest}>{l('带入有效标的和共同区间，配置回测','Configure a backtest with eligible symbols and shared dates')}</Link>
          <p>{l('需另选策略版本并确认参数。按已知表现选股会产生选择偏差，请另设样本外区间验证。','Choose a strategy version and check parameters. Validate on unseen dates to avoid selection bias.')}</p>
        </Panel>}
      </>}
    </Guard>
  </FormalPage>
}

export function ReviewSignal({ id }: { id: string }) {
  const { i18n } = useTranslation()
  const l = (zh: string, en: string) => i18n.language === 'en' ? en : zh
  const { data, error, loading, reload } = useLoad<Review>('research-tracking/' + id + '/review', 'analyses.submit')
  if (error) return <Button size="small" onClick={reload}>{l('复盘检查失败，重试','Retry review')}</Button>
  if (loading || !data) return <small>{l('检查新数据…','Checking…')}</small>
  if (!data.baseline) return <small>{l('暂无成功的非回放研究','No completed live study')}</small>
  const news = data.disclosure && data.disclosure > data.baseline
  const bars = data.latest && data.latest > data.baseline
  return <Space direction="vertical" size={3}>
    <small>{l('研究基准日 ','Research cutoff ')}{data.baseline}</small>
    {news && <Tag color="gold">{l('新财报 ','New filing ')}{data.disclosure}</Tag>}
    {bars && <span>{l('行情更新至 ','Prices through ')}{data.latest}</span>}
    {data.change != null && <small>{data.previous} → {data.latest} · {percent(data.change)}</small>}
    {!news && !bars && data.latest && <small>{l('未发现更新的本地证据','No newer local evidence')}</small>}
    {!data.disclosure && <small>{l('本地财报不可用','No local filings')}</small>}
    {!data.latest && <small>{l('本地日线不可用','No local prices')}</small>}
    <Button type="link" size="small" onClick={reload}>{l('重新检查','Check again')}</Button>
    {(news || bars) && <Link to={'/ai-research/new?instrument=' + id + '&focus=' + (news ? 'earnings' : 'trend')}>{l('按新证据复研','Review new evidence')}</Link>}
  </Space>
}

function Validation({ result }: { result: Result }) {
  const { api, onExpired } = useFormal()
  const { i18n } = useTranslation()
  const l = (zh: string, en: string) => i18n.language === 'en' ? en : zh
  type Outcome = { code: string; leader: boolean; before: number; after: number; first: number; last: number }
  type OutcomeSet = { status: 'ok' | 'incomplete' | 'tied' | 'insufficient'; available?: number; required?: number; start?: string; end?: string; items?: Outcome[]; leader_return?: number; sample_return?: number; spread?: number }
  const [outcome, setOutcome] = useState<OutcomeSet>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [periods, setPeriods] = useState(5)
  async function run() {
    setBusy(true); setOutcome(undefined); setError('')
    try {
      const response = await api<{ validation: OutcomeSet }>('research-comparison', {
        instruments:result.items.map(row => row.id), as_of:result.as_of, periods:result.periods,
        fingerprint:result.fingerprint, validation_periods:periods,
      })
      setOutcome(response.validation)
    } catch (reason) {
      if (reason === 'expired') onExpired()
      else setError(reason === 'RESEARCH_SAMPLE_CHANGED'
        ? l('基准数据已变化，请重新对比后再复盘。','Baseline changed. Re-run the comparison.')
        : l('复盘失败，请重试。','Review failed. Please retry.'))
    } finally { setBusy(false) }
  }
  return <Panel title={l('历史复盘 · 前期强势股能否继续领先？','Historical review · Did relative strength persist?')} testId="research-validation">
    <p>{l('锁定截止日涨跌幅高于中位数的股票，与全部有效样本分别等权比较。从截止日后首个共同收盘价起算，后续数据不参与选股。','Compare equal-weight above-median performers with the full sample starting at the first shared close after cutoff.')}</p>
    <Space wrap>
      <Select value={periods} disabled={busy} options={[5,20,60].map(value => ({value,label:value + l(' 个交易区间',' intervals')}))}
        onChange={v => { setPeriods(v); setOutcome(undefined); setError('') }} />
      <Button loading={busy} onClick={run}>{l('验证后续表现','Check subsequent performance')}</Button>
    </Space>
    {error && <Alert type="error" message={error} />}
    {outcome?.status === 'incomplete' && <Alert type="info" message={l('后续共同收盘价不足，已覆盖 ','Shared closes available ') + outcome.available + ' / ' + outcome.required} />}
    {outcome && ['tied','insufficient'].includes(outcome.status) && <Alert type="info" message={l('没有可单独验证的领先组。','No distinct leading group.')} />}
    {outcome?.status === 'ok' && <>
      <p>{outcome.start} — {outcome.end}</p>
      <KpiRow>
        <KpiCard label={l('领先组等权涨跌幅','Leader return')} value={percent(outcome.leader_return)} />
        <KpiCard label={l('全部样本等权涨跌幅','Sample return')} value={percent(outcome.sample_return)} />
        <KpiCard label={l('两组差值','Difference')} value={(100 * (outcome.spread ?? 0)).toFixed(2) + l(' 个百分点',' pp')} />
      </KpiRow>
      <Table<Outcome> size="small" pagination={false} rowKey="code" dataSource={outcome.items} scroll={{x:600}} columns={[
        { title:l('股票','Stock'), render:(_,r) => <>{r.code} {r.leader && <Tag>{l('领先组','Leader')}</Tag>}</> },
        { title:l('前期涨跌幅','Prior'), render:(_,r) => percent(r.before) },
        { title:l('复盘起价','First'), dataIndex:'first' },
        { title:l('复盘末价','Last'), dataIndex:'last' },
        { title:l('后续涨跌幅','After'), render:(_,r) => percent(r.after) },
      ]} />
      <p>{l('单次历史观察未模拟成交、停牌限制和费用，也未校正选样偏差。','Single-window observation without execution, suspension constraints, fees or selection-bias correction.')}</p>
    </>}
  </Panel>
}

type Industry = { industry: string; basis: string; count: number }

function IndustryPicker({ asOf, disabled, onSelect }: {
  asOf: string; disabled: boolean; onSelect: (items: Security[]) => void
}) {
  const { i18n } = useTranslation()
  const l = (zh: string, en: string) => i18n.language === 'en' ? en : zh
  const [selection, setSelection] = useState<string>()
  const [selected, setSelected] = useState<string[]>([])
  const params = new URLSearchParams({ as_of: asOf })
  if (selection) {
    const [basis, industry] = JSON.parse(selection)
    params.set('basis', basis)
    params.set('industry', industry)
  }
  const { data, loading, error, reload } = useLoad<{ groups: Industry[]; members: Security[] }>(
    asOf && asOf <= today() ? 'research-industries?' + params : null, 'market.read')
  const groups = data?.groups || []
  const members = data?.members || []
  if (error) return <Button onClick={reload}>{l('重试加载行业目录','Retry sector catalog')}</Button>
  return <Space wrap style={{ marginBottom:12 }}>
    <Select showSearch allowClear optionFilterProp="label" aria-label={l('行业筛选','Industry filter')}
      style={{width:260}} value={selection} loading={loading} disabled={disabled || loading}
      placeholder={l('从行业目录选取样本','Choose an industry')}
      onChange={value => { setSelection(value); setSelected([]) }}
      options={groups.map(g => ({ value:JSON.stringify([g.basis,g.industry]),
        label:g.industry + ' · ' + (g.basis === 'sw_history' ? l('申万历史','SW history') : l('当前目录','Current')) + ' · ' + g.count }))} />
    {selection && !loading && <>
      <Select mode="multiple" allowClear showSearch optionFilterProp="label" maxCount={12} maxTagCount={2}
        style={{width:300}} aria-label={l('行业成员','Industry members')} placeholder={l('选择行业成员','Select members')}
        value={selected} disabled={disabled} onChange={setSelected}
        options={members.map(m => ({ value:m.instrument_id, label:[m.local_symbol,m.name].join(' ') }))} />
      <Button disabled={disabled || (selected.length || members.length) < 2 || (!selected.length && members.length > 12)}
        onClick={() => onSelect(selected.length ? members.filter(m => selected.includes(m.instrument_id)) : members)}>
        {selected.length ? l('使用所选成员','Use selected') : l('使用全部成员','Use all')}
      </Button>
      <small>{l('目录数量不等于行情覆盖数。超过 12 只请手动选择。','Catalog counts do not guarantee price coverage. Select up to 12.')}</small>
    </>}
  </Space>
}

function PeerResearch({ result }: { result: Result }) {
  const { i18n } = useTranslation()
  const { api, onExpired } = useFormal()
  const l = (zh: string, en: string) => i18n.language === 'en' ? en : zh
  const models = useLoad<{ items: { id:string; name:string; enabled?: boolean; provider:string }[] }>('model-configs')
  const available = (models.data?.items ?? []).filter(m => m.enabled !== false && m.provider === 'deepseek')
  const [primary, setPrimary] = useState(result.items[0].id)
  const [model, setModel] = useState<string>()
  const [mode, setMode] = useState('deepseek_live')
  const [execution, setExecution] = useState('multi_agent')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState('')
  const [ready, setReady] = useState<{token:string; amount:string; key:string; input:string}>()
  const [task, setTask] = useState('')
  const payload = {
    instrument_id:primary, as_of:result.as_of, model_config_version_id:model || available[0]?.id,
    language:i18n.language === 'en' ? 'en' : 'zh', mode, execution_mode:execution,
    comparison:{ instruments:result.items.map(row => row.id), periods:result.periods, fingerprint:result.fingerprint },
  }
  const input = JSON.stringify(payload)
  const checked = ready?.input === input ? ready : undefined
  useEffect(() => { setReady(undefined); setFailure(''); setTask('') }, [input])
  async function run() {
    setBusy(true)
    setFailure('')
    try {
      if (!checked) {
        const pre = await api<{precheck_token:string; estimated_amount:string}>('analyses/precheck', payload)
        setReady({ token:pre.precheck_token, amount:pre.estimated_amount, key:crypto.randomUUID(), input })
      } else {
        const created = await api<{task_id:string}>('analyses', { ...payload, precheck_token:checked.token }, checked.key)
        setTask(created.task_id)
      }
    } catch (err) {
      if (err === 'expired') onExpired()
      if (typeof err === 'string' && /PRECHECK|SOURCE_CHANGED/.test(err)) setReady(undefined)
      setFailure(err === 'ANALYSIS_SOURCE_CHANGED' ? l('样本或行情已变化，请重新对比。','Sample changed. Compare again.')
        : err === 'ANALYSIS_REPLAY_MISSING' ? l('没有匹配的联合研究录制。','No matching recording.')
        : l('无法完成联合研究，请检查模型、预算和数据。','Check model, budget and data. ') + (typeof err === 'string' ? err : ''))
    } finally { setBusy(false) }
  }
  return <Panel title={l('AI 联合研究','AI peer research')} testId="research-peer">
    <p>{l('主标的提供共同区间的日线，其余标的仅提供区间表现与回撤。研究结果归入主标的档案。','Only the primary supplies daily bars. Peers supply window metrics. The report is filed under the primary.')}</p>
    <Space wrap>
      <Select aria-label={l('主标的','Primary')} style={{minWidth:160}} value={primary} disabled={busy} onChange={setPrimary}
        options={result.items.map(r => ({ value:r.id, label:r.code + ' ' + r.name }))} />
      <Select aria-label={l('协作方式','Execution')} value={execution} disabled={busy} onChange={setExecution}
        options={[{value:'multi_agent', label:l('多智能体','Multi-agent')},{value:'single_agent', label:l('单智能体','Single agent')}]} />
      <Select aria-label={l('模型配置','Model')} value={payload.model_config_version_id} loading={models.loading}
        disabled={busy} onChange={setModel} style={{width:170}} options={available.map(m => ({value:m.id,label:m.name}))} />
      <Select aria-label={l('运行方式','Run mode')} value={mode} disabled={busy} onChange={setMode}
        options={[{value:'deepseek_live',label:l('实网分析','Live')},{value:'replay',label:l('零费用回放','Replay')}]} />
      {!task && <Button loading={busy} disabled={!payload.model_config_version_id} onClick={run}>
        {checked ? l('确认提交联合研究','Confirm peer research') : l('预检联合研究','Check peer research')}
      </Button>}
      {task && <Link to={'/ai-research/runs/' + task}>{l('查看联合研究任务','Open research task')}</Link>}
    </Space>
    {!models.loading && !available.length && <p>{l('请先配置并启用 DeepSeek 模型。','Enable a DeepSeek model first.')}</p>}
    {mode === 'deepseek_live' && <p>{l('确认提交后，股票代码和上述价格证据将发送至 DeepSeek 并消耗预算。后续复盘数据不发送。','Confirmation sends stock codes and price evidence to DeepSeek and uses budget. Follow-up prices are excluded.')}</p>}
    {checked && !task && <Alert type="info" message={l('预计预算占用 ¥','Estimated budget ¥') + checked.amount} />}
    {failure && <Alert type="error" message={failure} />}
  </Panel>
}

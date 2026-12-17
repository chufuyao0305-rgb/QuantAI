import ResearchTasks, {researchTaskZh,researchTaskEn} from './ResearchTasks'
import StrategyResearch,{m3bZh,m3bEn} from './StrategyResearch'
import JointScreens,{jointZh,jointEn} from './JointScreens'
import PaperAccounts,{paperZh,paperEn} from './PaperAccounts'
import Portfolios,{portfolioZh,portfolioEn} from './Portfolios'
import NewsAlerts,{m4cZh,m4cEn} from './NewsAlerts'
import Reports, {reportZh,reportEn,engineZh,engineEn} from './Reports'
import AnalysisAdmission, {admissionZh,admissionEn} from './AnalysisAdmission'
import Budgets, {budgetZh,budgetEn} from './Budgets'
import Models, {modelZh,modelEn} from './Models'
import Strategies, {strategyZh,strategyEn} from './Strategies'
import Backtests, {backtestZh,backtestEn} from './Backtests'
import Screens, {screenZh,screenEn} from './Screens'
import ResearchSummary, {summaryZh,summaryEn} from './ResearchSummary'
import Datasets, {datasetZh,datasetEn,factorZh,factorEn} from './Datasets'
import Trainings, {trainingZh,trainingEn,trainingConfigZh,trainingConfigEn} from './Trainings'
import {ModelsList,PredictionsList,modelRegZh,modelRegEn,predictionZh,predictionEn} from './RegisteredModels'
import ReactDOM from 'react-dom/client'
import { useEffect, useState } from 'react'
import i18n from 'i18next'
import { initReactI18next, useTranslation } from 'react-i18next'
import { Alert, Button, Card, ConfigProvider, Input, Popconfirm, Space, Spin, Typography } from 'antd'
import { applyTheme, getAntdTheme } from '../theme/tokens'
import '../styles/global.css'
import './style.css'
import ServiceHealth, {healthZh,healthEn} from './ServiceHealth'
import Sources, {sourceZh,sourceEn} from './Sources'
import Audit, {auditZh, auditEn} from './Audit'
import { TaskPanel, taskEn, taskZh } from './TaskPanel'

const zh = {
  ...m3bZh,
  ...jointZh,
  ...paperZh,
  ...portfolioZh,
  ...m4cZh,
  ...taskZh, ...auditZh, ...sourceZh, ...healthZh, ...modelZh, ...budgetZh, ...admissionZh, ...reportZh, ...engineZh, ...researchTaskZh, ...strategyZh, ...backtestZh, ...screenZh, ...summaryZh, ...datasetZh, ...factorZh, ...trainingZh, ...modelRegZh, ...trainingConfigZh, ...predictionZh,
  title: '工作区登录', account: '账号', password: '密码', enter: '登录', exit: '退出登录', exitAll: '退出所有设备', exitAllAsk: '撤销此账号全部登录会话？', confirmExit: '确认退出', keepSession: '取消', memberRole: '修改角色', memberLogin: '已有账号', memberAdd: '添加成员', memberRemove: '移除成员', memberRemoveAsk: '撤销此成员的工作区访问权限？', memberCreate: '创建本机账号', memberCreateHint: '仅创建本机登录账号并加入当前工作区；不发送邮件邀请，密码不会出现在审计记录中。', memberPassword: '初始密码（12–256 字符）', MEMBER_EXISTS: '成员已在当前工作区。', LAST_ADMIN: '必须保留至少一位有效管理员。', VERSION_CONFLICT: '成员角色已变化，请刷新后重试。', LOGIN_EXISTS: '该登录名已存在，请改用「添加成员」或更换登录名。', LOGIN_INVALID: '登录名无效。',
  current: '当前工作区', members: '工作区成员', admin: '管理员', viewer: '只读成员', researcher: '研究员',
  switchLanguage: 'English', retry: '重试', denied: '账号或密码错误，或没有可用工作区。',
  limited: '登录过于频繁，请稍后重试。', expired: '会话已失效，请重新登录。',
  invalid: '请检查输入内容。', forbidden: '请求未获授权，请刷新重试。', missing: '工作区不可用。',
  unavailable: '服务暂时不可用，请重试。', required: '此项必填', more: '仅显示前 50 位成员',
}
const en: Record<keyof typeof zh, string> = {
  ...m3bEn,
  ...jointEn,
  ...paperEn,
  ...portfolioEn,
  ...m4cEn,
  ...taskEn, ...auditEn, ...sourceEn, ...healthEn, ...modelEn, ...budgetEn, ...admissionEn, ...reportEn, ...engineEn, ...researchTaskEn, ...strategyEn, ...backtestEn, ...screenEn, ...summaryEn, ...datasetEn, ...factorEn, ...trainingEn, ...modelRegEn, ...trainingConfigEn, ...predictionEn,
  title: 'Workspace sign-in', account: 'Account', password: 'Password', enter: 'Sign in', exit: 'Sign out', exitAll: 'Sign out all devices', exitAllAsk: 'Revoke all sessions for this account?', confirmExit: 'Confirm sign out', keepSession: 'Cancel', memberRole: 'Change role', memberLogin: 'Existing account', memberAdd: 'Add member', memberRemove: 'Remove member', memberRemoveAsk: 'Revoke this member’s workspace access?', memberCreate: 'Create local account', memberCreateHint: 'Creates a local sign-in and adds it to this workspace. No email invite is sent; the password is never written to the audit log.', memberPassword: 'Initial password (12–256 characters)', MEMBER_EXISTS: 'Already a member of this workspace.', LAST_ADMIN: 'Keep at least one active administrator.', VERSION_CONFLICT: 'Member role changed. Refresh and retry.', LOGIN_EXISTS: 'That login already exists. Add the member instead, or choose another login.', LOGIN_INVALID: 'Invalid login.',
  current: 'Current workspace', members: 'Workspace members', admin: 'Administrator', viewer: 'Viewer', researcher: 'Researcher',
  switchLanguage: '中文', retry: 'Retry', denied: 'Invalid credentials or no available workspace.',
  limited: 'Too many attempts. Try again later.', expired: 'Session expired. Sign in again.',
  invalid: 'Check your input.', forbidden: 'Request denied. Refresh and try again.', missing: 'Workspace unavailable.',
  unavailable: 'Service unavailable. Please retry.', required: 'Required', more: 'Showing the first 50 members',
}
void i18n.use(initReactI18next).init({
  resources: { zh: { identity: zh }, en: { identity: en } }, defaultNS: 'identity',
  lng: localStorage.getItem('qa.locale') === 'en' ? 'en' : 'zh', fallbackLng: 'zh',
})
applyTheme('light', 'cn')
type Person = { id: string; login: string; role: string }
type Session = { user: Person; workspace_id: string; permissions: string[];
  workspaces: { id: string; name: string; role: string }[] }

async function api<T>(path: string, body?: object, key?: string, method = 'POST', tag?: string): Promise<T> {
  const options: RequestInit = {}
  if (body) {
    const { csrf } = await api<{ csrf: string }>('auth/csrf')
    options.method = method
    options.headers = { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }
    if (key) options.headers['Idempotency-Key'] = key
    if (tag) options.headers['If-Match'] = '"' + tag + '"'
    if (method !== 'DELETE') options.body = JSON.stringify(body)
  }
  const response = await fetch('/api/v1/' + path, options)
  if (response.status === 204) return undefined as T
  const result = await response.json()
  if (!response.ok) throw result.error?.code
  return result.data
}

function Identity() {
  const [strategySource,setStrategySource]=useState<{space:string;id:string}>()
  const [researchSelection,setResearchSelection]=useState<{space:string;id:string}>()
  const [backtestSelection,setBacktestSelection]=useState<{space:string;id:string}>()
  const { t } = useTranslation()
  const [session, setSession] = useState<Session>()
  const [memberLogin, setMemberLogin] = useState('')
  const [members, setMembers] = useState<Person[]>([])
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const current = session?.workspaces.find(w => w.id === session.workspace_id)

  async function run(path = 'auth/me', body?: object) {
    setBusy(true)
    setError('')
    setMembers([])
    try {
      const next = await api<Session>(path, body)
      if (['auth/login', 'auth/workspace', 'auth/logout', 'auth/logout-all'].includes(path)) {
        try { localStorage.setItem('qa.session.changed', crypto.randomUUID()) } catch { /* Storage may be disabled. */ }
      }
      if (path === 'auth/logout' || path === 'auth/logout-all') { setSession(undefined); return }
      setSession(next)
      if (next.permissions.includes('members.read')) {
        const list = await api<{workspace_id: string; items: Person[]}>('members')
        if (list.workspace_id === next.workspace_id) setMembers(list.items)
        else setError('missing')
      }
    } catch (e) {
      if (e === 'expired') setSession(undefined)
      if (!(path === 'auth/me' && e === 'expired'))
        setError(typeof e === 'string' && Object.hasOwn(zh, e) ? e : 'unavailable')
    } finally { setBusy(false) }
  }
  useEffect(() => { void run() }, [])
  useEffect(() => {
    function changed(event: StorageEvent) {
      // Re-read server authorization instead of trusting any browser-stored identity.
      if (event.key === 'qa.session.changed' && event.storageArea === localStorage) window.location.reload()
    }
    window.addEventListener('storage', changed)
    return () => window.removeEventListener('storage', changed)
  }, [])
  useEffect(() => { document.documentElement.lang = i18n.language }, [i18n.language])

  return <main className={session && current ? 'identity identity-workspace' : 'identity'}>
    <Card>
      <header><strong>QuantAI</strong>
        <Button type="link" onClick={() => {
          const lang = i18n.language === 'zh' ? 'en' : 'zh'
          localStorage.setItem('qa.locale', lang)
          void i18n.changeLanguage(lang)
        }}>{t('switchLanguage')}</Button>
      </header>
      {error && <Alert type="error" message={t(error)} action={
        <Button size="small" onClick={() => void run()}>{t('retry')}</Button>} />}
      <Spin spinning={busy}>
        {session && current ? <>
          <Typography.Title level={3}>{session.user.login}</Typography.Title>
          <label>{t('current')}
            <select disabled={busy} value={current.id}
              onChange={e => void run('auth/workspace', { workspace_id: e.target.value })}>
              {session.workspaces.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </label>
          <Typography.Text type="secondary">{t(current.role)}</Typography.Text>
          {!busy && session.permissions.includes('audit.summary') &&
            <TaskPanel key={current.id} space={current.id} user={session.user.id} api={api}
              onExpired={() => setSession(undefined)} />}
          {members.length > 0 && <section>
            <h3>{t('members')}</h3>
            {session.permissions.includes('members.manage') && <div><Input aria-label={t('memberLogin')} value={memberLogin} onChange={e => setMemberLogin(e.target.value)} disabled={busy} />
              <Button disabled={busy || !memberLogin.trim()} onClick={async () => {
                setBusy(true); setError('')
                try {await api('members',{login:memberLogin,role:'viewer'}); setMemberLogin(''); await run()}
                catch(e) {setError(typeof e === 'string' && Object.hasOwn(zh,e) ? e : 'unavailable'); setBusy(false)}
              }}>{t('memberAdd')}</Button></div>}
            {members.map(m => <p key={m.id}>{m.login}<span>{t(m.role)}</span>
              {session.permissions.includes('members.manage') && <select aria-label={t('memberRole') + ' ' + m.login} value={m.role} disabled={busy} onChange={async e => {
                const role = e.target.value
                setBusy(true); setError('')
                try {
                  await api('members/' + m.id + '/role', {role, expected_role:m.role}, undefined, 'PUT')
                  await run()
                } catch(e) {setError(typeof e === 'string' && Object.hasOwn(zh,e) ? e : 'unavailable'); setBusy(false)}
              }}>{['admin','researcher','viewer'].map(role => <option key={role} value={role}>{t(role)}</option>)}</select>}
              {session.permissions.includes('members.manage') && <Popconfirm title={t('memberRemoveAsk')} okText={t('memberRemove')} cancelText={t('keepSession')} onConfirm={async () => {
                setBusy(true); setError('')
                try {await api('members/' + m.id, {}, undefined, 'DELETE'); await run()}
                catch(e) {setError(typeof e === 'string' && Object.hasOwn(zh,e) ? e : 'unavailable'); setBusy(false)}
              }}><Button disabled={busy}>{t('memberRemove')}</Button></Popconfirm>}
            </p>)}
            {members.length === 50 && <small>{t('more')}</small>}
          </section>}
          {!busy && session.permissions.includes('audit.read') && <Audit key={"audit-" + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('analyses.submit') && <ResearchSummary key={'summary-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('analyses.submit') && <AnalysisAdmission selectedEvidence={researchSelection?.space===current.id?researchSelection:undefined} key={'admission-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('models.read') && <Reports onStrategy={session.permissions.includes('strategies.manage')?id=>{setStrategySource({space:current.id,id});requestAnimationFrame(()=>document.getElementById('research-strategies')?.scrollIntoView({behavior:'smooth'}))}:undefined} key={'reports-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('analyses.submit') && <ResearchTasks key={'research-tasks-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('budgets.read') && <Budgets key={'budget-' + current.id} api={api} onExpired={() => setSession(undefined)} canManage={session.permissions.includes('budgets.manage')} />}
          {!busy && session.permissions.includes('models.read') && <Models key={'models-' + current.id} api={api} onExpired={() => setSession(undefined)} canManage={session.permissions.includes('models.manage')} />}
          {!busy && session.permissions.includes('strategies.read') && <Strategies selectedReport={strategySource?.space===current.id?strategySource:undefined} key={'strategies-' + current.id} api={api} onExpired={() => setSession(undefined)} canCreate={session.permissions.includes('strategies.manage')} onBacktest={session.permissions.includes('backtests.submit') ? id=>{setBacktestSelection({space:current.id,id});requestAnimationFrame(()=>document.getElementById('research-backtests')?.scrollIntoView({behavior:'smooth'}))} : undefined} />}
          {!busy && session.permissions.includes('backtests.submit') && <Backtests selectedStrategy={backtestSelection?.space===current.id?backtestSelection:undefined} key={'backtests-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('screens.submit') && <Screens onResearch={session.permissions.includes('analyses.submit')?id=>{setResearchSelection({space:current.id,id});requestAnimationFrame(()=>document.getElementById('research-admission')?.scrollIntoView({behavior:'smooth'}))}:undefined} key={'screens-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('datasets.read') && <Datasets key={'datasets-' + current.id} api={api} onExpired={() => setSession(undefined)} canCreate={session.permissions.includes('datasets.manage')} />}
          {!busy && session.permissions.includes('trainings.submit') && <Trainings key={'trainings-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('ml_models.read') && <ModelsList key={'ml-models-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('ml_predictions.read') && <PredictionsList canSubmit={session.permissions.includes('prediction_backtests.submit')} key={'ml-preds-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('comparisons.manage') && <StrategyResearch key={'strategy-research-'+current.id} api={api} onExpired={()=>setSession(undefined)} canManage={session.permissions.includes('strategies.manage')} />}
          {!busy && session.permissions.includes('joint.manage') && <JointScreens key={'joint-'+current.id} api={api} onExpired={()=>setSession(undefined)} canMap={session.permissions.includes('joint.mapping.manage')} />}
          {!busy && session.permissions.includes('paper.manage') && <PaperAccounts key={'paper-'+current.id} api={api} onExpired={()=>setSession(undefined)} canRules={session.permissions.includes('paper.rules.manage')} />}
          {!busy && session.permissions.includes('portfolios.manage') && <Portfolios key={'portfolios-'+current.id} api={api} onExpired={()=>setSession(undefined)} />}
          {!busy && session.permissions.includes('alerts.manage') && session.permissions.includes('news.manage') && <NewsAlerts key={'news-alerts-'+current.id} api={api} onExpired={()=>setSession(undefined)} />}
          {!busy && session.permissions.includes('snapshots.manage') && <Sources space={current.id} key={'sources-' + current.id} api={api} onExpired={() => setSession(undefined)} />}
          {!busy && session.permissions.includes('audit.read') && <ServiceHealth key={'health-' + current.id} onExpired={() => setSession(undefined)} />}
          <Space><Button disabled={busy} onClick={() => void run('auth/logout', {})}>{t('exit')}</Button><Popconfirm title={t('exitAllAsk')} okText={t('confirmExit')} cancelText={t('keepSession')} onConfirm={() => run('auth/logout-all', {})}><Button disabled={busy}>{t('exitAll')}</Button></Popconfirm></Space>
        </> : <form onSubmit={event => {
          event.preventDefault()
          const values = new FormData(event.currentTarget)
          void run('auth/login', { login: values.get('login'), password: values.get('password') })
        }}>
          <Typography.Title level={3}>{t('title')}</Typography.Title>
          <label>{t('account')}
            <Input required name="login" disabled={busy} autoComplete="username" maxLength={128} />
          </label>
          <label>{t('password')}
            <Input required name="password" disabled={busy} type="password" autoComplete="current-password" maxLength={256} />
          </label>
          <Button disabled={busy} block type="primary" htmlType="submit">{t('enter')}</Button>
        </form>}
      </Spin>
    </Card>
  </main>
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <ConfigProvider theme={getAntdTheme('light', 'cn')} button={{ autoInsertSpace: false }}><Identity /></ConfigProvider>,
)



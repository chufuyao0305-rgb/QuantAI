/**
 * 正式前端国际化。
 * - identity: 真实后端业务组件沿用 src/identity 内既有词条
 * - translation: 菜单/页头等沿用原型词条（保持与原型一致的命名）
 * - formal: 正式壳层与页面状态文案
 * 语言代码保持 zh / en，与业务组件内部判断保持一致。
 */
import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { zh as protoZh } from '@/i18n/locales/zh'
import { en as protoEn } from '@/i18n/locales/en'
import { formalZh, formalEn } from './messages'
import { researchTaskZh, researchTaskEn } from '@/identity/ResearchTasks'
import { m3bZh, m3bEn } from '@/identity/StrategyResearch'
import { jointZh, jointEn } from '@/identity/JointScreens'
import { paperZh, paperEn } from '@/identity/PaperAccounts'
import { portfolioZh, portfolioEn } from '@/identity/Portfolios'
import { m4cZh, m4cEn } from '@/identity/NewsAlerts'
import { reportZh, reportEn, engineZh, engineEn } from '@/identity/Reports'
import { admissionZh, admissionEn } from '@/identity/AnalysisAdmission'
import { budgetZh, budgetEn } from '@/identity/Budgets'
import { modelZh, modelEn } from '@/identity/Models'
import { strategyZh, strategyEn } from '@/identity/Strategies'
import { backtestZh, backtestEn } from '@/identity/Backtests'
import { screenZh, screenEn } from '@/identity/Screens'
import { summaryZh, summaryEn } from '@/identity/ResearchSummary'
import { datasetZh, datasetEn, factorZh, factorEn } from '@/identity/Datasets'
import { trainingZh, trainingEn, trainingConfigZh, trainingConfigEn } from '@/identity/Trainings'
import { modelRegZh, modelRegEn, predictionZh, predictionEn } from '@/identity/RegisteredModels'
import { healthZh, healthEn } from '@/identity/ServiceHealth'
import { sourceZh, sourceEn } from '@/identity/Sources'
import { auditZh, auditEn } from '@/identity/Audit'
import { taskEn, taskZh } from '@/identity/TaskPanel'


const identityZh = {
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

const identityEn: Record<keyof typeof identityZh, string> = {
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

export const defaultLocale = (): 'zh' | 'en' => {
  try {
    return localStorage.getItem('qa.formal.locale') === 'en' ? 'en' : 'zh'
  } catch {
    return 'zh'
  }
}

export function initFormalI18n(): typeof i18n {
  if (!i18n.isInitialized) {
    void i18n.use(initReactI18next).init({
      resources: {
        zh: { identity: identityZh, translation: protoZh, formal: formalZh },
        en: { identity: identityEn, translation: protoEn, formal: formalEn },
      },
      defaultNS: 'identity',
      ns: ['identity', 'translation', 'formal'],
      lng: defaultLocale(),
      fallbackLng: 'zh',
      interpolation: { escapeValue: false },
      returnNull: false,
    })
  }
  return i18n
}

export default i18n

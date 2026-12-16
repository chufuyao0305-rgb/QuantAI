import { expect, test, type Page } from '@playwright/test'

/** 全菜单可达性：每个规划菜单都必须能打开、有标题、有演示徽标、无请求错误态 */
const ROUTES: Array<[string, string]> = [
  ['/dashboard', '综合工作台'],
  ['/market/quotes', '行情'],
  ['/market/watchlists', '自选股'],
  ['/screening/rules', '条件选股'],
  ['/screening/joint', '联合选股'],
  ['/ai-research/new', '新建分析'],
  ['/ai-research/runs', '运行记录'],
  ['/ai-research/workflows', '工作流模板'],
  ['/quant/datasets', '数据集'],
  ['/quant/factors', '因子研究'],
  ['/quant/experiments', '实验与训练'],
  ['/quant/models', '模型与预测'],
  ['/strategies', '策略中心'],
  ['/backtests', '回测中心'],
  ['/backtests/new', '新建回测'],
  ['/backtests/compare', '回测中心'],
  ['/portfolios', '投资组合'],
  ['/paper/accounts', '虚拟账户'],
  ['/paper/orders', '委托与成交'],
  ['/paper/ledger', '模拟交易'],
  ['/news', '资讯与舆情'],
  ['/news/topics', '主题与情绪'],
  ['/alerts/rules', '预警规则'],
  ['/alerts/history', '触发历史'],
  ['/reports', '研究报告'],
  ['/ai-admin/models', '模型供应商'],
  ['/ai-admin/workflows', '工作流与提示词'],
  ['/ai-admin/usage', '用量与预算'],
  ['/data/sources', '数据中心'],
  ['/data/syncs', '同步与质量'],
  ['/data/snapshots', '快照与字典'],
  ['/tasks', '任务中心'],
  ['/tasks/schedules', '调度计划'],
  ['/settings/members', '系统管理'],
  ['/settings/preferences', '偏好'],
  ['/settings/audit', '审计与健康'],
  ['/settings/backups', '备份恢复'],
]

function collectPageErrors(page: Page): string[] {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  return errors
}

test.describe('全菜单可达性', () => {
  for (const [path, expected] of ROUTES) {
    test(`打开 ${path} 并渲染标题`, async ({ page }) => {
      const errors = collectPageErrors(page)
      await page.goto('/prototype.html#' + path)
      const title = page.getByTestId('page-title')
      await expect(title).toBeVisible()
      await expect(title).toContainText(expected)
      await expect(page.getByTestId('demo-badge').first()).toBeVisible()
      // 任何页面都不应停在错误态
      await expect(page.getByTestId('state-error')).toHaveCount(0)
      expect(errors, `页面运行时异常：${errors.join(' | ')}`).toHaveLength(0)
    })
  }

  test('未匹配路由进入 404 页面', async ({ page }) => {
    await page.goto('/prototype.html#' + '/this-route-does-not-exist')
    await expect(page.getByTestId('button-back-home')).toBeVisible()
    await page.getByTestId('button-back-home').click()
    await expect(page).toHaveURL(/\/dashboard$/)
  })

  test('侧边菜单点击可切换页面（含二级菜单）', async ({ page }) => {
    await page.goto('/prototype.html#' + '/dashboard')
    await page.getByRole('menuitem', { name: '行情列表' }).click()
    await expect(page).toHaveURL(/\/market\/quotes$/)
    await page.getByRole('menuitem', { name: '数据中心' }).click()
    await page.getByRole('menuitem', { name: '快照与字典' }).click()
    await expect(page).toHaveURL(/\/data\/snapshots$/)
    await expect(page.getByTestId('page-title')).toContainText('快照与字典')
  })
})

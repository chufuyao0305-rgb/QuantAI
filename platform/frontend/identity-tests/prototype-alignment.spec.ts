import { expect, test } from '@playwright/test'
import { login, open, panel, pick } from './helpers'

const pages = [
  ['/market/quotes', 'market-quotes-panel'],
  ['/ai-research/workflows', 'workflow-catalog'],
  ['/ai-admin/workflows', 'workflow-catalog'],
  ['/news/topics', 'news-topic-list'],
  ['/tasks/schedules', 'task-schedule-list'],
  ['/settings/backups', 'backup-history'],
] as const

test('prototype alignment: formal pages and original reference routes', async ({ page, context }, info) => {
  await login(page, 'browser-data')
  const prototype = await context.newPage()
  for (const [route, panelId] of pages) {
    await open(page, route)
    await expect(panel(page, panelId)).toBeVisible()
    await expect(panel(page, panelId).locator('table')).toBeVisible()
    await prototype.goto('/prototype.html#' + route)
    await expect(prototype.getByTestId('page-title')).toBeVisible()
    await expect(prototype.locator('table').first()).toBeVisible()
    const name = route.slice(1).replaceAll('/', '-')
    await page.screenshot({ path: info.outputPath(name + '-formal.png'), fullPage: true })
    await prototype.screenshot({ path: info.outputPath(name + '-prototype.png'), fullPage: true })
  }
  await prototype.close()

  await open(page, '/ai-admin/workflows')
  await panel(page, 'workflow-catalog').getByTestId('workflow-item-offline-evidence-v1').click()
  await panel(page, 'workflow-detail').getByRole('button', { name: '设为默认工作流' }).click()
  await page.locator('.ant-popconfirm').getByRole('button', { name: '确定' }).click()
  await expect(panel(page, 'workflow-catalog').getByTestId('workflow-item-offline-evidence-v1')).toContainText('当前默认')
  await open(page, '/ai-research/workflows')
  await expect(panel(page, 'workflow-catalog').getByTestId('workflow-item-offline-evidence-v1')).toContainText('当前默认')

  await open(page, '/tasks/schedules')
  const benchmark = panel(page, 'task-schedule-list').getByRole('switch', { name: '中证基准成分与申万行业同步' })
  await benchmark.click()
  await expect(benchmark).toBeChecked()
  await benchmark.click()
  await expect(benchmark).not.toBeChecked()
  const schedule = panel(page, 'task-schedule-list').getByRole('switch').first()
  const time = panel(page, 'task-schedule-list').locator('input[type=time]').first()
  await time.fill('09:13')
  await time.blur()
  await expect.poll(async () => {
    const response = await context.request.get('/api/v1/task-schedules')
    return (await response.json()).data?.items[0]?.utc_minute
  }).toBe(553)

  await pick(page, '执行周期 · 全市场 PIT 行情与估值湖同步', '星期三')
  await expect.poll(async () => {
    const response = await context.request.get('/api/v1/task-schedules')
    return (await response.json()).data?.items[0]?.iso_weekday
  }).toBe(3)
  await expect(schedule).not.toBeChecked()
  await schedule.click()
  await expect(schedule).toBeChecked()
  await page.reload()
  await expect(schedule).toBeChecked()
  await expect(time).toHaveValue('09:13')
  await schedule.click()
  await expect(schedule).not.toBeChecked()
})

test('isolated workflow versions and browser backup restore', async ({page, context}) => {
  await login(page, 'browser-m2')
  await open(page, '/ai-admin/workflows')
  const editor = panel(page, 'workflow-editor')
  await editor.getByLabel('工作流名称').fill('离线复验工作流')
  await editor.getByLabel('提示词', {exact: true}).fill('Version one prompt')
  await editor.getByRole('button', {name: '添加节点', exact: true}).click()
  const first = page.waitForResponse(r => r.url().endsWith('/api/v1/analysis-workflow-versions') && r.request().method() === 'POST')
  await editor.getByRole('button', {name: '发布工作流版本'}).click()
  const firstResponse = await first
  expect(firstResponse.status()).toBe(201)
  const version = (await firstResponse.json()).data
  expect(version.graph.map((node: {kind: string}) => node.kind)).toEqual(['evidence', 'prompt', 'model', 'limitations'])
  await expect(editor.getByText('工作流版本已发布')).toBeVisible()
  await editor.getByLabel('提示词', {exact: true}).fill('Version two prompt')
  await editor.getByRole('button', {name: '发布工作流版本'}).click()
  await expect(editor.getByText('工作流版本已发布')).toBeVisible()

  await open(page, '/ai-admin/models')
  await panel(page, 'model-config-create-panel').getByLabel('配置名称', {exact: true}).fill('Workflow test model')
  await panel(page, 'model-config-create-panel').getByRole('button', {name: '保存配置版本'}).click()
  await expect(panel(page, 'model-configs-panel')).toContainText('Workflow test model')
  await open(page, '/ai-admin/usage')
  await page.getByRole('button', {name: '保存预算', exact: true}).click()
  await expect(page.getByText('预算已保存')).toBeVisible()
  await open(page, '/data/sources')
  await panel(page, 'data-sync-actions-panel').getByRole('button', {name: '导入48会话合成研究样本', exact: true}).click()
  await expect.poll(async () => (await (await context.request.get('/api/v1/research-inputs')).json()).data.items[0]?.manifest.rows,
    {timeout: 60000}).toBe(48)
  await open(page, '/ai-research/new?workflow=' + version.id)
  await pick(page, '合成研究快照', /SYNTH_01/)
  await pick(page, '模型配置版本', /Workflow test model/)
  const admission = panel(page, 'ai-new-panel')
  await admission.getByRole('button', {name: '检查研究输入', exact: true}).click()
  await admission.getByRole('button', {name: '提交离线研究任务', exact: true}).click()
  await expect.poll(async () => (await (await context.request.get('/api/v1/analyses')).json()).data.items[0]?.status,
    {timeout: 60000}).toBe('succeeded')
  await open(page, '/reports')
  await panel(page, 'reports-panel').getByRole('link', {name: '查看报告', exact: true}).first().click()
  await expect(panel(page, 'workflow-report')).toContainText('Version one prompt')
  await expect(panel(page, 'workflow-report')).not.toContainText('Version two prompt')
  await expect(panel(page, 'workflow-report')).toContainText(/Offline model fixture. Prompt SHA-256: [a-f0-9]{64}/)


  await open(page, '/settings/backups')
  const backup = panel(page, 'backup-rehearsal')
  await backup.getByRole('button', {name: '创建演练备份'}).click()
  await expect(backup.getByText('演练备份已创建并校验')).toBeVisible({timeout: 60000})
  await expect.poll(async () => (await (await context.request.get('/api/v1/maintenance/backup-rehearsals')).json()).data.items.length).toBe(1)
  await page.reload()
  await expect(backup.getByRole('button', {name: '恢复所选备份'})).toBeDisabled()
  const backups = (await (await context.request.get('/api/v1/maintenance/backup-rehearsals')).json()).data.items
  await pick(page, '选择演练备份', backups[0].id)
  await backup.getByRole('button', {name: '恢复所选备份'}).click()
  await page.locator('.ant-popconfirm').getByRole('button', {name: '确定'}).click()
  await expect(backup.getByRole('alert')).toContainText('备份恢复已验证', {timeout: 60000})
  const application = panel(page, 'application-backup')
  const applicationCreated = page.waitForResponse(r => r.url().endsWith('/maintenance/application-backups') && r.request().method() === 'POST')
  await application.getByRole('button', {name: '创建应用备份', exact: true}).click()
  await page.locator('.ant-popconfirm').getByRole('button', {name: '确定'}).click()
  const createResponse = await applicationCreated
  expect(createResponse.status(), await createResponse.text()).toBe(200)
  await expect(application.getByText('应用备份已创建并校验')).toBeVisible({timeout: 90000})
  await page.reload()
  const applicationBundles = await (await context.request.get('/api/v1/maintenance/application-backups')).json()
  expect(applicationBundles.data.items).toHaveLength(1)
  await pick(page, '选择应用备份', applicationBundles.data.items[0].id)
  const applicationRestored = page.waitForResponse(r => r.url().includes('/maintenance/application-backups/') && r.url().endsWith('/restore'))
  await application.getByRole('button', {name: '恢复到新库', exact: true}).click()
  await page.locator('.ant-popconfirm').getByRole('button', {name: '确定'}).click()
  const restoreResponse = await applicationRestored
  expect(restoreResponse.status(), await restoreResponse.text()).toBe(200)
  await expect(application.getByRole('alert')).toContainText(/qa_restore_[a-f0-9]{32}.*工作区.*任务/, {timeout: 90000})

})

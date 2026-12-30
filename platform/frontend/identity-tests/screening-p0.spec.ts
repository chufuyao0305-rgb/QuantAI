import { expect, test } from '@playwright/test'
import { login, open, panel, locale } from './helpers'

test('formal screening workbench validates input, templates and stale preview', async ({ page }) => {
  await login(page, 'browser-m2')
  await open(page, '/screening/rules')
  const workbench = panel(page, 'cross-section-screen-panel')
  await expect(page.getByRole('tab', { name: '策略选股' })).toBeVisible()
  await expect(workbench.getByLabel('因子覆盖率门槛')).toHaveValue('100')
  await expect(workbench.getByText('剔除已知非正 PE/PB')).toBeVisible()
  await expect(workbench.getByText('本地数据湖有限样本，不是全市场承诺')).toBeVisible()
  await workbench.getByLabel('因子覆盖率门槛').fill('75')
  await expect(workbench.getByTestId('screen-coverage-warn')).toBeVisible()
  await workbench.getByRole('button', { name: '重置条件' }).click()
  await expect(workbench.getByLabel('因子覆盖率门槛')).toHaveValue('100')

  await workbench.getByLabel('PE_TTM min').fill('40')
  await workbench.getByLabel('PE_TTM max').fill('10')
  await workbench.getByRole('button', { name: '预览命中' }).click()
  await expect(workbench.getByText(/最小值不能大于最大值/)).toBeVisible()

  await workbench.getByRole('button', { name: '重置条件' }).click()
  await workbench.getByRole('button', { name: '超卖反转', exact: true }).click()
  await expect(page.getByText('切换完整模板将覆盖当前自定义条件')).toBeVisible()
  await page.getByRole('button', { name: /取\s*消/ }).click()
  await expect(workbench.getByLabel('PE_TTM max')).toHaveValue('40')

  await workbench.getByRole('button', { name: '超卖反转', exact: true }).click()
  await page.getByRole('button', { name: '覆盖并应用' }).click()
  await expect(workbench.getByLabel('PE_TTM max')).toHaveValue('')

  await locale(page, 'EN')
  await expect(page.getByRole('tab', { name: 'Strategy screen' })).toBeVisible()
  await locale(page, '中')

  let previewCalls = 0
  await page.route('**/api/v1/screens/preview', async (route) => {
    previewCalls += 1
    if (previewCalls === 1) await new Promise((resolve) => setTimeout(resolve, 1200))
    await route.continue()
  })
  await workbench.getByRole('button', { name: '重置条件' }).click()
  await workbench.getByRole('button', { name: '预览命中' }).click()
  await workbench.getByLabel('PE_TTM max').fill('15')
  await workbench.getByRole('button', { name: '预览命中' }).click()
  await expect(workbench.getByTestId('screen-preview-funnel')).toBeVisible({ timeout: 30000 })
  const currentFunnel = await workbench.getByTestId('screen-preview-funnel').innerText()
  await page.waitForTimeout(1500)
  expect(await workbench.getByTestId('screen-preview-funnel').innerText()).toBe(currentFunnel)
  await expect(workbench.getByLabel('PE_TTM max')).toHaveValue('15')
  expect(previewCalls).toBeGreaterThanOrEqual(2)

  await page.getByText(/开发 \/ 回归测试：旧单快照与合成宇宙规则选股|Dev \/ regression/).click()
  await expect(panel(page, 'screen-run-panel')).toBeVisible()
  await expect(panel(page, 'screens-panel')).toBeVisible()

  await page.getByRole('tab', { name: '运行记录' }).click()
  await expect(panel(page, 'cross-section-screen-panel')).toHaveCount(0)
  await expect(panel(page, 'screens-panel')).toBeVisible()
})

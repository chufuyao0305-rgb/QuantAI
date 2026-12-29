import { test, expect } from '@playwright/test'
import { login, open, panel } from './helpers'

test('Beta B-08 preferences persist across reload and local admin creates member account', async ({ page }) => {
  test.setTimeout(180000)
  await login(page, 'browser-m4c')

  await open(page, '/settings/preferences')
  await page.getByTestId('segmented-density').getByText('宽松', { exact: true }).click()
  await page.getByTestId('select-timezone').click()
  await page.locator('.ant-select-item-option').filter({ hasText: 'UTC' }).first().click()
  await page.getByTestId('select-default-range').click()
  await page.locator('.ant-select-item-option').filter({ hasText: '1y' }).first().click()

  await page.reload()
  await expect(page.getByTestId('page-title')).toBeVisible()
  await expect(page.getByTestId('segmented-density').locator('input[value="comfortable"]')).toBeChecked()
  await expect(page.getByTestId('select-timezone')).toContainText('UTC')
  await expect(page.getByTestId('select-default-market')).toContainText('CN')
  await expect(page.getByTestId('select-default-range')).toContainText('1y')

  await open(page, '/settings/members')
  const createPanel = panel(page, 'member-create-panel')
  await expect(createPanel).toBeVisible()
  const newLogin = 'beta-member-' + Date.now().toString(36)
  await createPanel.getByLabel('账号', { exact: true }).fill(newLogin)
  await createPanel.locator('input[type="password"]').fill('BetaMemberPass123!')
  const [created] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/v1/users') && r.request().method() === 'POST'),
    createPanel.getByRole('button').first().click(),
  ])
  expect(created.status(), await created.text()).toBe(201)
  await expect(page.getByTestId('page-content')).toContainText(newLogin)
})

test('Beta B-03 B-04 B-05 B-06 B-07 new pages render and expose required controls', async ({ page }) => {
  test.setTimeout(180000)
  await login(page, 'browser-m4c')

  // B-03: Model configs, provider connectivity and usage breakdown
  await open(page, '/ai-admin/models')
  await expect(panel(page, 'model-configs-panel')).toBeVisible()
  await expect(panel(page, 'model-connectivity')).toBeVisible()

  // B-04: Workflow master-detail catalog
  await open(page, '/ai-admin/workflows')
  await expect(page.getByTestId('workflow-catalog')).toBeVisible()

  // B-05: Stock detail 6 tabs
  await open(page, '/stocks/00000000-0000-4000-8000-000000000000')
  const tabs = page.getByTestId('page-content').locator('[role="tab"]')
  await expect(tabs).toHaveCount(6)
  for (let i = 0; i < 6; i++) {
    await tabs.nth(i).click()
    await expect(tabs.nth(i)).toHaveAttribute('aria-selected', 'true')
  }

  // B-06 / B-09: Backtest new page shows no-strategy guidance when empty
  await open(page, '/backtests/new')
  await expect(page.getByTestId('backtest-new-panel').getByRole('alert').first()).toBeVisible()

  // B-07: Task schedules page renders and includes alert_evaluate schedule row
  await open(page, '/tasks/schedules')
  await expect(page.getByTestId('page-title')).toContainText('任务')
  await expect(page.getByTestId('page-content')).toContainText(/预警/)
})

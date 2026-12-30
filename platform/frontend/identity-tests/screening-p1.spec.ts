import { expect, test, type Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { login, open, panel, pick } from './helpers'

async function api(page: Page, method: string, path: string, data?: unknown, key?: string) {
  const cookies = await page.context().cookies()
  const csrf = cookies.find((c) => c.name === '__Host-qa-csrf')?.value ?? ''
  const headers: Record<string, string> = { 'X-CSRF-Token': csrf, Origin: 'https://127.0.0.1:5191' }
  if (key) headers['Idempotency-Key'] = key
  const res = await page.context().request.fetch('/api/v1/' + path, { method, data, headers })
  return { status: res.status(), body: await res.json() }
}

test('formal screening legacy run and candidate detail stay on real APIs', async ({ page }) => {
  await login(page, 'browser-m2')
  const me = await api(page, 'GET', 'auth/me')
  expect(me.status).toBe(200)
  const workspaceId = me.body.data.workspace_id as string

  const imported = await api(
    page,
    'POST',
    'data-syncs',
    { workspace_id: workspaceId, source_id: 'fixture', fixture_version: 'fixture-v2' },
    randomUUID(),
  )
  expect([200, 202]).toContain(imported.status)
  await expect
    .poll(async () => {
      const inputs = await api(page, 'GET', 'research-inputs')
      return inputs.body.data.items[0]?.manifest?.rows
    }, { timeout: 60000 })
    .toBe(48)

  await open(page, '/screening/rules')
  await page.getByText(/开发 \/ 回归测试：旧单快照与合成宇宙规则选股|Dev \/ regression/).click()
  const screening = panel(page, 'screen-run-panel')
  await pick(page, '筛选证据快照', /SYNTH_01|600519/)
  await screening.getByLabel('最低动量', { exact: true }).fill('-1')
  const [screenSubmit] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/v1/screens') && r.request().method() === 'POST'),
    screening.getByRole('button', { name: '运行选股', exact: true }).click(),
  ])
  expect(screenSubmit.status()).toBe(202)
  const runs = panel(page, 'screens-panel')
  await expect(runs.getByRole('link', { name: '查看结果', exact: true }).first()).toBeVisible({ timeout: 60000 })
  await runs.getByRole('link', { name: '查看结果', exact: true }).first().click()
  await expect(page).toHaveURL(/\/screening\/runs\/[0-9a-f-]+$/)
  await expect(panel(page, 'screen-run-candidates')).toBeVisible()

  await open(page, '/screening/rules')
  const workbench = panel(page, 'cross-section-screen-panel')
  await workbench.getByRole('button', { name: '重置条件' }).click()
  await workbench.getByLabel('PE_TTM min').fill('')
  await workbench.getByLabel('PE_TTM max').fill('')
  await workbench.getByLabel('因子覆盖率门槛').fill('75')
  await expect(workbench.getByTestId('screen-coverage-warn')).toBeVisible()
  // Recorded browser lake has daily bars; drop PE/PB weights so coverage can pass on return_20.
  const deletes = workbench.locator('button.ant-btn-dangerous')
  await deletes.nth(0).click()
  await deletes.nth(0).click()
  await workbench.getByRole('button', { name: '预览命中' }).click()
  await expect(workbench.getByTestId('screen-preview-funnel')).toBeVisible({ timeout: 30000 })
  await expect(workbench.getByTestId('screen-preview-funnel')).toContainText(/最终入选\s+[1-9]/)
  await workbench.getByRole('button', { name: '开始选股' }).click()
  await expect(workbench.getByText(/多因子选股任务已提交/)).toBeVisible({ timeout: 30000 })
  await workbench.getByRole('link', { name: '查看结果' }).click()
  await expect(page).toHaveURL(/\/screening\/runs\/[0-9a-f-]+$/)
  await expect(page.getByText('综合分仅用于当前规则及样本内排序')).toBeVisible({ timeout: 60000 })
  await expect(page.getByText(/筛选过程：扫描 \d+ → 硬条件命中 \d+ → 覆盖达标 [1-9]\d* → 最终入选 [1-9]/)).toBeVisible()
  await page.locator('.ant-table-row-expand-icon').first().click()
  await expect(page.getByTestId('screen-candidate-detail')).toBeVisible()
  await expect(page.getByTestId('screen-candidate-detail')).toContainText('单项贡献')
  await page.getByRole('button', { name: '送入 AI 联合评审' }).click()
  await expect(page).toHaveURL(/\/screening\/joint\?screenTaskId=/)
})

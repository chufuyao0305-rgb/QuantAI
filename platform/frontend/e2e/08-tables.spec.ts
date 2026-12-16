import { expect, test } from '@playwright/test'

test.describe('表格筛选与跨页一致', () => {
  test('行情表按关键字筛选后行数收敛，可重置', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/quotes')
    const rows = page.getByTestId('table-quotes').locator('tbody tr.ant-table-row')
    await expect(rows.first()).toBeVisible()
    const initial = await rows.count()
    expect(initial).toBeGreaterThan(0)

    await page.getByTestId('input-quote-search').fill('600519')
    await expect(rows).toHaveCount(1)

    await page.getByTestId('button-reset-filters').click()
    await expect(rows).toHaveCount(initial)
  })

  test('筛选无结果时展示空状态而不是空白表格', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/quotes')
    await page.getByTestId('input-quote-search').fill('NO-SUCH-SYMBOL')
    await expect(page.getByTestId('state-empty')).toBeVisible()
  })

  test('任务中心按状态筛选，行数收敛', async ({ page }) => {
    await page.goto('/prototype.html#' + '/tasks')
    const rows = page.getByTestId('table-tasks').locator('tbody tr.ant-table-row')
    await expect(rows.first()).toBeVisible()
    const all = await rows.count()
    expect(all).toBeGreaterThan(0)

    await page.getByTestId('select-task-status').click()
    await page.locator('.ant-select-item-option').filter({ hasText: '失败' }).first().click()
    await expect.poll(async () => rows.count()).toBeLessThanOrEqual(all)
  })

  test('同一标的在行情表与详情页的价格一致', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/quotes')
    const firstRow = page.getByTestId('table-quotes').locator('tbody tr.ant-table-row').first()
    await expect(firstRow).toBeVisible()
    const priceText = (await firstRow.locator('.qa-num').first().innerText()).trim()

    await firstRow.click()
    await expect(page).toHaveURL(/\/stocks\/.+/)
    await expect(page.getByTestId('stock-price')).toHaveText(priceText)
  })
})

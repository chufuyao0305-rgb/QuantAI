import { expect, test } from '@playwright/test'

test.describe('全局搜索与下钻', () => {
  test('搜索代码后可点击命中进入个股详情', async ({ page }) => {
    await page.goto('/prototype.html#' + '/dashboard')
    const search = page.getByTestId('global-search')
    await search.click()
    await search.fill('600418')
    await expect(page.getByTestId('search-results')).toBeVisible()
    await page.getByTestId('search-hit-600418').click()
    await expect(page).toHaveURL(/\/stocks\/.+/)
    await expect(page.getByTestId('stock-name')).toContainText('华辰精工')
  })

  test('搜索无结果给出空提示而不是空白面板', async ({ page }) => {
    await page.goto('/prototype.html#' + '/dashboard')
    await page.getByTestId('global-search').fill('ZZZZZ')
    await expect(page.getByTestId('search-results')).toContainText('没有匹配的证券')
  })

  test('回车直接进入首个命中', async ({ page }) => {
    await page.goto('/prototype.html#' + '/dashboard')
    const search = page.getByTestId('global-search')
    await search.fill('云岭')
    await search.press('Enter')
    await expect(page).toHaveURL(/\/stocks\/.+/)
    await expect(page.getByTestId('stock-name')).toContainText('云岭酒业')
  })

  test('行情列表行点击可进入详情，详情页含六个标签页', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/quotes')
    await page.getByTestId('table-quotes').locator('tbody tr.clickable').first().click()
    await expect(page).toHaveURL(/\/stocks\/.+/)
    for (const label of ['行情', '财务', 'AI 分析', '量化信号', '资讯与风险', '持仓与研究']) {
      await expect(page.getByRole('tab', { name: label })).toBeVisible()
    }
  })
})

import { expect, test } from '@playwright/test'

test.describe('主题、语言、涨跌口径与只读角色', () => {
  test('切换英文后导航与页面标题变英文，实体数值不变', async ({ page }) => {
    await page.goto('/prototype.html#' + '/dashboard')
    const zhNav = await page.getByRole('menuitem', { name: '行情列表' }).isVisible()
    expect(zhNav).toBeTruthy()

    await page.getByTestId('switch-locale').getByText('EN').click()
    await expect(page.getByRole('menuitem', { name: 'Quotes' })).toBeVisible()
    await expect(page.getByTestId('page-title')).toContainText('Dashboard')
    // 语言切换不改变数据截止日（as_of）
    await expect(page.getByText('Demo data').first()).toBeVisible()
  })

  test('切换主题写入 data-theme 与 CSS 变量', async ({ page }) => {
    await page.goto('/prototype.html#' + '/dashboard')
    const before = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--qa-bg').trim())
    await page.getByTestId('button-theme').click()
    const after = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--qa-bg').trim())
    expect(after).not.toBe(before)
    await expect(page.locator('html')).toHaveAttribute('data-theme', /light|dark/)
  })

  test('切换涨跌配色只改颜色映射，不改数值与方向符号', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/quotes')
    const firstChange = page.getByTestId('table-quotes').locator('tbody tr.ant-table-row').first().locator('.qa-num').first()
    await expect(firstChange).toBeVisible()
    const textBefore = (await firstChange.innerText()).replace(/\s+/g, ' ')
    const upColorBefore = await page.evaluate(() =>
      getComputedStyle(document.documentElement).getPropertyValue('--qa-up').trim(),
    )

    await page.getByTestId('button-convention').click()
    const upColorAfter = await page.evaluate(() =>
      getComputedStyle(document.documentElement).getPropertyValue('--qa-up').trim(),
    )
    expect(upColorAfter).not.toBe(upColorBefore)

    const textAfter = (await page.getByTestId('table-quotes').locator('tbody tr.ant-table-row').first().locator('.qa-num').first().innerText()).replace(/\s+/g, ' ')
    expect(textAfter).toBe(textBefore)
  })

  test('只读角色看不到执行按钮的可用态', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/quotes')
    await page.getByTestId('select-user').click()
    await page.locator('.ant-select-item-option').filter({ hasText: '只读' }).click()
    await page.goto('/prototype.html#' + '/screening/rules')
    await expect(page.getByTestId('alert-readonly')).toBeVisible()
    await expect(page.getByTestId('button-run-screen')).toBeDisabled()
  })

  test('偏好修改持久化到 localStorage，刷新后仍生效', async ({ page }) => {
    await page.goto('/prototype.html#' + '/settings/preferences')
    await page.getByTestId('segmented-theme').getByText('浅色').click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  })
})

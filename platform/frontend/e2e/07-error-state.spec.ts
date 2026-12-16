import { expect, test } from '@playwright/test'

test.describe('错误态与演示控制', () => {
  test('演示控制注入一次失败 → 页面显示错误态 → 重试恢复', async ({ page }) => {
    await page.goto('/prototype.html#' + '/dashboard')

    // 打开演示控制并开启「下一次请求失败」
    await page.getByTestId('button-demo-tools').click()
    await page.getByTestId('demo-fail-next').click()
    await expect
      .poll(async () => page.evaluate(() => localStorage.getItem('quantai.prototype.v1') ?? ''))
      .toContain('"failNextRequest":true')
    await page.keyboard.press('Escape')

    // 新页面挂载会触发一次 Mock 请求，应当失败（研究报告为一级菜单，直接可达）
    await page.getByRole('menuitem', { name: '研究报告' }).click()
    await expect(page.getByTestId('state-error')).toBeVisible()
    await expect(page.getByTestId('button-retry')).toBeVisible()

    // 失败只消耗一次：重试后恢复
    await page.getByTestId('button-retry').click()
    await expect(page.getByTestId('state-error')).toHaveCount(0)
    await expect(page.getByTestId('page-title')).toContainText('研究报告')
  })

  test('重置演示数据可恢复初始状态', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/watchlists')
    await page.getByTestId('button-new-group').click()
    const groupModal = page.locator('.ant-modal-content').last()
    await groupModal.getByTestId('input-group-name').fill('待重置分组')
    await groupModal.locator('.ant-modal-footer .ant-btn-primary').click()
    await expect(page.getByText('待重置分组').first()).toBeVisible()

    await page.getByTestId('button-demo-tools').click()
    await page.locator('.ant-dropdown-menu-item').filter({ hasText: '重置演示数据' }).click()
    await expect(page).toHaveURL(/\/dashboard$/)
    await page.goto('/prototype.html#' + '/market/watchlists')
    await expect(page.getByText('待重置分组')).toHaveCount(0)
  })

  test('每个业务页面都带演示数据声明', async ({ page }) => {
    for (const path of ['/dashboard', '/market/quotes', '/ai-research/new', '/tasks', '/settings/members']) {
      await page.goto('/prototype.html#' + path)
      await expect(page.getByTestId('demo-strip')).toBeVisible()
    }
  })
})

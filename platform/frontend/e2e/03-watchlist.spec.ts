import { expect, test } from '@playwright/test'

const TARGET = '601318' // 恒安保险：初始不在任何自选分组内

test.describe('自选股闭环', () => {
  test('行情列表加入自选 → 自选股出现 → 移出 → 消失', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/quotes')
    await expect(page.getByTestId('table-quotes')).toBeVisible()

    await page.getByTestId(`button-add-watch-${TARGET}`).click()
    const addModal = page.locator('.ant-modal-content').last()
    await addModal.getByTestId('select-watch-group').click()
    await page.locator('.ant-select-item-option').filter({ hasText: '核心观察池' }).click()
    await addModal.locator('.ant-modal-footer .ant-btn-primary').click()
    await expect(page.locator('.ant-message').first()).toContainText(/已加入自选|加入自选/)

    await page.goto('/prototype.html#' + '/market/watchlists')
    await page.getByTestId('watch-group-wl-core').click()
    const removeButton = page.getByTestId(`button-remove-${TARGET}`)
    await expect(removeButton).toBeVisible()

    await removeButton.click()
    await expect(page.getByTestId(`button-remove-${TARGET}`)).toHaveCount(0)
  })

  test('可新建自选分组并出现在分组列表', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/watchlists')
    await page.getByTestId('button-new-group').click()
    const groupModal = page.locator('.ant-modal-content').last()
    await groupModal.getByTestId('input-group-name').fill('E2E 观察池')
    await groupModal.locator('.ant-modal-footer .ant-btn-primary').click()
    await expect(page.getByText('E2E 观察池').first()).toBeVisible()
  })

  test('批量分析携带分组标的进入 AI 新建页', async ({ page }) => {
    await page.goto('/prototype.html#' + '/market/watchlists')
    await page.getByTestId('button-batch-analyze').click()
    await expect(page).toHaveURL(/\/ai-research\/new/)
    await expect(page.getByTestId('page-title')).toContainText('新建分析')
  })
})

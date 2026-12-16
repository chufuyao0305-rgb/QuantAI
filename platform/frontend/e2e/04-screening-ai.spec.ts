import { expect, test } from '@playwright/test'

test.describe('选股与 AI 投研闭环', () => {
  test('条件选股运行后进入运行详情，含候选/排除/未评估三栏与派生入口', async ({ page }) => {
    await page.goto('/prototype.html#' + '/screening/rules')
    await page.getByTestId('button-run-screen').click()
    await expect(page.getByTestId('button-confirm-run')).toBeVisible()
    await page.getByTestId('button-confirm-run').click()

    await expect(page).toHaveURL(/\/screening\/runs\/.+/)
    await expect(page.getByText('候选', { exact: true }).first()).toBeVisible()
    await expect(page.getByText('排除', { exact: true }).first()).toBeVisible()
    await expect(page.getByText('未评估', { exact: true }).first()).toBeVisible()
    await expect(page.getByTestId('button-to-watchlist')).toBeVisible()
    await expect(page.getByTestId('button-to-strategy')).toBeVisible()
    await expect(page.getByTestId('button-derive')).toBeVisible()
  })

  test('选股运行产生的任务可在任务中心追溯', async ({ page }) => {
    await page.goto('/prototype.html#' + '/screening/rules')
    await page.getByTestId('button-run-screen').click()
    await page.getByTestId('button-confirm-run').click()
    await expect(page).toHaveURL(/\/screening\/runs\/.+/)
    await page.goto('/prototype.html#' + '/tasks')
    await expect(page.getByTestId('table-tasks')).toBeVisible()
    await expect(page.getByTestId('table-tasks').locator('tbody tr').first()).toBeVisible()
  })

  test('AI 新建分析：预检通过后提交并进入运行详情', async ({ page }) => {
    await page.goto('/prototype.html#' + '/ai-research/new')
    await page.getByTestId('button-precheck').click()
    await expect(page.getByTestId('alert-precheck-ok')).toBeVisible()

    await page.getByTestId('button-submit-analysis').click()
    await expect(page).toHaveURL(/\/ai-research\/runs\/.+/)
    await expect(page.getByTestId('page-title')).toContainText('运行记录')
  })

  test('AI 运行记录列表可下钻到详情', async ({ page }) => {
    await page.goto('/prototype.html#' + '/ai-research/runs')
    await page.getByTestId('link-analysis-ana-1').click()
    await expect(page).toHaveURL(/\/ai-research\/runs\/ana-1/)
    await expect(page.getByText('证据').first()).toBeVisible()
  })

  test('工作流模板只读展示节点', async ({ page }) => {
    await page.goto('/prototype.html#' + '/ai-research/workflows')
    await expect(page.getByTestId('page-title')).toContainText('工作流模板')
    await expect(page.getByTestId('table-workflow-detail-nodes')).toBeVisible()
  })
})

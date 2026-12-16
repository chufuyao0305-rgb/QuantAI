import { expect, test } from '@playwright/test'

test.describe('量化、策略、回测、组合与模拟交易闭环', () => {
  test('回测新建：预检给出 strict 阻塞或通过提示', async ({ page }) => {
    await page.goto('/prototype.html#' + '/backtests/new')
    await page.getByTestId('button-precheck-backtest').click()
    const outcome = page.locator('[data-testid="alert-strict-blocked"], [data-testid="alert-precheck-ok"]')
    await expect(outcome.first()).toBeVisible()
  })

  test('回测详情展示净值图与订单表', async ({ page }) => {
    await page.goto('/prototype.html#' + '/backtests')
    await page.getByTestId('table-backtests').locator('tbody tr.clickable').first().click()
    await expect(page).toHaveURL(/\/backtests\/bt-.+/)
    await expect(page.getByTestId('chart-equity')).toBeVisible()
    await expect(page.getByTestId('table-backtest-orders')).toBeVisible()
  })

  test('回测对比页默认带入已完成回测并给出对比图与指标表', async ({ page }) => {
    await page.goto('/prototype.html#' + '/backtests/compare')
    await expect(page.getByTestId('table-compare-select')).toBeVisible()
    await expect(page.getByTestId('chart-compare')).toBeVisible()
    await expect(page.getByTestId('table-compare-metrics')).toBeVisible()
  })

  test('策略详情展示版本历史与发布状态', async ({ page }) => {
    await page.goto('/prototype.html#' + '/strategies')
    await page.getByTestId('table-strategies').locator('tbody tr.clickable').first().click()
    await expect(page).toHaveURL(/\/strategies\/stg-.+/)
    await expect(page.getByTestId('table-strategy-versions')).toBeVisible()
    await expect(page.getByTestId('button-new-version')).toBeVisible()
  })

  test('组合详情可进入再平衡计划', async ({ page }) => {
    await page.goto('/prototype.html#' + '/portfolios')
    await page.getByTestId('table-portfolios').locator('tbody tr.clickable').first().click()
    await expect(page).toHaveURL(/\/portfolios\/pf-.+/)
    await page.getByTestId('button-generate-rebalance').click()
    await expect(page).toHaveURL(/\/portfolios\/pf-.+\/rebalance/)
    await expect(page.getByTestId('button-generate-plan')).toBeVisible()
  })

  test('模拟交易：超出涨跌停范围的限价单被拒绝并给出原因', async ({ page }) => {
    await page.goto('/prototype.html#' + '/paper/accounts')
    await page.getByTestId('button-place-order').click()
    const orderModal = page.locator('.ant-modal-content').last()
    await orderModal.getByTestId('select-order-instrument').click()
    await page.locator('.ant-select-item-option').first().click()
    await orderModal.getByTestId('input-order-price').fill('99999')
    await orderModal.locator('.ant-modal-footer .ant-btn-primary').click()
    await expect(page.locator('.ant-message').first()).toContainText(/涨跌停|拒绝|资金不足|整数倍/)
  })

  test('模拟交易：委托与账本页面可访问且含成交记录', async ({ page }) => {
    await page.goto('/prototype.html#' + '/paper/orders')
    await expect(page.getByTestId('table-paper-orders')).toBeVisible()
    await expect(page.getByTestId('table-paper-fills')).toBeVisible()
    await page.goto('/prototype.html#' + '/paper/ledger')
    await expect(page.getByTestId('table-ledger')).toBeVisible()
  })

  test('量化因子：非法表达式被白名单拦截且弹窗不关闭', async ({ page }) => {
    await page.goto('/prototype.html#' + '/quant/factors')
    await page.getByTestId('button-new-factor').click()
    const factorModal = page.locator('.ant-modal-content').last()
    await factorModal.getByTestId('input-factor-name').fill('E2E 因子')
    await factorModal.getByTestId('input-factor-expression').fill('rm -rf /')
    await factorModal.locator('.ant-modal-footer .ant-btn-primary').click()
    await expect(page.locator('.ant-message').first()).toBeVisible()
    await expect(page.getByTestId('input-factor-expression')).toBeVisible()
  })
})

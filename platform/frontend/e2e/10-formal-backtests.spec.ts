import { test, expect, type Page } from '@playwright/test'
import { metric, retestQuery } from '../src/formal/features/backtests/research-model'

const strategy = '10000000-0000-4000-8000-000000000001'
const ids = ['20000000-0000-4000-8000-000000000001', '20000000-0000-4000-8000-000000000002']
const config = { engine: 'pit_lake', lake_config: { start_date: '2024-01-02', end_date: '2024-01-04', universe_size: 30, symbols: ['600519.SH'] } }
const values = Object.fromEntries(Object.entries({ total_return: .1, annual_return: .3, max_drawdown: .05, sharpe: 1.2, volatility: .2, turnover_mean: .02, total_fees: 6 }).map(([key, value]) => [key, { value, reason: null, unit: key === 'sharpe' ? 'multiple' : 'ratio' }]))
const result = {
  synthetic: false, mode: 'point_in_time',
  strategy: { id: strategy, name: '契约测试策略', kind: 'close_momentum', params: { window: 1 } },
  manifest: { engine: 'pit_lake', initial_cash: 100000, currency: 'CNY', universe: ['600519.SH'], dates: { start: '2024-01-02', end: '2024-01-04' }, benchmark: 'equal_weight_pit_universe', price_basis: 'hfq' },
  standard_metrics: { values, schema: { annual_sessions: 252, risk_free_annual: 0 }, initial_point: { equity: 100000, drawdown: 0 }, curve: [{ date: '2024-01-02', equity: 100000, drawdown: 0 }, { date: '2024-01-03', equity: 95000, drawdown: .05 }, { date: '2024-01-04', equity: 110000, drawdown: 0 }] },
  benchmark: { name: 'equal_weight_pit_universe', total_return: .04, curve: [{ date: '2024-01-02', benchmark: 1 }, { date: '2024-01-03', benchmark: .98 }, { date: '2024-01-04', benchmark: 1.04 }] },
  metrics: { return_rate: .1, benchmark_total_return: .04, final_equity: 110000, final_cash: 20000, sessions: 3, orders: 1 },
  execution: { account: 100000, price_basis: 'hfq', trade_unit: 100 },
  input_evidence: { source: 'contract_fixture', instrument_count: 1 },
  reconciliation: { passed: true, equity_max_rel_diff: 0, lot_violations: 0, fills: 1 },
  equity: [{ date: '2024-01-04', equity: 110000, cash: 20000 }],
  orders: [{ date: '2024-01-02', instrument_id: '600519.SH', side: 'buy', price: 100, shares: 100, fee: 6 }],
}

async function fixture(page: Page, missing = false) {
  const submissions: Record<string, unknown>[] = []
  const runs = ids.map(task_id => ({ task_id, status: 'succeeded', created_at: '2024-01-05T00:00:00Z', config, strategy_id: strategy, strategy_name: '契约测试策略', result }))
  const strategies = [{ id: strategy, name: '契约测试策略', kind: 'close_momentum', params: { window: 1 } }]
  await page.route('**/api/v1/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace('/api/v1/', '')
    let data: unknown
    if (path === 'auth/me') data = { user: { id: 'user', login: 'contract-test', role: 'admin' }, workspace_id: 'workspace', permissions: ['backtests.submit', 'strategies.read', 'strategies.manage', 'comparisons.manage', 'prediction_backtests.submit'], workspaces: [{ id: 'workspace', name: 'Contract test', role: 'admin' }] }
    else if (path === 'auth/csrf') data = { csrf: 'contract-test' }
    else if (path === 'user/preferences') data = { synced: false }
    else if (path === 'strategies' && request.method() === 'POST') {
      strategies.push({ id: 'optimized', name: '优化草稿', kind: 'close_momentum', params: { window: 3 } })
      data = { id: 'optimized' }
    } else if (path === 'strategies') data = { items: strategies }
    else if (path.endsWith('/ai-diagnose')) data = { engine_mode: 'rules', diagnosis: [], suggested_draft: { name: '优化草稿', kind: 'close_momentum', params: { window: 3 } } }
    else if (path === 'backtests' && request.method() === 'POST') { submissions.push(request.postDataJSON()); data = { task_id: ids[0] } }
    else if (path === 'backtests') data = { items: runs }
    else if (path.startsWith('backtests/')) data = { run_id: ids[0], status: 'succeeded', strategy_id: strategy, config, result: missing ? { ...result, benchmark: null, metrics: { ...result.metrics, benchmark_total_return: null }, standard_metrics: { ...result.standard_metrics, values: { ...values, sharpe: { value: null, reason: 'ZERO_VOLATILITY', unit: 'multiple' } } } } : result, reproducible: false, reason: 'REPRODUCTION_ENVIRONMENT_UNAVAILABLE', result_sha256: 'contract-hash' }
    else if (path === 'lake-research/reference') data = { manifest: { first_session: '2023-01-01', last_session: '2024-12-31', sessions: 500 } }
    else if (path === 'backtest-comparisons' && request.method() === 'POST') data = { comparison_id: 'comparison', members: ids.map(run_id => ({ run_id, kind: 'backtest', manifest: result.manifest, metrics: result.standard_metrics, result_sha256: 'fixture' })), comparability: { comparable: false, differences: [{ field: 'dates', reason: 'INPUTS_DIFFER', values: ['A', 'B'] }] }, restrictions: [] }
    else if (path === 'backtest-comparisons') data = { items: [], next_cursor: null }
    else data = { items: [] }
    await route.fulfill({ contentType: 'application/json', body: JSON.stringify({ data }) })
  })
  return submissions
}

test('formal backtest list filters, selects and carries runs into comparison', async ({ page }) => {
  await fixture(page)
  await page.goto('/#/backtests')
  const panel = page.getByTestId('backtests-panel')
  await expect(panel).toContainText('累计净收益')
  await expect(panel).toContainText('10%')
  await panel.getByRole('textbox', { name: '搜索策略名称或任务 ID' }).fill('not-found')
  await expect(panel.locator('.ant-table-row')).toHaveCount(0)
  await panel.getByRole('textbox', { name: '搜索策略名称或任务 ID' }).clear()
  await panel.locator('.ant-table-row').nth(0).getByRole('checkbox').check()
  await panel.locator('.ant-table-row').nth(1).getByRole('checkbox').check()
  await panel.getByRole('button', { name: '比较所选回测' }).click()
  await expect(page.getByTestId('compare-runs-panel').getByRole('checkbox', { checked: true })).toHaveCount(2)
  await expect(page.getByTestId('compare-family-panel')).not.toBeVisible()
  await page.getByRole('button', { name: '创建比较报告', exact: true }).click()
  const report = page.getByRole('dialog')
  await expect(report).toContainText('口径不同，仅并排展示')
  await expect(report).toContainText('实际会话区间')
})

test('formal result renders normalized curves, costs, evidence and preserves optimized retest settings', async ({ page }) => {
  const submissions = await fixture(page)
  await page.goto('/#/backtests/' + ids[0])
  await expect(page.getByRole('img', { name: '归一化净值曲线 / 回撤曲线', exact: true })).toBeVisible()
  await expect(page.getByTestId('page-content')).toContainText('6 pp')
  await page.screenshot({ path: 'test-results/backtest-research-detail.png', fullPage: true })
  await page.getByRole('tab', { name: '持仓与交易' }).click()
  await expect(page.getByTestId('backtest-orders')).toContainText('费用（CNY）')
  await page.getByRole('tab', { name: '数据与复现' }).click()
  await expect(page.getByTestId('page-content')).toContainText('contract_fixture')
  await page.getByRole('tab', { name: 'AI 复盘' }).click()
  await page.getByRole('button', { name: '运行规则诊断', exact: true }).click()
  await page.getByRole('button', { name: /确认.*重新回测/ }).click()
  await expect(page).toHaveURL(/engine=pit_lake/)
  await expect(page.getByLabel('开始日期')).toHaveValue('2024-01-02')
  await expect(page.getByLabel('固定证券列表（可选）')).toHaveValue('600519.SH')
  const run = page.getByRole('button', { name: '运行回测', exact: true })
  await expect(run).toBeDisabled()
  await page.getByRole('button', { name: '检查配置', exact: true }).click()
  await expect(run).toBeEnabled()
  await page.getByLabel('动态股票池数量').fill('201')
  await expect(run).toBeDisabled()
  await expect(page.getByText('股票池数量必须为 1–200 的整数。', { exact: true })).toBeVisible()
  await page.getByLabel('动态股票池数量').fill('30')
  await page.getByRole('button', { name: '检查配置', exact: true }).click()
  await run.click()
  await expect.poll(() => submissions.length).toBe(1)
  expect(submissions[0]).toEqual({ strategy_id: 'optimized', ...config })
})

test('missing metrics and benchmark remain explicit in both languages', async ({ page }) => {
  await fixture(page, true)
  await page.goto('/#/backtests/' + ids[0])
  await expect(page.getByTestId('page-content')).toContainText('未提供已对齐的基准曲线')
  await expect(page.getByTestId('page-content')).toContainText('波动为零')
  await page.getByTestId('switch-locale').getByText('EN', { exact: true }).click()
  await expect(page.getByRole('tab', { name: 'Performance & curves' })).toBeVisible()
  await expect(page.getByTestId('page-content')).toContainText('No aligned benchmark curve')
})

test('PIT lake pins the selected version and rejects invalid inputs before submission', async ({ page }) => {
  const submissions = await fixture(page)
  await page.route('**/api/v1/strategies/' + strategy + '/versions', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ data: { items: [
    { id: 'frozen-v2', family_id: strategy, ordinal: 2, sha256: 'version-hash', config: { name: '契约测试策略', kind: 'close_momentum', params: { window: 3 } } },
  ] } }) }))
  await page.goto(`/#/backtests/new?strategy=${strategy}&engine=pit_lake&start=2024-01-02&end=2024-01-04`)
  const run = page.getByRole('button', { name: '运行回测', exact: true })
  const check = page.getByRole('button', { name: '检查配置', exact: true })
  await expect(page.locator('div.ant-select[aria-label="不可变策略版本"]')).toContainText('v2')
  await page.getByLabel('开始日期').fill('2025-01-01')
  await check.click()
  await expect(page.getByText('请选择有效日期，开始日期不能晚于结束日期。', { exact: true })).toBeVisible()
  await expect(run).toBeDisabled()
  await page.getByLabel('开始日期').fill('2022-01-01')
  await expect(page.getByText('回测区间超出当前数据覆盖范围。', { exact: true })).toBeVisible()
  await page.getByLabel('开始日期').fill('2024-01-02')
  await page.getByLabel('固定证券列表（可选）').fill('600519.SH,600519.SH')
  await expect(page.getByText('证券代码须为 6 位数字加 .SH / .SZ / .BJ，不可重复。', { exact: true })).toBeVisible()
  await expect(run).toBeDisabled()
  expect(submissions).toHaveLength(0)
  await page.getByLabel('固定证券列表（可选）').fill('600519.sh;000001.sz')
  await check.click()
  await run.click()
  await expect.poll(() => submissions.length).toBe(1)
  expect(submissions[0]).toEqual({ strategy_version_id: 'frozen-v2', engine: 'pit_lake', lake_config: { start_date: '2024-01-02', end_date: '2024-01-04', universe_size: 30, symbols: ['600519.SH', '000001.SZ'] } })
})

test('missing lake reference blocks configuration review and submission', async ({ page }) => {
  await fixture(page)
  await page.route('**/api/v1/lake-research/reference', route => route.fulfill({ contentType: 'application/json', body: JSON.stringify({ data: { manifest: null } }) }))
  await page.goto(`/#/backtests/new?strategy=${strategy}`)
  await page.getByRole('button', { name: '检查配置', exact: true }).click()
  await expect(page.getByRole('button', { name: '运行回测', exact: true })).toBeDisabled()
  await expect(page.getByTestId('page-content')).toContainText('请先加载可用数据集或构建 PIT 湖参考表。')
})

test('standard null reasons take precedence and retest keeps engine and immutable version', () => {
  expect(metric({ metrics: { sharpe: 99 }, standard_metrics: { values: { sharpe: { value: null, reason: 'ZERO_VOLATILITY', unit: 'multiple' } }, curve: [] } }, 'sharpe')).toBeNull()
  const url = new URL(retestQuery(strategy, { engine: 'baseline', strategy_version_id: 'frozen' }), 'https://local.test')
  expect(url.searchParams.get('engine')).toBe('baseline')
  expect(url.searchParams.get('version')).toBe('frozen')
})

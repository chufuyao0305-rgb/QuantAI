import { expect, test, type Page } from '@playwright/test'

const idA = '20000000-0000-4000-8000-000000000001'
const idB = '20000000-0000-4000-8000-000000000002'
const group = '20000000-0000-4000-8000-000000000003'
const day = '2026-12-28'

const quote = (instrument_id: string, code: string, name: string, close: number, ret: number) => ({
  instrument_id, lake_id: 'CN:SH:' + code, market: 'XSHG', local_symbol: code, name, industry: '银行', board: 'main',
  status: 'listed', currency: 'CNY', trade_date: day, open: close, high: close + 1, low: close - 1, close,
  prev_close: close / (1 + ret), change: close - close / (1 + ret), volume: 1e7, turnover: 2e8,
  return_1: ret, return_5: ret, return_20: ret, pe_ttm: 6.5, pb_mrq: 0.8, turnover_pct: 1.2, mcap_yi: 3000, main_net_wan: 1500,
})
const a = quote(idA, '600000', '甲银行', 10, 0.02)
const b = quote(idB, '600036', '乙银行', 40, -0.01)
const leader = { ...a, instrument_id: a.lake_id, catalog_id: idA }
const bars = Array.from({ length: 30 }, (_, i) => ({
  trade_date: new Date(Date.UTC(2026, 10, i + 1)).toISOString().slice(0, 10),
  open: 10 + i * 0.1, high: 10.5 + i * 0.1, low: 9.5 + i * 0.1, close: 10 + i * 0.1,
  previous_close: 9.9 + i * 0.1, volume_shares: 1e6, turnover_amount: 1e7, change: 0.01,
}))

async function fixture(page: Page, canManage = true) {
  const items: { instrument_id: string; local_symbol: string; market: string; name: string; lake_id: string; note: string; etag: string; quote: null }[] = []
  let created = false
  const seen: string[] = []
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname.replace('/api/v1/', '')
    const method = req.method()
    seen.push(method + ' ' + path + url.search)
    let data: unknown = { items: [] }
    if (path === 'auth/me') {
      data = {
        user: { id: 'user', login: 'market-test', role: 'researcher' },
        workspace_id: 'workspace',
        permissions: ['market.read', 'analyses.submit', 'alerts.manage', ...(canManage ? ['watchlists.manage'] : [])],
        workspaces: [{ id: 'workspace', name: 'Market test', role: 'researcher' }],
      }
    } else if (path === 'auth/csrf') data = { csrf: 'market-test' }
    else if (path === 'user/preferences') data = { synced: false }
    else if (path === 'market/quotes') {
      const ids = url.searchParams.getAll('ids')
      let rows = ids.length ? [a, b].filter((q) => ids.includes(q.instrument_id)) : [a, b]
      if (url.searchParams.get('order') === 'asc') rows = [...rows].reverse()
      data = { as_of: day, source_id: 'pit_lake', moneyflow_date: day, restrictions: [], total: rows.length, page: 1, page_size: 30, industries: ['银行'], items: rows }
    } else if (path === 'market/summary') {
      data = {
        as_of: day,
        indices: [{ code: '000300', name: '沪深300', trade_date: day, close: 4000, return_1: 0.01, return_20: 0.03, spark: [1, 2, 3], stale: false }],
        breadth: { total_scanned: 2, active_count: 2, suspended_count: 0, advancers: 1, decliners: 1, unchanged: 0, gain_over_5pct: 0, loss_over_5pct: 0,
          avg_return_1: 0.005, total_turnover: 4e8, limit_up: 0, limit_down: 0, distribution: [{ low: null, high: 0, count: 1 }, { low: 0, high: null, count: 1 }] },
        sectors: [{ industry: '银行', count: 2, advancers: 1, decliners: 1, avg_return_1: 0.005, avg_return_20: 0.01, cap_return_1: 0.005, total_turnover: 4e8, main_net_wan: 3000, leader }],
        top_gainers: [leader], top_losers: [leader], top_turnover: [leader],
        moneyflow: { date: day, available: true, inflow: [leader], outflow: [leader], net_total_wan: 3000 },
        margin: { date: day, rz_balance: 1e12, count: 2 },
      }
    } else if (path === 'market/resolve') data = a
    else if (path === 'market/stocks/' + idA) {
      data = {
        instrument: { ...a, asset_type: 'stock', mappings: [] }, quote: a, as_of: day, live_available: true,
        lifecycle: { status: 'listed' }, percentiles: { return_1: { value: 0.02, percentile: 1, n: 2 } },
        valuation: { as_of: day, sessions: 30, pe_percentile: 0.5, pb_percentile: 0.4, series: bars.map((r, i) => ({ date: r.trade_date, pe_ttm: 6 + i / 30, pb_mrq: 0.8 })) },
        fundamentals: [{ report_period: '2026-09-30', disclosed_at: '2026-11-10', source: 't', roe: 0.1, revenue: 1e10, net_profit: 4e9, net_profit_yoy: 0.05 }],
        moneyflow: [{ trade_date: day, close: 10, change_pct: 2, turnover_pct: 1.2, volume_ratio: 1, main_net_wan: 1500 }],
        margin: [{ trade_date: day, rz_balance: 1e10, rz_buy: 1e8, rz_net_buy: -2e7, rq_balance: 1e8 }],
        peers: [{ lake_id: b.lake_id, instrument_id: idB, name: b.name, close: 40, return_1: -0.01, pe_ttm: 6.5 }],
        sector: { industry: '银行', count: 2, return_1: 0.005, rank: 1 },
      }
    } else if (path === `market/stocks/${idA}/kline`) {
      const basis = url.searchParams.get('basis')
      data = { instrument_id: idA, source_id: 'pit_lake', price_basis: basis, currency: 'CNY', adjustment: basis === 'raw' ? 'none' : 'local_prev_close',
        coverage: { start: bars[0].trade_date, end: bars[29].trade_date }, events: [{ date: bars[5].trade_date, kind: 'ex_rights', ratio: 1.02 }], items: bars }
    } else if (path === 'market/live-quotes') {
      data = { available: true, items: { [idA]: { lake_id: a.lake_id, price: 11, prev_close: 10, change: 1, change_pct: 10, amount: 1e8, volume: 1e7, as_of: '2026-12-29T10:00:00+08:00' } } }
    } else if (path === 'market/compare') {
      data = { items: [a, b].map((q) => ({ ...q, roe: 0.1, net_profit_yoy: 0.05, points: bars.map((r, i) => ({ date: r.trade_date, value: i / 100 })) })) }
    } else if (path === 'watchlists') {
      if (method === 'POST') { created = true; data = { id: group, name: '自选股', items: [] } }
      else data = { items: created ? [{ id: group, name: '自选股', items }] : [] }
    } else if (path.startsWith(`watchlists/${group}/items/`)) {
      const id = path.split('/').pop()!
      const q = id === idA ? a : b
      if (method === 'DELETE') {
        items.splice(items.findIndex((i) => i.instrument_id === id), 1)
        return route.fulfill({ status: 204 })
      }
      const existing = items.find((i) => i.instrument_id === id)
      const note = (req.postDataJSON() as { note: string }).note
      if (existing) existing.note = note
      else items.push({ instrument_id: id, local_symbol: q.local_symbol, market: q.market, name: q.name, lake_id: q.lake_id, note, etag: 'e1', quote: null })
      data = { ok: true }
    }
    await route.fulfill({ contentType: 'application/json', body: JSON.stringify({ data }) })
  })
  return seen
}

test('formal market quotes, stock detail and watchlist', async ({ page }) => {
  const seen = await fixture(page)
  await page.goto('/#/market/quotes')
  const table = page.getByTestId('market-quotes-panel')
  const rows = table.locator('tbody tr.ant-table-row')
  await expect(page.getByTestId('market-index')).toContainText('沪深300')
  await expect(page.getByTestId('market-breadth')).toContainText('上涨 1')
  await expect(rows.first()).toContainText('+2.00%')
  await page.getByTestId('market-sectors').getByRole('button', { name: '银行' }).click()
  await expect(page).toHaveURL(/industry=/)
  await table.getByText('收盘价', { exact: true }).click()
  await expect.poll(() => seen.some((s) => s.includes('sort=close&order=desc'))).toBe(true)
  await rows.first().getByRole('button', { name: '加入自选' }).click()
  await expect(rows.first().getByRole('button', { name: '移除' })).toBeVisible()
  expect(seen).toContain(`PUT watchlists/${group}/items/${idA}`)

  await page.goto('/#/stocks/CN:SH:600000')
  await expect(page).toHaveURL(new RegExp('#/stocks/' + idA))
  await expect(page.getByTestId('stock-price')).toHaveText('10.00')
  await expect(page.getByTestId('stock-candles').locator('canvas').first()).toBeVisible()
  await expect(page.getByTestId('stock-events')).toContainText('1.0200')
  await page.getByTestId('stock-bars').getByText('后复权').click()
  await expect.poll(() => seen.some((s) => s.endsWith('kline?basis=hfq'))).toBe(true)
  await page.getByTestId('stock-overview').getByRole('button', { name: /盘中报价/ }).click()
  await expect(page.getByTestId('stock-price')).toHaveText('11.00')
  await page.getByRole('tab', { name: '财务' }).click()
  await expect(page.getByTestId('stock-valuation')).toContainText('6.50')
  await expect(page.getByTestId('stock-fundamentals')).toContainText('2026-09-30')
  await page.getByRole('tab', { name: '资金与两融' }).click()
  await expect(page.getByTestId('stock-margin')).toContainText('100.00亿')
  await page.getByRole('tab', { name: '量化信号' }).click()
  await expect(page.getByTestId('stock-percentiles')).toContainText('100.0%')

  await page.goto('/#/market/watchlists')
  const watch = page.getByTestId('watchlist-groups-panel')
  const members = watch.locator('tbody tr.ant-table-row')
  await expect(members).toHaveCount(1)
  await watch.getByRole('combobox').click()
  await page.locator('.ant-select-item-option').filter({ hasText: '乙银行' }).click()
  await watch.getByRole('button', { name: /加入自选/ }).click()
  await expect(members).toHaveCount(2)
  await page.getByRole('button', { name: /对比/ }).click()
  await expect(page.getByTestId('stock-compare').locator('tbody tr.ant-table-row')).toHaveCount(2)
  await page.locator('.ant-modal-close').click()
  await expect(page.getByTestId('stock-compare')).toHaveCount(0)
  await members.first().getByRole('button', { name: '移除' }).click()
  await page.locator('.ant-popconfirm:visible').getByRole('button').last().click()
  await expect(members).toHaveCount(1)
})

test('formal watchlist is read-only without manage permission', async ({ page }) => {
  await fixture(page, false)
  await page.goto('/#/market/watchlists')
  await expect(page.getByTestId('watchlist-groups-panel')).toBeVisible()
  await expect(page.getByRole('button', { name: /新建分组/ })).toHaveCount(0)
})

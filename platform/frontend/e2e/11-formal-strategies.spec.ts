import { expect, test, type Page } from '@playwright/test'

const family = '10000000-0000-4000-8000-000000000011'
const version = '10000000-0000-4000-8000-000000000012'

async function fixture(page: Page) {
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname.replace('/api/v1/', '')
    let data: unknown
    if (path === 'auth/me') {
      data = {
        user: { id: 'user', login: 'contract-test', role: 'admin' },
        workspace_id: 'workspace',
        permissions: ['strategies.read', 'strategies.manage', 'backtests.submit', 'paper.manage'],
        workspaces: [{ id: 'workspace', name: 'Contract test', role: 'admin' }],
      }
    } else if (path === 'auth/csrf') data = { csrf: 'contract-test' }
    else if (path === 'user/preferences') data = { synced: false }
    else if (path === 'strategies') {
      data = {
        items: [{
          id: family,
          name: 'E1-QualityValue',
          kind: 'dsl_rules',
          params: { entry_logic: 'all', entry_rules: [{ indicator: 'roe', op: 'gt', value: 0.15 }], rank_by: 'roe', rank_order: 'desc', top_n: 15, hold_days: 20 },
          input_hash: 'hash',
          created_at: '2026-12-01T00:00:00Z',
          version_id: version,
          latest_version_id: version,
          latest_ordinal: 2,
          provenance: {},
        }],
      }
    } else if (path === 'strategies/' + family) {
      data = {
        id: family,
        name: 'E1-QualityValue',
        kind: 'dsl_rules',
        params: { entry_logic: 'all', entry_rules: [{ indicator: 'roe', op: 'gt', value: 0.15 }], rank_by: 'roe', rank_order: 'desc', top_n: 15, hold_days: 20 },
        input_hash: 'hash',
        created_at: '2026-12-01T00:00:00Z',
        version_id: version,
        latest_version_id: version,
        latest_ordinal: 2,
        provenance: {},
      }
    } else if (path === 'strategies/' + family + '/versions') {
      data = { items: [{ id: version, family_id: family, ordinal: 2, parent_version_id: null, sha256: 'abc123', config: { params: { top_n: 15 } }, created_at: '2026-12-02T00:00:00Z' }] }
    } else if (path === 'signals/daily') data = { items: [] }
    else if (path === 'strategy-deployments') data = { items: [] }
    else if (path === 'paper-accounts') data = { items: [] }
    else data = { items: [] }
    await route.fulfill({ contentType: 'application/json', body: JSON.stringify({ data }) })
  })
}

test('formal strategy center lists DSL kind and opens structured detail', async ({ page }) => {
  await fixture(page)
  await page.goto('/#/strategies')
  await expect(page.getByTestId('strategies-panel')).toContainText('E1-QualityValue')
  await expect(page.getByTestId('strategies-panel')).toContainText('dsl_rules')
  await page.getByRole('link', { name: 'E1-QualityValue' }).click()
  await expect(page.getByTestId('strategy-overview')).toContainText('rank roe')
  await expect(page.getByTestId('strategy-overview')).toContainText('top 15')
  await expect(page.getByTestId('strategy-publish')).toBeVisible()
  await expect(page.getByTestId('strategy-deployments')).toBeVisible()
  await page.getByRole('button', { name: '载入当前参数' }).click()
  await expect(page.getByTestId('strategy-publish')).toContainText('入场条件')
})

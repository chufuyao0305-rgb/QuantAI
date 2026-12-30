import { test, expect, type Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { login, open, panel, main } from './helpers'

const BASE = 'https://127.0.0.1:5191'
const DOUBLE = process.env.QUANTAI_DEEPSEEK_BASE_URL || 'http://127.0.0.1:18191'
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(DOUBLE)) throw new Error('Expected loopback test double')

async function doubleCalls(page: Page) {
  const res = await page.context().request.get(DOUBLE + '/__double/calls')
  return (await res.json()).calls as number
}

async function doubleBehavior(page: Page, behavior: { stall: boolean; status: number | null }) {
  const res = await page.context().request.post(DOUBLE + '/__double/behavior', { data: behavior })
  expect(res.status()).toBe(200)
}

async function api(page: Page, method: string, path: string, data?: unknown, key?: string) {
  const cookies = await page.context().cookies()
  const csrf = cookies.find((c) => c.name === '__Host-qa-csrf')?.value ?? ''
  const headers: Record<string, string> = { 'X-CSRF-Token': csrf, Origin: 'https://127.0.0.1:5191' }
  if (key) headers['Idempotency-Key'] = key
  const res = await page.context().request.fetch('/api/v1/' + path, { method, data, headers })
  const text = await res.text()
  let body: any = null
  try { body = JSON.parse(text) } catch { body = text }
  return { status: res.status(), body }
}

async function selectOption(page: Page, select: ReturnType<Page['locator']>, text: string | RegExp) {
  await select.click()
  const re = typeof text === 'string' ? new RegExp('^\\s*' + text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*$') : text
  await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
    .filter({ hasText: re }).first().click()
}

async function pickByLabel(page: Page, label: string, text: string | RegExp) {
  await selectOption(page, page.locator(`div.ant-select[aria-label=${JSON.stringify(label)}]`).first(), text)
}

async function setupModelAndBudget(page: Page) {
  const models = await api(page, 'GET', 'model-configs')
  expect(models.status, JSON.stringify(models.body)).toBe(200)
  let model = (models.body.data.items as any[]).find((m) => m.enabled !== false && m.provider === 'deepseek')
  if (!model) {
    const created = await api(page, 'POST', 'model-configs', {
      name: 'Acceptance model', provider: 'deepseek', model: 'deepseek-flash', max_output_tokens: 512,
    })
    expect(created.status, JSON.stringify(created.body)).toBe(201)
    model = { id: created.body.data.id, name: created.body.data.name ?? 'Acceptance model' }
  }
  const budget = await api(page, 'GET', 'budgets')
  expect(budget.status, JSON.stringify(budget.body)).toBe(200)
  if (!budget.body.data.configured || Number(budget.body.data.monthly_limit) < 50) {
    const saved = await api(page, 'PUT', 'budgets', {
      currency: 'CNY', monthly_limit: '100', concurrency: 2, expected_version: budget.body.data.version,
    })
    expect(saved.status, JSON.stringify(saved.body)).toBe(200)
  }
  return { id: model.id as string, name: model.name as string }
}

async function waitTask(page: Page, id: string, timeout = 120000) {
  const start = Date.now()
  while (Date.now() - start < timeout) {
    const r = await api(page, 'GET', 'analyses/' + id)
    if (r.status === 200 && ['succeeded', 'failed', 'cancelled'].includes(r.body.data.status)) return r.body.data
    await page.waitForTimeout(1000)
  }
  throw new Error('task did not finish: ' + id)
}

test('AI research admin: desk, admission, live single/multi agent, report, archive, tracking', async ({ page }) => {
  test.setTimeout(300000)
  // Unauthenticated requests must be 401.
  const anon = await page.request.get('/api/v1/research-archive')
  expect(anon.status()).toBe(401)

  await login(page, 'browser-research-admin')
  const { name: modelName } = await setupModelAndBudget(page)

  // 1. Desk via menu, with a simulated load failure that recovers via retry.
  let failArchive = true
  const failArchiveRoute = async (route: import('@playwright/test').Route) => {
    if (failArchive) {
      await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: { code: 'unavailable' } }) })
    } else {
      await route.continue()
    }
  }
  await page.route('**/api/v1/research-archive?latest=true', failArchiveRoute)
  const nav = page.locator('[data-testid="main-nav"]')
  await nav.getByText('AI 投研中心', { exact: true }).click()
  await nav.getByText('投研工作台', { exact: true }).click()
  await expect(page).toHaveURL(/#\/ai-research\/desk/)
  await expect(main(page).locator('[data-testid="page-title"]')).toContainText('投研工作台')
  const loadAlert = main(page).getByRole('alert').filter({ hasText: '服务暂时不可用，请重试。' })
  await expect(loadAlert).toBeVisible()
  failArchive = false
  await loadAlert.getByRole('button', { name: '重试', exact: true }).click()
  const desk = main(page)
  await expect(desk.getByText('各标的最新研究')).toBeVisible()
  await page.unroute('**/api/v1/research-archive?latest=true', failArchiveRoute)

  // 2. Start research from archive/instrument preset: open the new page with 600519.SH.
  const instruments = await api(page, 'GET', 'instruments?page_size=30&query=600519')
  expect(instruments.status).toBe(200)
  const instrument = instruments.body.data.items.find((i: any) => i.local_symbol?.includes('600519'))
  expect(instrument, JSON.stringify(instruments.body)).toBeTruthy()
  await open(page, '/ai-research/new?instrument=' + instrument.instrument_id)
  const form = panel(page, 'ai-new-panel')
  await expect(form.locator('div.ant-select[aria-label="研究标的"]')).toContainText('600519')

  // Expand advanced config and verify default selections.
  await form.locator('summary').click()
  await expect(form.locator('div.ant-select[aria-label="研究工作流"]')).toContainText('offline-evidence-v2')
  await expect(form.locator('div.ant-select[aria-label="Model transport"]')).toContainText('DeepSeek Flash')
  await expect(form.locator('div.ant-select[aria-label="智能体执行模式"]')).toContainText('单智能体')
  await expect(form.locator('div.ant-select[aria-label="模型配置版本"]')).toContainText(modelName)

  // Set evidence cutoff to the recorded fixture end.
  const asOf = form.locator('input[aria-label="证据截止日期"]')
  await asOf.fill('2024-12-31')
  await expect(asOf).toHaveValue('2024-12-31')
  const focusBox = form.locator('.formal-toolbar').filter({ hasText: '研究重点' }).locator('.ant-select').first()

  // Missing replay must fail clearly, not fall back to a paid call. The earnings
  // focus is never recorded as live, so this check stays deterministic across runs.
  await selectOption(page, focusBox, '盈利质量')
  await pickByLabel(page, 'Model transport', '回放实网录制（0 费用）')
  const callsBefore = (await (await page.request.get(DOUBLE + '/__double/calls')).json()).calls
  await form.getByRole('button', { name: '检查研究输入', exact: true }).click()
  await expect(main(page).getByRole('alert').filter({ hasText: '没有相同输入的实网录制' })).toBeVisible()
  const callsAfter = (await (await page.request.get(DOUBLE + '/__double/calls')).json()).calls
  expect(callsAfter).toBe(callsBefore)

  // Live precheck passes; changing focus invalidates the old precheck; re-precheck and submit.
  await pickByLabel(page, 'Model transport', 'DeepSeek Flash')
  await selectOption(page, focusBox, '综合研判')
  await expect(main(page).getByRole('alert').filter({ hasText: '没有相同输入的实网录制' })).toHaveCount(0)
  await form.getByRole('button', { name: '检查研究输入', exact: true }).click()
  await expect(main(page).getByRole('alert').filter({ hasText: '预检通过，预计费用上限' })).toBeVisible()
  await expect(form.getByRole('button', { name: '提交研究任务', exact: true })).toBeVisible()
  await selectOption(page, focusBox, '风险排查')
  await expect(form.getByRole('button', { name: '提交研究任务', exact: true })).toHaveCount(0)
  await form.getByRole('button', { name: '检查研究输入', exact: true }).click()
  await expect(main(page).getByRole('alert').filter({ hasText: '预检通过，预计费用上限' })).toBeVisible()

  const [submitted] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/v1/analyses') && r.request().method() === 'POST'),
    form.getByRole('button', { name: '提交研究任务', exact: true }).click(),
  ])
  expect(submitted.status(), await submitted.text()).toBe(202)
  const taskId = (await submitted.json()).data.task_id as string
  await expect(main(page).getByRole('alert').filter({ hasText: '任务已提交' })).toBeVisible()

  const done = await waitTask(page, taskId)
  expect(done.status, JSON.stringify(done.error_code)).toBe('succeeded')

  // 3. Run detail and report page.
  await open(page, '/ai-research/runs/' + taskId)
  const detailResult = panel(page, 'task-result')
  await expect(detailResult).toContainText('DeepSeek 实网生成')
  await expect(main(page).getByRole('alert').filter({ hasText: 'DeepSeek 实网生成' })).toBeVisible()
  await panel(page, 'analysis-progress').getByText('engine', { exact: true }).waitFor()
  await detailResult.getByRole('button', { name: '查看报告', exact: true }).click()
  await expect(page).toHaveURL(new RegExp('#/reports/' + taskId))
  const reportMain = main(page)
  await expect(reportMain.getByRole('alert').filter({ hasText: 'DeepSeek 实网生成' })).toBeVisible()
  await expect(reportMain.getByText('推断', { exact: true })).toBeVisible()
  await expect(reportMain.getByText('风险', { exact: true })).toBeVisible()
  await expect(reportMain.getByText('不确定性', { exact: true })).toBeVisible()
  await expect(panel(page, 'report-facts')).toContainText('数据引用')
  await expect(panel(page, 'report-facts')).toContainText('量化行情摘要')
  // Guard status tag and report terms are localized, never raw codes.
  await expect(reportMain.getByText('需人工复核', { exact: true }).first()).toBeVisible()
  await expect(reportMain.getByText('报告未引用经核验的价格', { exact: true }).first()).toBeVisible()
  await expect(reportMain.getByText('模型结论仍属未核验推断', { exact: true }).first()).toBeVisible()
  await expect(panel(page, 'report-citations')).toContainText('已核验')
  // Engine details are inside collapsed <details>; expand and verify structured engine output.
  await reportMain.locator('summary').filter({ hasText: '报告输入' }).click()
  await expect(panel(page, 'report-engine')).toContainText('commit')
  await expect(panel(page, 'report-engine')).toContainText('输入 Token')
  await expect(panel(page, 'report-quant-link')).toBeVisible()
  await expect(panel(page, 'report-quant-link')).toContainText('量化研究关联')
  await expect(panel(page, 'report-quant-link')).toContainText('横截面排位百分位')
  await page.screenshot({ path: 'test-results/acceptance-report.png', fullPage: true })

  // 4. Archive keeps history and shows excerpt; desk shows only latest per instrument.
  await open(page, '/ai-research/archive')
  const archive = main(page)
  const archiveRow = archive.locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })
  await expect(archiveRow.first()).toBeVisible()
  console.log('ARCHIVE_EXCERPT', JSON.stringify(await archiveRow.first().innerText()))
  expect(await archiveRow.count()).toBeGreaterThanOrEqual(1)
  await open(page, '/ai-research/desk')
  const deskRow = main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })
  await expect(deskRow).toHaveCount(1)

  // 5. Tracking: follow, set due date and note, refresh, due tag, unfollow with confirm.
  const followSaved = page.waitForResponse((r) => r.url().includes('/api/v1/research-tracking/') && r.request().method() === 'PUT' && r.status() === 200)
  await deskRow.getByRole('button', { name: '跟踪', exact: true }).click()
  await followSaved
  await open(page, '/ai-research/tracking')
  const trackingPanel = main(page)
  const trackRow = trackingPanel.locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })
  await expect(trackRow).toHaveCount(1)
  const dateSaved = page.waitForResponse((r) => r.url().includes('/api/v1/research-tracking/') && r.request().method() === 'PUT' && r.status() === 200)
  await trackRow.locator('input[type="date"]').fill('2026-01-01')
  await dateSaved
  const noteSaved = page.waitForResponse((r) => r.url().includes('/api/v1/research-tracking/') && r.request().method() === 'PUT' && r.status() === 200)
  await trackRow.locator('textarea').fill('等待年报披露后复盘')
  await noteSaved
  await page.reload()
  const trackRowAfter = main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })
  await expect(trackRowAfter.locator('input[type="date"]')).toHaveValue('2026-01-01')
  await expect(trackRowAfter.locator('textarea')).toHaveValue('等待年报披露后复盘')
  await expect(trackRowAfter.getByText('待复盘', { exact: true })).toBeVisible()
  // Another page writes first. A stale save must preserve the draft and the other writer's note.
  const current = (await api(page, 'GET', 'research-tracking')).body.data.items[0]
  const otherWrite = await api(page, 'PUT', 'research-tracking/' + current.instrument_id, {
    expected_version: current.updated_at, date: current.date, note: '另一页面的笔记',
  })
  expect(otherWrite.status).toBe(200)
  await trackRowAfter.locator('textarea').fill('未同步草稿')
  await expect(main(page).getByText(/其他页面已修改此计划/)).toBeVisible()
  await expect(trackRowAfter.locator('textarea')).toHaveValue('未同步草稿')
  await page.reload()
  await expect(trackRowAfter.locator('textarea')).toHaveValue('另一页面的笔记')
  const unfollowed = page.waitForResponse((r) => r.url().includes('/api/v1/research-tracking/') && r.request().method() === 'DELETE')
  await trackRowAfter.getByRole('button', { name: '取消跟踪', exact: true }).click()
  await page.getByRole('tooltip').getByRole('button', { name: '确定', exact: true }).or(page.getByRole('button', { name: '确定', exact: true })).last().click()
  await unfollowed
  await expect(main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })).toHaveCount(0)
  await expect(page.getByText('取消跟踪并删除复盘笔记？')).toHaveCount(0)

  // 6. Legacy browser notes migrate to the account once, server values win on conflicts.
  const me = (await api(page, 'GET', 'auth/me')).body.data
  const legacyKey = 'quantai.research.watch.' + me.workspace_id + ':' + me.user.id
  await page.evaluate(({ key, symbol }) => {
    localStorage.setItem(key, JSON.stringify({ [symbol]: { date: '2024-12-15', note: '本机旧笔记' } }))
  }, { key: legacyKey, symbol: instrument.instrument_id })
  const imported = page.waitForResponse((r) => r.url().endsWith('/api/v1/research-tracking/import') && r.request().method() === 'POST')
  await page.reload()
  expect((await imported).status()).toBe(200)
  const legacyRow = main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })
  await expect(legacyRow).toHaveCount(1)
  await expect(legacyRow.locator('input[type="date"]')).toHaveValue('2024-12-15')
  await expect(legacyRow.locator('textarea')).toHaveValue('本机旧笔记')
  await expect(legacyRow.getByText('待复盘', { exact: true })).toBeVisible()
  expect(await page.evaluate((key) => localStorage.getItem(key), legacyKey)).toBeNull()
  const persisted = await api(page, 'GET', 'research-tracking')
  expect(persisted.body.data.items.some((item: any) => item.instrument_id === instrument.instrument_id && item.date === '2024-12-15')).toBe(true)
  const legacyDeleted = page.waitForResponse((r) => r.url().includes('/api/v1/research-tracking/') && r.request().method() === 'DELETE')
  await legacyRow.getByRole('button', { name: '取消跟踪', exact: true }).click()
  await page.getByRole('tooltip').getByRole('button', { name: '确定', exact: true }).or(page.getByRole('button', { name: '确定', exact: true })).last().click()
  await legacyDeleted
  await expect(main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })).toHaveCount(0)
})

async function findInstrument(page: Page, code = '600519') {
  const instruments = await api(page, 'GET', 'instruments?page_size=30&query=' + code)
  expect(instruments.status).toBe(200)
  const instrument = instruments.body.data.items.find((i: any) => i.local_symbol?.includes(code))
  expect(instrument, JSON.stringify(instruments.body)).toBeTruthy()
  return instrument as { instrument_id: string }
}

async function submitAnalysisViaApi(page: Page, body: Record<string, unknown>) {
  const precheck = await api(page, 'POST', 'analyses/precheck', body)
  expect(precheck.status, JSON.stringify(precheck.body)).toBe(200)
  const response = await api(page, 'POST', 'analyses', { ...body, precheck_token: precheck.body.data.precheck_token }, randomUUID())
  expect(response.status, JSON.stringify(response.body)).toBe(202)
  return response.body.data.task_id as string
}

async function runAnalysisViaApi(page: Page, body: Record<string, unknown>, expectStatus = 'succeeded') {
  const taskId = await submitAnalysisViaApi(page, body)
  const done = await waitTask(page, taskId)
  expect(done.status, JSON.stringify({ error: done.error_code, taskId })).toBe(expectStatus)
  return done
}

test('AI research admin: replay, multi-agent, archive compare and >20 history', async ({ page }) => {
  test.setTimeout(420000)
  await login(page, 'browser-research-admin')
  const { id: modelId } = await setupModelAndBudget(page)
  const instrument = await findInstrument(page)
  const instrumentId = instrument.instrument_id

  // Live single-agent recording for a specific focus and cutoff.
  await runAnalysisViaApi(page, {
    instrument_id: instrumentId, model_config_version_id: modelId, as_of: '2024-12-31',
    language: 'zh', mode: 'deepseek_live', workflow_version_id: 'offline-evidence-v2',
    focus: 'risk', execution_mode: 'single_agent',
  })

  // Replay the identical request through the UI: zero external calls and a replay banner.
  await open(page, '/ai-research/new?instrument=' + instrumentId)
  const replayForm = panel(page, 'ai-new-panel')
  await replayForm.locator('summary').click()
  await replayForm.locator('input[aria-label="证据截止日期"]').fill('2024-12-31')
  const focusBox = replayForm.locator('.formal-toolbar').filter({ hasText: '研究重点' }).locator('.ant-select').first()
  await selectOption(page, focusBox, '风险排查')
  await pickByLabel(page, 'Model transport', '回放实网录制（0 费用）')
  const callsBeforeReplay = await doubleCalls(page)
  await replayForm.getByRole('button', { name: '检查研究输入', exact: true }).click()
  await expect(main(page).getByRole('alert').filter({ hasText: '预检通过，预计费用上限 0' })).toBeVisible()
  const [replayRes] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/v1/analyses') && r.request().method() === 'POST'),
    replayForm.getByRole('button', { name: '提交研究任务', exact: true }).click(),
  ])
  expect(replayRes.status(), await replayRes.text()).toBe(202)
  const replayId = (await replayRes.json()).data.task_id as string
  const replayDone = await waitTask(page, replayId)
  expect(replayDone.status, JSON.stringify(replayDone.error_code)).toBe('succeeded')
  expect(await doubleCalls(page)).toBe(callsBeforeReplay)
  await open(page, '/reports/' + replayId)
  await expect(main(page).getByRole('alert').filter({ hasText: '回放报告' })).toBeVisible()

  // Multi-agent live run through the UI.
  await open(page, '/ai-research/new?instrument=' + instrumentId)
  const multiForm = panel(page, 'ai-new-panel')
  await multiForm.locator('summary').click()
  await multiForm.locator('input[aria-label="证据截止日期"]').fill('2024-12-31')
  await pickByLabel(page, '智能体执行模式', '多智能体协作')
  const callsBeforeMulti = await doubleCalls(page)
  await multiForm.getByRole('button', { name: '检查研究输入', exact: true }).click()
  await expect(main(page).getByRole('alert').filter({ hasText: '预检通过' })).toBeVisible()
  const [multiRes] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/v1/analyses') && r.request().method() === 'POST'),
    multiForm.getByRole('button', { name: '提交研究任务', exact: true }).click(),
  ])
  expect(multiRes.status(), await multiRes.text()).toBe(202)
  const multiId = (await multiRes.json()).data.task_id as string
  const multiDone = await waitTask(page, multiId)
  expect(multiDone.status, JSON.stringify(multiDone.error_code)).toBe('succeeded')
  const multiDelta = (await doubleCalls(page)) - callsBeforeMulti
  expect(multiDelta).toBeGreaterThanOrEqual(3)
  expect(multiDelta).toBeLessThanOrEqual(6)
  expect(multiDone.result.external_calls).toBe(multiDelta)
  await open(page, '/reports/' + multiId)
  await expect(panel(page, 'report-capabilities')).toBeVisible()
  await expect(panel(page, 'report-capabilities')).toContainText('实际激活专家')
  const experts = await panel(page, 'report-capabilities').innerText()
  console.log('MULTI_CAPABILITIES', JSON.stringify(experts))
  expect(experts).not.toContain('—\n')
  const evidenceTrace = panel(page, 'report-evidence-trace')
  await expect(evidenceTrace).toBeVisible()
  const traceText = await evidenceTrace.innerText()
  console.log('MULTI_TRACE', JSON.stringify(traceText))
  expect(traceText).toContain('quant')
  expect(traceText).toContain('quote')
  expect(traceText).toContain('price_history')
  await expect(panel(page, 'report-quant-link')).toBeVisible()
  await expect(panel(page, 'report-quant-link')).toContainText('量化研究关联')
  await page.screenshot({ path: 'test-results/acceptance-multi-report.png', fullPage: true })

  // Archive tags distinguish replay and multi-agent rows; desk keeps one row per instrument.
  await open(page, '/ai-research/archive')
  const rows = main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })
  await expect(rows.first()).toBeVisible()
  const archiveText = await main(page).locator('.ant-table-tbody').innerText()
  expect(archiveText).toContain('多智能体')
  expect(archiveText).toContain('回放')
  await open(page, '/ai-research/desk')
  await expect(main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: '600519' })).toHaveCount(1)

  // Seed more completed live runs via the real worker until the archive exceeds 20 records.
  const archiveApi = await api(page, 'GET', 'research-archive')
  const have = archiveApi.body.data.items.length as number
  const need = Math.max(0, 22 - have)
  for (let i = 0; i < need; i += 1) {
    const d = new Date(Date.UTC(2024, 11, 20) - i * 86400000).toISOString().slice(0, 10)
    await runAnalysisViaApi(page, {
      instrument_id: instrumentId, model_config_version_id: modelId, as_of: d,
      language: 'zh', mode: 'deepseek_live', workflow_version_id: 'offline-evidence-v2',
      focus: 'general', execution_mode: 'single_agent',
    })
  }
  const seeded = await api(page, 'GET', 'research-archive')
  expect(seeded.body.data.items.length).toBeGreaterThanOrEqual(22)
  const pagedApi = await api(page, 'GET', 'research-archive?page=1&page_size=10')
  expect(pagedApi.status).toBe(200)
  expect(pagedApi.body.data.items.length).toBe(10)
  expect(pagedApi.body.data.total).toBeGreaterThanOrEqual(22)
  expect(pagedApi.body.data.stats.total).toBe(pagedApi.body.data.total)
  expect(pagedApi.body.data.stats.instruments).toBeGreaterThanOrEqual(1)

  // Archive pagination: pick two reports on different pages, compare excerpts, open source, clear selection.
  await open(page, '/ai-research/archive')
  const page1Row = main(page).locator('.ant-table-tbody tr.ant-table-row').first()
  await expect(page1Row).toBeVisible()
  const firstHref = await page1Row.getByRole('link', { name: '报告', exact: true }).getAttribute('href')
  await page1Row.locator('.ant-checkbox-wrapper').click()
  await main(page).locator('.ant-pagination-item-2').click()
  const page2Row = main(page).locator('.ant-table-tbody tr.ant-table-row').first()
  await expect(page2Row).toBeVisible()
  await page2Row.locator('.ant-checkbox-wrapper').click()
  const compare = main(page).locator('article')
  await expect(compare).toHaveCount(2)
  await expect(compare.first().locator('a')).toHaveAttribute('href', /#\/reports\//)
  expect(firstHref).toContain('#/reports/')
  expect(await compare.first().innerText()).toMatch(/Observation|Multi-agent|[A-Za-z]/)
  await main(page).getByRole('button', { name: '清除对比', exact: true }).click()
  await expect(compare).toHaveCount(0)

  // Server-side search filters across all history, not just the current page.
  const searchBox = main(page).getByPlaceholder('搜索名称或代码')
  await searchBox.fill('不存在的代码')
  await searchBox.press('Enter')
  await expect(main(page).locator('.ant-table-tbody tr.ant-table-row')).toHaveCount(0)
  await searchBox.fill('600519')
  await searchBox.press('Enter')
  await expect(main(page).locator('.ant-table-tbody tr.ant-table-row').first()).toBeVisible()
  const searchedApi = await api(page, 'GET', 'research-archive?page=1&page_size=10&query=600519')
  expect(searchedApi.body.data.total).toBeGreaterThanOrEqual(22)
  await searchBox.fill('')
  await searchBox.press('Enter')
  await expect(main(page).locator('.ant-table-tbody tr.ant-table-row').first()).toBeVisible()

  // The oldest report remains reachable on the last page.
  const total = seeded.body.data.items.length as number
  const lastPage = Math.ceil(total / 10)
  await main(page).locator('.ant-pagination-item-' + lastPage).click()
  const lastRow = main(page).locator('.ant-table-tbody tr.ant-table-row').last()
  await expect(lastRow).toBeVisible()
  await expect(lastRow.getByRole('link', { name: '报告', exact: true })).toBeVisible()
  await page.screenshot({ path: 'test-results/acceptance-archive-last-page.png', fullPage: true })
})

test('AI research roles: researcher run detail, viewer 403 and report ownership', async ({ page, browser }) => {
  test.setTimeout(240000)
  const contextOptions = { baseURL: BASE, ignoreHTTPSErrors: true, viewport: { width: 1280, height: 900 } }

  // Admin session in a separate context supplies a report id owned by the research admin.
  const adminContext = await browser.newContext(contextOptions)
  const adminPage = await adminContext.newPage()
  await login(adminPage, 'browser-research-admin')
  await setupModelAndBudget(adminPage)
  const adminReports = await api(adminPage, 'GET', 'reports')
  expect(adminReports.status).toBe(200)
  expect(adminReports.body.data.items.length).toBeGreaterThan(0)
  const adminReportId = adminReports.body.data.items[0].id as string
  const adminArchive = await api(adminPage, 'GET', 'research-archive')
  const adminTaskId = adminArchive.body.data.items[0].task_id as string
  const adminBody = JSON.stringify(adminArchive.body.data.items[0].excerpt ?? '')
  await adminContext.close()

  // Researcher in the shared research workspace. The personal workspace has no runs yet.
  await login(page, 'browser-researcher')
  await pickByLabel(page, '当前工作区', 'Researcher personal')
  await open(page, '/ai-research/desk')
  await expect(main(page).locator('[data-testid="page-title"]')).toContainText('投研工作台')
  await expect(main(page).locator('.qa-kpi-value').first()).toHaveText('0')
  await expect(main(page).locator('.ant-table-placeholder, .ant-empty').first()).toBeVisible()
  await pickByLabel(page, '当前工作区', 'A Research')
  expect((await api(page, 'GET', 'research-archive')).status).toBe(200)
  expect((await api(page, 'GET', 'research-tracking')).status).toBe(200)
  expect((await api(page, 'GET', 'reports')).status).toBe(200)
  expect((await api(page, 'GET', 'reports/' + adminReportId)).status).toBe(404)
  expect((await api(page, 'GET', 'analyses')).status).toBe(200)
  const researcherModels = await api(page, 'GET', 'model-configs')
  const researcherModel = researcherModels.body.data.items.find((m: any) => m.enabled !== false)
  expect(researcherModel).toBeTruthy()
  const instrument = await findInstrument(page)
  const own = await runAnalysisViaApi(page, {
    instrument_id: instrument.instrument_id, model_config_version_id: researcherModel.id, as_of: '2024-12-31',
    language: 'zh', mode: 'deepseek_live', workflow_version_id: 'offline-evidence-v2',
    focus: 'general', execution_mode: 'single_agent',
  })
  const ownId = own.task_id as string
  // Task center remains admin-only, but the AI run detail endpoint is available to analyses.submit.
  expect((await api(page, 'GET', 'tasks/' + ownId)).status).toBe(403)
  expect((await api(page, 'GET', 'analyses/' + ownId)).status).toBe(200)
  await open(page, '/ai-research/runs/' + ownId)
  await expect(panel(page, 'task-result')).toContainText('DeepSeek 实网生成')
  await expect(main(page).getByRole('alert').filter({ hasText: 'DeepSeek 实网生成' })).toBeVisible()
  await panel(page, 'task-result').getByRole('button', { name: '查看报告', exact: true }).click()
  await expect(page).toHaveURL(new RegExp('#/reports/' + ownId))
  await expect(main(page).getByText('推断', { exact: true })).toBeVisible()
  // Another user's report link stays unreadable even with models.read.
  await open(page, '/reports/' + adminReportId)
  await expect(main(page).getByText('未找到对应记录，或当前账号无权查看。')).toBeVisible()
  expect(await main(page).innerText()).not.toContain(adminBody.slice(0, 24))
  await page.screenshot({ path: 'test-results/acceptance-researcher.png', fullPage: true })

  // Viewer: no AI research permissions and no report body anywhere.
  const viewerContext = await browser.newContext(contextOptions)
  const viewer = await viewerContext.newPage()
  await login(viewer, 'browser')
  await pickByLabel(viewer, '当前工作区', 'B Review')
  for (const path of ['research-archive', 'research-tracking', 'analyses', 'analyses/' + adminTaskId, 'reports', 'reports/' + adminReportId, 'tasks', 'tasks/' + adminTaskId, 'model-configs']) {
    const r = await api(viewer, 'GET', path)
    expect(r.status, path + ' ' + JSON.stringify(r.body)).toBe(403)
  }
  await open(viewer, '/ai-research/desk')
  await expect(main(viewer).getByText('当前角色无权访问此区块')).toBeVisible()
  await open(viewer, '/reports/' + adminReportId)
  await expect(main(viewer).getByText('当前角色无权访问此区块')).toBeVisible()
  expect(await main(viewer).innerText()).not.toContain(adminBody.slice(0, 24))
  await open(viewer, '/ai-research/runs/' + adminTaskId)
  await expect(main(viewer).getByText('当前角色无权访问此区块')).toBeVisible()
  await viewerContext.close()
})

test('AI research failures: engine error state and running-task cancel', async ({ page }) => {
  test.setTimeout(180000)
  await login(page, 'browser-research-admin')
  const { id: modelId } = await setupModelAndBudget(page)
  const instrument = await findInstrument(page)
  const base = {
    instrument_id: instrument.instrument_id, model_config_version_id: modelId, as_of: '2024-12-31',
    language: 'zh', mode: 'deepseek_live', workflow_version_id: 'offline-evidence-v2',
    focus: 'general', execution_mode: 'single_agent',
  }

  // Engine/provider failure: task ends failed with a visible error, no report link.
  await doubleBehavior(page, { stall: false, status: 500 })
  try {
    const failed = await runAnalysisViaApi(page, base, 'failed')
    console.log('ENGINE_FAILURE_CODE', failed.error_code)
    expect(failed.error_code).toBeTruthy()
    await open(page, '/ai-research/runs/' + failed.task_id)
    await expect(main(page).locator('.qa-kpi-value').filter({ hasText: '失败' })).toBeVisible()
    await expect(panel(page, 'task-result')).toContainText('暂无结果')
    await expect(panel(page, 'task-result').getByRole('button', { name: '查看报告', exact: true })).toHaveCount(0)
    expect((await api(page, 'GET', 'reports/' + failed.task_id)).status).toBe(404)
  } finally {
    await doubleBehavior(page, { stall: false, status: null })
  }

  // Cancel a running task from the runs page; terminal cancel is rejected.
  await doubleBehavior(page, { stall: true, status: null })
  let cancelledId = ''
  try {
    cancelledId = await submitAnalysisViaApi(page, base)
    const start = Date.now()
    while (Date.now() - start < 20000) {
      const state = await api(page, 'GET', 'analyses/' + cancelledId)
      if (state.status === 200 && state.body.data.status === 'running') break
      await page.waitForTimeout(300)
    }
    await open(page, '/ai-research/runs')
    const runRow = main(page).locator('.ant-table-tbody tr.ant-table-row').filter({ hasText: cancelledId })
    await expect(runRow).toBeVisible()
    await runRow.getByRole('button', { name: '取消研究任务', exact: true }).click()
    await page.getByRole('tooltip').getByRole('button', { name: '确认取消', exact: true }).last().click()
    const deadline = Date.now() + 30000
    let status = ''
    while (Date.now() < deadline) {
      const state = await api(page, 'GET', 'analyses/' + cancelledId)
      status = state.body.data?.status
      if (status === 'cancelled') break
      await page.waitForTimeout(500)
    }
    expect(status).toBe('cancelled')
    const terminal = await api(page, 'POST', 'analyses/' + cancelledId + '/cancel', { reason: 'user_request' })
    expect(terminal.status).toBe(409)
    expect(terminal.body.error.code).toBe('TASK_TERMINAL')
    await open(page, '/ai-research/runs/' + cancelledId)
    await expect(main(page).locator('.qa-kpi-value').filter({ hasText: '已取消' })).toBeVisible()
    await expect(panel(page, 'task-result')).toContainText('暂无结果')
  } finally {
    await doubleBehavior(page, { stall: false, status: null })
  }
})


async function waitAnyTask(page: Page, id: string, timeout = 180000) {
  const start = Date.now()
  while (Date.now() - start < timeout) {
    const r = await api(page, 'GET', 'tasks/' + id)
    if (r.status === 200 && ['succeeded', 'failed', 'cancelled'].includes(r.body.data.status)) return r.body.data
    await page.waitForTimeout(1000)
  }
  throw new Error('task did not finish: ' + id)
}

test('AI research report links real PIT quant prediction on the exact as_of', async ({ page }) => {
  test.setTimeout(300000)
  await login(page, 'browser-m2')
  const { id: modelId } = await setupModelAndBudget(page)
  const pits = await api(page, 'GET', 'pit-datasets')
  expect(pits.status, JSON.stringify(pits.body)).toBe(200)
  const pit = (pits.body.data.items as any[]).find((item) => item.instrument_count >= 5)
  expect(pit, JSON.stringify(pits.body)).toBeTruthy()
  const datasetRes = await api(page, 'POST', 'datasets', {
    name: 'AI link dataset', kind: 'pit_real',
    config: { pit_dataset_id: pit.id, prefer_adjust: 'raw' },
  })
  expect([200, 201]).toContain(datasetRes.status)
  const dataset = datasetRes.body.data
  expect(dataset.config.sessions).toBe(125)
  const trainRes = await api(page, 'POST', 'trainings', {
    dataset_id: dataset.id, project: 'AI link', model_type: 'ridge',
    segments: { train: [3, 90], valid: [91, 105], test: [110, 123] },
  }, randomUUID())
  expect(trainRes.status, JSON.stringify(trainRes.body)).toBe(202)
  const trainTask = trainRes.body.data.task_id as string
  const trained = await waitAnyTask(page, trainTask)
  expect(trained.status, JSON.stringify(trained.error_code)).toBe('succeeded')
  const trainings = await api(page, 'GET', 'trainings?compact=true')
  const trainedRow = (trainings.body.data.items as any[]).find((item) => item.task_id === trainTask)
  expect(trainedRow?.result?.windows?.[0]?.prediction_id).toBeTruthy()
  const predictionId = trainedRow.result.windows[0].prediction_id as string
  const scores = await api(page, 'GET', 'predictions/' + predictionId + '/scores')
  expect(scores.status).toBe(200)
  const cutoff = (scores.body.data.items as any[])
    .filter((item) => item.instrument === 'CN:SH:600519')
    .map((item) => item.date)
    .sort()
    .at(-1) as string
  expect(cutoff < '2024-12-31').toBe(true)

  const instrument = await findInstrument(page)
  const done = await runAnalysisViaApi(page, {
    instrument_id: instrument.instrument_id, model_config_version_id: modelId, as_of: cutoff,
    language: 'zh', mode: 'deepseek_live', workflow_version_id: 'offline-evidence-v2',
    focus: 'general', execution_mode: 'single_agent',
  })
  const link = done.result.quant_link
  expect(link.available).toBe(true)
  expect(link.instrument).toBe('CN:SH:600519')
  expect(link.as_of).toBe(cutoff)
  expect(link.primary.prediction_id).toBe(predictionId)
  expect(link.primary.model_type).toBe('ridge')
  expect(link.primary.dataset_version_id).toBe(dataset.id)

  await open(page, '/reports/' + done.task_id)
  const panelLink = panel(page, 'report-quant-link')
  await expect(panelLink).toBeVisible()
  await expect(panelLink).toContainText('量化研究关联')
  await expect(panelLink).toContainText('CN:SH:600519')
  await expect(panelLink).toContainText(predictionId)
  await expect(panelLink).toContainText('ridge')
  await expect(panelLink).toContainText(dataset.id)
  await expect(panelLink).toContainText(cutoff)
  await expect(panelLink).toContainText('未识别出明确方向')
  await expect(panelLink).toContainText('暂不做分歧判定')
  await expect(panelLink).not.toContainText('没有匹配的真实 PIT 量化预测')
  await page.screenshot({ path: 'test-results/acceptance-quant-link.png', fullPage: true })
})

test('AI research comparison aligns local prices and passes the sample to strategy validation', async ({ page }) => {
  await login(page, 'browser-research-admin')
  const first = await findInstrument(page, '600519')
  const second = await findInstrument(page, '000858')
  const query = new URLSearchParams()
  query.append('instrument', first.instrument_id)
  query.append('instrument', second.instrument_id)
  await open(page, '/ai-research/compare?' + query.toString())
  await main(page).getByLabel('对比截止日').fill('2024-12-27')
  const request = page.waitForResponse(r => r.url().endsWith('/api/v1/research-comparison'))
  await main(page).getByRole('button', { name: '开始对比' }).click()
  const response = await request
  expect(response.status()).toBe(200)
  const result = (await response.json()).data
  expect(result.dates).toHaveLength(21)
  expect(result.dates[20]).toBe('2024-12-27')
  const table = panel(page, 'research-comparison')
  await expect(table).toContainText('600519.SH')
  await expect(table).toContainText('000858.SZ')
  await expect(main(page)).toContainText('行业样本')
  await main(page).getByRole('button', { name: '验证后续表现' }).click()
  await expect(panel(page, 'research-validation')).toContainText('后续共同收盘价不足')
  await main(page).getByLabel('对比截止日').fill('2024-11-29')
  await main(page).getByRole('button', { name: '开始对比' }).click()
  await main(page).getByRole('button', { name: '验证后续表现' }).click()
  await expect(panel(page, 'research-validation')).toContainText('领先组等权涨跌幅')
  await page.screenshot({ path: 'test-results/acceptance-comparison.png', fullPage: true })
  await main(page).getByRole('link', { name: /带入有效标的/ }).click()
  await expect(page).toHaveURL(/backtests\/new/)
  const setup = new URLSearchParams(new URL(page.url()).hash.split('?')[1])
  expect(setup.get('symbols')).toBe('000858.SZ,600519.SH')
  expect(setup.get('start')).toMatch(/^2024-/)
  expect(setup.get('end')).toBe('2024-11-29')
})

test('AI research industry catalog and peer analysis share a frozen comparison', async ({ page }) => {
  await login(page, 'browser-research-admin')
  await setupModelAndBudget(page)
  await open(page, '/ai-research/compare')
  await main(page).getByLabel('对比截止日').fill('2024-12-27')
  // Ant Design's wrapper is a div, so click() alone does not wait for its disabled input.
  await expect(main(page).locator('div.ant-select[aria-label="行业筛选"] input')).toBeEnabled()
  await page.locator('div.ant-select[aria-label="行业筛选"] .ant-select-selector').click()
  await page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').filter({hasText:/白酒/}).first().click({timeout:10000})
  await main(page).getByRole('button', { name:'使用全部成员' }).click()
  await main(page).getByRole('button', { name:'开始对比' }).click()
  const peer = panel(page, 'research-peer')
  await expect(peer).toContainText('联合研究')
  await peer.getByRole('button', { name:'预检联合研究' }).click()
  await expect(peer).toContainText('预计预算占用')
  const submission = page.waitForResponse(r => r.url().endsWith('/api/v1/analyses') && r.request().method() === 'POST')
  await peer.getByRole('button', { name:'确认提交联合研究' }).click()
  const response = await submission
  expect(response.status()).toBe(202)
  const task = (await response.json()).data.task_id
  expect((await waitTask(page, task)).status).toBe('succeeded')
  await open(page, '/reports/' + task)
  const report = panel(page, 'report-peers')
  await expect(report).toContainText('000858.SZ')
  await expect(report).toContainText('600519.SH')
  await expect(report).toContainText('数值核验仅覆盖主标的')
  await report.screenshot({ path: 'test-results/acceptance-peer.png' })
})

test('AI research reminder inbox reads a scheduled review without model calls', async ({ page }) => {
  await login(page, 'browser-research-admin')
  const symbol = await findInstrument(page, '000858')
  const path = 'research-tracking/' + symbol.instrument_id
  const plan = await api(page, 'PUT', path, { date:'2024-12-01', note:'Reminder check' })
  expect(plan.status).toBe(200)
  const before = await doubleCalls(page)
  try {
    await expect.poll(async () => {
      const inbox = await api(page, 'GET', 'research-reminders')
      return inbox.body.data.items.some((i: any) => i.instrument_id === symbol.instrument_id)
    }, { timeout:60000, intervals:[1000,3000] }).toBeTruthy()
    await open(page, '/ai-research/desk')
    const row = panel(page, 'research-reminders').locator('tr').filter({hasText:'000858'})
    await expect(row).toContainText('2024-12-01')
    await row.getByRole('button', {name:'标为已读'}).click()
    await expect(row).toHaveCount(0)
    expect(await doubleCalls(page)).toEqual(before)
  } finally {
    await api(page, 'DELETE', path + '?expected_version=' + encodeURIComponent(plan.body.data.updated_at))
  }
})

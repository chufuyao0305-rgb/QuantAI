import { test, expect } from '@playwright/test'

test('AI completes, produces report, survives reload and exports', async ({ page }) => {
  await page.goto('/prototype.html#' + '/ai-research/new')
  await page.getByTestId('button-precheck').click()
  await expect(page.getByTestId('alert-precheck-ok')).toBeVisible()
  await page.getByTestId('button-submit-analysis').click()
  await expect(page.getByTestId('button-view-report')).toBeVisible({ timeout: 30000 })
  await page.reload()
  await page.getByTestId('button-view-report').click()
  await expect(page).toHaveURL(/\/reports\//)
  await expect(page.locator('body')).not.toContainText('v?')
  const download = page.waitForEvent('download')
  await page.getByTestId('button-export-report').click()
  expect((await download).suggestedFilename()).toMatch(/\.md$/)
})

test('cancel synchronizes all task domains; selected prediction and limit are frozen', async ({ page }) => {
  await page.goto('/prototype.html#' + '/dashboard')
  const result = await page.evaluate(async () => {
    // Exercise the same store and engine modules used by the running application.
    const source = '/src/'
    const { buildSeedDb } = await import(source + 'mock/seed.ts')
    const { tickDb } = await import(source + 'mock/engine.ts')
    const db = buildSeedDb()
    const collections = ['factorEvaluations', 'experiments', 'predictions', 'dataSyncs']
    const cancelled = collections.map((name) => {
      const entity = db[name][0]
      const task = structuredClone(db.tasks[0])
      task.id = 'cancel-' + name
      task.status = 'cancelling'
      task.relatedId = entity.id
      entity.status = 'running'
      db.tasks = [task]
      tickDb(db)
      return entity.status
    })
    const run = db.screenRuns[0]
    const selected = structuredClone(db.predictions[0])
    selected.id = 'selected-prediction'
    selected.signals = [{ instrumentId: db.instruments[1].id, score: 99, quantile: 99 }]
    db.predictions.push(selected)
    run.mode = 'joint'
    run.quantSignal = selected.id
    run.candidateLimit = 1
    const task = structuredClone(db.tasks[0])
    task.kind = 'screen-run'
    task.relatedId = run.id
    task.status = 'running'
    task.progress = 99
    task.failureCode = undefined
    db.tasks = [task]
    tickDb(db)
    return { cancelled, candidates: run.candidates.map((x: { instrumentId: string }) => x.instrumentId), expected: selected.signals[0].instrumentId }
  })
  expect(result.cancelled).toEqual(['cancelled', 'cancelled', 'cancelled', 'cancelled'])
  expect(result.candidates).toEqual([result.expected])
})


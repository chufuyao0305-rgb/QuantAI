import {expect, test} from '@playwright/test'
import {readFileSync, writeFileSync} from 'node:fs'
import {join} from 'node:path'
import {login, open, panel, rows, pick} from './helpers'

test('Phase 4 dataset quality, blocked isolation and backtest detail', async ({page, context}) => {
  test.setTimeout(300000)
  await login(page, 'browser-m2')
  await open(page, '/quant/datasets')
  await panel(page, 'dataset-create-panel').getByLabel('数据集名称', {exact: true}).fill('Phase4 quality dataset')
  await panel(page, 'dataset-create-panel').getByRole('button', {name: '创建数据集', exact: true}).click()
  const datasets = panel(page, 'datasets-panel')
  await expect(rows(datasets).filter({hasText: 'Phase4 quality dataset'})).toHaveCount(1)
  await expect(datasets).toContainText('就绪')
  await rows(datasets).filter({hasText: 'Phase4 quality dataset'}).getByText('Phase4 quality dataset', {exact: true}).click()
  const detail = panel(page, 'dataset-detail-panel')
  await expect(detail).toBeVisible()
  await expect(detail).toContainText('质量状态')
  await expect(detail).toContainText('来源已核验')
  await expect(detail).toContainText('交易日历版本')
  await expect(detail).toContainText('完整率')

  const created = await context.request.get('/api/v1/datasets')
  const payload = await created.json()
  const item = (payload.data.items as Array<{id: string; name: string}>).find(row => row.name === 'Phase4 quality dataset')
  expect(item).toBeTruthy()
  const detailApi = await context.request.get('/api/v1/datasets/' + item!.id)
  expect(detailApi.status()).toBe(200)
  const quality = (await detailApi.json()).data
  expect(quality.verification.verified).toBe(true)
  expect(quality.quality.status).toBe('ready')
  expect(quality.quality.completeness).toBe(1)
  expect(quality.config.pit_dataset_id).toBeTruthy()

  await open(page, '/quant/experiments?tab=new')
  await pick(page, '选择数据集', 'Phase4 quality dataset · PIT')
  await panel(page, 'training-form').getByRole('button', {name: '发起训练', exact: true}).click()
  await expect.poll(async () => {
    const response = await context.request.get('/api/v1/trainings')
    const items = (await response.json()).data.items as Array<{status: string; result?: {dataset?: {name?: string}}}>
    return items.filter(row => row.status === 'succeeded' && row.result?.dataset?.name === 'Phase4 quality dataset').length
  }, {timeout: 180000}).toBeGreaterThan(0)
  await expect(panel(page, 'trainings-panel')).toContainText('Phase4 quality dataset')
  await open(page, '/quant/signals')
  const predictions = panel(page, 'quant-predictions-panel')
  await rows(predictions).filter({hasText: 'Phase4 quality dataset'}).getByRole('button', {name: '运行预测回测', exact: true}).click()
  const runs = panel(page, 'prediction-runs-panel')
  await expect(runs.getByText('查看预测回测报告', {exact: true}).first()).toBeVisible({timeout: 180000})
  await runs.getByText('查看预测回测报告', {exact: true}).first().click()
  const report = panel(page, 'prediction-report-panel')
  await expect(report).toContainText('规则版本')
  await expect(report).toContainText('交易日历版本')
  await expect(report).toContainText('实际使用基准')
  await expect(report).toContainText('费用构成')
  await expect(report).toContainText('来源已核验')

  const artifactRoot = process.env.QUANTAI_ARTIFACT_ROOT
  expect(artifactRoot).toBeTruthy()
  const pitId = quality.config.pit_dataset_id as string
  const me = await context.request.get('/api/v1/auth/me')
  const workspaceId = (await me.json()).data.workspace_id as string
  const barsPath = join(artifactRoot!, workspaceId, 'pit', pitId, 'bars.parquet')
  writeFileSync(barsPath, Buffer.concat([readFileSync(barsPath), Buffer.from('x')]))
  await open(page, '/quant/datasets')
  await expect(panel(page, 'datasets-isolated-panel')).toBeVisible()
  await expect(panel(page, 'datasets-isolated-panel')).toContainText('Phase4 quality dataset')
  await panel(page, 'datasets-isolated-panel').getByText('Phase4 quality dataset', {exact: true}).click()
  await expect(panel(page, 'dataset-detail-panel')).toContainText('阻断')
})

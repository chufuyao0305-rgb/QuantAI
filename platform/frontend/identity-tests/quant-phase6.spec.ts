import {expect, test, type Page} from '@playwright/test'
import {execFileSync} from 'node:child_process'
import {randomUUID} from 'node:crypto'
import {resolve} from 'node:path'
import {login, open, panel, rows, pick} from './helpers'

async function api(page: Page, method: string, path: string, data?: unknown, key?: string) {
  const cookies = await page.context().cookies()
  const csrf = cookies.find((c) => c.name === '__Host-qa-csrf')?.value ?? ''
  const headers: Record<string, string> = { 'X-CSRF-Token': csrf, Origin: 'https://127.0.0.1:5191' }
  if (key) headers['Idempotency-Key'] = key
  const res = await page.context().request.fetch('/api/v1/' + path, { method, data, headers })
  return { status: res.status(), body: await res.json() }
}

test('Phase 6 archives, review states and paper admission', async ({page, context}) => {
  test.setTimeout(360000)
  await login(page, 'browser-m2')
  const me = await context.request.get('/api/v1/auth/me')
  const workspaceId = (await me.json()).data.workspace_id as string
  const python = resolve(process.cwd(), '../.venv-backend/Scripts/python.exe')
  execFileSync(python, ['-c', [
    'import os, sys',
    'from pathlib import Path',
    'sys.path.insert(0, str(Path(".").resolve()))',
    'from sqlalchemy import create_engine',
    'import real_bars',
    'engine = create_engine(os.environ["QUANTAI_DATABASE_URL"])',
    'space = os.environ["PHASE6_SPACE"]',
    'with engine.begin() as db:',
    '    real_bars.pit_dataset(db, space, sessions=60)',
  ].join('\n')], {
    cwd: resolve(process.cwd(), '../backend'),
    env: {...process.env, PHASE6_SPACE: workspaceId},
    stdio: 'pipe',
  })

  await open(page, '/quant/datasets')
  await panel(page, 'dataset-create-panel').getByLabel('数据集名称', {exact: true}).fill('Phase6 archive dataset')
  await panel(page, 'dataset-create-panel').getByRole('button', {name: '创建数据集', exact: true}).click()
  await expect(rows(panel(page, 'datasets-panel')).filter({hasText: 'Phase6 archive dataset'})).toHaveCount(1)

  await open(page, '/quant/experiments?tab=new')
  await pick(page, '选择数据集', 'Phase6 archive dataset · PIT')
  await panel(page, 'training-form').getByRole('button', {name: '发起训练', exact: true}).click()
  await expect.poll(async () => {
    const response = await context.request.get('/api/v1/trainings')
    const items = (await response.json()).data.items as Array<{status: string; result?: {dataset?: {name?: string}; prediction_id?: string}}>
    return items.filter(row => row.status === 'succeeded' && row.result?.dataset?.name === 'Phase6 archive dataset').length
  }, {timeout: 180000}).toBeGreaterThan(0)

  const predictions = await api(page, 'GET', 'predictions')
  const prediction = (predictions.body.data.items as Array<{id: string; lineage?: {dataset_name?: string}}>)
    .find(item => item.lineage?.dataset_name === 'Phase6 archive dataset')
  expect(prediction).toBeTruthy()

  await open(page, '/quant/signals')
  await rows(panel(page, 'quant-predictions-panel')).filter({hasText: 'Phase6 archive dataset'}).getByRole('button', {name: '运行预测回测', exact: true}).click()
  await expect.poll(async () => {
    const runs = await api(page, 'GET', 'prediction-backtests')
    const items = runs.body.data.items as Array<{status: string; result?: {prediction_id?: string}}>
    return items.filter(row => row.status === 'succeeded' && row.result?.prediction_id === prediction!.id).length
  }, {timeout: 180000}).toBeGreaterThan(0)
  const datasets = await api(page, 'GET', 'datasets')
  const dataset = (datasets.body.data.items as Array<{id: string; name: string; config: {pit_dataset_id: string}}>)
    .find(item => item.name === 'Phase6 archive dataset')
  expect(dataset).toBeTruthy()
  const strategy = await api(page, 'POST', 'strategies', {
    name: 'Phase6 frozen ranks', kind: 'prediction_topk_dropout', prediction_id: prediction!.id, params: {topk: 2, n_drop: 1},
  }, randomUUID())
  expect(strategy.status).toBe(201)
  const rule = await api(page, 'POST', 'paper-rules', {
    name: 'Phase6 browser rule', fee_rate: '0.0003', minimum_fee: '5', participation: '0.2',
  }, randomUUID())
  expect(rule.status).toBe(201)
  const account = await api(page, 'POST', 'paper-accounts', {
    name: 'Phase6 browser paper', rule_id: rule.body.data.id, initial_cash: '200000',
    pit_dataset_id: dataset!.config.pit_dataset_id, mode: 'forward',
  }, randomUUID())
  expect(account.status).toBe(201)

  await open(page, '/quant/archives')
  await expect(panel(page, 'quant-review-rules')).toContainText('quant-review-v1')
  await expect(panel(page, 'quant-review-rules')).toContainText('待用户确认')
  await panel(page, 'archive-create-panel').getByLabel('研究假设', {exact: true}).fill('Phase6 真实样本外可追溯')
  await pick(page, '选择预测', /Phase6 archive dataset/)
  await panel(page, 'archive-create-panel').getByRole('button', {name: '建立档案', exact: true}).click()
  await expect(rows(panel(page, 'archives-panel')).filter({hasText: 'Phase6 真实样本外可追溯'})).toHaveCount(1)
  await rows(panel(page, 'archives-panel')).getByRole('button', {name: '查看证据链', exact: true}).click()
  await expect(panel(page, 'archive-trace-panel')).toContainText('hypothesis')
  await expect(panel(page, 'archive-trace-panel')).toContainText('dataset')
  await expect(panel(page, 'archive-trace-panel')).toContainText('backtest')
  await rows(panel(page, 'archives-panel')).getByRole('button', {name: '建立草稿', exact: true}).click()
  await expect(panel(page, 'reviews-panel')).toContainText('草稿')
  await panel(page, 'reviews-panel').getByRole('button', {name: '待评审', exact: true}).click()
  await expect(panel(page, 'reviews-panel')).toContainText('待评审')
  await panel(page, 'reviews-panel').getByRole('button', {name: '通过', exact: true}).click()
  await expect(panel(page, 'reviews-panel').locator('.ant-tag').filter({hasText: /^通过$/})).toHaveCount(1)
  await expect.poll(async () => {
    const reviews = await api(page, 'GET', 'quant-reviews')
    return (reviews.body.data.items as Array<{status: string}>).filter(item => item.status === 'passed').length
  }).toBeGreaterThan(0)
  await pick(page, '选择已通过评审', /[0-9a-f]{8}/)
  await pick(page, '选择冻结策略', 'Phase6 frozen ranks')
  await pick(page, '选择模拟账户', 'Phase6 browser paper')
  await panel(page, 'admission-panel').getByRole('button', {name: '确认准入', exact: true}).click()
  await expect(panel(page, 'admission-panel')).toContainText('已确认')
  await expect(panel(page, 'admission-panel')).toContainText('否')
  await panel(page, 'admission-panel').getByRole('button', {name: '暂停', exact: true}).click()
  await expect(panel(page, 'admission-panel')).toContainText('已暂停')
  await panel(page, 'admission-panel').getByRole('button', {name: '恢复', exact: true}).click()
  await expect(panel(page, 'admission-panel')).toContainText('已恢复')
  await panel(page, 'admission-panel').getByRole('button', {name: '撤销', exact: true}).click()
  await expect(panel(page, 'admission-panel')).toContainText('已撤销')
})

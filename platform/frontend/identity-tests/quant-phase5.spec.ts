import {expect, test} from '@playwright/test'
import {execFileSync} from 'node:child_process'
import {resolve} from 'node:path'
import {login, open, panel, rows, pick} from './helpers'

test('Phase 5 multi-benchmark metrics, robustness and sealed OOS', async ({page, context}) => {
  test.setTimeout(300000)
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
    'space = os.environ["PHASE5_SPACE"]',
    'with engine.begin() as db:',
    '    real_bars.pit_dataset(db, space, sessions=60)',
  ].join('\n')], {
    cwd: resolve(process.cwd(), '../backend'),
    env: {...process.env, PHASE5_SPACE: workspaceId},
    stdio: 'pipe',
  })

  await open(page, '/quant/datasets')
  await panel(page, 'dataset-create-panel').getByLabel('数据集名称', {exact: true}).fill('Phase5 eval dataset')
  await panel(page, 'dataset-create-panel').getByRole('button', {name: '创建数据集', exact: true}).click()
  const datasets = panel(page, 'datasets-panel')
  await expect(rows(datasets).filter({hasText: 'Phase5 eval dataset'})).toHaveCount(1)

  await open(page, '/quant/experiments?tab=new')
  await pick(page, '选择数据集', 'Phase5 eval dataset · PIT')
  await panel(page, 'training-form').getByRole('button', {name: '发起训练', exact: true}).click()
  await expect.poll(async () => {
    const response = await context.request.get('/api/v1/trainings')
    const items = (await response.json()).data.items as Array<{status: string; result?: {dataset?: {name?: string}}}>
    return items.filter(row => row.status === 'succeeded' && row.result?.dataset?.name === 'Phase5 eval dataset').length
  }, {timeout: 180000}).toBeGreaterThan(0)
  await open(page, '/quant/experiments')
  await expect(panel(page, 'trainings-panel')).toContainText('Phase5 eval dataset')
  await panel(page, 'trainings-panel').getByText('查看结果', {exact: true}).first().click()
  const training = panel(page, 'training-result')
  await expect(training).toContainText('防过拟合封存')
  await expect(training).toContainText('最终样本外已封存')

  await open(page, '/quant/signals')
  const predictions = panel(page, 'quant-predictions-panel')
  await rows(predictions).filter({hasText: 'Phase5 eval dataset'}).getByRole('button', {name: '运行预测回测', exact: true}).click()
  const runs = panel(page, 'prediction-runs-panel')
  await expect(runs.getByText('查看预测回测报告', {exact: true}).first()).toBeVisible({timeout: 180000})
  await runs.getByText('查看预测回测报告', {exact: true}).first().click()
  const report = panel(page, 'prediction-report-panel')
  await expect(report).toContainText('多基准对照')
  await expect(report).toContainText('沪深300')
  await expect(report).toContainText('中证500')
  await expect(report).toContainText('中证1000')
  await expect(report).toContainText('上证指数')
  await expect(report).toContainText('超额收益')
  await expect(report).toContainText('信息比率')
  await expect(report).toContainText('跟踪误差')
  await expect(report).toContainText('稳健性试验')
})

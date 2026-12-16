import { expect, type Page } from '@playwright/test'

/** 通过正式版登录页登录，并等待外壳就绪。 */
export async function login(page: Page, user: string) {
  await page.goto('/')
  await page.getByLabel('账号').fill(user)
  await page.getByLabel('密码', { exact: true }).fill(process.env.QUANTAI_TEST_PASSWORD!)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.locator('[data-testid="current-user"]')).toBeVisible()
}

/** 按 HashRouter 路由打开正式版页面。 */
export async function open(page: Page, route: string) {
  await page.goto('/#' + route)
  await expect(page.locator('[data-testid="page-content"]')).toBeVisible()
}

/** 切换壳层语言（中 / EN）。 */
export async function locale(page: Page, lang: '中' | 'EN') {
  await page.locator('[data-testid="switch-locale"]').getByText(lang, { exact: true }).click()
}

/** 当前路由页面主容器（避免命中壳层/弹层）。 */
export function main(page: Page) {
  return page.locator('[data-testid="page-content"]')
}

/** 面板（按 data-testid）。 */
export function panel(page: Page, testId: string) {
  return page.locator(`[data-testid="${testId}"]`)
}

/** AntD 表格数据行（限定在容器内）。 */
export function rows(scope: ReturnType<Page['locator']>) {
  return scope.locator('.ant-table-tbody tr.ant-table-row')
}

/** 读取本地上传的下载内容为 JSON。 */
export async function downloadJson(download: import('@playwright/test').Download) {
  const stream = await download.createReadStream()
  const chunks: Buffer[] = []
  for await (const chunk of stream!) chunks.push(Buffer.from(chunk))
  return JSON.parse(Buffer.concat(chunks).toString())
}

/** 选择 AntD Select 下拉项（按 aria-label 定位，选项按全文匹配）。 */
export async function pick(page: Page, label: string, text: string | RegExp) {
  await page.locator(`div.ant-select[aria-label=${JSON.stringify(label)}]`).first().click()
  const re =
    typeof text === 'string'
      ? new RegExp('^\\s*' + text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*$')
      : text
  await page
    .locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')
    .filter({ hasText: re })
    .first()
    .click()
}

/** 当前输入值（AntD Select 选中项文案）。 */
export async function pickText(page: Page, label: string) {
  const box = page.locator(`div.ant-select[aria-label=${JSON.stringify(label)}]`).first()
  return (await box.locator('.ant-select-selection-item').first().innerText()).trim()
}

import { defineConfig } from '@playwright/test'
import { resolve } from 'node:path'

export default defineConfig({
  testDir: './identity-tests',
  outputDir: process.env.QUANTAI_RELEASE_URL && process.env.QUANTAI_ARTIFACT_ROOT
    ? resolve(process.env.QUANTAI_ARTIFACT_ROOT, 'playwright')
    : 'test-results',
  // The isolated stage harness has one solo Celery consumer. Keep files serial
  // so existing timing checks do not queue behind unrelated training workloads.
  workers: 1,
  timeout: 240000,
  expect: { timeout: 30000 },
  use: { baseURL: process.env.QUANTAI_RELEASE_URL || 'https://127.0.0.1:5191', ignoreHTTPSErrors: true, trace:'retain-on-failure', screenshot:'only-on-failure', launchOptions: { args: ['--headless=new'] } },
  webServer: process.env.QUANTAI_RELEASE_URL ? undefined : [
    { command: '"../.tmp/m1/Scripts/python.exe" -m uvicorn app:app --app-dir ../backend --port 8191 --no-proxy-headers',
      url: 'http://127.0.0.1:8191/api/v1/auth/csrf' },
    { command: 'npm run dev -- --port 5191', url: 'https://127.0.0.1:5191/', ignoreHTTPSErrors: true },
  ],
})

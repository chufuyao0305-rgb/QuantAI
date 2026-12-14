import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './identity-tests',
  timeout: 240000,
  expect: { timeout: 30000 },
  use: { baseURL: 'https://127.0.0.1:5191', ignoreHTTPSErrors: true, launchOptions: { args: ['--headless=new'] } },
  webServer: [
    { command: '".tmp/m1/Scripts/python.exe" -m uvicorn app:app --app-dir backend --port 8191 --no-proxy-headers',
      url: 'http://127.0.0.1:8191/api/v1/auth/csrf' },
    { command: 'npm run dev -- --port 5191', url: 'https://127.0.0.1:5191/workspace.html', ignoreHTTPSErrors: true },
  ],
})

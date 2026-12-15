import { defineConfig } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'

const python = process.env.APPLY_E2E_PYTHON || (process.platform === 'win32'
  ? resolve('..', '.venv', 'Scripts', 'python.exe') : 'python')
process.env.PLAYWRIGHT_BROWSERS_PATH ||= resolve('.browsers')
if (process.platform === 'win32') {
  const scratch = resolve('.browsers', 'tmp')
  mkdirSync(scratch, {recursive: true})
  process.env.TEMP = scratch
  process.env.TMP = scratch
}

export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 60000,
  use: {
    baseURL: 'http://127.0.0.1:8199',
    viewport: { width: 1440, height: 1000 },
    trace: 'retain-on-failure',
    video: { mode: process.env.CAPTURE_DEMO ? 'on' : 'retain-on-failure', size: {width: 1152, height: 800} },
    launchOptions: { slowMo: process.env.CAPTURE_DEMO ? 170 : 0 },
  },
  webServer: {
    command: `"${python}" -m backend.tests.e2e_server`,
    cwd: resolve('..'),
    url: 'http://127.0.0.1:8199/ready',
    timeout: 45000,
    reuseExistingServer: false,
  },
})

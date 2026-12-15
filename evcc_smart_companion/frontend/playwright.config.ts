import { randomUUID } from 'node:crypto'
import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const suffix = process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python'
const python = fileURLToPath(new URL('../.venv/' + suffix, import.meta.url))
const shutdown = process.env.EVCCSC_TEST_SHUTDOWN ?? randomUUID()
process.env.EVCCSC_TEST_SHUTDOWN = shutdown

export default defineConfig({
  testDir: './e2e',
  globalTeardown: './e2e/shutdown.ts',
  workers: 1,
  use: {
    baseURL: 'http://127.0.0.1:8099',
    launchOptions: { executablePath: process.env.EVCCSC_CHROMIUM },
    trace: 'retain-on-failure',
  },
  webServer: {
    command: '"' + python + '" -m tests.dev_stack',
    url: 'http://127.0.0.1:8099/health',
    cwd: fileURLToPath(new URL('../', import.meta.url)),
    env: { EVCCSC_TEST_SHUTDOWN: shutdown },
    timeout: 45_000,
  },
})

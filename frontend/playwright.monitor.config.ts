import { defineConfig } from '@playwright/test'
import reads from './playwright.reads.config'
export default defineConfig({ ...reads, testMatch: /device-monitor\.spec\.ts/ })

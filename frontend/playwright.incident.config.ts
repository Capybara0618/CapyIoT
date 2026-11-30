import { defineConfig } from '@playwright/test'
import reads from './playwright.reads.config'
export default defineConfig({ ...reads, testMatch: /incident-detail\.spec\.ts/ })

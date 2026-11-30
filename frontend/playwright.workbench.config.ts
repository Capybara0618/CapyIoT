import { defineConfig } from '@playwright/test'
import reads from './playwright.reads.config'
export default defineConfig({ ...reads, testMatch: /supervisor-workbench\.spec\.ts/ })

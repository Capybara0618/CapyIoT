import { defineConfig } from '@playwright/test'
import reads from './playwright.reads.config'

// Every request is intercepted by these fixtures; no live business writes or model calls.
export default defineConfig({
  ...reads,
  testMatch:
    /(device-monitor|supervisor-workbench|supervisor-filters|incident-detail|role-experience|microservices-feedback)\.spec\.ts/,
})

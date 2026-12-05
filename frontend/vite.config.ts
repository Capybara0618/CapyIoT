import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/api': { target: process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:8080' },
      '/live': { target: process.env.MEDIA_PROXY_TARGET ?? 'http://127.0.0.1:8088' },
    },
  },
})

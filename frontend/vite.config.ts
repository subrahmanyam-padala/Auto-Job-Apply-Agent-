import { defineConfig } from 'vite'

const backend = process.env.APPLY_API_ORIGIN || 'http://127.0.0.1:8000'

export default defineConfig({
  esbuild: { jsx: 'automatic' },
  server: { proxy: { '/api': backend } },
  preview: { proxy: { '/api': backend } },
})

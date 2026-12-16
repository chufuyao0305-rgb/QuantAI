import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    fs: { deny: ['.env', '.env.*', '*.{crt,pem}', '**/.git/**', '**/.tmp/**', '**/backend/**'] },
    https: process.env.QA_DEV_CERT ? { cert: process.env.QA_DEV_CERT, key: process.env.QA_DEV_KEY } : undefined,
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: { '/api/v1': 'http://127.0.0.1:8191' },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      input: { workspace: 'index.html', prototype: 'prototype.html', legacyWorkspace: 'workspace.html' },
      output: {
        // 图表与组件库体积大，拆包避免单个 chunk 过大（不改变产物行为）
        manualChunks: {
          echarts: ['echarts'],
          antd: ['antd', '@ant-design/icons'],
          charts: ['lightweight-charts'],
        },
      },
    },
  },
})

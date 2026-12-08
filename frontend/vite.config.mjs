// Vite 配置（纯 JS，避免沙箱内 esbuild 无法 spawn 的问题）
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        // 批量简历导入逐份调 LLM/MinerU，单批最多约 20 份，放宽代理超时避免中途断开
        timeout: 900_000,
        proxyTimeout: 900_000,
      },
    },
  },
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 1600,
  },
})

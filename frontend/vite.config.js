import { realpathSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

function needsSymlinkPreservation() {
  if (process.platform !== 'win32') return false
  try {
    realpathSync.native(fileURLToPath(new URL('.', import.meta.url)))
    return false
  } catch (error) {
    if (error.code !== 'EPERM' && error.code !== 'EACCES') throw error
    return true
  }
}

export default defineConfig({
  plugins: [vue()],
  // 部分 Windows 受限环境允许读写项目，但无法查询文件的最终路径。
  resolve: { preserveSymlinks: needsSymlinkPreservation() },
  build: {
    // 保留上一版带哈希的资源，已打开的标签页仍会按原地址加载各功能模块。
    emptyOutDir: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('/node_modules/@vue/') || id.includes('/node_modules/vue-router/')) return 'vue-vendor'
        },
      },
    },
  },
  server: {
    proxy: { '/api': { target: process.env.HEJIAN_API_PROXY_TARGET || 'http://127.0.0.1:8000', ws: true } },
  },
})


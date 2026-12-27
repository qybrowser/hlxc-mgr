import vue from '@vitejs/plugin-vue'
import { resolve } from 'node:path'
import { defineConfig } from 'vite'

// Two separate front ends: the admin console (server/ui) and the desktop client (client/ui).
// They share business components from shared/ui but each owns its shell, navigation and styles.
export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: 'dist/ui',
    rollupOptions: {
      input: {
        server: resolve(__dirname, 'server/ui/index.html'),
        client: resolve(__dirname, 'client/ui/index.html'),
      },
    },
  },
})

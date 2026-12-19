import { defineConfig } from 'vite';
export default defineConfig({
  server: { proxy: { '/api': 'http://127.0.0.1:8783' } },
  build: { target: 'es2022', sourcemap: false, chunkSizeWarningLimit: 1200 },
});

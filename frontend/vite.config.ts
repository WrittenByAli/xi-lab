import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

// VITE_BASE: the URL path the build is served under. Default "/" (nginx,
// docker compose, Playwright). The Hugging Face Space build sets "/app/",
// since the agentic site owns the root there (deploy/hf-space/Dockerfile).
const base = process.env.VITE_BASE || '/'

export default defineConfig({
  base: base.endsWith('/') ? base : `${base}/`,
  plugins: [tailwindcss(), react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})

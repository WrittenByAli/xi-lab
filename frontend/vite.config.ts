import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig, type Plugin } from 'vite'

// VITE_BASE: the URL path the build is served under. Default "/" (nginx,
// docker compose, Playwright). The Hugging Face Space build sets "/app/",
// since the agentic site owns the root there (deploy/hf-space/Dockerfile).
const base = process.env.VITE_BASE || '/'

/**
 * Two changes to the built index.html, for a short first visit.
 * - The stylesheet moves from the head to just below the loading screen: a browser draws
 *   nothing until the head's stylesheets are in.
 * - The 3D scene takes longest to get ready, so the page starts its thread at once, and
 *   StadiumBackdrop takes it over (window.xiScene). Only where the scene will be shown.
 */
function quickStart(): Plugin {
  let root = '/'
  return {
    name: 'xi-lab:quick-start',
    apply: 'build',
    enforce: 'post',
    configResolved(config) {
      root = config.base
    },
    generateBundle: {
      order: 'post',
      handler(_, bundle) {
        const page = bundle['index.html']
        const worker = Object.keys(bundle).find((name) => /stadium\.worker-[\w-]+\.js$/.test(name))
        if (page?.type !== 'asset' || !worker) this.error('quick-start: no index.html or no scene worker in the build')
        const sheets: string[] = []
        const start = `<script>
      if (document.documentElement.matches('.loading[data-theme=dark]') && window.OffscreenCanvas) try {
        window.xiScene = new Worker('${root}${worker}', { type: 'module' })
        window.xiScene.onerror = function () { window.xiScene = null }
      } catch (e) {}
    </script>`
        const html = String(page.source).replace(/\n\s*<link rel="stylesheet"[^>]*href="[^"]*\/assets\/[^>]*>/g, (link) => {
          sheets.push(link.trim())
          return ''
        })
        const at = '<div id="root">'
        if (!sheets.length || !html.includes(at)) this.error('quick-start: index.html is not as expected')
        page.source = html.replace('</head>', `  ${start}\n  </head>`).replace(at, `${sheets.join('\n    ')}\n    ${at}`)
      },
    },
  }
}

export default defineConfig({
  base: base.endsWith('/') ? base : `${base}/`,
  plugins: [tailwindcss(), react(), quickStart()],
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

// Builds the 3D scene for the Selection Room, which has no build step of its own:
//   npm run build:scene
// src/scene/stadium.ts and the parts of three.js it uses become one file,
// ../agentic/scene/stadium.js, served from the site itself. Run it after changing the
// scene and commit the result.
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'

const here = (p) => fileURLToPath(new URL(p, import.meta.url))
await build({
  configFile: false,
  publicDir: false,
  logLevel: 'warn',
  build: {
    outDir: here('../../agentic/scene'),
    emptyOutDir: false,
    target: 'es2022',
    minify: true,
    lib: { entry: here('../src/scene/stadium.ts'), formats: ['es'], fileName: () => 'stadium.js' },
  },
})
const out = here('../../agentic/scene/stadium.js')
const three = JSON.parse(readFileSync(here('../node_modules/three/package.json'), 'utf8')).version
const banner = `/*! Built from frontend/src/scene/stadium.ts (npm run build:scene). Includes three.js ${three}, MIT licence: LICENSE-three.txt */\n`
writeFileSync(out, banner + readFileSync(out, 'utf8'))
writeFileSync(here('../../agentic/scene/LICENSE-three.txt'), readFileSync(here('../node_modules/three/LICENSE'), 'utf8'))
console.log(`agentic/scene/stadium.js: ${Math.round(readFileSync(out).length / 1024)} KB`)

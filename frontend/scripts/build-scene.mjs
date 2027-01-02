// Builds the 3D scene for the Selection Room, which has no build step of its own:
//   npm run build:scene
// src/scene/stadium.ts and the parts of three.js it uses become one file,
// ../agentic/scene/stadium.js, which both the scene's worker and the page can start from
// (stadium.room.ts). The page's side of it, src/scene/client.ts, becomes client.js. Both are
// served from the site itself. Run this after changing either and commit the result.
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { build } from 'vite'

const here = (p) => fileURLToPath(new URL(p, import.meta.url))
const bundle = (entry, name, minify) => build({
  configFile: false,
  publicDir: false,
  logLevel: 'warn',
  build: {
    outDir: here('../../agentic/scene'),
    emptyOutDir: false,
    target: 'es2022',
    minify,
    lib: { entry: here(`../src/scene/${entry}.ts`), formats: ['es'], fileName: () => `${name}.js` },
  },
})
await bundle('stadium.room', 'stadium', true)
await bundle('client', 'client', false)
const out = here('../../agentic/scene/stadium.js')
const three = JSON.parse(readFileSync(here('../node_modules/three/package.json'), 'utf8')).version
const banner = `/*! Built from frontend/src/scene/stadium.ts (npm run build:scene). Includes three.js ${three}, MIT licence: LICENSE-three.txt */\n`
writeFileSync(out, banner + readFileSync(out, 'utf8'))
const client = here('../../agentic/scene/client.js')
writeFileSync(client, `// Built from frontend/src/scene/client.ts (npm run build:scene). Do not edit.\n${readFileSync(client, 'utf8')}`)
writeFileSync(here('../../agentic/scene/LICENSE-three.txt'), readFileSync(here('../node_modules/three/LICENSE'), 'utf8'))
console.log(`agentic/scene/stadium.js: ${Math.round(readFileSync(out).length / 1024)} KB`)

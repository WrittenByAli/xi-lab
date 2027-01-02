/*
 * The scene as the Selection Room loads it, built into one file (scripts/build-scene.mjs).
 * A worker started with that file serves the scene at once, with no second request; a page
 * that cannot draw from a worker imports createStadium from it.
 */
import { serveStadium } from './stadium'

export { createStadium } from './stadium'

if ('WorkerGlobalScope' in globalThis) serveStadium()

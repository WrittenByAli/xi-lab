import { useEffect, useRef } from 'react'
import { openStadium, perFrame, type Backdrop } from '../../scene/client'
import type { ViewName } from '../../scene/stadium'

/** Where the camera stands for each page. */
const VIEW_BY_PATH: Record<string, ViewName> = {
  '/': 'hero',
  '/squad': 'room',
  '/simulate': 'side',
  '/players': 'meeting',
  '/compare': 'limits',
  '/results': 'network',
}

/** On the overview the camera moves on as the page scrolls. */
const TOUR: ViewName[] = ['hero', 'side', 'limits', 'network']

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** Automated browsers (tests, screenshots) get still frames, unless ?motion=1 asks for more. */
const automated = () => navigator.webdriver && new URLSearchParams(window.location.search).get('motion') !== '1'

/** What index.html has started: the loading screen, and the scene's thread (vite.config.ts). */
const page = window as { xiLoader?: { step: (name: string) => void; done: () => void }; xiScene?: Worker | null }
const loader = () => page.xiLoader

/** The scene's thread: the one index.html started, or a new one when there is none. */
function thread(): Worker {
  const early = page.xiScene
  page.xiScene = null
  return early ?? new Worker(new URL('../../scene/stadium.worker.ts', import.meta.url), { type: 'module' })
}

/**
 * The 3D stadium behind the app (src/scene/stadium.ts), in the dark theme. It is
 * decoration: hidden from assistive technology, still under reduced motion, and simply
 * absent without WebGL. It runs in a worker, so drawing it does not hold up the page, and the
 * loading screen stays until it is ready.
 */
export default function StadiumBackdrop({ path, dark }: { path: string; dark: boolean }) {
  const host = useRef<HTMLDivElement>(null)
  const scene = useRef<Backdrop | null>(null)
  const at = useRef(path)
  const veilRef = useRef<(away: number) => void>(() => {})

  useEffect(() => {
    if (!dark || !host.current) {
      loader()?.done()
      return
    }
    const box = host.current
    let gone = false
    let room = 0
    let veil = -1
    const cover = (away: number) => {
      if (away === veil) return
      veil = away
      box.style.setProperty('--away', String(away))
      scene.current?.veil(away)
    }
    veilRef.current = cover
    cover(at.current === '/' && window.scrollY < 40 ? 0 : 1)

    const tour = () => {
      if (!scene.current || at.current !== '/') return
      const t = room > 0 ? Math.min(0.999, window.scrollY / room) * (TOUR.length - 1) : 0
      const i = Math.floor(t)
      scene.current.blend(TOUR[i], TOUR[i + 1], t - i)
      cover(Math.round(Math.min(1, window.scrollY / (window.innerHeight * 0.7)) * 100) / 100)
    }
    const scrolled = perFrame(tour)
    const move = perFrame((e: PointerEvent) => scene.current?.pointer((e.clientX / window.innerWidth) * 2 - 1, (e.clientY / window.innerHeight) * 2 - 1))
    const resize = perFrame(() => scene.current?.resize())
    // The page's height, read when it changes rather than on every scroll.
    const sizes = new ResizeObserver(() => {
      room = document.documentElement.scrollHeight - window.innerHeight
      tour()
    })
    sizes.observe(document.body)
    const lower = () => {
      scene.current?.dispose()
      scene.current = null
      document.documentElement.classList.remove('has-stage')
    }

    const timer = window.setTimeout(async () => {
      try {
        const stadium = await openStadium(box, {
          worker: thread,
          scene: () => import('../../scene/stadium'),
          onStep: (step) => loader()?.step(step),
          motion: reduced() ? 'fixed' : automated() ? 'step' : 'full',
          view: VIEW_BY_PATH[at.current] ?? 'side',
          onFail: lower,
        })
        if (gone) {
          stadium.dispose()
          return
        }
        scene.current = stadium
        document.documentElement.classList.add('has-stage')
        stadium.setView(VIEW_BY_PATH[at.current] ?? 'side')
        stadium.veil(Math.max(0, veil))
        stadium.start()
        tour()
      } catch {
        if (!gone) lower()
      }
      loader()?.done()
    })
    window.addEventListener('scroll', scrolled, { passive: true })
    window.addEventListener('pointermove', move, { passive: true })
    window.addEventListener('resize', resize)
    return () => {
      gone = true
      window.clearTimeout(timer)
      sizes.disconnect()
      window.removeEventListener('scroll', scrolled)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('resize', resize)
      lower()
    }
  }, [dark])

  useEffect(() => {
    at.current = path
    veilRef.current(path === '/' && window.scrollY < 40 ? 0 : 1)
    scene.current?.setView(VIEW_BY_PATH[path] ?? 'side')
  }, [path])

  return <div ref={host} className="stage" aria-hidden="true" />
}

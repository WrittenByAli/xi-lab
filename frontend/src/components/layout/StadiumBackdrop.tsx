import { useEffect, useRef } from 'react'
import type { Stadium, ViewName } from '../../scene/stadium'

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

/**
 * The 3D stadium behind the app (src/scene/stadium.ts), in the dark theme. It is
 * decoration: hidden from assistive technology, still under reduced motion, and simply
 * absent without WebGL. The scene's code loads after the page, in its own chunk.
 */
export default function StadiumBackdrop({ path, dark }: { path: string; dark: boolean }) {
  const host = useRef<HTMLDivElement>(null)
  const scene = useRef<Stadium | null>(null)
  const at = useRef(path)

  useEffect(() => {
    if (!dark || !host.current) return
    const box = host.current
    const canvas = document.createElement('canvas')
    let gone = false

    const tour = () => {
      if (!scene.current || at.current !== '/') return
      const room = document.documentElement.scrollHeight - window.innerHeight
      const t = room > 0 ? Math.min(0.999, window.scrollY / room) * (TOUR.length - 1) : 0
      const i = Math.floor(t)
      scene.current.blend(TOUR[i], TOUR[i + 1], t - i)
      box.style.setProperty('--away', String(Math.min(1, window.scrollY / (window.innerHeight * 0.7))))
    }
    const move = (e: PointerEvent) => scene.current?.pointer((e.clientX / window.innerWidth) * 2 - 1, (e.clientY / window.innerHeight) * 2 - 1)
    const resize = () => {
      scene.current?.resize()
      tour()
    }
    const lower = () => {
      scene.current = null
      document.documentElement.classList.remove('has-stage')
      canvas.remove()
    }

    const timer = window.setTimeout(async () => {
      try {
        const { createStadium } = await import('../../scene/stadium')
        if (gone) return
        box.prepend(canvas)
        scene.current = createStadium(canvas, {
          motion: reduced() ? 'fixed' : automated() ? 'step' : 'full',
          view: VIEW_BY_PATH[at.current] ?? 'side',
          onFail: lower,
        })
        document.documentElement.classList.add('has-stage')
        tour()
      } catch {
        lower()
      }
    }, 250)
    window.addEventListener('scroll', tour, { passive: true })
    window.addEventListener('pointermove', move, { passive: true })
    window.addEventListener('resize', resize)
    return () => {
      gone = true
      window.clearTimeout(timer)
      window.removeEventListener('scroll', tour)
      window.removeEventListener('pointermove', move)
      window.removeEventListener('resize', resize)
      scene.current?.dispose()
      lower()
    }
  }, [dark])

  useEffect(() => {
    at.current = path
    host.current?.style.setProperty('--away', path === '/' && window.scrollY < 40 ? '0' : '1')
    scene.current?.setView(VIEW_BY_PATH[path] ?? 'side')
  }, [path])

  return <div ref={host} className="stage" aria-hidden="true" />
}

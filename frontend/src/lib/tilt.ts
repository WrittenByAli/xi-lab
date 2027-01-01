/**
 * Elements marked data-tilt lean towards the pointer, with a light under it (index.css).
 * One listener serves the whole page. Off for touch and under reduced motion.
 */
import { perFrame } from '../scene/client'

export function installTilt(): () => void {
  const fine = window.matchMedia('(hover: hover) and (pointer: fine)').matches
  if (!fine || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return () => {}
  let leaning: HTMLElement | null = null
  const move = perFrame((e: PointerEvent) => {
    const card = (e.target as Element | null)?.closest?.<HTMLElement>('[data-tilt]') ?? null
    if (leaning && leaning !== card) leaning.classList.remove('is-leaning')
    leaning = card
    if (!card) return
    const r = card.getBoundingClientRect()
    const x = (e.clientX - r.left) / r.width
    const y = (e.clientY - r.top) / r.height
    card.classList.add('is-leaning')
    card.style.setProperty('--ry', `${(x - 0.5) * 12}deg`)
    card.style.setProperty('--rx', `${(0.5 - y) * 10}deg`)
    card.style.setProperty('--mx', `${x * 100}%`)
    card.style.setProperty('--my', `${y * 100}%`)
  })
  document.addEventListener('pointermove', move, { passive: true })
  return () => document.removeEventListener('pointermove', move)
}

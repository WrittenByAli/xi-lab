import { Suspense, useEffect, useState } from 'react'
import { NavLink, useLocation, useOutlet } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { useIsFetching } from '@tanstack/react-query'
import { Menu, Moon, Sun, X } from 'lucide-react'
import clsx from 'clsx'
import { useGender, type Gender } from '../../lib/genderContext'
import { useTheme, type Theme } from '../../lib/theme'
import { installTilt } from '../../lib/tilt'
import Segmented from '../ui/Segmented'
import Skeleton from '../ui/Skeleton'
import { EASE } from '../ui/motion'
import ErrorBoundary from './ErrorBoundary'
import StadiumBackdrop from './StadiumBackdrop'

export const NAV = [
  { to: '/', label: 'Overview', index: '01' },
  { to: '/squad', label: 'XI Builder', index: '02' },
  { to: '/simulate', label: 'Match Simulator', index: '03' },
  { to: '/players', label: 'Players', index: '04' },
  { to: '/compare', label: 'Compare', index: '05' },
  { to: '/results', label: 'Results & Live', index: '06' },
] as const

const GENDER_OPTIONS = [
  { value: 'male', label: "Men's" },
  { value: 'female', label: "Women's" },
] as const satisfies readonly { value: Gender; label: string }[]

function Wordmark() {
  return (
    <NavLink to="/" className="group flex items-baseline gap-2.5 shrink-0">
      <span className="font-display text-[26px] leading-none text-ink">
        XI<span className="text-oxblood">·</span>Lab
      </span>
      <span className="sr-only">overview</span>
      <span className="hidden xl:inline eyebrow text-[10px]">Cricket selection engine</span>
    </NavLink>
  )
}

function DesktopNav() {
  const { pathname } = useLocation()
  return (
    <nav aria-label="Main" className="hidden lg:flex items-stretch h-full">
      {NAV.map(({ to, label }) => {
        const active = to === '/' ? pathname === '/' : pathname.startsWith(to)
        return (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            className={clsx(
              'relative flex items-center px-3 xl:px-4 text-[13px] font-medium transition-colors duration-150',
              active ? 'text-ink' : 'text-ink-3 hover:text-ink',
            )}
          >
            {label}
            {active && (
              <motion.span
                layoutId="nav-indicator"
                className="absolute left-3 right-3 xl:left-4 xl:right-4 -bottom-px h-[2px] bg-oxblood"
                transition={{ type: 'spring', stiffness: 420, damping: 36 }}
              />
            )}
          </NavLink>
        )
      })}
    </nav>
  )
}

function MobileNav({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { gender, setGender } = useGender()
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="lg:hidden fixed inset-x-0 top-16 bottom-0 z-40 bg-paper"
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ duration: 0.25, ease: EASE }}
        >
          <nav aria-label="Main" className="px-5 py-6">
            {NAV.map(({ to, label, index }, i) => (
              <motion.div
                key={to}
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: 0.03 * i, duration: 0.3, ease: EASE }}
              >
                <NavLink
                  to={to}
                  end={to === '/'}
                  onClick={onClose}
                  className={({ isActive }) =>
                    clsx(
                      'flex items-baseline gap-4 py-3.5 border-b border-rule',
                      isActive ? 'text-oxblood' : 'text-ink',
                    )
                  }
                >
                  <span className="stat text-[11px] text-ink-4">{index}</span>
                  <span className="font-display text-[28px] leading-none">{label}</span>
                </NavLink>
              </motion.div>
            ))}
            <div className="mt-8">
              <div className="eyebrow mb-2">Competition</div>
              <Segmented options={GENDER_OPTIONS} value={gender} onChange={setGender} label="Men's or women's cricket" />
            </div>
          </nav>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

function PageFallback() {
  return (
    // At least a screen tall, so the footer starts below the fold while a page's code loads
    // and does not jump down when it arrives (the app's main layout shift).
    <div className="min-h-[100svh] space-y-4 py-12">
      <Skeleton className="h-4 w-32" />
      <Skeleton className="h-12 w-2/3" />
      <Skeleton className="h-64 w-full" />
    </div>
  )
}

function ThemeToggle({ theme, setTheme }: { theme: Theme; setTheme: (t: Theme) => void }) {
  const dark = theme === 'dark'
  return (
    <button
      type="button"
      onClick={() => setTheme(dark ? 'light' : 'dark')}
      className="rounded-[3px] border border-rule p-2 text-ink-2 transition-colors hover:border-ink-3 hover:text-ink cursor-pointer"
      aria-label={dark ? 'Switch to the light ivory theme' : 'Switch to the dark theme'}
      title={dark ? 'Light theme' : 'Dark theme'}
    >
      {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </button>
  )
}

/** Thin line under the header while any query is loading. */
function FetchProgress() {
  const fetching = useIsFetching()
  return (
    <AnimatePresence>
      {fetching > 0 && (
        <motion.div
          className="pointer-events-none absolute inset-x-0 -bottom-px h-[2px] overflow-hidden"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0, transition: { duration: 0.4 } }}
          role="progressbar"
          aria-label="Loading data"
        >
          <div className="progress-slide h-full w-1/2 bg-oxblood" />
        </motion.div>
      )}
    </AnimatePresence>
  )
}

export default function Shell() {
  const { gender, setGender } = useGender()
  const [theme, setTheme] = useTheme()
  const location = useLocation()
  const outlet = useOutlet()
  const [menuOpen, setMenuOpen] = useState(false)
  const [scrolled, setScrolled] = useState(false)

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => installTilt(), [])

  useEffect(() => {
    setMenuOpen(false)
    window.scrollTo({ top: 0 })
  }, [location.pathname])

  return (
    <div className="shell min-h-screen flex flex-col bg-paper text-ink">
      <StadiumBackdrop path={location.pathname} dark={theme === 'dark'} />
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-[60] focus:bg-ink focus:text-paper focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <header
        className={clsx(
          'sticky top-0 z-50 h-16 border-b transition-[background-color,box-shadow,border-color] duration-300',
          scrolled ? 'border-rule bg-paper/95 shadow-[0_10px_30px_-18px_rgba(0,0,0,0.55)]' : 'border-transparent bg-paper',
        )}
      >
        <FetchProgress />
        <div className="mx-auto flex h-full max-w-[1400px] items-center justify-between gap-6 px-5 sm:px-8">
          <Wordmark />
          <DesktopNav />
          <div className="flex items-center gap-2 sm:gap-3">
            <ThemeToggle theme={theme} setTheme={setTheme} />
            <div className="hidden lg:block">
              <Segmented
                size="sm"
                options={GENDER_OPTIONS}
                value={gender}
                onChange={setGender}
                label="Men's or women's cricket"
              />
            </div>
            <button
              type="button"
              className="lg:hidden -mr-2 p-2 text-ink cursor-pointer"
              aria-label={menuOpen ? 'Close menu' : 'Open menu'}
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((o) => !o)}
            >
              {menuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
          </div>
        </div>
      </header>
      <MobileNav open={menuOpen} onClose={() => setMenuOpen(false)} />

      <main id="main" className="flex-1">
        <div className="mx-auto max-w-[1400px] px-5 sm:px-8">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={location.pathname}
              // The page turns up out of the ground and tips away when it leaves.
              style={{ transformOrigin: '50% 0%', transformPerspective: 1400 }}
              initial={{ opacity: 0, y: 34, rotateX: 7 }}
              animate={{ opacity: 1, y: 0, rotateX: 0 }}
              exit={{ opacity: 0, y: -14, rotateX: -4, transition: { duration: 0.2 } }}
              transition={{ duration: 0.6, ease: EASE }}
            >
              <ErrorBoundary key={location.pathname}>
                <Suspense fallback={<PageFallback />}>{outlet}</Suspense>
              </ErrorBoundary>
            </motion.div>
          </AnimatePresence>
        </div>
      </main>

      <footer className="mt-16 border-t border-rule">
        <div className="mx-auto flex max-w-[1400px] flex-col gap-2 px-5 py-6 text-[12px] text-ink-3 sm:flex-row sm:items-center sm:justify-between sm:px-8">
          <span>
            Ball-by-ball data from{' '}
            <a className="underline decoration-rule-strong underline-offset-2 hover:text-ink" href="https://cricsheet.org" target="_blank" rel="noreferrer">
              Cricsheet
            </a>{' '}
            (ODC-BY). Model estimates, not betting advice.
          </span>
          <span className="stat">XI-Lab</span>
        </div>
      </footer>
    </div>
  )
}

import { lazy } from 'react'
import { BrowserRouter, Routes, Route } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MotionConfig } from 'framer-motion'
import Shell from './components/layout/Shell'
import { GenderProvider } from './lib/genderContext'

const Dashboard = lazy(() => import('./pages/Dashboard'))
const SquadBuilder = lazy(() => import('./pages/SquadBuilder'))
const Simulator = lazy(() => import('./pages/Simulator'))
const Players = lazy(() => import('./pages/Players'))
const Results = lazy(() => import('./pages/Results'))
const Compare = lazy(() => import('./pages/Compare'))
const NotFound = lazy(() => import('./pages/NotFound'))

// The build's base path ("/" or e.g. "/app/", from VITE_BASE at build time)
// without the trailing slash, as React Router expects.
const basename = import.meta.env.BASE_URL.replace(/\/+$/, '') || '/'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      // One retry for network trouble and 5xx; a 4xx (no data for this
      // format, unknown player) will not change on a second try.
      retry: (count, err) => count < 1 && !/^4\d\d:/.test(err instanceof Error ? err.message : ''),
    },
  },
})

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <GenderProvider>
        {/* Honour the OS "reduce motion" setting across every animation. */}
        <MotionConfig reducedMotion="user">
          <BrowserRouter basename={basename}>
            <Routes>
              <Route element={<Shell />}>
                <Route index element={<Dashboard />} />
                <Route path="squad" element={<SquadBuilder />} />
                <Route path="simulate" element={<Simulator />} />
                <Route path="players" element={<Players />} />
                <Route path="compare" element={<Compare />} />
                <Route path="results" element={<Results />} />
                <Route path="*" element={<NotFound />} />
              </Route>
            </Routes>
          </BrowserRouter>
        </MotionConfig>
      </GenderProvider>
    </QueryClientProvider>
  )
}

import { useEffect, useState } from 'react'

export type Theme = 'dark' | 'light'
const KEY = 'xilab_theme'

function current(): Theme {
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'
}

/** Dark is the default; the choice is kept in localStorage. index.html
 *  applies the stored value before first paint to avoid a flash. */
export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(current)
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#141210' : '#F3F0E8')
    try {
      localStorage.setItem(KEY, theme)
    } catch {
      /* storage blocked: the theme still applies for this visit */
    }
  }, [theme])
  return [theme, setTheme]
}

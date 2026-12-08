// Light / dark / system theme. index.html applies the saved choice before first
// paint; this keeps <html class="dark"> in step after that.
import { useEffect, useState } from 'react'
import { cx } from './ui'

export type Theme = 'light' | 'dark' | 'system'
const KEY = 'theme'
const media = window.matchMedia('(prefers-color-scheme: dark)')

function saved(): Theme {
  const t = localStorage.getItem(KEY)
  return t === 'light' || t === 'dark' ? t : 'system'
}

function apply(theme: Theme) {
  const dark = theme === 'dark' || (theme === 'system' && media.matches)
  document.documentElement.classList.toggle('dark', dark)
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(saved)
  useEffect(() => {
    apply(theme)
    if (theme === 'system') localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, theme)
    if (theme !== 'system') return
    const follow = () => apply('system')
    media.addEventListener('change', follow)
    return () => media.removeEventListener('change', follow)
  }, [theme])
  return [theme, setTheme] as const
}

const OPTIONS: { value: Theme; label: string; icon: string }[] = [
  { value: 'light', label: 'Light', icon: 'M12 4V2M12 22v-2M4.9 4.9 3.5 3.5M20.5 20.5l-1.4-1.4M4 12H2M22 12h-2M4.9 19.1l-1.4 1.4M20.5 3.5l-1.4 1.4M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z' },
  { value: 'dark', label: 'Dark', icon: 'M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z' },
  { value: 'system', label: 'Auto', icon: 'M3 4h18v12H3zM8 20h8M12 16v4' },
]

export function ThemeSwitch() {
  const [theme, setTheme] = useTheme()
  return (
    <div role="radiogroup" aria-label="Color theme" className="flex rounded-md border border-line bg-subtle p-0.5">
      {OPTIONS.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={theme === o.value}
          onClick={() => setTheme(o.value)}
          className={cx('flex h-7 flex-1 items-center justify-center gap-1 rounded text-xs font-medium',
            theme === o.value ? 'bg-surface text-fg shadow-sm' : 'text-muted hover:text-fg')}
        >
          <svg aria-hidden="true" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d={o.icon} /></svg>
          {o.label}
        </button>
      ))}
    </div>
  )
}
